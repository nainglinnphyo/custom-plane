# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""State machine, approver resolution and visibility rules for the approval engine.

All writes go through this module (the views never duplicate the rules). State transitions run
inside ``transaction.atomic`` with ``select_for_update`` on the request row so two approvals
cannot race each other.
"""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.utils import timezone

from plane.custom.company.models import Department, DepartmentMember, DepartmentRole
from plane.db.models import Project, User, Workspace, WorkspaceMember
from plane.db.models.project import ROLE

from .models import (
    ApprovalAction,
    ApprovalActionType,
    ApprovalFlow,
    ApprovalRequest,
    ApprovalRequestStatus,
    ApprovalStep,
    ApprovalStepStatus,
    ApproverRuleType,
)
from .notifications import notify_requester, notify_step_approvers
from .registry import AdapterNotRegistered, get_adapter

MAX_STEPS = 20
MAX_COMMENT_LENGTH = 2000

ROLE_VALUES = {role.value for role in ROLE}
ROLE_LABELS = {role.value: role.name.title() for role in ROLE}


class ApprovalError(Exception):
    """Raised for rule violations; ``message`` is safe to return to API clients."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _parse_uuid(value):
    try:
        return UUID(str(value))
    except (TypeError, ValueError, AttributeError):
        return None


def _parse_role(value):
    if isinstance(value, bool):
        return None
    try:
        role = int(value)
    except (TypeError, ValueError):
        return None
    return role if role in ROLE_VALUES else None


# ------------------------------------------------------------------ flow validation


def validate_steps_definition(workspace: Workspace, definition) -> list[dict]:
    """Validate and normalise ``ApprovalFlow.steps_definition``.

    Supported rules:
      * ``{"type": "user", "user_id": "<uuid>"}``
      * ``{"type": "project_lead"}``
      * ``{"type": "role", "role": 20|15|5}``
      * ``{"type": "department_head", "department_id": "<uuid>"}`` (department optional; defaults to
        the requester's department at submission time)
    """
    if not isinstance(definition, list) or not definition:
        raise ApprovalError("steps_definition must be a non-empty list.")
    if len(definition) > MAX_STEPS:
        raise ApprovalError(f"A flow can have at most {MAX_STEPS} steps.")

    normalized: list[dict] = []
    for index, step in enumerate(definition, start=1):
        if not isinstance(step, dict):
            raise ApprovalError(f"Step {index} must be an object.")
        rule_type = step.get("type")
        if rule_type not in ApproverRuleType.values:
            raise ApprovalError(f"Step {index} has an unsupported approver type.")

        if rule_type == ApproverRuleType.USER.value:
            unknown = set(step) - {"type", "user_id"}
            if unknown:
                raise ApprovalError(f"Step {index} contains unsupported fields.")
            parsed = _parse_uuid(step.get("user_id"))
            if parsed is None:
                raise ApprovalError(f"Step {index} requires a valid user_id.")
            if not WorkspaceMember.objects.filter(workspace=workspace, member_id=parsed, is_active=True).exists():
                raise ApprovalError(f"Step {index} user must be an active member of this workspace.")
            normalized.append({"type": "user", "user_id": str(parsed)})

        elif rule_type == ApproverRuleType.ROLE.value:
            unknown = set(step) - {"type", "role"}
            if unknown:
                raise ApprovalError(f"Step {index} contains unsupported fields.")
            role = _parse_role(step.get("role"))
            if role is None:
                raise ApprovalError(f"Step {index} role must be one of 20, 15 or 5.")
            normalized.append({"type": "role", "role": role})

        elif rule_type == ApproverRuleType.PROJECT_LEAD.value:
            unknown = set(step) - {"type"}
            if unknown:
                raise ApprovalError(f"Step {index} contains unsupported fields.")
            normalized.append({"type": "project_lead"})

        else:  # department_head
            unknown = set(step) - {"type", "department_id"}
            if unknown:
                raise ApprovalError(f"Step {index} contains unsupported fields.")
            department_id = step.get("department_id")
            if department_id in (None, ""):
                normalized.append({"type": "department_head"})
            else:
                parsed = _parse_uuid(department_id)
                if parsed is None:
                    raise ApprovalError(f"Step {index} department_id must be a valid UUID.")
                if not Department.objects.filter(pk=parsed, workspace=workspace).exists():
                    raise ApprovalError(f"Step {index} department does not belong to this workspace.")
                normalized.append({"type": "department_head", "department_id": str(parsed)})

    return normalized


