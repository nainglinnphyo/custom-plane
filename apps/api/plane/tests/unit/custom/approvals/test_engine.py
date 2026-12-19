# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from datetime import timedelta
from uuid import uuid4

import pytest
from django.utils import timezone

from plane.custom.approvals.models import (
    ApprovalAction,
    ApprovalActionType,
    ApprovalFlow,
    ApprovalRequest,
    ApprovalRequestStatus,
    ApprovalStepStatus,
)
from plane.custom.approvals.registry import (
    AdapterNotRegistered,
    ApprovalAdapter,
    clear_adapters,
    get_adapter,
    has_adapter,
    register_adapter,
    unregister_adapter,
)
from plane.custom.approvals.services import (
    ApprovalError,
    act_on_request,
    can_act_on_request,
    can_cancel_request,
    can_view_request,
    cancel_request,
    delete_flow,
    expire_stale_requests,
    inbox_requests,
    resolve_active_flow,
    submit_request,
    visible_requests,
)
from plane.custom.company.models import Department, DepartmentMember, DepartmentRole
from plane.db.models import Notification, Project, User, Workspace, WorkspaceMember

pytestmark = pytest.mark.unit


class RecordingAdapter(ApprovalAdapter):
    def __init__(self):
        self.calls = []
        self.fail_on = None

    def _record(self, name, request):
        if self.fail_on == name:
            raise RuntimeError(f"{name} failed")
        self.calls.append((name, str(request.pk)))

    def lock_subject(self, request):
        self._record("lock_subject", request)

    def unlock_subject(self, request):
        self._record("unlock_subject", request)

    def on_submit(self, request):
        self._record("on_submit", request)

    def on_approved(self, request):
        self._record("on_approved", request)

    def on_rejected(self, request):
        self._record("on_rejected", request)

    def on_cancelled(self, request):
        self._record("on_cancelled", request)

    def on_expired(self, request):
        self._record("on_expired", request)


@pytest.fixture
def adapter():
    clear_adapters()
    instance = RecordingAdapter()
    register_adapter("timesheet", instance)
    yield instance
    clear_adapters()


def make_user(prefix="u"):
    uid = uuid4().hex[:8]
    return User.objects.create(
        email=f"{prefix}-{uid}@plane.so", username=f"{prefix}_{uid}", display_name=f"{prefix}{uid}"
    )


def add_member(workspace, role=15, prefix="m"):
    user = make_user(prefix)
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role, is_active=True)
    return user


def make_workspace(owner=None):
    owner = owner or make_user("owner")
    ws = Workspace.objects.create(name="W", owner=owner, slug=f"ws-{uuid4().hex[:8]}")
    WorkspaceMember.objects.create(workspace=ws, member=owner, role=20, is_active=True)
    return ws, owner


def make_project(workspace, owner, lead=None):
    return Project.objects.create(
        name=f"P {uuid4().hex[:6]}",
        identifier=f"P{uuid4().hex[:4].upper()}",
        workspace=workspace,
        created_by=owner,
        project_lead=lead,
    )


def make_flow(workspace, steps, **kwargs):
    return ApprovalFlow.objects.create(
        workspace=workspace,
        name=kwargs.pop("name", f"Flow {uuid4().hex[:6]}"),
        subject_type=kwargs.pop("subject_type", "timesheet"),
        steps_definition=steps,
        **kwargs,
    )


def make_department(workspace, name="Engineering", lead=None):
    department = Department.objects.create(workspace=workspace, name=name)
    if lead is not None:
        DepartmentMember.objects.create(department=department, member=lead, role=DepartmentRole.LEAD.value)
    return department


