# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from rest_framework import status
from rest_framework.response import Response

from plane.app.views.base import BaseAPIView
from plane.custom.core.permissions import WorkspaceAdminPermission
from plane.db.models import Project, Workspace

from .actions import Action, ResourceType, action_resource
from .models import PolicyAssignment, PolicyRule, ScopeType, SubjectType
from .policy import PolicyLayer
from .serializers import (
    ROLE_OPTIONS,
    PolicyAssignmentSerializer,
    PolicyAssignmentWriteSerializer,
    PolicyCheckSerializer,
    PolicyRuleSerializer,
    PolicyRuleWriteSerializer,
)
from .services import (
    PolicyError,
    create_assignment,
    delete_rule,
    subject_label_map,
    update_assignment,
)


def _error(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({"error": message}, status=code)


class _AdminWorkspaceEndpoint(BaseAPIView):
    permission_classes = [WorkspaceAdminPermission]

    def get_workspace(self, slug):
        # the permission class already proved the caller is an active workspace admin
        return Workspace.objects.get(slug=slug)


class PolicyRuleListEndpoint(_AdminWorkspaceEndpoint):
    def get(self, request, slug):
        rules = PolicyRule.objects.filter(workspace__slug=slug)
        return Response(PolicyRuleSerializer(rules, many=True).data)

    def post(self, request, slug):
        workspace = self.get_workspace(slug)
        serializer = PolicyRuleWriteSerializer(data=request.data, context={"workspace": workspace})
        serializer.is_valid(raise_exception=True)
        rule = serializer.save(workspace=workspace)
        return Response(PolicyRuleSerializer(rule).data, status=status.HTTP_201_CREATED)


class PolicyRuleDetailEndpoint(_AdminWorkspaceEndpoint):
    def _rule(self, slug, pk):
        return PolicyRule.objects.filter(pk=pk, workspace__slug=slug).first()

    def get(self, request, slug, pk):
        rule = self._rule(slug, pk)
        if rule is None:
            return _error("Policy rule not found.", status.HTTP_404_NOT_FOUND)
        return Response(PolicyRuleSerializer(rule).data)

    def patch(self, request, slug, pk):
        rule = self._rule(slug, pk)
        if rule is None:
            return _error("Policy rule not found.", status.HTTP_404_NOT_FOUND)
        workspace = self.get_workspace(slug)
        serializer = PolicyRuleWriteSerializer(rule, data=request.data, partial=True, context={"workspace": workspace})
        serializer.is_valid(raise_exception=True)
        rule = serializer.save()
        return Response(PolicyRuleSerializer(rule).data)

    def delete(self, request, slug, pk):
        rule = self._rule(slug, pk)
        if rule is None:
            return _error("Policy rule not found.", status.HTTP_404_NOT_FOUND)
        delete_rule(rule)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PolicyAssignmentListEndpoint(_AdminWorkspaceEndpoint):
    def get(self, request, slug):
        assignments = PolicyAssignment.objects.filter(rule__workspace__slug=slug).select_related("rule")
        rule_id = request.query_params.get("rule")
        if rule_id:
            assignments = assignments.filter(rule_id=rule_id)
        assignments = list(assignments)
        labels = subject_label_map(assignments)
        return Response(PolicyAssignmentSerializer(assignments, many=True, context={"labels": labels}).data)

    def post(self, request, slug):
        workspace = self.get_workspace(slug)
        serializer = PolicyAssignmentWriteSerializer(data=request.data, context={"workspace": workspace})
        serializer.is_valid(raise_exception=True)
        cleaned = serializer.validated_data
        try:
            assignment = create_assignment(workspace, cleaned["rule"], cleaned)
        except PolicyError as e:
            return _error(e.message)
        assignment = PolicyAssignment.objects.select_related("rule").get(pk=assignment.pk)
        labels = subject_label_map([assignment])
        return Response(
            PolicyAssignmentSerializer(assignment, context={"labels": labels}).data,
            status=status.HTTP_201_CREATED,
        )


class PolicyAssignmentDetailEndpoint(_AdminWorkspaceEndpoint):
    def _assignment(self, slug, pk):
        return PolicyAssignment.objects.filter(pk=pk, rule__workspace__slug=slug).select_related("rule").first()

    def get(self, request, slug, pk):
        assignment = self._assignment(slug, pk)
        if assignment is None:
            return _error("Policy assignment not found.", status.HTTP_404_NOT_FOUND)
        labels = subject_label_map([assignment])
        return Response(PolicyAssignmentSerializer(assignment, context={"labels": labels}).data)

    def patch(self, request, slug, pk):
        assignment = self._assignment(slug, pk)
        if assignment is None:
            return _error("Policy assignment not found.", status.HTTP_404_NOT_FOUND)
        workspace = self.get_workspace(slug)
        serializer = PolicyAssignmentWriteSerializer(
            assignment, data=request.data, partial=True, context={"workspace": workspace}
        )
        serializer.is_valid(raise_exception=True)
        try:
            assignment = update_assignment(workspace, assignment, serializer.validated_data)
        except PolicyError as e:
            return _error(e.message)
        labels = subject_label_map([assignment])
        return Response(PolicyAssignmentSerializer(assignment, context={"labels": labels}).data)

    def delete(self, request, slug, pk):
        assignment = self._assignment(slug, pk)
        if assignment is None:
            return _error("Policy assignment not found.", status.HTTP_404_NOT_FOUND)
        assignment.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PolicyCheckEndpoint(_AdminWorkspaceEndpoint):
    """Dry-run: which deny rule (if any) would match this request-shaped evaluation."""

    def post(self, request, slug):
        workspace = self.get_workspace(slug)
        serializer = PolicyCheckSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        project_id = data.get("project_id")
        if project_id and not Project.objects.filter(pk=project_id, workspace=workspace).exists():
            return _error("Invalid scope: project does not belong to this workspace.")
        context = {
            "workspace_id": workspace.id,
            "project_id": project_id,
            **data.get("context", {}),
        }
        matched = PolicyLayer.matching_rules(request.user, data["action"], data["resource_type"], context)
        return Response(
            {
                "allowed": not matched,
                "action": data["action"],
                "resource_type": data["resource_type"],
                "matched_rules": [{"id": rule.id, "name": rule.name, "priority": rule.priority} for rule in matched],
            }
        )


class PolicyMetaEndpoint(_AdminWorkspaceEndpoint):
    def get(self, request, slug):
        return Response(
            {
                "actions": [
                    {
                        "value": action.value,
                        "label": action.label,
                        "resource_type": action_resource(action.value),
                    }
                    for action in Action
                ],
                "resources": [{"value": r.value, "label": r.label} for r in ResourceType],
                "subject_types": [{"value": value, "label": label} for value, label in SubjectType.choices],
                "scope_types": [{"value": value, "label": label} for value, label in ScopeType.choices],
                "roles": ROLE_OPTIONS,
            }
        )


__all__ = [
    "PolicyAssignmentDetailEndpoint",
    "PolicyAssignmentListEndpoint",
    "PolicyCheckEndpoint",
    "PolicyMetaEndpoint",
    "PolicyRuleDetailEndpoint",
    "PolicyRuleListEndpoint",
]
