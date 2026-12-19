# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Restrict-only policy evaluation layer (decision D3).

``PolicyLayer.check`` is evaluated *after* the core role check and can only return ``False``
(deny) or ``None`` (defer to the core decision). It never returns ``True`` and never grants a
permission the core role check would deny.
"""

from plane.custom.company.models import DepartmentMember
from plane.custom.teams.models import TeamMember
from plane.db.models import Workspace, WorkspaceMember

from .models import PolicyRule, ScopeType, SubjectType


def _conditions_match(conditions, context) -> bool:
    """Every condition entry must match the evaluation context.

    A scalar matches by string equality; a list uses IN semantics. Missing context keys never match.
    """
    if not isinstance(conditions, dict):
        return False
    for key, expected in conditions.items():
        if key not in context:
            return False
        actual = context[key]
        if actual is None:
            if expected is not None:
                return False
            continue
        if isinstance(expected, list):
            if str(actual) not in {str(v) for v in expected}:
                return False
        elif str(actual) != str(expected):
            return False
    return True


def _user_subjects(user, workspace_id) -> set[tuple[str, str]]:
    subjects = {(SubjectType.USER.value, str(user.id))}

    role = (
        WorkspaceMember.objects.filter(workspace_id=workspace_id, member=user, is_active=True)
        .values_list("role", flat=True)
        .first()
    )
    if role is not None:
        subjects.add((SubjectType.ROLE.value, str(role)))

    department_ids = DepartmentMember.objects.filter(
        member=user, department__workspace_id=workspace_id, department__deleted_at__isnull=True
    ).values_list("department_id", flat=True)
    subjects.update((SubjectType.DEPARTMENT.value, str(pk)) for pk in department_ids)

    team_ids = TeamMember.objects.filter(
        member=user, team__workspace_id=workspace_id, team__deleted_at__isnull=True
    ).values_list("team_id", flat=True)
    subjects.update((SubjectType.TEAM.value, str(pk)) for pk in team_ids)

    return subjects


def _resolve_workspace_id(context):
    workspace_id = context.get("workspace_id")
    if workspace_id:
        return workspace_id
    workspace = context.get("workspace")
    if workspace is not None:
        return getattr(workspace, "id", workspace)
    slug = context.get("workspace_slug")
    if slug:
        return Workspace.objects.filter(slug=slug).values_list("id", flat=True).first()
    return None


class PolicyLayer:
    """Deny-only policy evaluation against ``PolicyRule`` + ``PolicyAssignment``."""

    @staticmethod
    def matching_rules(user, action: str, resource: str, context: dict) -> list[PolicyRule]:
        """Return every active deny rule that matches this (user, action, resource, context)."""
        if user is None or not getattr(user, "is_authenticated", False):
            return []
        context = context or {}
        workspace_id = _resolve_workspace_id(context)
        if not workspace_id:
            return []

        rules = PolicyRule.objects.filter(
            workspace_id=workspace_id,
            action=action,
            resource_type=resource,
            is_active=True,
            effect="deny",
        )
        # Fast path: workspaces without any matching rule pay a single indexed query.
        if not rules.exists():
            return []

        subjects = _user_subjects(user, workspace_id)
        project_id = context.get("project_id")
        project_id = str(project_id) if project_id is not None else None

        matched: list[PolicyRule] = []
        for rule in rules.prefetch_related("assignments").order_by("priority", "created_at"):
            if not _conditions_match(rule.conditions, context):
                continue
            for assignment in rule.assignments.all():
                if (assignment.subject_type, assignment.subject_id) not in subjects:
                    continue
                if assignment.scope_type == ScopeType.WORKSPACE.value:
                    matched.append(rule)
                    break
                if (
                    assignment.scope_type == ScopeType.PROJECT.value
                    and project_id is not None
                    and str(assignment.scope_id) == project_id
                ):
                    matched.append(rule)
                    break
        return matched

    @staticmethod
    def check(user, action: str, resource: str, context: dict) -> bool | None:
        """Return ``False`` when a deny rule matches, else ``None`` (defer to the core role check)."""
        if PolicyLayer.matching_rules(user, action, resource, context):
            return False
        return None
