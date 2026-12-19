/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Mirrors the Custom Plane approval API (apps/api/plane/custom/approvals).

export type TApproverRuleType = "user" | "project_lead" | "role" | "department_head";
export type TApprovalRequestStatus = "pending" | "approved" | "rejected" | "cancelled" | "expired";
export type TApprovalStepStatus = "pending" | "approved" | "rejected" | "skipped";
export type TApprovalActionType = "submit" | "approve" | "reject" | "cancel" | "expire";

export type TApprovalStepRule = {
  type: TApproverRuleType;
  user_id?: string;
  role?: number;
  department_id?: string;
};

export type TApprovalFlow = {
  id: string;
  name: string;
  subject_type: string;
  steps_definition: TApprovalStepRule[];
  is_active: boolean;
  allow_self_approval: boolean;
  expiry_hours: number;
  created_at: string;
  updated_at: string;
};

export type TApprovalFlowPayload = {
  name: string;
  subject_type: string;
  steps_definition: TApprovalStepRule[];
  is_active: boolean;
  allow_self_approval: boolean;
  expiry_hours: number;
};

export type TApprovalStep = {
  id: string;
  order: number;
  status: TApprovalStepStatus;
  approver: string | null;
  approver_label: string | null;
  approver_role: number | null;
  approver_role_label: string | null;
  approver_department: string | null;
  approver_department_name: string | null;
  acted_at: string | null;
  acted_by: string | null;
  acted_by_label: string | null;
};

export type TApprovalAction = {
  id: string;
  step: string | null;
  actor: string | null;
  actor_label: string | null;
  action: TApprovalActionType;
  comment: string;
  is_override: boolean;
  created_at: string;
};

export type TApprovalRequest = {
  id: string;
  flow: string;
  flow_name: string;
  subject_type: string;
  subject_id: string;
  project: string | null;
  project_name: string | null;
  requested_by: string | null;
  requested_by_name: string | null;
  status: TApprovalRequestStatus;
  current_step: number;
  expires_at: string | null;
  completed_at: string | null;
  context: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  steps: TApprovalStep[];
  actions: TApprovalAction[];
  can_act: boolean;
  can_cancel: boolean;
};

/** Editable draft of one step rule in the flow modal. */
export type TStepDraft = {
  type: TApproverRuleType;
  userId: string | null;
  role: string | null;
  departmentId: string | null;
};
