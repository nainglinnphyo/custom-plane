# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from rest_framework.permissions import BasePermission

from plane.custom.core.permissions import policy_permits
from plane.db.models import WorkspaceMember
from plane.db.models.project import ROLE


class ApprovalPermission(BasePermission):
    """Workspace-level access to the approval engine.

    * active workspace ADMIN or MEMBER only (guests never use approvals)
    * views with ``requires_workspace_admin = True`` (flow configuration) require ADMIN
    The request is then passed through the restrict-only RBAC policy layer (``approval`` resource).
    """

    def has_permission(self, request, view):
        if request.user.is_anonymous:
            return False
        membership = WorkspaceMember.objects.filter(
            workspace__slug=view.workspace_slug, member=request.user, is_active=True
        ).first()
        if membership is None:
            return False
        request.workspace_role = membership.role
        request.workspace_membership = membership
        if membership.role not in (ROLE.ADMIN.value, ROLE.MEMBER.value):
            return False
        if getattr(view, "requires_workspace_admin", False) and membership.role != ROLE.ADMIN.value:
            return False
        resource = getattr(view, "policy_resource", None)
        if resource and not policy_permits(request, resource, membership.workspace_id):
            return False
        return True
