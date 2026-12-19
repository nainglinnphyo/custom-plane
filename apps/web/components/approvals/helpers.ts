/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TApprovalRequestStatus, TApprovalStep, TApprovalStepRule, TApproverRuleType, TStepDraft } from "./types";

export const APPROVER_RULE_TYPES: TApproverRuleType[] = ["user", "project_lead", "role", "department_head"];

export const REQUEST_STATUSES: TApprovalRequestStatus[] = ["pending", "approved", "rejected", "cancelled", "expired"];

/** Default draft for a newly added approval step. */
export const getDefaultStepDraft = (): TStepDraft => ({
  type: "project_lead",
  userId: null,
  role: null,
  departmentId: null,
});

/** Convert a stored step rule into an editable draft. */
export const ruleToStepDraft = (rule: TApprovalStepRule): TStepDraft => ({
  type: rule.type,
  userId: rule.user_id ?? null,
  role: rule.role !== undefined && rule.role !== null ? String(rule.role) : null,
  departmentId: rule.department_id ?? null,
});

/** Convert a step draft to the API payload, or null when a required field is missing. */
export const buildStepPayload = (draft: TStepDraft): TApprovalStepRule | null => {
  if (draft.type === "user") {
    return draft.userId ? { type: "user", user_id: draft.userId } : null;
  }
  if (draft.type === "role") {
    const role = Number(draft.role);
    if (!draft.role || !Number.isInteger(role)) return null;
    return { type: "role", role };
  }
  if (draft.type === "department_head") {
    return draft.departmentId
      ? { type: "department_head", department_id: draft.departmentId }
      : { type: "department_head" };
  }
  return { type: "project_lead" };
};

/** Convert every step draft, returning null if any step is incomplete. */
export const buildStepsPayload = (drafts: TStepDraft[]): TApprovalStepRule[] | null => {
  if (drafts.length === 0) return null;
  const payload: TApprovalStepRule[] = [];
  for (const draft of drafts) {
    const built = buildStepPayload(draft);
    if (!built) return null;
    payload.push(built);
  }
  return payload;
};

/** Display label for a resolved approval step assignee. */
export const getStepAssigneeLabel = (step: TApprovalStep, fallback: string): string => {
  if (step.approver_label) return step.approver_label;
  if (step.approver_role_label) return step.approver_role_label;
  if (step.approver_department_name) return step.approver_department_name;
  return fallback;
};

/** Swap one step with its neighbour; returns a new array (no-op at the edges). */
export const moveStep = <T extends TStepDraft>(drafts: T[], index: number, direction: -1 | 1): T[] => {
  const target = index + direction;
  if (index < 0 || index >= drafts.length || target < 0 || target >= drafts.length) return drafts;
  const next = [...drafts];
  [next[index], next[target]] = [next[target], next[index]];
  return next;
};

/** The API reports problems as `{field: [messages]}`, `{error: message}` or nested DRF errors. */
export const getApiErrorMessage = (error: unknown, fallback: string): string => {
  if (!error || typeof error !== "object") return fallback;
  const record = error as Record<string, unknown>;
  if (typeof record.error === "string") return record.error;
  const first = Object.values(record)[0];
  if (typeof first === "string") return first;
  if (Array.isArray(first) && typeof first[0] === "string") return first[0];
  return fallback;
};
