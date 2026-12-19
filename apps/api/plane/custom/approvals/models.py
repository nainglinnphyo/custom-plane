# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from plane.db.models.base import BaseModel


class ApproverRuleType(models.TextChoices):
    USER = "user", "Specific user"
    PROJECT_LEAD = "project_lead", "Project lead"
    ROLE = "role", "Workspace role"
    DEPARTMENT_HEAD = "department_head", "Department head"


class ApprovalRequestStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    CANCELLED = "cancelled", "Cancelled"
    EXPIRED = "expired", "Expired"


class ApprovalStepStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    SKIPPED = "skipped", "Skipped"


class ApprovalActionType(models.TextChoices):
    SUBMIT = "submit", "Submitted"
    APPROVE = "approve", "Approved"
    REJECT = "reject", "Rejected"
    CANCEL = "cancel", "Cancelled"
    EXPIRE = "expire", "Expired"


class ApprovalFlow(BaseModel):
    """Template describing the ordered approver rules for one subject type (e.g. ``timesheet``)."""

    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="custom_approval_flows")
    name = models.CharField(max_length=255)
    subject_type = models.CharField(max_length=50)
    # Ordered list of approver rule objects; validated by ``services.validate_steps_definition``.
    steps_definition = models.JSONField(default=list)
    is_active = models.BooleanField(default=True)
    allow_self_approval = models.BooleanField(default=False)
    expiry_hours = models.PositiveSmallIntegerField(
        default=168,
        validators=[MinValueValidator(1), MaxValueValidator(8760)],
    )

    class Meta:
        db_table = "custom_approval_flows"
        verbose_name = "Approval Flow"
        verbose_name_plural = "Approval Flows"
        ordering = ("name", "created_at")
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "name"],
                condition=models.Q(deleted_at__isnull=True),
                name="custom_approval_flow_unique_name_workspace_when_deleted_at_null",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.subject_type})"


class ApprovalRequest(BaseModel):
    """One submission of a subject to an approval flow.

    ``subject_type`` is snapshotted from the flow so that later flow edits cannot change which
    subject adapter handles an existing request. ``subject_content_type`` + ``subject_id`` is the
    generic reference to the subject object (timesheet, document, risk, ...).
    """

    workspace = models.ForeignKey("db.Workspace", on_delete=models.CASCADE, related_name="custom_approval_requests")
    flow = models.ForeignKey(ApprovalFlow, on_delete=models.PROTECT, related_name="requests")
    subject_type = models.CharField(max_length=50)
    subject_content_type = models.ForeignKey(
        ContentType, on_delete=models.PROTECT, related_name="custom_approval_requests"
    )
    subject_id = models.UUIDField()
    project = models.ForeignKey(
        "db.Project",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="custom_approval_requests",
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="custom_requested_approval_requests",
    )
    status = models.CharField(
        max_length=20,
        choices=ApprovalRequestStatus.choices,
        default=ApprovalRequestStatus.PENDING,
    )
    current_step = models.PositiveIntegerField(default=1)
    expires_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    # Extra context supplied by the subject module (stored for adapters and future conditions).
    context = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "custom_approval_requests"
        verbose_name = "Approval Request"
        verbose_name_plural = "Approval Requests"
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=["workspace", "status"], name="custom_appr_req_ws_status_idx"),
            models.Index(fields=["expires_at"], name="custom_appr_req_expires_idx"),
            models.Index(fields=["requested_by", "status"], name="custom_appr_req_requester_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "subject_content_type", "subject_id"],
                condition=models.Q(status="pending", deleted_at__isnull=True),
                name="custom_approval_request_pending_subject_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(current_step__gte=1),
                name="custom_approval_request_current_step_gte_1",
            ),
        ]

    def __str__(self):
        return f"{self.subject_type}:{self.subject_id} ({self.status})"


class ApprovalStep(BaseModel):
    """One ordered approval step. Exactly one assignee target is set:

    * ``approver`` — a specific user (also used for a resolved project lead);
    * ``approver_role`` — any active workspace member with that role may act;
    * ``approver_department`` — any active lead of that department may act.
    """

    request = models.ForeignKey(ApprovalRequest, on_delete=models.CASCADE, related_name="steps")
    order = models.PositiveIntegerField()
    approver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="custom_approval_steps",
    )
    approver_role = models.PositiveSmallIntegerField(null=True, blank=True)
    approver_department = models.ForeignKey(
        "custom_company.Department",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="custom_approval_steps",
    )
    status = models.CharField(max_length=20, choices=ApprovalStepStatus.choices, default=ApprovalStepStatus.PENDING)
    acted_at = models.DateTimeField(null=True, blank=True)
    acted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="custom_acted_approval_steps",
    )

    class Meta:
        db_table = "custom_approval_steps"
        verbose_name = "Approval Step"
        verbose_name_plural = "Approval Steps"
        ordering = ("request", "order")
        constraints = [
            models.UniqueConstraint(
                fields=["request", "order"],
                condition=models.Q(deleted_at__isnull=True),
                name="custom_approval_step_unique_order_when_deleted_at_null",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(approver__isnull=False, approver_role__isnull=True, approver_department__isnull=True)
                    | models.Q(approver__isnull=True, approver_role__isnull=False, approver_department__isnull=True)
                    | models.Q(approver__isnull=True, approver_role__isnull=True, approver_department__isnull=False)
                ),
                name="custom_approval_step_single_assignee",
            ),
        ]

    def __str__(self):
        return f"{self.request_id} step {self.order} ({self.status})"


class ApprovalAction(BaseModel):
    """Append-only audit log of every state transition on a request."""

    request = models.ForeignKey(ApprovalRequest, on_delete=models.CASCADE, related_name="actions")
    step = models.ForeignKey(
        ApprovalStep,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="actions",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="custom_approval_actions",
    )
    action = models.CharField(max_length=20, choices=ApprovalActionType.choices)
    comment = models.TextField(blank=True, default="")
    is_override = models.BooleanField(default=False)

    class Meta:
        db_table = "custom_approval_actions"
        verbose_name = "Approval Action"
        verbose_name_plural = "Approval Actions"
        ordering = ("created_at", "id")
        indexes = [
            models.Index(fields=["request", "created_at"], name="custom_appr_action_request_idx"),
        ]

    def __str__(self):
        return f"{self.request_id} {self.action} by {self.actor_id}"
