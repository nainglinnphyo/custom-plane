# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from rest_framework import serializers

from .models import ApprovalAction, ApprovalFlow, ApprovalRequest, ApprovalStep
from .services import (
    ROLE_LABELS,
    ApprovalError,
    can_act_on_request,
    can_cancel_request,
    validate_steps_definition,
)


def _user_label(user) -> str | None:
    if user is None:
        return None
    return getattr(user, "display_name", None) or getattr(user, "email", None) or str(user.pk)


class ApprovalFlowSerializer(serializers.ModelSerializer):
    class Meta:
        model = ApprovalFlow
        fields = [
            "id",
            "name",
            "subject_type",
            "steps_definition",
            "is_active",
            "allow_self_approval",
            "expiry_hours",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class ApprovalFlowWriteSerializer(serializers.ModelSerializer):
    steps_definition = serializers.JSONField()
    is_active = serializers.BooleanField(required=False, default=True)
    allow_self_approval = serializers.BooleanField(required=False, default=False)
    expiry_hours = serializers.IntegerField(required=False, default=168, min_value=1, max_value=8760)

    class Meta:
        model = ApprovalFlow
        fields = ["name", "subject_type", "steps_definition", "is_active", "allow_self_approval", "expiry_hours"]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Name is required.")
        if len(value) > 255:
            raise serializers.ValidationError("Name must be at most 255 characters.")
        clash = ApprovalFlow.objects.filter(workspace=self.context["workspace"], name__iexact=value)
        if self.instance:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError("An approval flow with this name already exists.")
        return value

    def validate_subject_type(self, value):
        value = value.strip().lower()
        if not value:
            raise serializers.ValidationError("Subject type is required.")
        if len(value) > 50:
            raise serializers.ValidationError("Subject type must be at most 50 characters.")
        return value

    def validate_steps_definition(self, value):
        try:
            return validate_steps_definition(self.context["workspace"], value)
        except ApprovalError as e:
            raise serializers.ValidationError(e.message) from e


class ApprovalStepSerializer(serializers.ModelSerializer):
    approver_label = serializers.SerializerMethodField()
    approver_role_label = serializers.SerializerMethodField()
    approver_department_name = serializers.SerializerMethodField()
    acted_by_label = serializers.SerializerMethodField()

    class Meta:
        model = ApprovalStep
        fields = [
            "id",
            "order",
            "status",
            "approver",
            "approver_label",
            "approver_role",
            "approver_role_label",
            "approver_department",
            "approver_department_name",
            "acted_at",
            "acted_by",
            "acted_by_label",
        ]
        read_only_fields = fields

    def get_approver_label(self, obj):
        return _user_label(obj.approver)

    def get_approver_role_label(self, obj):
        return ROLE_LABELS.get(obj.approver_role) if obj.approver_role is not None else None

    def get_approver_department_name(self, obj):
        return obj.approver_department.name if obj.approver_department_id else None

    def get_acted_by_label(self, obj):
        return _user_label(obj.acted_by)


class ApprovalActionSerializer(serializers.ModelSerializer):
    actor_label = serializers.SerializerMethodField()

    class Meta:
        model = ApprovalAction
        fields = ["id", "step", "actor", "actor_label", "action", "comment", "is_override", "created_at"]
        read_only_fields = fields

    def get_actor_label(self, obj):
        return _user_label(obj.actor)


class ApprovalRequestSerializer(serializers.ModelSerializer):
    flow_name = serializers.SerializerMethodField()
    requested_by_name = serializers.SerializerMethodField()
    project_name = serializers.SerializerMethodField()
    steps = serializers.SerializerMethodField()
    actions = serializers.SerializerMethodField()
    can_act = serializers.SerializerMethodField()
    can_cancel = serializers.SerializerMethodField()

    class Meta:
        model = ApprovalRequest
        fields = [
            "id",
            "flow",
            "flow_name",
            "subject_type",
            "subject_id",
            "project",
            "project_name",
            "requested_by",
            "requested_by_name",
            "status",
            "current_step",
            "expires_at",
            "completed_at",
            "context",
            "created_at",
            "updated_at",
            "steps",
            "actions",
            "can_act",
            "can_cancel",
        ]
        read_only_fields = fields

    def get_flow_name(self, obj):
        return obj.flow.name if obj.flow_id else None

    def get_requested_by_name(self, obj):
        return _user_label(obj.requested_by)

    def get_project_name(self, obj):
        return obj.project.name if obj.project_id else None

    def get_steps(self, obj):
        steps = sorted(obj.steps.all(), key=lambda step: step.order)
        return ApprovalStepSerializer(steps, many=True).data

    def get_actions(self, obj):
        actions = sorted(obj.actions.all(), key=lambda action: (action.created_at, str(action.id)))
        return ApprovalActionSerializer(actions, many=True).data

    def _user(self):
        request = self.context.get("request")
        return getattr(request, "user", None) if request is not None else None

    def get_can_act(self, obj):
        user = self._user()
        if user is None or not user.is_authenticated:
            return False
        return can_act_on_request(obj, user)

    def get_can_cancel(self, obj):
        user = self._user()
        if user is None or not user.is_authenticated:
            return False
        return can_cancel_request(obj, user)


class ApprovalActionInputSerializer(serializers.Serializer):
    comment = serializers.CharField(required=False, allow_blank=True, max_length=2000, default="")


__all__ = [
    "ApprovalActionInputSerializer",
    "ApprovalActionSerializer",
    "ApprovalFlowSerializer",
    "ApprovalFlowWriteSerializer",
    "ApprovalRequestSerializer",
    "ApprovalStepSerializer",
]
