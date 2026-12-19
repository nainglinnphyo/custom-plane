# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.db import models

from plane.db.models.base import BaseModel

from .actions import Action, ResourceType


class PolicyEffect(models.TextChoices):
    DENY = "deny", "Deny"


class SubjectType(models.TextChoices):
    USER = "user", "User"
    DEPARTMENT = "department", "Department"
    TEAM = "team", "Team"
    ROLE = "role", "Workspace role"


class ScopeType(models.TextChoices):
    WORKSPACE = "workspace", "Workspace"
    PROJECT = "project", "Project"


class PolicyRule(BaseModel):
    """A deny-only rule. ``effect`` exists for forward-compatibility but is constrained to ``deny``."""

    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="custom_policy_rules")
    name = models.CharField(max_length=255)
    action = models.CharField(max_length=100, choices=Action.choices)
    resource_type = models.CharField(max_length=50, choices=ResourceType.choices)
    effect = models.CharField(max_length=10, choices=PolicyEffect.choices, default=PolicyEffect.DENY)
    # All entries must match the evaluation context: ``{"key": value}`` or ``{"key": [v1, v2]}``
    # (IN semantics). An empty dict matches everything.
    conditions = models.JSONField(default=dict, blank=True)
    priority = models.IntegerField(default=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "custom_rbac_policy_rules"
        verbose_name = "Policy Rule"
        verbose_name_plural = "Policy Rules"
        ordering = ("priority", "created_at")
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "name"],
                condition=models.Q(deleted_at__isnull=True),
                name="custom_policy_rule_unique_name_workspace_when_deleted_at_null",
            ),
            models.CheckConstraint(
                condition=models.Q(effect="deny"),
                name="custom_policy_rule_effect_deny_only",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.action})"


class PolicyAssignment(BaseModel):
    """Binds a rule to a subject (user/department/team/workspace role) in a workspace or project scope.

    ``subject_id`` is a string so it can hold UUIDs (user/department/team) as well as the integer
    workspace role values (20/15/5). Existence and same-workspace membership are validated in
    ``services.validate_subject``.
    """

    rule = models.ForeignKey(PolicyRule, on_delete=models.CASCADE, related_name="assignments")
    subject_type = models.CharField(max_length=20, choices=SubjectType.choices)
    subject_id = models.CharField(max_length=64)
    scope_type = models.CharField(max_length=20, choices=ScopeType.choices, default=ScopeType.WORKSPACE)
    scope_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "custom_rbac_policy_assignments"
        verbose_name = "Policy Assignment"
        verbose_name_plural = "Policy Assignments"
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=["rule", "subject_type", "subject_id"], name="custom_policy_asgn_subject_idx"),
        ]
        constraints = [
            # NULL scope_id needs its own partial unique constraint per scope type
            models.UniqueConstraint(
                fields=["rule", "subject_type", "subject_id", "scope_type"],
                condition=models.Q(scope_type="workspace", deleted_at__isnull=True),
                name="custom_policy_assignment_unique_workspace_when_deleted_at_null",
            ),
            models.UniqueConstraint(
                fields=["rule", "subject_type", "subject_id", "scope_type", "scope_id"],
                condition=models.Q(scope_type="project", deleted_at__isnull=True),
                name="custom_policy_assignment_unique_project_when_deleted_at_null",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(scope_type="workspace", scope_id__isnull=True)
                    | models.Q(scope_type="project", scope_id__isnull=False)
                ),
                name="custom_policy_assignment_scope_matches_id",
            ),
        ]

    def __str__(self):
        return f"{self.rule_id} -> {self.subject_type}:{self.subject_id} ({self.scope_type})"
