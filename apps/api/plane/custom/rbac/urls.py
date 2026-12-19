# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.urls import path

from .views import (
    PolicyAssignmentDetailEndpoint,
    PolicyAssignmentListEndpoint,
    PolicyCheckEndpoint,
    PolicyMetaEndpoint,
    PolicyRuleDetailEndpoint,
    PolicyRuleListEndpoint,
)

_BASE = "workspaces/<str:slug>/rbac"

urlpatterns = [
    path(f"{_BASE}/rules/", PolicyRuleListEndpoint.as_view(), name="custom-rbac-rules"),
    path(f"{_BASE}/rules/<uuid:pk>/", PolicyRuleDetailEndpoint.as_view(), name="custom-rbac-rule"),
    path(f"{_BASE}/assignments/", PolicyAssignmentListEndpoint.as_view(), name="custom-rbac-assignments"),
    path(f"{_BASE}/assignments/<uuid:pk>/", PolicyAssignmentDetailEndpoint.as_view(), name="custom-rbac-assignment"),
    path(f"{_BASE}/check/", PolicyCheckEndpoint.as_view(), name="custom-rbac-check"),
    path(f"{_BASE}/meta/", PolicyMetaEndpoint.as_view(), name="custom-rbac-meta"),
]