# ------------------------------------------------------------------ approver resolution


def _active_workspace_member(workspace_id, user_id):
    return (
        WorkspaceMember.objects.filter(workspace_id=workspace_id, member_id=user_id, is_active=True)
        .select_related("member")
        .first()
    )


def _resolve_step(workspace: Workspace, definition: dict, requester: User, project=None) -> dict:
    """Resolve one step definition into ApprovalStep assignee kwargs at submission time."""
    rule_type = definition.get("type")

    if rule_type == ApproverRuleType.USER.value:
        parsed = _parse_uuid(definition.get("user_id"))
        membership = _active_workspace_member(workspace.id, parsed) if parsed else None
        if membership is None:
            raise ApprovalError("A user step references a user who is not an active workspace member.")
        return {"approver": membership.member}

    if rule_type == ApproverRuleType.ROLE.value:
        role = _parse_role(definition.get("role"))
        if role is None:
            raise ApprovalError("Invalid role in approval flow.")
        return {"approver_role": role}

    if rule_type == ApproverRuleType.PROJECT_LEAD.value:
        if project is None:
            raise ApprovalError("A project is required to resolve a project lead approver.")
        lead = project.project_lead
        if lead is None or _active_workspace_member(workspace.id, lead.id) is None:
            raise ApprovalError("The project has no active project lead to approve this step.")
        return {"approver": lead}

    # department_head
    department_id = definition.get("department_id")
    if department_id:
        department = Department.objects.filter(pk=_parse_uuid(department_id), workspace=workspace).first()
        if department is None:
            raise ApprovalError("The department for this step no longer exists.")
    else:
        department = (
            Department.objects.filter(
                workspace=workspace,
                memberships__member=requester,
                memberships__deleted_at__isnull=True,
            )
            .distinct()
            .order_by("name")
            .first()
        )
        if department is None:
            raise ApprovalError("Could not determine a department for the requester.")
    return {"approver_department": department}


def _ensure_step_has_candidates(workspace: Workspace, definition: dict, requester: User, allow_self_approval: bool):
    """Reject a submission that would leave a group step with no eligible approver."""
    rule_type = definition.get("type")
    if rule_type == ApproverRuleType.ROLE.value:
        role = _parse_role(definition.get("role"))
        candidates = WorkspaceMember.objects.filter(
            workspace=workspace, role=role, is_active=True, member__isnull=False
        )
        if not allow_self_approval:
            candidates = candidates.exclude(member=requester)
        if not candidates.exists():
            raise ApprovalError("No eligible approver is available for a role step.")
    elif rule_type == ApproverRuleType.DEPARTMENT_HEAD.value:
        department_kwargs = _resolve_step(workspace, definition, requester)["approver_department"]
        candidates = DepartmentMember.objects.filter(
            department=department_kwargs,
            role=DepartmentRole.LEAD.value,
            member__isnull=False,
            member__member_workspace__workspace=workspace,
            member__member_workspace__is_active=True,
            member__member_workspace__deleted_at__isnull=True,
        )
        if not allow_self_approval:
            candidates = candidates.exclude(member=requester)
        if not candidates.exists():
            raise ApprovalError("No eligible department lead is available for this step.")


# ------------------------------------------------------------------ submission


