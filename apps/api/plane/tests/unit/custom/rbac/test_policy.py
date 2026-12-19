# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from uuid import uuid4

import pytest

from plane.custom.company.models import Department, DepartmentMember
from plane.custom.rbac.actions import Action, ResourceType
from plane.custom.rbac.models import PolicyAssignment, PolicyRule, ScopeType, SubjectType
from plane.custom.rbac.policy import PolicyLayer
from plane.custom.teams.models import CustomTeam, TeamMember
from plane.db.models import Project, User, Workspace, WorkspaceMember

pytestmark = pytest.mark.unit


def make_user(prefix="u"):
    uid = uuid4().hex[:8]
    return User.objects.create(email=f"{prefix}-{uid}@plane.so", username=f"{prefix}_{uid}")


def make_workspace(owner):
    slug = f"ws-{uuid4().hex[:8]}"
    ws = Workspace.objects.create(name="W", owner=owner, slug=slug)
    WorkspaceMember.objects.create(workspace=ws, member=owner, role=20)
    return ws


def make_group_member(workspace, role=15):
    user = make_user(f"r{role}")
    WorkspaceMember.objects.create(workspace=workspace, member=user, role=role, is_active=True)
    return user


def deny_rule(workspace, action=Action.DEPARTMENT_VIEW.value, resource=ResourceType.DEPARTMENT.value, **kwargs):
    return PolicyRule.objects.create(
        workspace=workspace,
        name=kwargs.pop("name", f"rule-{uuid4().hex[:6]}"),
        action=action,
        resource_type=resource,
        **kwargs,
    )


def assign(rule, subject_type, subject_id, scope_type=ScopeType.WORKSPACE.value, scope_id=None):
    return PolicyAssignment.objects.create(
        rule=rule, subject_type=subject_type, subject_id=str(subject_id), scope_type=scope_type, scope_id=scope_id
    )


@pytest.mark.django_db
class TestPolicyLayerBasics:
    def test_no_rules_defers_to_core(self, workspace, create_user):
        assert (
            PolicyLayer.check(create_user, Action.DEPARTMENT_VIEW.value, "department", {"workspace": workspace}) is None
        )

    def test_anonymous_defers(self, workspace):
        assert PolicyLayer.check(None, Action.DEPARTMENT_VIEW.value, "department", {"workspace": workspace}) is None

    def test_missing_workspace_defers(self, create_user):
        assert PolicyLayer.check(create_user, Action.DEPARTMENT_VIEW.value, "department", {}) is None

    def test_denies_matching_user_rule_and_ignores_other_actions(self, workspace, create_user):
        rule = deny_rule(workspace)
        assign(rule, SubjectType.USER.value, create_user.id)
        ctx = {"workspace_id": workspace.id}
        assert PolicyLayer.check(create_user, Action.DEPARTMENT_VIEW.value, "department", ctx) is False
        assert PolicyLayer.check(create_user, Action.DEPARTMENT_MANAGE.value, "department", ctx) is None
        assert PolicyLayer.check(create_user, Action.TEAM_VIEW.value, "team", ctx) is None

    def test_only_returns_false_or_none_never_grants(self, workspace, create_user):
        ctx = {"workspace_id": workspace.id}
        assert PolicyLayer.check(create_user, Action.DEPARTMENT_VIEW.value, "department", ctx) is None
        rule = deny_rule(workspace)
        assign(rule, SubjectType.USER.value, create_user.id)
        assert PolicyLayer.check(create_user, Action.DEPARTMENT_VIEW.value, "department", ctx) is False

    def test_resolves_workspace_from_slug(self, workspace, create_user):
        rule = deny_rule(workspace)
        assign(rule, SubjectType.USER.value, create_user.id)
        ctx = {"workspace_slug": workspace.slug}
        assert PolicyLayer.check(create_user, Action.DEPARTMENT_VIEW.value, "department", ctx) is False


@pytest.mark.django_db
class TestPolicySubjects:
    def test_role_subject(self, workspace, create_user):
        rule = deny_rule(workspace)
        assign(rule, SubjectType.ROLE.value, 15)
        member = make_group_member(workspace, 15)
        guest = make_group_member(workspace, 5)
        ctx = {"workspace_id": workspace.id}
        assert PolicyLayer.check(member, Action.DEPARTMENT_VIEW.value, "department", ctx) is False
        assert PolicyLayer.check(guest, Action.DEPARTMENT_VIEW.value, "department", ctx) is None
        # admin (create_user, role 20) is unaffected
        assert PolicyLayer.check(create_user, Action.DEPARTMENT_VIEW.value, "department", ctx) is None

    def test_department_subject(self, workspace, create_user):
        dept = Department.objects.create(workspace=workspace, name="Engineering")
        member = make_group_member(workspace)
        outsider = make_group_member(workspace)
        DepartmentMember.objects.create(department=dept, member=member)
        rule = deny_rule(workspace)
        assign(rule, SubjectType.DEPARTMENT.value, dept.id)
        ctx = {"workspace_id": workspace.id}
        assert PolicyLayer.check(member, Action.DEPARTMENT_VIEW.value, "department", ctx) is False
        assert PolicyLayer.check(outsider, Action.DEPARTMENT_VIEW.value, "department", ctx) is None

    def test_team_subject(self, workspace, create_user):
        team = CustomTeam.objects.create(workspace=workspace, name="Core")
        member = make_group_member(workspace)
        outsider = make_group_member(workspace)
        TeamMember.objects.create(team=team, member=member)
        rule = deny_rule(workspace)
        assign(rule, SubjectType.TEAM.value, team.id)
        ctx = {"workspace_id": workspace.id}
        assert PolicyLayer.check(member, Action.DEPARTMENT_VIEW.value, "department", ctx) is False
        assert PolicyLayer.check(outsider, Action.DEPARTMENT_VIEW.value, "department", ctx) is None


