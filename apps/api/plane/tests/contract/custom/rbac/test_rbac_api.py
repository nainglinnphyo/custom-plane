# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from plane.custom.company.models import Department, DepartmentMember
from plane.custom.rbac.actions import Action, ResourceType
from plane.custom.rbac.models import PolicyAssignment, PolicyRule, SubjectType
from plane.custom.teams.models import CustomTeam, TeamMember
from plane.db.models import Project, ProjectMember, User, Workspace, WorkspaceMember

pytestmark = pytest.mark.contract


def make_user(prefix="u"):
    uid = uuid4().hex[:8]
    return User.objects.create(
        email=f"{prefix}-{uid}@plane.so", username=f"{prefix}_{uid}", display_name=f"{prefix}{uid}"
    )


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_workspace(owner=None, role=20):
    owner = owner or make_user("owner")
    ws = Workspace.objects.create(name="Other", owner=owner, slug=f"ws-{uuid4().hex[:8]}")
    WorkspaceMember.objects.create(workspace=ws, member=owner, role=role)
    return ws, owner


def role_client(workspace, role):
    user = make_user(f"r{role}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role)
    return client_for(user), user


def url(workspace, path=""):
    return f"/api/custom/workspaces/{workspace.slug}/rbac/{path}"


def make_rule(workspace, name="Rule", action=Action.DEPARTMENT_VIEW.value, resource="department", **kwargs):
    return PolicyRule.objects.create(workspace=workspace, name=name, action=action, resource_type=resource, **kwargs)


def make_assignment(rule, subject_type, subject_id, scope_type="workspace", scope_id=None):
    return PolicyAssignment.objects.create(
        rule=rule, subject_type=subject_type, subject_id=str(subject_id), scope_type=scope_type, scope_id=scope_id
    )


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(
        name="P", identifier=f"P{uuid4().hex[:4].upper()}", workspace=workspace, created_by=create_user
    )
    ProjectMember.objects.create(project=project, member=create_user, role=20, is_active=True)
    return project


@pytest.mark.django_db
class TestPermissionMatrix:
    @pytest.mark.parametrize("path", ["rules/", "assignments/", "meta/"])
    def test_anonymous_and_non_members_rejected(self, workspace, path):
        assert APIClient().get(url(workspace, path)).status_code in (401, 403)
        assert client_for(make_user("out")).get(url(workspace, path)).status_code == 403

    @pytest.mark.parametrize("path", ["rules/", "assignments/", "meta/"])
    def test_guest_and_member_cannot_access_rbac_admin(self, workspace, path):
        guest, _ = role_client(workspace, 5)
        member, _ = role_client(workspace, 15)
        assert guest.get(url(workspace, path)).status_code == 403
        assert member.get(url(workspace, path)).status_code == 403

    def test_member_cannot_check(self, workspace):
        member, _ = role_client(workspace, 15)
        assert (
            member.post(url(workspace, "check/"), {"action": Action.DEPARTMENT_VIEW.value}, format="json").status_code
            == 403
        )

    def test_admin_can_access(self, session_client, workspace):
        assert session_client.get(url(workspace, "rules/")).status_code == 200
        assert session_client.get(url(workspace, "assignments/")).status_code == 200
        assert session_client.get(url(workspace, "meta/")).status_code == 200

    def test_inactive_admin_rejected(self, workspace):
        client, user = role_client(workspace, 20)
        WorkspaceMember.objects.filter(workspace=workspace, member=user).update(is_active=False)
        assert client.get(url(workspace, "rules/")).status_code == 403


@pytest.mark.django_db
class TestRulesApi:
    def test_create_list_update_delete(self, session_client, workspace):
        base = url(workspace, "rules/")
        payload = {
            "name": "Deny department view",
            "action": Action.DEPARTMENT_VIEW.value,
            "resource_type": "department",
            "conditions": {"environment": ["prod"]},
            "priority": 10,
        }
        r = session_client.post(base, payload, format="json")
        assert r.status_code == 201, r.data
        assert r.data["effect"] == "deny" and r.data["priority"] == 10
        rule_id = r.data["id"]

        listed = session_client.get(base).data
        assert [x["name"] for x in listed] == ["Deny department view"]

        r = session_client.patch(f"{base}{rule_id}/", {"is_active": False, "priority": 50}, format="json")
        assert r.status_code == 200 and r.data["is_active"] is False and r.data["priority"] == 50
        assert session_client.get(f"{base}{rule_id}/").data["name"] == "Deny department view"

        assert session_client.delete(f"{base}{rule_id}/").status_code == 204
        assert session_client.get(base).data == []
        assert session_client.get(f"{base}{rule_id}/").status_code == 404

    def test_name_unique_case_insensitive(self, session_client, workspace):
        base = url(workspace, "rules/")
        payload = {"name": "No view", "action": Action.DEPARTMENT_VIEW.value, "resource_type": "department"}
        assert session_client.post(base, payload, format="json").status_code == 201
        assert session_client.post(base, {**payload, "name": "no view"}, format="json").status_code == 400

    @pytest.mark.parametrize(
        "overrides",
        [
            {"action": "unknown.action"},
            {"action": Action.DEPARTMENT_VIEW.value, "resource_type": "team"},
            {"conditions": "not-an-object"},
            {"conditions": {"nested": {"a": 1}}},
            {"name": "   "},
        ],
    )
    def test_validation(self, session_client, workspace, overrides):
        payload = {
            "name": "Rule",
            "action": Action.DEPARTMENT_VIEW.value,
            "resource_type": "department",
            **overrides,
        }
        assert session_client.post(url(workspace, "rules/"), payload, format="json").status_code == 400

    def test_cannot_change_action_to_other_resource(self, session_client, workspace):
        rule = make_rule(workspace)
        r = session_client.patch(url(workspace, f"rules/{rule.id}/"), {"action": Action.TEAM_VIEW.value}, format="json")
        assert r.status_code == 400

    def test_cannot_access_other_workspace_rule(self, session_client, workspace):
        foreign_ws, _ = make_workspace()
        foreign_rule = make_rule(foreign_ws)
        assert session_client.get(url(workspace, f"rules/{foreign_rule.id}/")).status_code == 404
        assert (
            session_client.patch(url(workspace, f"rules/{foreign_rule.id}/"), {"name": "x"}, format="json").status_code
            == 404
        )
        assert session_client.delete(url(workspace, f"rules/{foreign_rule.id}/")).status_code == 404


@pytest.mark.django_db
class TestAssignmentsApi:
    def test_user_assignment_crud_and_labels(self, session_client, workspace, create_user):
        rule = make_rule(workspace)
        base = url(workspace, "assignments/")
        payload = {
            "rule": str(rule.id),
            "subject_type": SubjectType.USER.value,
            "subject_id": str(create_user.id),
        }
        r = session_client.post(base, payload, format="json")
        assert r.status_code == 201, r.data
        assert r.data["subject_label"] == create_user.display_name
        assert r.data["scope_type"] == "workspace" and r.data["scope_id"] is None
        assignment_id = r.data["id"]

        # duplicate
        assert session_client.post(base, payload, format="json").status_code == 400

        # list filtered by rule
        assert len(session_client.get(f"{base}?rule={rule.id}").data) == 1
        assert session_client.get(f"{base}?rule={uuid4()}").data == []

        # patch to role subject
        r = session_client.patch(
            f"{base}{assignment_id}/",
            {"subject_type": SubjectType.ROLE.value, "subject_id": "15"},
            format="json",
        )
        assert r.status_code == 200 and r.data["subject_label"] == "Member"

        assert session_client.delete(f"{base}{assignment_id}/").status_code == 204
        assert session_client.get(base).data == []
        assert session_client.get(f"{base}{assignment_id}/").status_code == 404

    def test_department_and_team_subjects(self, session_client, workspace):
        dept = Department.objects.create(workspace=workspace, name="Engineering")
        team = CustomTeam.objects.create(workspace=workspace, name="Core")
        rule = make_rule(workspace)
        base = url(workspace, "assignments/")
        for subject_type, subject_id, label in [
            (SubjectType.DEPARTMENT.value, dept.id, "Engineering"),
            (SubjectType.TEAM.value, team.id, "Core"),
        ]:
            r = session_client.post(
                base,
                {"rule": str(rule.id), "subject_type": subject_type, "subject_id": str(subject_id)},
                format="json",
            )
            assert r.status_code == 201, r.data
            assert r.data["subject_label"] == label

    def test_rejects_foreign_and_malformed_subjects_and_scopes(self, session_client, workspace, create_user):
        rule = make_rule(workspace)
        base = url(workspace, "assignments/")
        foreign_ws, foreign_owner = make_workspace()
        foreign_dept = Department.objects.create(workspace=foreign_ws, name="F")
        foreign_team = CustomTeam.objects.create(workspace=foreign_ws, name="FT")
        foreign_project = Project.objects.create(
            name="FP", identifier=f"F{uuid4().hex[:4].upper()}", workspace=foreign_ws, created_by=foreign_owner
        )
        cases = [
            {"subject_type": "user", "subject_id": str(foreign_owner.id)},
            {"subject_type": "department", "subject_id": str(foreign_dept.id)},
            {"subject_type": "team", "subject_id": str(foreign_team.id)},
            {"subject_type": "role", "subject_id": "99"},
            {"subject_type": "user", "subject_id": "not-a-uuid"},
            {
                "subject_type": "user",
                "subject_id": str(create_user.id),
                "scope_type": "project",
                "scope_id": str(uuid4()),
            },
            {
                "subject_type": "user",
                "subject_id": str(create_user.id),
                "scope_type": "project",
                "scope_id": str(foreign_project.id),
            },
            {
                "subject_type": "user",
                "subject_id": str(create_user.id),
                "scope_type": "workspace",
                "scope_id": str(uuid4()),
            },
        ]
        for case in cases:
            r = session_client.post(base, {"rule": str(rule.id), **case}, format="json")
            assert r.status_code == 400, case

    def test_project_scoped_assignment(self, session_client, workspace, create_user, project):
        rule = make_rule(workspace, Action.MILESTONE_VIEW.value, "milestone")
        base = url(workspace, "assignments/")
        r = session_client.post(
            base,
            {
                "rule": str(rule.id),
                "subject_type": "user",
                "subject_id": str(create_user.id),
                "scope_type": "project",
                "scope_id": str(project.id),
            },
            format="json",
        )
        assert r.status_code == 201, r.data
        assert str(r.data["scope_id"]) == str(project.id)

    def test_cannot_use_foreign_rule(self, session_client, workspace, create_user):
        foreign_ws, _ = make_workspace()
        foreign_rule = make_rule(foreign_ws)
        r = session_client.post(
            url(workspace, "assignments/"),
            {"rule": str(foreign_rule.id), "subject_type": "role", "subject_id": "15"},
            format="json",
        )
        assert r.status_code == 400

    def test_cannot_access_other_workspace_assignment(self, session_client, workspace):
        foreign_ws, _ = make_workspace()
        foreign_rule = make_rule(foreign_ws)
        foreign_assignment = make_assignment(foreign_rule, "role", "15")
        assert session_client.get(url(workspace, f"assignments/{foreign_assignment.id}/")).status_code == 404
        assert session_client.delete(url(workspace, f"assignments/{foreign_assignment.id}/")).status_code == 404


@pytest.mark.django_db
class TestMetaAndCheckApi:
    def test_meta_lists_vocabulary(self, session_client, workspace):
        data = session_client.get(url(workspace, "meta/")).data
        assert {a["value"] for a in data["actions"]} >= {Action.DEPARTMENT_VIEW.value, Action.MILESTONE_MANAGE.value}
        assert {r["value"] for r in data["resources"]} == {r.value for r in ResourceType}
        assert {r["value"] for r in data["roles"]} == {"20", "15", "5"}

    def test_check_reports_match_and_allow(self, session_client, workspace, create_user):
        rule = make_rule(workspace, name="No dept view", action=Action.DEPARTMENT_VIEW.value)
        make_assignment(rule, "user", create_user.id)
        base = url(workspace, "check/")

        denied = session_client.post(base, {"action": Action.DEPARTMENT_VIEW.value}, format="json").data
        assert denied["allowed"] is False
        assert [r["name"] for r in denied["matched_rules"]] == ["No dept view"]

        allowed = session_client.post(base, {"action": Action.TEAM_VIEW.value}, format="json").data
        assert allowed["allowed"] is True and allowed["matched_rules"] == []

    def test_check_project_and_condition_context(self, session_client, workspace, create_user, project):
        rule = make_rule(
            workspace,
            action=Action.MILESTONE_VIEW.value,
            resource="milestone",
            conditions={"priority": "high"},
        )
        make_assignment(rule, "user", create_user.id, scope_type="project", scope_id=project.id)
        base = url(workspace, "check/")

        matching = {
            "action": Action.MILESTONE_VIEW.value,
            "project_id": str(project.id),
            "context": {"priority": "high"},
        }
        assert session_client.post(base, matching, format="json").data["allowed"] is False
        assert (
            session_client.post(base, {**matching, "context": {"priority": "low"}}, format="json").data["allowed"]
            is True
        )
        assert session_client.post(base, {**matching, "project_id": str(uuid4())}, format="json").status_code == 400

    def test_check_rejects_foreign_project(self, session_client, workspace, create_user):
        foreign_ws, foreign_owner = make_workspace()
        foreign_project = Project.objects.create(
            name="FP", identifier=f"F{uuid4().hex[:4].upper()}", workspace=foreign_ws, created_by=foreign_owner
        )
        r = session_client.post(
            url(workspace, "check/"),
            {"action": Action.MILESTONE_VIEW.value, "project_id": str(foreign_project.id)},
            format="json",
        )
        assert r.status_code == 400


@pytest.mark.django_db
class TestPolicyEnforcementOnCustomEndpoints:
    def test_deny_rule_blocks_member_and_leaves_admin(self, session_client, workspace):
        member_client, _ = role_client(workspace, 15)
        dept_url = f"/api/custom/workspaces/{workspace.slug}/departments/"
        assert member_client.get(dept_url).status_code == 200
        rule = make_rule(workspace, action=Action.DEPARTMENT_VIEW.value, resource="department")
        make_assignment(rule, "role", "15")
        assert member_client.get(dept_url).status_code == 403
        assert session_client.get(dept_url).status_code == 200

    def test_deny_write_only_keeps_read(self, session_client, workspace):
        rule = make_rule(workspace, action=Action.DEPARTMENT_MANAGE.value, resource="department")
        make_assignment(rule, "role", "20")
        base = f"/api/custom/workspaces/{workspace.slug}/departments/"
        assert session_client.get(base).status_code == 200
        assert session_client.post(base, {"name": "Eng"}, format="json").status_code == 403

    def test_department_and_team_memberships_are_subjects(self, session_client, workspace, create_user):
        member_client, member = role_client(workspace, 15)
        dept = Department.objects.create(workspace=workspace, name="Eng")
        DepartmentMember.objects.create(department=dept, member=member)
        team = CustomTeam.objects.create(workspace=workspace, name="Core")
        TeamMember.objects.create(team=team, member=member)
        dept_url = f"/api/custom/workspaces/{workspace.slug}/departments/"

        rule = make_rule(workspace, name="dept deny", action=Action.DEPARTMENT_VIEW.value, resource="department")
        make_assignment(rule, "department", dept.id)
        assert member_client.get(dept_url).status_code == 403
        make_assignment(rule, "team", team.id)
        assert member_client.get(dept_url).status_code == 403

    def test_project_scoped_milestone_deny(self, workspace, project, create_user):
        from datetime import date

        from plane.custom.milestones.models import Milestone

        Milestone.objects.create(name="M", due_date=date.today(), project=project)
        member = make_user("m15")
        WorkspaceMember.objects.create(workspace=workspace, member=member, role=15)
        ProjectMember.objects.create(project=project, member=member, role=15, is_active=True)
        client = client_for(member)
        timeline_url = f"/api/custom/workspaces/{workspace.slug}/projects/{project.id}/timeline/"
        assert client.get(timeline_url).status_code == 200

        rule = make_rule(workspace, action=Action.MILESTONE_VIEW.value, resource="milestone")
        make_assignment(rule, "role", "15", scope_type="project", scope_id=project.id)
        assert client.get(timeline_url).status_code == 403

        # another project of the same workspace is unaffected
        other = Project.objects.create(
            name="Q", identifier=f"Q{uuid4().hex[:4].upper()}", workspace=workspace, created_by=create_user
        )
        ProjectMember.objects.create(project=other, member=member, role=15, is_active=True)
        other_url = f"/api/custom/workspaces/{workspace.slug}/projects/{other.id}/timeline/"
        assert client.get(other_url).status_code == 200

    def test_policy_cannot_grant_access_core_denies(self, workspace):
        guest_client, _ = role_client(workspace, 5)
        rule = make_rule(workspace, action=Action.DEPARTMENT_VIEW.value, resource="department")
        make_assignment(rule, "role", "5")
        dept_url = f"/api/custom/workspaces/{workspace.slug}/departments/"
        assert guest_client.get(dept_url).status_code == 403

        # no deny rule for a guest without one: core still denies (restrict-only never grants)
        other_ws, _ = make_workspace()
        assert other_ws.slug != workspace.slug
        assert guest_client.get(f"/api/custom/workspaces/{other_ws.slug}/departments/").status_code == 403

    def test_rbac_admin_endpoints_are_not_blocked_by_policy(self, session_client, workspace):
        rule = make_rule(workspace, action=Action.DEPARTMENT_VIEW.value, resource="department")
        make_assignment(rule, "role", "20")
        assert session_client.get(f"/api/custom/workspaces/{workspace.slug}/departments/").status_code == 403
        # admin can still manage the rule that locked them out
        assert session_client.get(url(workspace, "rules/")).status_code == 200
        assert session_client.delete(url(workspace, f"rules/{rule.id}/")).status_code == 204
        assert session_client.get(f"/api/custom/workspaces/{workspace.slug}/departments/").status_code == 200