@transaction.atomic
def submit_request(
    flow: ApprovalFlow,
    subject,
    requested_by: User,
    project=None,
    context: dict | None = None,
) -> ApprovalRequest:
    """Create a pending request + its steps + the ``submit`` action for ``subject``.

    Called by subject modules (timesheets in PR 6) inside their own submission flow.
    """
    workspace = flow.workspace
    if not flow.is_active:
        raise ApprovalError("Cannot submit to an inactive approval flow.")
    if _active_workspace_member(workspace.id, requested_by.id) is None:
        raise ApprovalError("Requester is not an active member of this workspace.", 403)

    if project is not None:
        project = Project.objects.filter(pk=getattr(project, "pk", project), workspace=workspace).first()
        if project is None:
            raise ApprovalError("Project does not belong to this workspace.")

    subject_pk = getattr(subject, "pk", None)
    if subject_pk is None:
        raise ApprovalError("Subject must be a saved model instance.")
    subject_content_type = ContentType.objects.get_for_model(subject)

    try:
        adapter = get_adapter(flow.subject_type)
    except AdapterNotRegistered as e:
        raise ApprovalError(str(e)) from e

    normalized_steps = validate_steps_definition(workspace, flow.steps_definition)

    if ApprovalRequest.objects.filter(
        workspace=workspace,
        subject_content_type=subject_content_type,
        subject_id=subject_pk,
        status=ApprovalRequestStatus.PENDING,
    ).exists():
        raise ApprovalError("A pending approval request already exists for this subject.")

    resolved_steps = []
    for definition in normalized_steps:
        kwargs = _resolve_step(workspace, definition, requested_by, project=project)
        if "approver" in kwargs and not flow.allow_self_approval and kwargs["approver"].pk == requested_by.pk:
            raise ApprovalError("Self-approval is not allowed for this flow.")
        if definition["type"] in (ApproverRuleType.ROLE.value, ApproverRuleType.DEPARTMENT_HEAD.value):
            _ensure_step_has_candidates(workspace, definition, requested_by, flow.allow_self_approval)
        resolved_steps.append(kwargs)

    now = timezone.now()
    expires_at = now + timedelta(hours=flow.expiry_hours) if flow.expiry_hours else None
    request = ApprovalRequest.objects.create(
        workspace=workspace,
        flow=flow,
        subject_type=flow.subject_type,
        subject_content_type=subject_content_type,
        subject_id=subject_pk,
        project=project,
        requested_by=requested_by,
        status=ApprovalRequestStatus.PENDING,
        current_step=1,
        expires_at=expires_at,
        context=context or {},
    )
    steps = [
        ApprovalStep.objects.create(request=request, order=order, **kwargs)
        for order, kwargs in enumerate(resolved_steps, start=1)
    ]
    ApprovalAction.objects.create(request=request, actor=requested_by, action=ApprovalActionType.SUBMIT)

    adapter.lock_subject(request)
    adapter.on_submit(request)
    notify_step_approvers(
        request,
        steps[0],
        title=f"Approval requested: {flow.name}",
        sender="in_app:custom_approvals:requested",
        triggered_by_id=requested_by.id,
    )
    return request


# ------------------------------------------------------------------ candidate matching


def _membership_for(user, workspace_id):
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    return WorkspaceMember.objects.filter(workspace_id=workspace_id, member=user, is_active=True).first()


def _lead_department_ids(user_id, workspace_id) -> set[str]:
    return {
        str(pk)
        for pk in DepartmentMember.objects.filter(
            member_id=user_id,
            role=DepartmentRole.LEAD.value,
            department__workspace_id=workspace_id,
            department__deleted_at__isnull=True,
        ).values_list("department_id", flat=True)
    }


def _step_matches(step: ApprovalStep, user_id, role, lead_department_ids: set[str]) -> bool:
    if step.approver_id is not None:
        return step.approver_id == user_id
    if step.approver_role is not None:
        return step.approver_role == role
    if step.approver_department_id is not None:
        return str(step.approver_department_id) in lead_department_ids
    return False


