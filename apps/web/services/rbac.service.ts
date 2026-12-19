/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { API_BASE_URL } from "@plane/constants";
import type {
  TPolicyAssignment,
  TPolicyAssignmentPayload,
  TPolicyRule,
  TPolicyRulePayload,
  TRbacMeta,
} from "@/components/rbac/types";
import { APIService } from "@/services/api.service";

/** Client for the Custom Plane RBAC API, mounted under `/api/custom/`. */
export class RbacService extends APIService {
  constructor() {
    super(API_BASE_URL);
  }

  private path(workspaceSlug: string, rest: string) {
    return `/api/custom/workspaces/${workspaceSlug}/rbac/${rest}`;
  }

  private async unwrap<T>(request: Promise<{ data: T }>): Promise<T> {
    return request
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  getMeta(workspaceSlug: string): Promise<TRbacMeta> {
    return this.unwrap(this.get(this.path(workspaceSlug, "meta/")));
  }

  getRules(workspaceSlug: string): Promise<TPolicyRule[]> {
    return this.unwrap(this.get(this.path(workspaceSlug, "rules/")));
  }

  createRule(workspaceSlug: string, data: TPolicyRulePayload): Promise<TPolicyRule> {
    return this.unwrap(this.post(this.path(workspaceSlug, "rules/"), data));
  }

  updateRule(workspaceSlug: string, id: string, data: Partial<TPolicyRulePayload>): Promise<TPolicyRule> {
    return this.unwrap(this.patch(this.path(workspaceSlug, `rules/${id}/`), data));
  }

  deleteRule(workspaceSlug: string, id: string): Promise<void> {
    return this.unwrap(this.delete(this.path(workspaceSlug, `rules/${id}/`)));
  }

  getAssignments(workspaceSlug: string, ruleId?: string): Promise<TPolicyAssignment[]> {
    const query = ruleId ? `?rule=${ruleId}` : "";
    return this.unwrap(this.get(this.path(workspaceSlug, `assignments/${query}`)));
  }

  createAssignment(workspaceSlug: string, data: TPolicyAssignmentPayload): Promise<TPolicyAssignment> {
    return this.unwrap(this.post(this.path(workspaceSlug, "assignments/"), data));
  }

  updateAssignment(
    workspaceSlug: string,
    id: string,
    data: Partial<TPolicyAssignmentPayload>
  ): Promise<TPolicyAssignment> {
    return this.unwrap(this.patch(this.path(workspaceSlug, `assignments/${id}/`), data));
  }

  deleteAssignment(workspaceSlug: string, id: string): Promise<void> {
    return this.unwrap(this.delete(this.path(workspaceSlug, `assignments/${id}/`)));
  }
}
