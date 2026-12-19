/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { API_BASE_URL } from "@plane/constants";
import type { TApprovalFlow, TApprovalFlowPayload, TApprovalRequest } from "@/components/approvals/types";
import { APIService } from "@/services/api.service";

/** Client for the Custom Plane approval engine API, mounted under `/api/custom/`. */
export class ApprovalsService extends APIService {
  constructor() {
    super(API_BASE_URL);
  }

  private path(workspaceSlug: string, rest: string) {
    return `/api/custom/workspaces/${workspaceSlug}/approvals/${rest}`;
  }

  private async unwrap<T>(request: Promise<{ data: T }>): Promise<T> {
    return request
      .then((response) => response?.data)
      .catch((error) => {
        throw error?.response?.data;
      });
  }

  getInbox(workspaceSlug: string): Promise<TApprovalRequest[]> {
    return this.unwrap(this.get(this.path(workspaceSlug, "inbox/")));
  }

  getRequests(workspaceSlug: string): Promise<TApprovalRequest[]> {
    return this.unwrap(this.get(this.path(workspaceSlug, "requests/")));
  }

  approveRequest(workspaceSlug: string, requestId: string, comment: string): Promise<TApprovalRequest> {
    return this.unwrap(this.post(this.path(workspaceSlug, `requests/${requestId}/approve/`), { comment }));
  }

  rejectRequest(workspaceSlug: string, requestId: string, comment: string): Promise<TApprovalRequest> {
    return this.unwrap(this.post(this.path(workspaceSlug, `requests/${requestId}/reject/`), { comment }));
  }

  cancelRequest(workspaceSlug: string, requestId: string): Promise<TApprovalRequest> {
    return this.unwrap(this.post(this.path(workspaceSlug, `requests/${requestId}/cancel/`), {}));
  }

  getFlows(workspaceSlug: string): Promise<TApprovalFlow[]> {
    return this.unwrap(this.get(this.path(workspaceSlug, "flows/")));
  }

  createFlow(workspaceSlug: string, data: TApprovalFlowPayload): Promise<TApprovalFlow> {
    return this.unwrap(this.post(this.path(workspaceSlug, "flows/"), data));
  }

  updateFlow(workspaceSlug: string, flowId: string, data: Partial<TApprovalFlowPayload>): Promise<TApprovalFlow> {
    return this.unwrap(this.patch(this.path(workspaceSlug, `flows/${flowId}/`), data));
  }

  deleteFlow(workspaceSlug: string, flowId: string): Promise<void> {
    return this.unwrap(this.delete(this.path(workspaceSlug, `flows/${flowId}/`)));
  }
}
