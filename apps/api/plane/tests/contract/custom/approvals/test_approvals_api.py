# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from plane.custom.approvals.models import ApprovalFlow, ApprovalRequest, ApprovalRequestStatus
from plane.custom.approvals.registry import ApprovalAdapter, clear_adapters, register_adapter
from plane.custom.approvals.services import submit_request
from plane.custom.rbac.actions import Action
from plane.custom.rbac.models import PolicyAssignment, PolicyRule, SubjectType
from plane.db.models import Project, User, Workspace, WorkspaceMember

pytestmark = pytest.mark.contract


class NoopAdapter(ApprovalAdapter):
    pass


@pytest.fixture(autouse=True)
def adapter():
    clear_adapters()
    register_adapter("timesheet", NoopAdapter())
    yield
    clear_adapters()


def make_user(prefix="u"):
    uid = uuid4().hex[:8]
    return User.objects.create(
        email=f"{prefix}-{uid}@plane.so", username=f"{prefix}_{uid}", display_name=f"{prefix}{uid}"
    )


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def add_member(workspace, role, prefix="m"):
    user = make_user(prefix)
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role, is_active=True)
    return user


def make_workspace(owner=None, role=20):
    owner = owner or make_user("owner")
    ws = Workspace.objects.create(name="Other", owner=owner, slug=f"ws-{uuid4().hex[:8]}")
    WorkspaceMember.objects.create(workspace=ws, member=owner, role=role, is_active=True)
    return ws, owner


def url(workspace, path=""):
    return f"/api/custom/workspaces/{workspace.slug}/approvals/{path}"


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


def make_request(flow, subject, requester):
    return submit_request(flow, subject, requester)


def request_url(workspace, request, suffix=""):
    return url(workspace, f"requests/{request.pk}/{suffix}")


@pytest.mark.django_db
class TestPermissionMatrix:
    def test_anonymous_and_non_members_rejected(self, workspace):
        assert APIClient().get(url(workspace, "inbox/")).status_code in (401, 403)
        outsider = client_for(make_user("out"))
        assert outsider.get(url(workspace, "inbox/")).status_code == 403
        assert outsider.get(url(workspace, "flows/")).status_code == 403

    def test_guest_denied_everywhere(self, workspace):
        guest = client_for(add_member(workspace, 5, "guest"))
        for path in ("inbox/", "requests/", "flows/"):
            assert guest.get(url(workspace, path)).status_code == 403

    def test_member_can_read_inbox_but_not_manage_flows(self, workspace):
        member = client_for(add_member(workspace, 15, "member"))
        assert member.get(url(workspace, "inbox/")).status_code == 200
        assert member.get(url(workspace, "requests/")).status_code == 200
        assert member.get(url(workspace, "flows/")).status_code == 403
        payload = {"name": "F", "subject_type": "timesheet", "steps_definition": [{"type": "project_lead"}]}
        assert member.post(url(workspace, "flows/"), payload, format="json").status_code == 403

    def test_admin_can_manage_flows(self, session_client, workspace):
        assert session_client.get(url(workspace, "flows/")).status_code == 200


