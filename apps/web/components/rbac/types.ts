/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Mirrors the Custom Plane RBAC API (apps/api/plane/custom/rbac).

export type TSubjectType = "user" | "department" | "team" | "role";
export type TScopeType = "workspace" | "project";

export type TPolicyRule = {
  id: string;
  name: string;
  action: string;
  resource_type: string;
  effect: "deny";
  conditions: Record<string, unknown>;
  priority: number;
  is_active: boolean;
  created_at: string;
  updated_at: string;
};

export type TPolicyRulePayload = {
  name: string;
  action: string;
  resource_type: string;
  conditions: Record<string, unknown>;
  priority: number;
  is_active: boolean;
};

export type TPolicyAssignment = {
  id: string;
  rule: string;
  rule_name: string;
  subject_type: TSubjectType;
  subject_id: string;
  subject_label: string;
  scope_type: TScopeType;
  scope_id: string | null;
  created_at: string;
};

export type TPolicyAssignmentPayload = {
  rule: string;
  subject_type: TSubjectType;
  subject_id: string;
  scope_type: TScopeType;
  scope_id?: string | null;
};

export type TRbacActionMeta = {
  value: string;
  label: string;
  resource_type: string;
};

export type TRbacOption = {
  value: string;
  label: string;
};

export type TRbacMeta = {
  actions: TRbacActionMeta[];
  resources: TRbacOption[];
  subject_types: TRbacOption[];
  scope_types: TRbacOption[];
  roles: TRbacOption[];
};
