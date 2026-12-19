# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from rest_framework import serializers

from plane.db.models.project import ROLE

from .actions import Action, ResourceType, action_resource
from .models import PolicyAssignment, PolicyRule, ScopeType, SubjectType
from .services import PolicyError, validate_action_resource


class PolicyRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = PolicyRule
        fields = [
            "id",
            "name",
            "action",
            "resource_type",
            "effect",
            "conditions",
            "priority",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class PolicyRuleWriteSerializer(serializers.ModelSerializer):
    conditions = serializers.JSONField(default=dict, required=False)
    priority = serializers.IntegerField(required=False, default=100)
    is_active = serializers.BooleanField(required=False, default=True)

    class Meta:
        model = PolicyRule
        fields = ["name", "action", "resource_type", "conditions", "priority", "is_active"]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Name is required.")
        return value

    def validate_conditions(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Conditions must be a JSON object.")
        for key, expected in value.items():
            if not isinstance(key, str) or not key:
                raise serializers.ValidationError("Condition keys must be non-empty strings.")
            if isinstance(expected, dict):
                raise serializers.ValidationError("Condition values must be scalars or lists of scalars.")
            if isinstance(expected, list) and any(isinstance(v, (dict, list)) for v in expected):
                raise serializers.ValidationError("Condition list values must be scalars.")
        return value

    def validate(self, attrs):
        action = attrs.get("action", getattr(self.instance, "action", None))
        resource_type = attrs.get("resource_type", getattr(self.instance, "resource_type", None))
        try:
            validate_action_resource(action, resource_type)
        except PolicyError as e:
            raise serializers.ValidationError({"resource_type": e.message})

        name = attrs.get("name")
        if name is not None:
            clash = PolicyRule.objects.filter(workspace=self.context["workspace"], name__iexact=name)
            if self.instance:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise serializers.ValidationError({"name": "A policy rule with this name already exists."})
        return attrs


class PolicyAssignmentSerializer(serializers.ModelSerializer):
    """Expects ``labels`` (from ``services.subject_label_map``) in the serializer context."""

    rule_name = serializers.CharField(source="rule.name", read_only=True)
    subject_label = serializers.SerializerMethodField()

    class Meta:
        model = PolicyAssignment
        fields = [
            "id",
            "rule",
            "rule_name",
            "subject_type",
            "subject_id",
            "subject_label",
            "scope_type",
            "scope_id",
            "created_at",
        ]
        read_only_fields = fields

    def get_subject_label(self, obj):
        labels = self.context.get("labels") or {}
        return labels.get((obj.subject_type, obj.subject_id), obj.subject_id)


class PolicyAssignmentWriteSerializer(serializers.Serializer):
    rule = serializers.PrimaryKeyRelatedField(queryset=PolicyRule.objects.all())
    subject_type = serializers.ChoiceField(choices=SubjectType.choices)
    subject_id = serializers.CharField(max_length=64)
    scope_type = serializers.ChoiceField(choices=ScopeType.choices, default=ScopeType.WORKSPACE.value)
    scope_id = serializers.UUIDField(required=False, allow_null=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # resolve rules inside the workspace only
        self.fields["rule"].queryset = PolicyRule.objects.filter(workspace=self.context["workspace"])


class PolicyCheckSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=Action.choices)
    project_id = serializers.UUIDField(required=False, allow_null=True)
    context = serializers.DictField(required=False, default=dict)

    def validate(self, attrs):
        attrs["resource_type"] = action_resource(attrs["action"])
        return attrs


ROLE_OPTIONS = [
    {"value": str(ROLE.ADMIN.value), "label": "Admin"},
    {"value": str(ROLE.MEMBER.value), "label": "Member"},
    {"value": str(ROLE.GUEST.value), "label": "Guest"},
]

__all__ = [
    "PolicyAssignmentSerializer",
    "PolicyAssignmentWriteSerializer",
    "PolicyCheckSerializer",
    "PolicyRuleSerializer",
    "PolicyRuleWriteSerializer",
    "ROLE_OPTIONS",
    "ResourceType",
]