@pytest.mark.django_db
class TestFlowsApi:
    def test_flow_crud(self, session_client, workspace):
        approver = add_member(workspace, 15, "approver")
        base = url(workspace, "flows/")
        payload = {
            "name": "Timesheet approval",
            "subject_type": " Timesheet ",
            "steps_definition": [
                {"type": "user", "user_id": str(approver.id)},
                {"type": "role", "role": "15"},
            ],
            "allow_self_approval": False,
            "expiry_hours": 48,
        }
        r = session_client.post(base, payload, format="json")
        assert r.status_code == 201, r.data
        assert r.data["subject_type"] == "timesheet"
        assert r.data["steps_definition"] == [
            {"type": "user", "user_id": str(approver.id)},
            {"type": "role", "role": 15},
        ]
        assert r.data["expiry_hours"] == 48
        flow_id = r.data["id"]

        listed = session_client.get(base).data
        assert [f["name"] for f in listed] == ["Timesheet approval"]
        assert session_client.get(f"{base}{flow_id}/").data["name"] == "Timesheet approval"

        r = session_client.patch(
            f"{base}{flow_id}/",
            {"name": "Renamed", "is_active": False, "expiry_hours": 24},
            format="json",
        )
        assert r.status_code == 200 and r.data["name"] == "Renamed" and r.data["is_active"] is False
        assert session_client.delete(f"{base}{flow_id}/").status_code == 204
        assert session_client.get(base).data == []
        assert session_client.get(f"{base}{flow_id}/").status_code == 404

    def test_flow_validation(self, session_client, workspace, create_user):
        base = url(workspace, "flows/")
        valid_steps = [{"type": "project_lead"}]
        cases = [
            {"subject_type": "timesheet", "steps_definition": valid_steps},
            {"name": "   ", "subject_type": "timesheet", "steps_definition": valid_steps},
            {"name": "F", "subject_type": "  ", "steps_definition": valid_steps},
            {"name": "F", "subject_type": "timesheet", "steps_definition": []},
            {"name": "F", "subject_type": "timesheet", "steps_definition": [{"type": "bad"}]},
            {"name": "F", "subject_type": "timesheet", "steps_definition": "not-a-list"},
            {"name": "F", "subject_type": "timesheet", "steps_definition": valid_steps, "expiry_hours": 0},
            {
                "name": "F",
                "subject_type": "timesheet",
                "steps_definition": [{"type": "user", "user_id": str(uuid4())}],
            },
            {
                "name": "F",
                "subject_type": "timesheet",
                "steps_definition": [{"type": "department_head", "department_id": str(uuid4())}],
            },
        ]
        for case in cases:
            assert session_client.post(base, case, format="json").status_code == 400, case

    def test_name_unique_case_insensitive(self, session_client, workspace):
        base = url(workspace, "flows/")
        payload = {"name": "Flow", "subject_type": "timesheet", "steps_definition": [{"type": "project_lead"}]}
        assert session_client.post(base, payload, format="json").status_code == 201
        assert session_client.post(base, {**payload, "name": "flow"}, format="json").status_code == 400

    def test_foreign_workspace_flow_is_404(self, session_client, workspace):
        foreign_ws, _ = make_workspace()
        foreign_flow = make_flow(foreign_ws, [{"type": "project_lead"}])
        base = url(workspace, f"flows/{foreign_flow.id}/")
        assert session_client.get(base).status_code == 404
        assert session_client.patch(base, {"name": "x"}, format="json").status_code == 404
        assert session_client.delete(base).status_code == 404

    def test_cannot_delete_flow_with_requests(self, session_client, workspace, create_user):
        member = add_member(workspace, 15, "approver")
        flow = make_flow(workspace, [{"type": "user", "user_id": str(member.id)}])
        subject = make_project(workspace, create_user)
        make_request(flow, subject, create_user)
        r = session_client.delete(url(workspace, f"flows/{flow.id}/"))
        assert r.status_code == 400
        assert ApprovalFlow.objects.filter(pk=flow.pk).exists()


