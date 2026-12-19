# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.urls import path

from .views import (
    ApprovalFlowDetailEndpoint,
    ApprovalFlowListEndpoint,
    ApprovalInboxEndpoint,
    ApprovalRequestApproveEndpoint,
    ApprovalRequestCancelEndpoint,
    ApprovalRequestDetailEndpoint,
    ApprovalRequestListEndpoint,
    ApprovalRequestRejectEndpoint,
)

_BASE = "workspaces/<str:slug>/approvals"

urlpatterns = [
    path(f"{_BASE}/flows/", ApprovalFlowListEndpoint.as_view(), name="custom-approval-flows"),
    path(f"{_BASE}/flows/<uuid:pk>/", ApprovalFlowDetailEndpoint.as_view(), name="custom-approval-flow"),
    path(f"{_BASE}/inbox/", ApprovalInboxEndpoint.as_view(), name="custom-approval-inbox"),
    path(f"{_BASE}/requests/", ApprovalRequestListEndpoint.as_view(), name="custom-approval-requests"),
    path(f"{_BASE}/requests/<uuid:pk>/", ApprovalRequestDetailEndpoint.as_view(), name="custom-approval-request"),
    path(
        f"{_BASE}/requests/<uuid:pk>/approve/",
        ApprovalRequestApproveEndpoint.as_view(),
        name="custom-approval-request-approve",
    ),
    path(
        f"{_BASE}/requests/<uuid:pk>/reject/",
        ApprovalRequestRejectEndpoint.as_view(),
        name="custom-approval-request-reject",
    ),
    path(
        f"{_BASE}/requests/<uuid:pk>/cancel/",
        ApprovalRequestCancelEndpoint.as_view(),
        name="custom-approval-request-cancel",
    ),
    # Convenience alias matching docs/05: `/approvals/<id>/...`
    path(f"{_BASE}/<uuid:pk>/", ApprovalRequestDetailEndpoint.as_view(), name="custom-approval-detail"),
    path(
        f"{_BASE}/<uuid:pk>/approve/",
        ApprovalRequestApproveEndpoint.as_view(),
        name="custom-approval-approve",
    ),
    path(
        f"{_BASE}/<uuid:pk>/reject/",
        ApprovalRequestRejectEndpoint.as_view(),
        name="custom-approval-reject",
    ),
    path(
        f"{_BASE}/<uuid:pk>/cancel/",
        ApprovalRequestCancelEndpoint.as_view(),
        name="custom-approval-cancel",
    ),
]
