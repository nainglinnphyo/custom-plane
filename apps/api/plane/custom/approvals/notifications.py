# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Core ``Notification`` rows created by the approval engine.

The notification center (module 12) is not built yet, so these rows use the existing core
``Notification`` model and a dedicated ``entity_name`` (``custom_approval_request``). They appear
in the core notification API and can later be rendered by the custom notification UI.
"""

from __future__ import annotations

from plane.custom.company.models import DepartmentMember, DepartmentRole
from plane.db.models import Notification, WorkspaceMember

ENTITY_NAME = "custom_approval_request"


def _step_candidates(step, workspace_id) -> set:
    if step.approver_id is not None:
        return {step.approver_id}
    if step.approver_role is not None:
        return set(
            WorkspaceMember.objects.filter(
                workspace_id=workspace_id,
                role=step.approver_role,
                is_active=True,
                deleted_at__isnull=True,
            ).values_list("member_id", flat=True)
        )
    if step.approver_department_id is not None:
        return set(
            DepartmentMember.objects.filter(
                department_id=step.approver_department_id,
                role=DepartmentRole.LEAD.value,
                member__isnull=False,
                member__member_workspace__workspace_id=workspace_id,
                member__member_workspace__is_active=True,
                member__member_workspace__deleted_at__isnull=True,
            ).values_list("member_id", flat=True)
        )
    return set()


def _create(request, *, receiver_id, title, sender, triggered_by_id=None) -> Notification:
    return Notification.objects.create(
        workspace_id=request.workspace_id,
        project_id=request.project_id,
        data={
            "approval_request": {
                "id": str(request.pk),
                "flow_id": str(request.flow_id),
                "flow_name": request.flow.name,
                "subject_type": request.subject_type,
                "subject_id": str(request.subject_id),
                "status": request.status,
                "current_step": request.current_step,
            }
        },
        entity_identifier=request.pk,
        entity_name=ENTITY_NAME,
        title=title,
        message={
            "request_id": str(request.pk),
            "flow_name": request.flow.name,
            "subject_type": request.subject_type,
            "status": request.status,
        },
        sender=sender,
        triggered_by_id=triggered_by_id,
        receiver_id=receiver_id,
    )


def notify_step_approvers(
    request,
    step,
    *,
    title: str,
    sender: str,
    triggered_by_id=None,
) -> int:
    """Notify every eligible approver of ``step`` (excluding the actor and disallowed self)."""
    if step is None:
        return 0
    allow_self = request.flow.allow_self_approval
    created = 0
    for receiver_id in _step_candidates(step, request.workspace_id):
        if triggered_by_id is not None and receiver_id == triggered_by_id:
            continue
        if not allow_self and receiver_id == request.requested_by_id:
            continue
        _create(
            request,
            receiver_id=receiver_id,
            title=title,
            sender=sender,
            triggered_by_id=triggered_by_id,
        )
        created += 1
    return created


def notify_requester(request, *, title: str, sender: str, triggered_by_id=None) -> int:
    """Notify the requester of a terminal transition, unless they performed it themselves."""
    if request.requested_by_id is None:
        return 0
    if triggered_by_id is not None and triggered_by_id == request.requested_by_id:
        return 0
    _create(
        request,
        receiver_id=request.requested_by_id,
        title=title,
        sender=sender,
        triggered_by_id=triggered_by_id,
    )
    return 1