@pytest.mark.django_db
class TestPolicyScopeAndConditions:
    def test_project_scope_only_applies_to_that_project(self, workspace, create_user):
        project = Project.objects.create(name="P", identifier="P1", workspace=workspace, created_by=create_user)
        other = Project.objects.create(name="Q", identifier="P2", workspace=workspace, created_by=create_user)
        rule = deny_rule(workspace, Action.MILESTONE_VIEW.value, ResourceType.MILESTONE.value)
        assign(rule, SubjectType.USER.value, create_user.id, ScopeType.PROJECT.value, project.id)
        base = {"workspace_id": workspace.id}
        assert (
            PolicyLayer.check(create_user, Action.MILESTONE_VIEW.value, "milestone", {**base, "project_id": project.id})
            is False
        )
        assert (
            PolicyLayer.check(create_user, Action.MILESTONE_VIEW.value, "milestone", {**base, "project_id": other.id})
            is None
        )
        assert PolicyLayer.check(create_user, Action.MILESTONE_VIEW.value, "milestone", base) is None

    def test_workspace_scope_applies_to_project_context(self, workspace, create_user):
        project = Project.objects.create(name="P", identifier="P1", workspace=workspace, created_by=create_user)
        rule = deny_rule(workspace, Action.MILESTONE_VIEW.value, ResourceType.MILESTONE.value)
        assign(rule, SubjectType.USER.value, create_user.id)
        ctx = {"workspace_id": workspace.id, "project_id": project.id}
        assert PolicyLayer.check(create_user, Action.MILESTONE_VIEW.value, "milestone", ctx) is False

    def test_inactive_rule_ignored(self, workspace, create_user):
        rule = deny_rule(workspace, is_active=False)
        assign(rule, SubjectType.USER.value, create_user.id)
        assert (
            PolicyLayer.check(create_user, Action.DEPARTMENT_VIEW.value, "department", {"workspace_id": workspace.id})
            is None
        )

    def test_rule_for_other_resource_or_action_ignored(self, workspace, create_user):
        rule = deny_rule(workspace, Action.TEAM_VIEW.value, ResourceType.TEAM.value)
        assign(rule, SubjectType.USER.value, create_user.id)
        assert (
            PolicyLayer.check(create_user, Action.DEPARTMENT_VIEW.value, "department", {"workspace_id": workspace.id})
            is None
        )

    def test_conditions_scalar_list_and_missing_key(self, workspace, create_user):
        rule = deny_rule(workspace, conditions={"priority": "high"})
        assign(rule, SubjectType.USER.value, create_user.id)
        base = {"workspace_id": workspace.id}
        assert (
            PolicyLayer.check(create_user, Action.DEPARTMENT_VIEW.value, "department", {**base, "priority": "high"})
            is False
        )
        assert (
            PolicyLayer.check(create_user, Action.DEPARTMENT_VIEW.value, "department", {**base, "priority": "low"})
            is None
        )
        assert PolicyLayer.check(create_user, Action.DEPARTMENT_VIEW.value, "department", base) is None

        rule.conditions = {"environment": ["prod", "uat"]}
        rule.save()
        assert (
            PolicyLayer.check(create_user, Action.DEPARTMENT_VIEW.value, "department", {**base, "environment": "uat"})
            is False
        )
        assert (
            PolicyLayer.check(create_user, Action.DEPARTMENT_VIEW.value, "department", {**base, "environment": "dev"})
            is None
        )

    def test_unassigned_rule_does_not_match(self, workspace, create_user):
        deny_rule(workspace)
        assert (
            PolicyLayer.check(create_user, Action.DEPARTMENT_VIEW.value, "department", {"workspace_id": workspace.id})
            is None
        )

    def test_matching_rules_reports_all_and_highest_priority_first(self, workspace, create_user):
        low = deny_rule(workspace, priority=200, name="low")
        high = deny_rule(workspace, priority=10, name="high")
        assign(low, SubjectType.USER.value, create_user.id)
        assign(high, SubjectType.ROLE.value, 20)
        matched = PolicyLayer.matching_rules(
            create_user, Action.DEPARTMENT_VIEW.value, "department", {"workspace_id": workspace.id}
        )
        assert [r.name for r in matched] == ["high", "low"]
