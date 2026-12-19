# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from uuid import uuid4

import pytest

from plane.custom.company.models import Department
from plane.custom.rbac.actions import Action, ResourceType
from plane.custom.rbac.models import PolicyAssignment, PolicyRule, ScopeType, SubjectType
from plane.custom.rbac.services import (
    PolicyError,
    create_assignment,
    delete_rule,
    subject_label_map,
    update_assignment,
    validate_action_resource,
    validate_scope,
    validate_subject,
)
from plane.custom.teams.models import CustomTeam
from plane.db.models import Project, User, Workspace, WorkspaceMember

pytestmark = pytest.mark.unit


def make_user(prefix="u"):
    uid = uuid4().hex[:8]
    return User.objects.create(
        email=f"{prefix}-{uid}@plane.so", username=f"{prefix}_{uid}", display_name=f"{prefix} {uid}"
    )


def make_workspace(owner):
    ws = Workspace.objects.create(name="W", owner=owner, slug=f"ws-{uuid4().hex[:8]}")
    WorkspaceMember.objects.create(workspace=ws, member=owner, role=20)
    return ws


@pytest.mark.django_db
class TestValidateSubject:
    def test_accepts_workspace_member_department_team_and_role(self, workspace, create_user):
        dept = Department.objects.create(workspace=workspace, name="Eng")
        team = CustomTeam.objects.create(workspace=workspace, name="Core")
        assert validate_subject(workspace, SubjectType.USER.value, create_user.id) == str(create_user.id)
        assert validate_subject(workspace, SubjectType.DEPARTMENT.value, dept.id) == str(dept.id)
        assert validate_subject(workspace, SubjectType.TEAM.value, team.id) == str(team.id)
        assert validate_subject(workspace, SubjectType.ROLE.value, "20") == "20"

    def test_rejects_foreign_and_malformed_subjects(self, workspace, create_user):
        foreign_owner = make_user("f")
        foreign = make_workspace(foreign_owner)
        foreign_dept = Department.objects.create(workspace=foreign, name="F")
        foreign_team = CustomTeam.objects.create(workspace=foreign, name="FT")

        with pytest.raises(PolicyError):
            validate_subject(workspace, SubjectType.USER.value, foreign_owner.id)
        with pytest.raises(PolicyError):
            validate_subject(workspace, SubjectType.DEPARTMENT.value, foreign_dept.id)
        with pytest.raises(PolicyError):
            validate_subject(workspace, SubjectType.TEAM.value, foreign_team.id)
        with pytest.raises(PolicyError):
            validate_subject(workspace, SubjectType.USER.value, "not-a-uuid")
        with pytest.raises(PolicyError):
            validate_subject(workspace, SubjectType.ROLE.value, "99")
        with pytest.raises(PolicyError):
            validate_subject(workspace, "group", str(create_user.id))

    def test_rejects_inactive_or_deleted_workspace_members(self, workspace, create_user):
        user = make_user("inactive")
        WorkspaceMember.objects.create(workspace=workspace, member=user, role=15, is_active=False)
        with pytest.raises(PolicyError):
            validate_subject(workspace, SubjectType.USER.value, user.id)


@pytest.mark.django_db
class TestValidateScope:
    def test_workspace_scope_has_no_id(self, workspace):
        assert validate_scope(workspace, ScopeType.WORKSPACE.value, None) is None
        with pytest.raises(PolicyError):
            validate_scope(workspace, ScopeType.WORKSPACE.value, uuid4())

    def test_project_scope_must_belong_to_workspace(self, workspace, create_user):
        project = Project.objects.create(name="P", identifier="P1", workspace=workspace, created_by=create_user)
        assert validate_scope(workspace, ScopeType.PROJECT.value, project.id) == project.id
        with pytest.raises(PolicyError):
            validate_scope(workspace, ScopeType.PROJECT.value, None)
        foreign_owner = make_user("f")
        foreign = make_workspace(foreign_owner)
        foreign_project = Project.objects.create(name="F", identifier="F1", workspace=foreign, created_by=foreign_owner)
        with pytest.raises(PolicyError):
            validate_scope(workspace, ScopeType.PROJECT.value, foreign_project.id)


def test_validate_action_resource():
    validate_action_resource(Action.DEPARTMENT_VIEW.value, ResourceType.DEPARTMENT.value)
    with pytest.raises(PolicyError):
        validate_action_resource(Action.DEPARTMENT_VIEW.value, ResourceType.TEAM.value)


@pytest.mark.django_db
class TestAssignmentsAndLabels:
    def test_create_duplicate_update_delete_rule_cascades(self, workspace, create_user):
        rule = PolicyRule.objects.create(
            workspace=workspace, name="No dept view", action=Action.DEPARTMENT_VIEW.value, resource_type="department"
        )
        assignment = create_assignment(
            workspace,
            rule,
            {
                "subject_type": SubjectType.USER.value,
                "subject_id": str(create_user.id),
                "scope_type": ScopeType.WORKSPACE.value,
                "scope_id": None,
            },
        )
        assert assignment.subject_id == str(create_user.id)

        with pytest.raises(PolicyError):
            create_assignment(
                workspace,
                rule,
                {
                    "subject_type": SubjectType.USER.value,
                    "subject_id": str(create_user.id),
                    "scope_type": ScopeType.WORKSPACE.value,
                },
            )

        updated = update_assignment(
            workspace,
            assignment,
            {"subject_type": SubjectType.ROLE.value, "subject_id": "15", "scope_type": ScopeType.WORKSPACE.value},
        )
        assert updated.subject_type == SubjectType.ROLE.value and updated.subject_id == "15"

        delete_rule(rule)
        assert not PolicyRule.objects.filter(pk=rule.pk).exists()
        assert not PolicyAssignment.objects.filter(rule_id=rule.pk).exists()

    def test_labels_for_all_subject_types(self, workspace, create_user):
        dept = Department.objects.create(workspace=workspace, name="Engineering")
        team = CustomTeam.objects.create(workspace=workspace, name="Core")
        rule = PolicyRule.objects.create(
            workspace=workspace, name="R", action=Action.DEPARTMENT_VIEW.value, resource_type="department"
        )
        rows = [
            PolicyAssignment.objects.create(rule=rule, subject_type="user", subject_id=str(create_user.id)),
            PolicyAssignment.objects.create(rule=rule, subject_type="department", subject_id=str(dept.id)),
            PolicyAssignment.objects.create(rule=rule, subject_type="team", subject_id=str(team.id)),
            PolicyAssignment.objects.create(rule=rule, subject_type="role", subject_id="15"),
        ]
        labels = subject_label_map(rows)
        assert labels[("user", str(create_user.id))] == create_user.display_name
        assert labels[("department", str(dept.id))] == "Engineering"
        assert labels[("team", str(team.id))] == "Core"
        assert labels[("role", "15")] == "Member"