@pytest.mark.django_db
class TestSubmission:
    def test_submit_creates_request_steps_action_and_calls_adapter(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        flow = make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}])
        subject = make_project(workspace, create_user)

        request = submit_request(flow, subject, create_user, context={"note": "x"})

        assert request.status == ApprovalRequestStatus.PENDING
        assert request.current_step == 1
        assert request.subject_type == "timesheet"
        assert str(request.subject_id) == str(subject.pk)
        assert request.context == {"note": "x"}
        assert request.expires_at is not None and request.expires_at > timezone.now()
        steps = list(request.steps.order_by("order"))
        assert len(steps) == 1 and steps[0].approver_id == approver.id
        assert steps[0].status == ApprovalStepStatus.PENDING
        actions = list(request.actions.all())
        assert len(actions) == 1 and actions[0].action == ApprovalActionType.SUBMIT
        assert actions[0].actor_id == create_user.id
        assert adapter.calls == [("lock_subject", str(request.pk)), ("on_submit", str(request.pk))]

    def test_resolves_every_rule_type(self, workspace, create_user, adapter):
        user_approver = add_member(workspace, 15, "specific")
        lead = add_member(workspace, 15, "lead")
        department_lead = add_member(workspace, 15, "deptlead")
        department = make_department(workspace, "Engineering", department_lead)
        DepartmentMember.objects.create(department=department, member=create_user, role=DepartmentRole.MEMBER.value)
        project = make_project(workspace, create_user, lead=lead)
        flow = make_flow(
            workspace,
            [
                {"type": "user", "user_id": str(user_approver.id)},
                {"type": "project_lead"},
                {"type": "role", "role": 15},
                {"type": "department_head", "department_id": str(department.id)},
            ],
        )

        request = submit_request(flow, project, create_user, project=project)

        steps = list(request.steps.order_by("order"))
        assert [s.order for s in steps] == [1, 2, 3, 4]
        assert steps[0].approver_id == user_approver.id
        assert steps[1].approver_id == lead.id
        assert steps[2].approver_role == 15
        assert steps[3].approver_department_id == department.id

    def test_department_head_defaults_to_requester_department(self, workspace, create_user, adapter):
        dept_lead = add_member(workspace, 15, "deptlead")
        department = make_department(workspace, "Ops", dept_lead)
        DepartmentMember.objects.create(department=department, member=create_user, role=DepartmentRole.MEMBER.value)
        flow = make_flow(workspace, [{"type": "department_head"}])
        project = make_project(workspace, create_user)

        request = submit_request(flow, project, create_user)
        assert request.steps.get().approver_department_id == department.id

    @pytest.mark.parametrize(
        "steps,message",
        [
            ([], "non-empty"),
            ([{"type": "nope"}], "unsupported"),
            ([{"type": "user"}], "valid user_id"),
            ([{"type": "user", "user_id": "not-a-uuid"}], "valid user_id"),
            ([{"type": "user", "user_id": str(uuid4())}], "active member"),
            ([{"type": "role", "role": 99}], "role must be one of"),
            ([{"type": "role"}], "role must be one of"),
            ([{"type": "department_head", "department_id": str(uuid4())}], "belong to this workspace"),
            ([{"type": "project_lead", "extra": 1}], "unsupported fields"),
            ([{"type": "user", "user_id": "x", "extra": 1}], "unsupported fields"),
        ],
    )
    def test_invalid_steps_rejected(self, workspace, create_user, adapter, steps, message):
        flow = make_flow(workspace, steps)
        subject = make_project(workspace, create_user)
        with pytest.raises(ApprovalError) as exc:
            submit_request(flow, subject, create_user)
        assert message in exc.value.message

    def test_too_many_steps_rejected(self, workspace, create_user, adapter):
        flow = make_flow(workspace, [{"type": "project_lead"}] * 21)
        subject = make_project(workspace, create_user)
        with pytest.raises(ApprovalError) as exc:
            submit_request(flow, subject, create_user)
        assert "at most 20" in exc.value.message

    def test_inactive_flow_rejected(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        flow = make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}], is_active=False)
        subject = make_project(workspace, create_user)
        with pytest.raises(ApprovalError):
            submit_request(flow, subject, create_user)

    def test_non_member_requester_rejected(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        flow = make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}])
        subject = make_project(workspace, create_user)
        outsider = make_user("outsider")
        with pytest.raises(ApprovalError) as exc:
            submit_request(flow, subject, outsider)
        assert exc.value.status_code == 403

    def test_missing_adapter_rejected(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        flow = make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}], subject_type="unknown")
        subject = make_project(workspace, create_user)
        with pytest.raises(ApprovalError) as exc:
            submit_request(flow, subject, create_user)
        assert "No approval adapter" in exc.value.message

    def test_duplicate_pending_subject_rejected(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        flow = make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}])
        subject = make_project(workspace, create_user)
        submit_request(flow, subject, create_user)
        with pytest.raises(ApprovalError) as exc:
            submit_request(flow, subject, create_user)
        assert "already exists" in exc.value.message

    def test_self_approval_blocked_by_default_and_configurable(self, workspace, create_user, adapter):
        flow = make_flow(workspace, [{"type": "user", "user_id": str(create_user.id)}])
        subject = make_project(workspace, create_user)
        with pytest.raises(ApprovalError) as exc:
            submit_request(flow, subject, create_user)
        assert "Self-approval" in exc.value.message

        flow.allow_self_approval = True
        flow.save()
        request = submit_request(flow, subject, create_user)
        assert request.steps.get().approver_id == create_user.id

    def test_role_step_without_other_candidate_rejected(self, workspace, create_user, adapter):
        flow = make_flow(workspace, [{"type": "role", "role": 20}])
        subject = make_project(workspace, create_user)
        # create_user is the only admin and self-approval is off
        with pytest.raises(ApprovalError) as exc:
            submit_request(flow, subject, create_user)
        assert "No eligible approver" in exc.value.message

    def test_department_head_requires_a_lead(self, workspace, create_user, adapter):
        department = make_department(workspace, "Empty")
        flow = make_flow(workspace, [{"type": "department_head", "department_id": str(department.id)}])
        subject = make_project(workspace, create_user)
        with pytest.raises(ApprovalError) as exc:
            submit_request(flow, subject, create_user)
        assert "No eligible department lead" in exc.value.message

    def test_project_lead_requires_project_and_lead(self, workspace, create_user, adapter):
        flow = make_flow(workspace, [{"type": "project_lead"}])
        subject = make_project(workspace, create_user)
        with pytest.raises(ApprovalError) as exc:
            submit_request(flow, subject, create_user)
        assert "project is required" in exc.value.message
        with pytest.raises(ApprovalError) as exc:
            submit_request(flow, subject, create_user, project=subject)
        assert "no active project lead" in exc.value.message

    def test_adapter_failure_rolls_back_submission(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        flow = make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}])
        subject = make_project(workspace, create_user)
        adapter.fail_on = "on_submit"
        with pytest.raises(RuntimeError):
            submit_request(flow, subject, create_user)
        assert not ApprovalRequest.objects.filter(workspace=workspace).exists()