@pytest.mark.django_db
class TestRequestsApi:
    def _setup(self, workspace, create_user):
        first = add_member(workspace, 15, "first")
        second = add_member(workspace, 15, "second")
        flow = make_flow(
            workspace,
            [{"type": "user", "user_id": str(first.id)}, {"type": "user", "user_id": str(second.id)}],
        )
        subject = make_project(workspace, create_user)
        request = make_request(flow, subject, create_user)
        return request, first, second

    def test_inbox_visibility_and_step_approval_flow(self, session_client, workspace, create_user):
        request, first, second = self._setup(workspace, create_user)
        first_client = client_for(first)
        second_client = client_for(second)
        outsider = add_member(workspace, 15, "unrelated")
        outsider_client = client_for(outsider)
        other_admin = add_member(workspace, 20, "other_admin")
        other_admin_client = client_for(other_admin)

        # inbox only shows requests the user can act on
        inbox = first_client.get(url(workspace, "inbox/")).data
        assert [r["id"] for r in inbox] == [str(request.id)]
        assert inbox[0]["can_act"] is True and inbox[0]["can_cancel"] is False
        assert second_client.get(url(workspace, "inbox/")).data == []
        # a non-requester admin can override; the requester-admin cannot self-approve
        assert other_admin_client.get(url(workspace, "inbox/")).data[0]["can_act"] is True
        assert session_client.get(url(workspace, "inbox/")).data == []

        # requester, approver and admin can view; unrelated member cannot
        assert session_client.get(request_url(workspace, request)).status_code == 200
        assert first_client.get(request_url(workspace, request)).status_code == 200
        assert outsider_client.get(request_url(workspace, request)).status_code == 403
        assert outsider_client.get(url(workspace, "requests/")).data == []

        # wrong step approver cannot act yet
        r = second_client.post(request_url(workspace, request, "approve/"), {}, format="json")
        assert r.status_code == 403

        r = first_client.post(request_url(workspace, request, "approve/"), {"comment": "ok"}, format="json")
        assert r.status_code == 200, r.data
        assert r.data["status"] == "pending" and r.data["current_step"] == 2
        assert r.data["steps"][0]["status"] == "approved"
        assert str(r.data["steps"][0]["acted_by"]) == str(first.id)
        assert r.data["actions"][-1]["action"] == "approve"
        assert r.data["actions"][-1]["comment"] == "ok"
        assert second_client.get(url(workspace, "inbox/")).data[0]["id"] == str(request.id)

        r = second_client.post(request_url(workspace, request, "approve/"), {}, format="json")
        assert r.status_code == 200 and r.data["status"] == "approved"
        assert r.data["completed_at"] is not None
        assert second_client.get(url(workspace, "inbox/")).data == []

        # terminal requests cannot be acted on
        assert second_client.post(request_url(workspace, request, "reject/"), {}, format="json").status_code == 400

    def test_reject_and_resubmit_via_api(self, session_client, workspace, create_user):
        request, first, _ = self._setup(workspace, create_user)
        first_client = client_for(first)
        r = first_client.post(request_url(workspace, request, "reject/"), {"comment": "no"}, format="json")
        assert r.status_code == 200 and r.data["status"] == "rejected"
        assert r.data["steps"][0]["status"] == "rejected"
        assert r.data["steps"][1]["status"] == "pending"

        flow = request.flow
        subject = Project.objects.get(pk=request.subject_id)
        new_request = make_request(flow, subject, create_user)
        assert new_request.pk != request.pk

        # requester sees both; status + subject filters work
        listed = session_client.get(url(workspace, "requests/")).data
        assert len(listed) == 2
        assert len(session_client.get(url(workspace, "requests/?status=pending")).data) == 1
        assert len(session_client.get(url(workspace, "requests/?subject_type=timesheet")).data) == 2
        assert session_client.get(url(workspace, "requests/?status=rejected")).data[0]["id"] == str(request.id)

    def test_cancel_and_admin_override(self, session_client, workspace, create_user):
        request, first, _ = self._setup(workspace, create_user)
        first_client = client_for(first)
        assert first_client.post(request_url(workspace, request, "cancel/"), {}, format="json").status_code == 403
        other_admin = add_member(workspace, 20, "other_admin")
        admin_client = client_for(other_admin)
        r = admin_client.post(request_url(workspace, request, "approve/"), {"comment": "admin"}, format="json")
        assert r.status_code == 200 and r.data["status"] == "pending"
        override_action = r.data["actions"][-1]
        assert override_action["action"] == "approve" and override_action["is_override"] is True

        # A non-requester workspace admin still cannot cancel the request.
        r = admin_client.post(request_url(workspace, request, "cancel/"), {}, format="json")
        assert r.status_code == 403
        # Requester/admins cannot approve their own request unless the flow allows it.
        r = session_client.post(request_url(workspace, request, "approve/"), {}, format="json")
        assert r.status_code == 403

    def test_requester_cancel(self, session_client, workspace, create_user):
        request, _, _ = self._setup(workspace, create_user)
        r = session_client.post(request_url(workspace, request, "cancel/"), {}, format="json")
        assert r.status_code == 200, r.data
        assert r.data["status"] == "cancelled"
        assert all(step["status"] == "skipped" for step in r.data["steps"])
        assert session_client.get(url(workspace, "inbox/")).data == []

    def test_foreign_workspace_request_is_404(self, session_client, workspace):
        assert session_client.get(url(workspace, f"requests/{uuid4()}/")).status_code == 404
        assert session_client.post(url(workspace, f"requests/{uuid4()}/approve/"), {}, format="json").status_code == 404
        foreign_ws, foreign_owner = make_workspace()
        foreign_approver = add_member(foreign_ws, 15, "foreign_approver")
        flow = make_flow(foreign_ws, [{"type": "user", "user_id": str(foreign_approver.id)}])
        foreign_request = make_request(flow, make_project(foreign_ws, foreign_owner), foreign_owner)
        assert session_client.get(url(workspace, f"requests/{foreign_request.id}/")).status_code == 404
        assert (
            session_client.post(
                url(workspace, f"requests/{foreign_request.id}/approve/"), {}, format="json"
            ).status_code
            == 404
        )

    def test_comment_validation(self, session_client, workspace, create_user):
        request, first, _ = self._setup(workspace, create_user)
        r = client_for(first).post(request_url(workspace, request, "approve/"), {"comment": "x" * 2001}, format="json")
        assert r.status_code == 400

    def test_self_approval_via_api(self, session_client, workspace, create_user):
        flow = make_flow(workspace, [{"type": "user", "user_id": str(create_user.id)}])
        subject = make_project(workspace, create_user)
        with pytest.raises(Exception):
            make_request(flow, subject, create_user)
        r = session_client.patch(url(workspace, f"flows/{flow.id}/"), {"allow_self_approval": True}, format="json")
        assert r.status_code == 200 and r.data["allow_self_approval"] is True
        flow.refresh_from_db()
        request = make_request(flow, subject, create_user)
        r = session_client.post(request_url(workspace, request, "approve/"), {}, format="json")
        assert r.status_code == 200 and r.data["status"] == "approved"


