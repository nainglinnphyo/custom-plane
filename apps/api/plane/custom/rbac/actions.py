# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Closed action vocabulary for the restrict-only RBAC policy layer.

Every action is ``custom.<resource>.<verb>``. Rules are matched on the exact action string; an
action that is not listed here cannot be created. Add new actions in the PR that introduces the
module they protect (the model ``choices`` migration is additive).
"""

from django.db import models


class ResourceType(models.TextChoices):
    DEPARTMENT = "department", "Department"
    TEAM = "team", "Team"
    MILESTONE = "milestone", "Milestone"
    TIMESHEET = "timesheet", "Timesheet"
    APPROVAL = "approval", "Approval"
    REPORT = "report", "Report"


class Action(models.TextChoices):
    DEPARTMENT_VIEW = "custom.department.view", "View departments"
    DEPARTMENT_MANAGE = "custom.department.manage", "Manage departments"
    TEAM_VIEW = "custom.team.view", "View teams"
    TEAM_MANAGE = "custom.team.manage", "Manage teams"
    MILESTONE_VIEW = "custom.milestone.view", "View milestones"
    MILESTONE_MANAGE = "custom.milestone.manage", "Manage milestones"
    TIMESHEET_VIEW = "custom.timesheet.view", "View timesheets"
    TIMESHEET_SUBMIT = "custom.timesheet.submit", "Submit timesheets"
    TIMESHEET_APPROVE = "custom.timesheet.approve", "Approve timesheets"
    APPROVAL_VIEW = "custom.approval.view", "View approvals"
    APPROVAL_ACT = "custom.approval.act", "Act on approvals"
    REPORT_VIEW = "custom.report.view", "View reports"


# resource -> (read action, write action). Used by the existing custom permissions so every
# custom endpoint can be narrowed by a deny rule.
RESOURCE_ACTIONS = {
    ResourceType.DEPARTMENT.value: (Action.DEPARTMENT_VIEW.value, Action.DEPARTMENT_MANAGE.value),
    ResourceType.TEAM.value: (Action.TEAM_VIEW.value, Action.TEAM_MANAGE.value),
    ResourceType.MILESTONE.value: (Action.MILESTONE_VIEW.value, Action.MILESTONE_MANAGE.value),
    ResourceType.TIMESHEET.value: (Action.TIMESHEET_VIEW.value, Action.TIMESHEET_SUBMIT.value),
    ResourceType.APPROVAL.value: (Action.APPROVAL_VIEW.value, Action.APPROVAL_ACT.value),
    ResourceType.REPORT.value: (Action.REPORT_VIEW.value, Action.REPORT_VIEW.value),
}


def action_resource(action: str) -> str:
    """``custom.department.view`` -> ``department``."""
    parts = action.split(".")
    return parts[1] if len(parts) >= 3 and parts[0] == "custom" else ""


def action_for(resource: str, write: bool) -> str:
    """Return the view/manage action for a resource, or "" if the resource is unknown."""
    pair = RESOURCE_ACTIONS.get(resource)
    if pair is None:
        return ""
    return pair[1] if write else pair[0]