@pytest.mark.django_db
class TestStateMachine:
    def _request(self, workspace, create_user, adapter, steps):
        flow = make_flow(workspace, steps)
        subject = make_project(workspace, create_user)
        return submit_request(flow, subject, create_user), subject

    def test_multi_step_approval_advances_and_completes(self, workspace, create_user, adapter):
        first = add_member(workspace, 15, "first")
        second = add_member(workspace, 15, "second")
        request, _ = self._request(
            workspace,
            create_user,
            adapter,
            [{"type": "user", "user_id": str(first.id)}, {"type": "user", "user_id": str(second.id)}],
        )
        adapter.calls.clear()

        request = act_on_request(request.pk, first, "approve", "  looks good ")
        assert request.status == ApprovalRequestStatus.PENDING
        assert request.current_step == 2
        assert request.steps.get(order=1).status == ApprovalStepStatus.APPROVED
        assert request.steps.get(order=1).acted_by_id == first.id
        assert request.completed_at is None
        action = request.actions.get(action=ApprovalActionType.APPROVE)
        assert action.comment == "looks good" and action.is_override is False
        assert adapter.calls == []  # not final yet

        request = act_on_request(request.pk, second, "approve")
        assert request.status == ApprovalRequestStatus.APPROVED
        assert request.completed_at is not None
        assert request.steps.get(order=2).status == ApprovalStepStatus.APPROVED
        assert adapter.calls == [("on_approved", str(request.pk))]

    def test_reject_is_terminal_and_unlocks_subject(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        other = add_member(workspace, 15, "other")
        request, subject = self._request(
            workspace, create_user, adapter, [{"type": "user", "user_id": str(approver.id)}]
        )
        adapter.calls.clear()

        with pytest.raises(ApprovalError) as exc:
            act_on_request(request.pk, other, "reject")
        assert exc.value.status_code == 403

        request = act_on_request(request.pk, approver, "reject", "missing hours")
        assert request.status == ApprovalRequestStatus.REJECTED
        assert request.steps.get().status == ApprovalStepStatus.REJECTED
        assert adapter.calls == [("unlock_subject", str(request.pk)), ("on_rejected", str(request.pk))]
        action = request.actions.get(action=ApprovalActionType.REJECT)
        assert action.comment == "missing hours"

        with pytest.raises(ApprovalError):
            act_on_request(request.pk, approver, "approve")

        # A rejected subject can be resubmitted as a new request.
        flow = request.flow
        new_request = submit_request(flow, subject, create_user)
        assert new_request.pk != request.pk

    def test_illegal_transitions_rejected(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        request, _ = self._request(workspace, create_user, adapter, [{"type": "user", "user_id": str(approver.id)}])
        act_on_request(request.pk, approver, "approve")
        request.refresh_from_db()
        assert request.status == ApprovalRequestStatus.APPROVED
        with pytest.raises(ApprovalError):
            act_on_request(request.pk, approver, "reject")
        with pytest.raises(ApprovalError):
            cancel_request(request.pk, create_user)
        with pytest.raises(ApprovalError):
            act_on_request(request.pk, approver, "cancel")

    def test_comment_too_long_rejected(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        request, _ = self._request(workspace, create_user, adapter, [{"type": "user", "user_id": str(approver.id)}])
        with pytest.raises(ApprovalError):
            act_on_request(request.pk, approver, "approve", "x" * 2001)

    def test_admin_override_is_logged(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        admin = add_member(workspace, 20, "override-admin")
        request, _ = self._request(workspace, create_user, adapter, [{"type": "user", "user_id": str(approver.id)}])
        request = act_on_request(request.pk, admin, "approve", "override")
        assert request.status == ApprovalRequestStatus.APPROVED
        action = request.actions.get(action=ApprovalActionType.APPROVE)
        assert action.actor_id == admin.id and action.is_override is True
        assert request.steps.get().acted_by_id == admin.id

    def test_role_step_any_role_member_can_act(self, workspace, create_user, adapter):
        first = add_member(workspace, 15, "first")
        second = add_member(workspace, 15, "second")
        flow = make_flow(workspace, [{"type": "role", "role": 15}])
        subject = make_project(workspace, create_user)
        request = submit_request(flow, subject, create_user)

        assert can_act_on_request(request, first)
        assert can_act_on_request(request, second)
        request = act_on_request(request.pk, second, "approve")
        assert request.status == ApprovalRequestStatus.APPROVED
        action = request.actions.get(action=ApprovalActionType.APPROVE)
        assert action.is_override is False and action.actor_id == second.id

    def test_department_head_step_lead_can_act(self, workspace, create_user, adapter):
        lead = add_member(workspace, 15, "lead")
        regular = add_member(workspace, 15, "regular")
        department = make_department(workspace, "Eng", lead)
        DepartmentMember.objects.create(department=department, member=regular, role=DepartmentRole.MEMBER.value)
        flow = make_flow(workspace, [{"type": "department_head", "department_id": str(department.id)}])
        subject = make_project(workspace, create_user)
        request = submit_request(flow, subject, create_user)

        assert can_act_on_request(request, lead)
        assert not can_act_on_request(request, regular)
        with pytest.raises(ApprovalError):
            act_on_request(request.pk, regular, "approve")
        request = act_on_request(request.pk, lead, "approve")
        assert request.status == ApprovalRequestStatus.APPROVED

    def test_self_approval_blocked_at_action_for_group_step(self, workspace, create_user, adapter):
        other_admin = add_member(workspace, 20, "admin")
        flow = make_flow(workspace, [{"type": "role", "role": 20}])
        subject = make_project(workspace, create_user)
        request = submit_request(flow, subject, create_user)
        assert not can_act_on_request(request, create_user)
        with pytest.raises(ApprovalError) as exc:
            act_on_request(request.pk, create_user, "approve")
        assert exc.value.status_code == 403
        request = act_on_request(request.pk, other_admin, "approve")
        assert request.status == ApprovalRequestStatus.APPROVED

    def test_adapter_failure_rolls_back_transition(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        request, _ = self._request(workspace, create_user, adapter, [{"type": "user", "user_id": str(approver.id)}])
        adapter.fail_on = "on_approved"
        with pytest.raises(RuntimeError):
            act_on_request(request.pk, approver, "approve")
        request.refresh_from_db()
        assert request.status == ApprovalRequestStatus.PENDING
        assert request.steps.get().status == ApprovalStepStatus.PENDING
        assert not request.actions.filter(action=ApprovalActionType.APPROVE).exists()

    def test_double_approve_second_attempt_rejected(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        request, _ = self._request(workspace, create_user, adapter, [{"type": "user", "user_id": str(approver.id)}])
        act_on_request(request.pk, approver, "approve")
        with pytest.raises(ApprovalError):
            act_on_request(request.pk, approver, "approve")
        assert request.actions.filter(action=ApprovalActionType.APPROVE).count() == 1

    def test_cancel_by_requester_only(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        request, _ = self._request(workspace, create_user, adapter, [{"type": "user", "user_id": str(approver.id)}])
        adapter.calls.clear()
        with pytest.raises(ApprovalError) as exc:
            cancel_request(request.pk, approver)
        assert exc.value.status_code == 403

        request = cancel_request(request.pk, create_user)
        assert request.status == ApprovalRequestStatus.CANCELLED
        assert request.completed_at is not None
        assert request.steps.get().status == ApprovalStepStatus.SKIPPED
        assert adapter.calls == [("unlock_subject", str(request.pk)), ("on_cancelled", str(request.pk))]
        action = request.actions.get(action=ApprovalActionType.CANCEL)
        assert action.actor_id == create_user.id

    def test_expire_stale_requests(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        request, _ = self._request(workspace, create_user, adapter, [{"type": "user", "user_id": str(approver.id)}])
        fresh_flow = make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}], name="Fresh")
        fresh_subject = make_project(workspace, create_user)
        fresh = submit_request(fresh_flow, fresh_subject, create_user)
        ApprovalRequest.objects.filter(pk=request.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        adapter.calls.clear()

        assert expire_stale_requests() == 1
        request.refresh_from_db()
        fresh.refresh_from_db()
        assert request.status == ApprovalRequestStatus.EXPIRED
        assert request.completed_at is not None
        assert request.steps.get().status == ApprovalStepStatus.SKIPPED
        assert adapter.calls == [("unlock_subject", str(request.pk)), ("on_expired", str(request.pk))]
        assert request.actions.filter(action=ApprovalActionType.EXPIRE).count() == 1
        assert fresh.status == ApprovalRequestStatus.PENDING

    def test_request_not_found(self, create_user):
        with pytest.raises(ApprovalError) as exc:
            act_on_request(uuid4(), create_user, "approve")
        assert exc.value.status_code == 404


@pytest.mark.django_db
class TestVisibilityAndFlows:
    def _seed(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        unrelated = add_member(workspace, 15, "unrelated")
        flow = make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}])
        subject = make_project(workspace, create_user)
        request = submit_request(flow, subject, create_user)
        return request, approver, unrelated, flow, subject

    def test_visibility_and_inbox(self, workspace, create_user, adapter):
        request, approver, unrelated, _, _ = self._seed(workspace, create_user, adapter)

        other_admin = add_member(workspace, 20, "other-admin")
        assert can_view_request(request, create_user)
        assert can_view_request(request, approver)
        assert can_view_request(request, other_admin)
        assert not can_view_request(request, unrelated)

        assert [r.pk for r in inbox_requests(approver, workspace)] == [request.pk]
        assert [r.pk for r in inbox_requests(unrelated, workspace)] == []
        # a non-requester admin can override, so pending requests appear in their inbox too
        assert [r.pk for r in inbox_requests(other_admin, workspace)] == [request.pk]
        # the requester (also an admin) cannot approve their own request while self-approval is off
        assert [r.pk for r in inbox_requests(create_user, workspace)] == []
        assert [r.pk for r in visible_requests(approver, workspace)] == [request.pk]
        assert [r.pk for r in visible_requests(unrelated, workspace)] == []
        assert len(visible_requests(create_user, workspace)) == 1

        act_on_request(request.pk, approver, "approve")
        request.refresh_from_db()
        assert inbox_requests(approver, workspace) == []
        assert can_cancel_request(request, create_user) is False

    def test_cancel_visibility_and_self_approval_inbox(self, workspace, create_user, adapter):
        other_admin = add_member(workspace, 20, "admin2")
        flow = make_flow(workspace, [{"type": "role", "role": 20}])
        subject = make_project(workspace, create_user)
        request = submit_request(flow, subject, create_user)
        assert can_cancel_request(request, create_user)
        assert not can_cancel_request(request, other_admin)
        # requester cannot approve their own request; the other admin can
        assert request.pk not in [r.pk for r in inbox_requests(create_user, workspace)]
        assert request.pk in [r.pk for r in inbox_requests(other_admin, workspace)]

    def test_resolve_active_flow_returns_first_active(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        first = make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}], name="A")
        make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}], name="B")
        make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}], name="C", is_active=False)
        assert resolve_active_flow(workspace, "timesheet").pk == first.pk
        assert resolve_active_flow(workspace, "other") is None

    def test_delete_flow_refused_when_requests_exist(self, workspace, create_user, adapter):
        _, _, _, flow, _ = self._seed(workspace, create_user, adapter)
        with pytest.raises(ApprovalError):
            delete_flow(flow)

    def test_delete_flow_soft_deletes_unused_flow(self, workspace, create_user):
        flow = make_flow(workspace, [{"type": "project_lead"}])
        delete_flow(flow)
        assert not ApprovalFlow.objects.filter(pk=flow.pk).exists()
        assert ApprovalAction.objects.count() == 0