def is_step_candidate(step: ApprovalStep, user, workspace_id) -> bool:
    membership = _membership_for(user, workspace_id)
    if membership is None:
        return False
    return _step_matches(
        step,
        user.id,
        membership.role,
        _lead_department_ids(user.id, workspace_id),
    )


def _steps_list(request: ApprovalRequest) -> list[ApprovalStep]:
    return list(request.steps.all())


def can_view_request(request: ApprovalRequest, user, workspace_id=None) -> bool:
    """Requester, any step approver/group member, or a workspace admin may view a request."""
    workspace_id = workspace_id or request.workspace_id
    membership = _membership_for(user, workspace_id)
    if membership is None:
        return False
    if membership.role == ROLE.ADMIN.value:
        return True
    if request.requested_by_id == user.id:
        return True
    lead_ids = _lead_department_ids(user.id, workspace_id)
    return any(_step_matches(step, user.id, membership.role, lead_ids) for step in _steps_list(request))


def _can_act(request: ApprovalRequest, user, membership, lead_ids) -> bool:
    if request.status != ApprovalRequestStatus.PENDING:
        return False
    active_step = next((s for s in _steps_list(request) if s.order == request.current_step), None)
    if active_step is None or active_step.status != ApprovalStepStatus.PENDING:
        return False
    if request.requested_by_id == user.id and not request.flow.allow_self_approval:
        return False
    if _step_matches(active_step, user.id, membership.role, lead_ids):
        return True
    # workspace Admin override (logged as is_override in ApprovalAction)
    return membership.role == ROLE.ADMIN.value


def can_act_on_request(request: ApprovalRequest, user, workspace_id=None) -> bool:
    workspace_id = workspace_id or request.workspace_id
    membership = _membership_for(user, workspace_id)
    if membership is None:
        return False
    return _can_act(request, user, membership, _lead_department_ids(user.id, workspace_id))


def can_cancel_request(request: ApprovalRequest, user) -> bool:
    return request.status == ApprovalRequestStatus.PENDING and request.requested_by_id == user.id


def visible_requests(user, workspace: Workspace, queryset=None):
    """Requests the user may see: admins see all, members see own + requests they approve."""
    qs = queryset if queryset is not None else ApprovalRequest.objects.filter(workspace=workspace)
    qs = (
        qs.filter(workspace=workspace)
        .select_related("flow", "project", "requested_by")
        .prefetch_related(
            "steps", "actions", "actions__actor", "steps__approver", "steps__acted_by", "steps__approver_department"
        )
    )
    membership = _membership_for(user, workspace.id)
    if membership is None:
        return []
    requests = list(qs)
    if membership.role == ROLE.ADMIN.value:
        return requests
    lead_ids = _lead_department_ids(user.id, workspace.id)
    visible = []
    for item in requests:
        if item.requested_by_id == user.id:
            visible.append(item)
        elif any(_step_matches(step, user.id, membership.role, lead_ids) for step in _steps_list(item)):
            visible.append(item)
    return visible


def inbox_requests(user, workspace: Workspace) -> list[ApprovalRequest]:
    """Pending requests the user can act on right now (step candidate or admin override)."""
    membership = _membership_for(user, workspace.id)
    if membership is None:
        return []
    qs = (
        ApprovalRequest.objects.filter(workspace=workspace, status=ApprovalRequestStatus.PENDING)
        .select_related("flow", "project", "requested_by")
        .prefetch_related(
            "steps", "actions", "actions__actor", "steps__approver", "steps__acted_by", "steps__approver_department"
        )
    )
    lead_ids = _lead_department_ids(user.id, workspace.id)
    return [item for item in qs if _can_act(item, user, membership, lead_ids)]


# ------------------------------------------------------------------ transitions


def _adapter_for(request: ApprovalRequest):
    try:
        return get_adapter(request.subject_type)
    except AdapterNotRegistered as e:
        raise ApprovalError(str(e)) from e


def _validate_comment(comment) -> str:
    comment = (comment or "").strip()
    if len(comment) > MAX_COMMENT_LENGTH:
        raise ApprovalError(f"Comment must be at most {MAX_COMMENT_LENGTH} characters.")
    return comment


