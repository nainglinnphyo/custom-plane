# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from rest_framework.permissions import SAFE_METHODS, BasePermission

from plane.app.permissions import ROLE
from plane.db.models import WorkspaceMember


def policy_permits(request, resource: str, workspace_id, project_id=None) -> bool:
    """Apply the restrict-only RBAC policy layer for a custom endpoint.

    Called after the core role check has already passed. Returns True when no deny rule matches
    (defer to the core decision); the layer can never grant access the role check denied.
    """
    from plane.custom.rbac.actions import action_for
    from plane.custom.rbac.policy import PolicyLayer

    action = action_for(resource, request.method not in SAFE_METHODS)
    if not action:
        return True
    context = {"workspace_id": workspace_id}
    if project_id:
        context["project_id"] = project_id
    return PolicyLayer.check(request.user, action, resource, context) is not False


class WorkspaceAdminPermission(BasePermission):
    """Active workspace ADMIN only. The workspace comes from the ``slug`` URL kwarg."""

    def has_permission(self, request, view):
        if request.user.is_anonymous:
            return False
        membership = WorkspaceMember.objects.filter(
            workspace__slug=view.workspace_slug, member=request.user, is_active=True
        ).first()
        if membership is None:
            return False
        request.workspace_role = membership.role
        return membership.role == ROLE.ADMIN.value


class WorkspaceDirectoryPermission(BasePermission):
    """Workspace-level access for organisational data (departments, teams).

    * read:  active workspace ADMIN or MEMBER (guests do not see the org directory)
    * write: active workspace ADMIN
    The workspace comes from the ``slug`` URL kwarg; non-members get 403 for every verb.
    A custom deny rule (``view.policy_resource``) may additionally deny the request.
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
        if request.method in SAFE_METHODS:
            allowed = membership.role in (ROLE.ADMIN.value, ROLE.MEMBER.value)
        else:
            allowed = membership.role == ROLE.ADMIN.value
        if not allowed:
            return False
        resource = getattr(view, "policy_resource", None)
        if resource and not policy_permits(request, resource, membership.workspace_id):
            return False
        return True