@pytest.mark.django_db
class TestNotifications:
    def test_submission_notifies_specific_approver(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")
        flow = make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}], name="Timesheets")
        subject = make_project(workspace, create_user)

        request = submit_request(flow, subject, create_user)

        notification = Notification.objects.get(entity_name="custom_approval_request")
        assert notification.receiver_id == approver.id
        assert notification.workspace_id == workspace.id
        assert notification.triggered_by_id == create_user.id
        assert notification.entity_identifier == request.pk
        assert notification.sender == "in_app:custom_approvals:requested"
        assert notification.title == "Approval requested: Timesheets"
        assert notification.data["approval_request"]["id"] == str(request.pk)
        assert notification.data["approval_request"]["flow_name"] == "Timesheets"

    def test_role_step_notifies_candidates_except_requester(self, workspace, create_user, adapter):
        first = add_member(workspace, 20, "admin1")
        second = add_member(workspace, 20, "admin2")
        flow = make_flow(workspace, [{"type": "role", "role": 20}])
        subject = make_project(workspace, create_user)
        # create_user is the requester and an admin, but self-approval is disabled.
        request = submit_request(flow, subject, create_user)
        receivers = set(Notification.objects.filter(entity_identifier=request.pk).values_list("receiver_id", flat=True))
        assert receivers == {first.id, second.id}

    def test_step_activation_and_completion_notifications(self, workspace, create_user, adapter):
        first = add_member(workspace, 15, "first")
        second = add_member(workspace, 15, "second")
        flow = make_flow(
            workspace,
            [{"type": "user", "user_id": str(first.id)}, {"type": "user", "user_id": str(second.id)}],
            name="Two-step",
        )
        subject = make_project(workspace, create_user)
        request = submit_request(flow, subject, create_user)

        Notification.objects.filter(entity_identifier=request.pk).delete()
        act_on_request(request.pk, first, "approve")
        activation = Notification.objects.filter(entity_identifier=request.pk)
        assert list(activation.values_list("receiver_id", flat=True)) == [second.id]

        act_on_request(request.pk, second, "approve")
        completion = Notification.objects.filter(
            entity_identifier=request.pk, sender="in_app:custom_approvals:completed"
        )
        assert list(completion.values_list("receiver_id", flat=True)) == [create_user.id]
        assert "approved" in completion.get().title

    def test_reject_cancel_and_expire_notifications(self, workspace, create_user, adapter):
        approver = add_member(workspace, 15, "approver")

        reject_flow = make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}], name="Reject flow")
        reject_request = submit_request(reject_flow, make_project(workspace, create_user), create_user)
        Notification.objects.filter(entity_identifier=reject_request.pk).delete()
        act_on_request(reject_request.pk, approver, "reject")
        reject_notice = Notification.objects.get(entity_identifier=reject_request.pk)
        assert reject_notice.receiver_id == create_user.id
        assert "rejected" in reject_notice.title

        cancel_flow = make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}], name="Cancel flow")
        cancel_request_obj = submit_request(cancel_flow, make_project(workspace, create_user), create_user)
        Notification.objects.filter(entity_identifier=cancel_request_obj.pk).delete()
        cancel_request(cancel_request_obj.pk, create_user)
        cancel_notice = Notification.objects.get(entity_identifier=cancel_request_obj.pk)
        assert cancel_notice.receiver_id == approver.id
        assert "cancelled" in cancel_notice.title

        expire_flow = make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}], name="Expire flow")
        expire_request = submit_request(expire_flow, make_project(workspace, create_user), create_user)
        ApprovalRequest.objects.filter(pk=expire_request.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        Notification.objects.filter(entity_identifier=expire_request.pk).delete()
        expire_stale_requests()
        expire_notice = Notification.objects.get(entity_identifier=expire_request.pk)
        assert expire_notice.receiver_id == create_user.id
        assert "expired" in expire_notice.title

    def test_self_approval_does_not_notify_self(self, workspace, create_user, adapter):
        flow = make_flow(workspace, [{"type": "user", "user_id": str(create_user.id)}], allow_self_approval=True)
        subject = make_project(workspace, create_user)
        request = submit_request(flow, subject, create_user)
        assert not Notification.objects.filter(entity_identifier=request.pk).exists()
        act_on_request(request.pk, create_user, "approve")
        assert not Notification.objects.filter(entity_identifier=request.pk).exists()


class TestAdapterRegistry:
    def test_expire_task_is_on_the_beat_schedule(self):
        from plane.celery import app

        entry = app.conf.beat_schedule["custom-approvals-expire-stale-requests"]
        assert entry["task"] == "plane.custom.approvals.tasks.expire_stale_requests"

    def test_register_class_and_unknown(self):
        class Dummy(ApprovalAdapter):
            pass

        clear_adapters()
        assert not has_adapter("x")
        with pytest.raises(AdapterNotRegistered):
            get_adapter("x")
        register_adapter("x", Dummy)
        assert isinstance(get_adapter("x"), Dummy)
        unregister_adapter("x")
        assert not has_adapter("x")

    def test_invalid_subject_type(self):
        with pytest.raises(ValueError):
            register_adapter("", ApprovalAdapter())