@pytest.mark.django_db
class TestRbacIntegration:
    def test_policy_deny_applies_to_approval_endpoints(self, workspace, create_user):
        approver = add_member(workspace, 15, "approver")
        approver_client = client_for(approver)
        assert approver_client.get(url(workspace, "inbox/")).status_code == 200

        rule = PolicyRule.objects.create(
            workspace=workspace,
            name="Deny approval view",
            action=Action.APPROVAL_VIEW.value,
            resource_type="approval",
        )
        PolicyAssignment.objects.create(
            rule=rule,
            subject_type=SubjectType.USER.value,
            subject_id=str(approver.id),
            scope_type="workspace",
        )
        assert approver_client.get(url(workspace, "inbox/")).status_code == 403

        # deny on approve (act) blocks the POST
        flow = make_flow(workspace, [{"type": "user", "user_id": str(approver.id)}])
        subject = make_project(workspace, create_user)
        request = make_request(flow, subject, create_user)
        act_rule = PolicyRule.objects.create(
            workspace=workspace,
            name="Deny approval act",
            action=Action.APPROVAL_ACT.value,
            resource_type="approval",
        )
        PolicyAssignment.objects.create(
            rule=act_rule,
            subject_type=SubjectType.USER.value,
            subject_id=str(approver.id),
            scope_type="workspace",
        )
        r = approver_client.post(request_url(workspace, request, "approve/"), {}, format="json")
        assert r.status_code == 403
        assert ApprovalRequest.objects.get(pk=request.pk).status == ApprovalRequestStatus.PENDING

    def test_deny_rule_cannot_grant_guest_access(self, workspace, create_user):
        guest = add_member(workspace, 5, "guest")
        rule = PolicyRule.objects.create(
            workspace=workspace,
            name="Deny guest approvals",
            action=Action.APPROVAL_VIEW.value,
            resource_type="approval",
        )
        PolicyAssignment.objects.create(
            rule=rule,
            subject_type=SubjectType.ROLE.value,
            subject_id="5",
            scope_type="workspace",
        )
        assert client_for(guest).get(url(workspace, "inbox/")).status_code == 403
