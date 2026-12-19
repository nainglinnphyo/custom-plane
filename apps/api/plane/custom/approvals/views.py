# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from rest_framework import status
from rest_framework.response import Response

from plane.app.views.base import BaseAPIView
from plane.db.models import Workspace

from .models import ApprovalFlow, ApprovalRequest
from .permissions import ApprovalPermission
from .serializers import (
    ApprovalActionInputSerializer,
    ApprovalFlowSerializer,
    ApprovalFlowWriteSerializer,
    ApprovalRequestSerializer,
)
from .services import (
    ApprovalError,
    act_on_request,
    can_view_request,
    cancel_request,
    delete_flow,
    inbox_requests,
    visible_requests,
)


def _error(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({"error": message}, status=code)


def _request_queryset(slug):
    return (
        ApprovalRequest.objects.filter(workspace__slug=slug)
        .select_related("flow", "project", "requested_by")
        .prefetch_related(
            "steps",
            "actions",
            "actions__actor",
            "steps__approver",
            "steps__acted_by",
            "steps__approver_department",
        )
    )


class _ApprovalEndpoint(BaseAPIView):
    permission_classes = [ApprovalPermission]
    policy_resource = "approval"

    def get_workspace(self, slug) -> Workspace:
        # the permission class already proved the caller is an active member
        return Workspace.objects.get(slug=slug)

    def get_context(self):
        return {"request": self.request}


class ApprovalFlowListEndpoint(_ApprovalEndpoint):
    requires_workspace_admin = True

    def get(self, request, slug):
        flows = ApprovalFlow.objects.filter(workspace__slug=slug)
        return Response(ApprovalFlowSerializer(flows, many=True).data)

    def post(self, request, slug):
        workspace = self.get_workspace(slug)
        serializer = ApprovalFlowWriteSerializer(data=request.data, context={"workspace": workspace})
        serializer.is_valid(raise_exception=True)
        flow = serializer.save(workspace=workspace)
        return Response(ApprovalFlowSerializer(flow).data, status=status.HTTP_201_CREATED)


class ApprovalFlowDetailEndpoint(_ApprovalEndpoint):
    requires_workspace_admin = True

    def _flow(self, slug, pk):
        return ApprovalFlow.objects.filter(pk=pk, workspace__slug=slug).first()

    def get(self, request, slug, pk):
        flow = self._flow(slug, pk)
        if flow is None:
            return _error("Approval flow not found.", status.HTTP_404_NOT_FOUND)
        return Response(ApprovalFlowSerializer(flow).data)

    def patch(self, request, slug, pk):
        flow = self._flow(slug, pk)
        if flow is None:
            return _error("Approval flow not found.", status.HTTP_404_NOT_FOUND)
        serializer = ApprovalFlowWriteSerializer(
            flow, data=request.data, partial=True, context={"workspace": self.get_workspace(slug)}
        )
        serializer.is_valid(raise_exception=True)
        flow = serializer.save()
        return Response(ApprovalFlowSerializer(flow).data)

    def delete(self, request, slug, pk):
        flow = self._flow(slug, pk)
        if flow is None:
            return _error("Approval flow not found.", status.HTTP_404_NOT_FOUND)
        try:
            delete_flow(flow)
        except ApprovalError as e:
            return _error(e.message, e.status_code)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ApprovalInboxEndpoint(_ApprovalEndpoint):
    def get(self, request, slug):
        workspace = self.get_workspace(slug)
        requests = inbox_requests(request.user, workspace)
        return Response(ApprovalRequestSerializer(requests, many=True, context=self.get_context()).data)


class ApprovalRequestListEndpoint(_ApprovalEndpoint):
    def get(self, request, slug):
        workspace = self.get_workspace(slug)
        requests = visible_requests(request.user, workspace)
        status_filter = request.query_params.get("status")
        if status_filter:
            requests = [item for item in requests if item.status == status_filter]
        subject_filter = request.query_params.get("subject_type")
        if subject_filter:
            requests = [item for item in requests if item.subject_type == subject_filter]
        return Response(ApprovalRequestSerializer(requests, many=True, context=self.get_context()).data)


class ApprovalRequestDetailEndpoint(_ApprovalEndpoint):
    def get(self, request, slug, pk):
        item = _request_queryset(slug).filter(pk=pk).first()
        if item is None:
            return _error("Approval request not found.", status.HTTP_404_NOT_FOUND)
        if not can_view_request(item, request.user):
            return _error("You do not have permission to view this approval request.", status.HTTP_403_FORBIDDEN)
        return Response(ApprovalRequestSerializer(item, context=self.get_context()).data)


class _ApprovalActionEndpoint(_ApprovalEndpoint):
    action_name = ""

    def post(self, request, slug, pk):
        if not _request_queryset(slug).filter(pk=pk).exists():
            return _error("Approval request not found.", status.HTTP_404_NOT_FOUND)
        serializer = ApprovalActionInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            if self.action_name == "cancel":
                cancel_request(pk, request.user)
            else:
                act_on_request(pk, request.user, self.action_name, serializer.validated_data.get("comment", ""))
        except ApprovalError as e:
            return _error(e.message, e.status_code)
        item = _request_queryset(slug).get(pk=pk)
        return Response(ApprovalRequestSerializer(item, context=self.get_context()).data)


class ApprovalRequestApproveEndpoint(_ApprovalActionEndpoint):
    action_name = "approve"


class ApprovalRequestRejectEndpoint(_ApprovalActionEndpoint):
    action_name = "reject"


class ApprovalRequestCancelEndpoint(_ApprovalActionEndpoint):
    action_name = "cancel"


__all__ = [
    "ApprovalFlowDetailEndpoint",
    "ApprovalFlowListEndpoint",
    "ApprovalInboxEndpoint",
    "ApprovalRequestApproveEndpoint",
    "ApprovalRequestCancelEndpoint",
    "ApprovalRequestDetailEndpoint",
    "ApprovalRequestListEndpoint",
    "ApprovalRequestRejectEndpoint",
]
