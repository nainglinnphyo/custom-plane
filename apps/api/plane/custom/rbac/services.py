# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Business rules for RBAC rules and assignments. Views call these; they never duplicate the rules."""

from uuid import UUID

from django.db import transaction

from plane.custom.company.models import Department
from plane.custom.teams.models import CustomTeam
from plane.db.models import Project, User, Workspace, WorkspaceMember
from plane.db.models.project import ROLE

from .models import PolicyAssignment, PolicyRule, ScopeType, SubjectType

ROLE_SUBJECT_VALUES = {str(role.value) for role in ROLE}
ROLE_LABELS = {str(ROLE.ADMIN.value): "Admin", str(ROLE.MEMBER.value): "Member", str(ROLE.GUEST.value): "Guest"}


class PolicyError(Exception):
    """Raised for rule violations; ``message`` is safe to return to API clients."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _parse_uuid(value):
    try:
        return UUID(str(value))
    except (TypeError, ValueError, AttributeError):
        return None


def validate_subject(workspace: Workspace, subject_type: str, subject_id) -> str:
    """Validate that the subject exists in this workspace and return its normalised string id.

    Foreign or malformed ids are reported with a generic message so an admin cannot use this
    endpoint to probe another workspace's objects.
    """
    if subject_type not in SubjectType.values:
        raise PolicyError("Invalid subject type.")
    raw = str(subject_id).strip()
    if subject_type == SubjectType.ROLE.value:
        if raw not in ROLE_SUBJECT_VALUES:
            raise PolicyError("Invalid subject: role must be one of 20, 15 or 5.")
        return raw

    parsed = _parse_uuid(raw)
    if parsed is None:
        raise PolicyError("Invalid subject.")
    if subject_type == SubjectType.USER.value:
        exists = WorkspaceMember.objects.filter(workspace=workspace, member_id=parsed, is_active=True).exists()
    elif subject_type == SubjectType.DEPARTMENT.value:
        exists = Department.objects.filter(pk=parsed, workspace=workspace).exists()
    else:  # team
        exists = CustomTeam.objects.filter(pk=parsed, workspace=workspace).exists()
    if not exists:
        raise PolicyError("Invalid subject.")
    return str(parsed)


def validate_scope(workspace: Workspace, scope_type: str, scope_id) -> UUID | None:
    """Return the normalised scope id (None for workspace scope) after validating the target."""
    if scope_type not in ScopeType.values:
        raise PolicyError("Invalid scope type.")
    if scope_type == ScopeType.WORKSPACE.value:
        if scope_id is not None:
            raise PolicyError("A workspace-scoped assignment must not have a scope id.")
        return None
    parsed = _parse_uuid(scope_id)
    if parsed is None:
        raise PolicyError("Project scope requires a valid project id.")
    if not Project.objects.filter(pk=parsed, workspace=workspace).exists():
        raise PolicyError("Invalid scope: project does not belong to this workspace.")
    return parsed


def validate_action_resource(action: str, resource_type: str) -> None:
    from .actions import action_resource

    if action_resource(action) != resource_type:
        raise PolicyError("The action does not belong to the selected resource type.")


@transaction.atomic
def delete_rule(rule: PolicyRule) -> None:
    PolicyAssignment.objects.filter(rule=rule).delete()
    rule.delete()


@transaction.atomic
def create_assignment(workspace: Workspace, rule: PolicyRule, cleaned: dict) -> PolicyAssignment:
    subject_id = validate_subject(workspace, cleaned["subject_type"], cleaned["subject_id"])
    scope_id = validate_scope(workspace, cleaned["scope_type"], cleaned.get("scope_id"))
    duplicate = PolicyAssignment.objects.filter(
        rule=rule,
        subject_type=cleaned["subject_type"],
        subject_id=subject_id,
        scope_type=cleaned["scope_type"],
        scope_id=scope_id,
    ).exists()
    if duplicate:
        raise PolicyError("This assignment already exists for the rule.")
    return PolicyAssignment.objects.create(
        rule=rule,
        subject_type=cleaned["subject_type"],
        subject_id=subject_id,
        scope_type=cleaned["scope_type"],
        scope_id=scope_id,
    )


@transaction.atomic
def update_assignment(workspace: Workspace, assignment: PolicyAssignment, cleaned: dict) -> PolicyAssignment:
    subject_type = cleaned.get("subject_type", assignment.subject_type)
    subject_id = validate_subject(workspace, subject_type, cleaned.get("subject_id", assignment.subject_id))
    scope_type = cleaned.get("scope_type", assignment.scope_type)
    scope_value = cleaned.get("scope_id", assignment.scope_id) if "scope_id" in cleaned else assignment.scope_id
    if scope_type == ScopeType.WORKSPACE.value:
        scope_id = validate_scope(workspace, scope_type, cleaned.get("scope_id"))
    else:
        scope_id = validate_scope(workspace, scope_type, scope_value)
    rule = cleaned.get("rule", assignment.rule)
    duplicate = (
        PolicyAssignment.objects.filter(
            rule=rule,
            subject_type=subject_type,
            subject_id=subject_id,
            scope_type=scope_type,
            scope_id=scope_id,
        )
        .exclude(pk=assignment.pk)
        .exists()
    )
    if duplicate:
        raise PolicyError("This assignment already exists for the rule.")
    assignment.rule = rule
    assignment.subject_type = subject_type
    assignment.subject_id = subject_id
    assignment.scope_type = scope_type
    assignment.scope_id = scope_id
    assignment.save()
    return assignment


def subject_label_map(assignments) -> dict[tuple[str, str], str]:
    """Resolve display labels for a batch of assignments without per-row queries."""
    assignments = list(assignments)
    labels: dict[tuple[str, str], str] = {}
    user_ids = [
        a.subject_id
        for a in assignments
        if a.subject_type == SubjectType.USER.value and _parse_uuid(a.subject_id) is not None
    ]
    if user_ids:
        for user in User.objects.filter(pk__in=user_ids):
            labels[(SubjectType.USER.value, str(user.pk))] = user.display_name or user.email or str(user.pk)
    dept_ids = [
        a.subject_id
        for a in assignments
        if a.subject_type == SubjectType.DEPARTMENT.value and _parse_uuid(a.subject_id) is not None
    ]
    if dept_ids:
        for dept in Department.objects.filter(pk__in=dept_ids):
            labels[(SubjectType.DEPARTMENT.value, str(dept.pk))] = dept.name
    team_ids = [
        a.subject_id
        for a in assignments
        if a.subject_type == SubjectType.TEAM.value and _parse_uuid(a.subject_id) is not None
    ]
    if team_ids:
        for team in CustomTeam.objects.filter(pk__in=team_ids):
            labels[(SubjectType.TEAM.value, str(team.pk))] = team.name
    for assignment in assignments:
        if assignment.subject_type == SubjectType.ROLE.value:
            labels[(SubjectType.ROLE.value, assignment.subject_id)] = ROLE_LABELS.get(
                assignment.subject_id, assignment.subject_id
            )
    return labels