@transaction.atomic
def act_on_request(request_id, actor: User, action: str, comment: str = "") -> ApprovalRequest:
    """Approve or reject the active step of a pending request."""
    if action not in ("approve", "reject"):
        raise ApprovalError("Unsupported approval action.")
    comment = _validate_comment(comment)

    request = (
        ApprovalRequest.objects.select_for_update(of=("self",))
        .select_related("flow", "workspace", "requested_by")
        .filter(pk=request_id)
        .first()
    )
    if request is None:
        raise ApprovalError("Approval request not found.", 404)
    workspace = request.workspace
    membership = _membership_for(actor, workspace.id)
    if membership is None:
        raise ApprovalError("You are not an active member of this workspace.", 403)
    if request.status != ApprovalRequestStatus.PENDING:
        raise ApprovalError("Only pending approval requests can be acted on.")

    active_step = ApprovalStep.objects.select_for_update().filter(request=request, order=request.current_step).first()
    if active_step is None or active_step.status != ApprovalStepStatus.PENDING:
        raise ApprovalError("The active approval step is not pending.")

    candidate = _step_matches(
        active_step,
        actor.id,
        membership.role,
        _lead_department_ids(actor.id, workspace.id),
    )
    is_admin = membership.role == ROLE.ADMIN.value
    if not candidate and not is_admin:
        raise ApprovalError("Only the active step approver or a workspace admin can act on this request.", 403)
    if request.requested_by_id == actor.id and not request.flow.allow_self_approval:
        raise ApprovalError("Self-approval is not allowed for this flow.", 403)
    is_override = is_admin and not candidate

    now = timezone.now()
    if action == "approve":
        active_step.status = ApprovalStepStatus.APPROVED
        active_step.acted_at = now
        active_step.acted_by = actor
        active_step.save(update_fields=["status", "acted_at", "acted_by", "updated_at"])
        next_step = (
            ApprovalStep.objects.filter(request=request, order__gt=request.current_step).order_by("order").first()
        )
        if next_step is not None:
            request.current_step = next_step.order
            request.save(update_fields=["current_step", "updated_at"])
        else:
            request.status = ApprovalRequestStatus.APPROVED
            request.completed_at = now
            request.save(update_fields=["status", "completed_at", "updated_at"])
        ApprovalAction.objects.create(
            request=request,
            step=active_step,
            actor=actor,
            action=ApprovalActionType.APPROVE,
            comment=comment,
            is_override=is_override,
        )
        if request.status == ApprovalRequestStatus.APPROVED:
            _adapter_for(request).on_approved(request)
            notify_requester(
                request,
                title=f"Approval request approved: {request.flow.name}",
                sender="in_app:custom_approvals:completed",
                triggered_by_id=actor.id,
            )
        else:
            notify_step_approvers(
                request,
                next_step,
                title=f"Approval requested: {request.flow.name}",
                sender="in_app:custom_approvals:requested",
                triggered_by_id=actor.id,
            )
        return request

    # reject
    active_step.status = ApprovalStepStatus.REJECTED
    active_step.acted_at = now
    active_step.acted_by = actor
    active_step.save(update_fields=["status", "acted_at", "acted_by", "updated_at"])
    request.status = ApprovalRequestStatus.REJECTED
    request.completed_at = now
    request.save(update_fields=["status", "completed_at", "updated_at"])
    ApprovalAction.objects.create(
        request=request,
        step=active_step,
        actor=actor,
        action=ApprovalActionType.REJECT,
        comment=comment,
        is_override=is_override,
    )
    adapter = _adapter_for(request)
    adapter.unlock_subject(request)
    adapter.on_rejected(request)
    notify_requester(
        request,
        title=f"Approval request rejected: {request.flow.name}",
        sender="in_app:custom_approvals:completed",
        triggered_by_id=actor.id,
    )
    return request


@transaction.atomic
def cancel_request(request_id, actor: User) -> ApprovalRequest:
    """Cancel a pending request (requester only)."""
    request = (
        ApprovalRequest.objects.select_for_update(of=("self",))
        .select_related("flow", "workspace", "requested_by")
        .filter(pk=request_id)
        .first()
    )
    if request is None:
        raise ApprovalError("Approval request not found.", 404)
    if request.requested_by_id != actor.id:
        raise ApprovalError("Only the requester can cancel this approval request.", 403)
    if request.status != ApprovalRequestStatus.PENDING:
        raise ApprovalError("Only pending approval requests can be cancelled.")

    now = timezone.now()
    active_step = ApprovalStep.objects.filter(
        request=request, order=request.current_step, status=ApprovalStepStatus.PENDING
    ).first()
    ApprovalStep.objects.filter(request=request, status=ApprovalStepStatus.PENDING).update(
        status=ApprovalStepStatus.SKIPPED, updated_at=now
    )
    request.status = ApprovalRequestStatus.CANCELLED
    request.completed_at = now
    request.save(update_fields=["status", "completed_at", "updated_at"])
    ApprovalAction.objects.create(request=request, actor=actor, action=ApprovalActionType.CANCEL, comment="")
    adapter = _adapter_for(request)
    adapter.unlock_subject(request)
    adapter.on_cancelled(request)
    notify_step_approvers(
        request,
        active_step,
        title=f"Approval request cancelled: {request.flow.name}",
        sender="in_app:custom_approvals:completed",
        triggered_by_id=actor.id,
    )
    return request


def expire_stale_requests() -> int:
    """Expire pending requests whose ``expires_at`` has passed. Returns the number expired."""
    now = timezone.now()
    pending_ids = list(
        ApprovalRequest.objects.filter(
            status=ApprovalRequestStatus.PENDING,
            expires_at__isnull=False,
            expires_at__lte=now,
        ).values_list("pk", flat=True)
    )
    expired = 0
    for request_id in pending_ids:
        with transaction.atomic():
            request = (
                ApprovalRequest.objects.select_for_update(of=("self",))
                .select_related("flow")
                .filter(pk=request_id, status=ApprovalRequestStatus.PENDING)
                .first()
            )
            if request is None or request.expires_at is None or request.expires_at > timezone.now():
                continue
            transition_time = timezone.now()
            ApprovalStep.objects.filter(request=request, status=ApprovalStepStatus.PENDING).update(
                status=ApprovalStepStatus.SKIPPED, updated_at=transition_time
            )
            request.status = ApprovalRequestStatus.EXPIRED
            request.completed_at = transition_time
            request.save(update_fields=["status", "completed_at", "updated_at"])
            ApprovalAction.objects.create(request=request, action=ApprovalActionType.EXPIRE)
            adapter = _adapter_for(request)
            adapter.unlock_subject(request)
            adapter.on_expired(request)
            notify_requester(
                request,
                title=f"Approval request expired: {request.flow.name}",
                sender="in_app:custom_approvals:completed",
            )
            expired += 1
    return expired


def resolve_active_flow(workspace: Workspace, subject_type: str) -> ApprovalFlow | None:
    """Return the active flow a subject module should submit to for ``subject_type``."""
    return (
        ApprovalFlow.objects.filter(workspace=workspace, subject_type=subject_type, is_active=True)
        .order_by("created_at")
        .first()
    )


def delete_flow(flow: ApprovalFlow) -> None:
    if ApprovalRequest.objects.filter(flow=flow).exists():
        raise ApprovalError("This flow has approval requests; deactivate it instead of deleting it.")
    flow.delete()


__all__ = [
    "ApprovalError",
    "act_on_request",
    "can_act_on_request",
    "can_cancel_request",
    "can_view_request",
    "cancel_request",
    "delete_flow",
    "expire_stale_requests",
    "inbox_requests",
    "is_step_candidate",
    "resolve_active_flow",
    "submit_request",
    "validate_steps_definition",
    "visible_requests",
]
