/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo, useState } from "react";
import { observer } from "mobx-react";
import useSWR from "swr";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { AddOutline, DeleteOutline, EditOutline } from "@makeplane/propel/icons";
import { setToast } from "@plane/blocks/toast";
import { EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { EUserWorkspaceRoles } from "@plane/types";
// components
import { DetailedEmptyState } from "@/components/empty-state/detailed-empty-state-root";
import { useMember } from "@/hooks/store/use-member";
import { useUserPermissions } from "@/hooks/store/user";
import { ApprovalsService } from "@/services/approvals.service";
import { OrganizationService } from "@/services/organization.service";
// local imports
import { FlowModal } from "./flow-modal";
import { getApiErrorMessage, getStepAssigneeLabel } from "./helpers";
import { RequestDetailModal } from "./request-detail-modal";
import type { TApprovalFlow, TApprovalRequest, TApprovalRequestStatus } from "./types";

const approvalsService = new ApprovalsService();
const organizationService = new OrganizationService();

type Props = { workspaceSlug: string };
type TTab = "inbox" | "requests" | "flows";

export const ApprovalsRoot = observer(function ApprovalsRoot(props: Props) {
  const { workspaceSlug } = props;
  const { t } = useTranslation();
  const { allowPermissions } = useUserPermissions();
  const {
    workspace: { workspaceMemberIds, fetchWorkspaceMembers },
    getUserDetails,
  } = useMember();
  const [tab, setTab] = useState<TTab>("inbox");
  const [editingFlow, setEditingFlow] = useState<{ open: boolean; flow: TApprovalFlow | null }>({
    open: false,
    flow: null,
  });
  const [deletingFlow, setDeletingFlow] = useState<TApprovalFlow | null>(null);
  const [isDeletingFlow, setIsDeletingFlow] = useState(false);
  const [selectedRequest, setSelectedRequest] = useState<TApprovalRequest | null>(null);

  const canView = allowPermissions(
    [EUserWorkspaceRoles.ADMIN, EUserWorkspaceRoles.MEMBER],
    EUserPermissionsLevel.WORKSPACE,
    workspaceSlug
  );
  const canAdmin = allowPermissions([EUserWorkspaceRoles.ADMIN], EUserPermissionsLevel.WORKSPACE, workspaceSlug);

  const inbox = useSWR(canView ? ["custom-approvals-inbox", workspaceSlug] : null, () =>
    approvalsService.getInbox(workspaceSlug)
  );
  const requests = useSWR(canView ? ["custom-approvals-requests", workspaceSlug] : null, () =>
    approvalsService.getRequests(workspaceSlug)
  );
  const flows = useSWR(canAdmin ? ["custom-approval-flows", workspaceSlug] : null, () =>
    approvalsService.getFlows(workspaceSlug)
  );
  const departments = useSWR(canAdmin ? ["custom-approval-departments", workspaceSlug] : null, () =>
    organizationService.getDepartments(workspaceSlug)
  );
  useSWR(canAdmin && !workspaceMemberIds ? ["custom-workspace-members", workspaceSlug] : null, () =>
    fetchWorkspaceMembers(workspaceSlug)
  );

  const memberOptions = useMemo(
    () =>
      (workspaceMemberIds ?? []).map((id) => ({
        value: id,
        label: getUserDetails(id)?.display_name ?? id,
      })),
    [workspaceMemberIds, getUserDetails]
  );

  const statusLabels: Record<TApprovalRequestStatus, string> = useMemo(
    () => ({
      pending: t("approvals.status_pending"),
      approved: t("approvals.status_approved"),
      rejected: t("approvals.status_rejected"),
      cancelled: t("approvals.status_cancelled"),
      expired: t("approvals.status_expired"),
    }),
    [t]
  );

  const refreshRequests = () => {
    void inbox.mutate();
    void requests.mutate();
  };

  const handleDeleteFlow = async () => {
    if (!deletingFlow) return;
    setIsDeletingFlow(true);
    try {
      await approvalsService.deleteFlow(workspaceSlug, deletingFlow.id);
      setToast({ type: "success", title: t("success"), message: t("approvals.toast_deleted") });
      void flows.mutate();
      setDeletingFlow(null);
    } catch (error) {
      setToast({
        type: "error",
        title: t("error"),
        message:
          error && typeof error === "object" && "error" in error
            ? getApiErrorMessage(error, t("approvals.flow_delete_blocked"))
            : t("approvals.flow_delete_blocked"),
      });
    } finally {
      setIsDeletingFlow(false);
    }
  };

  if (!canView) {
    return <div className="py-10 text-center text-13 text-secondary">{t("something_went_wrong")}</div>;
  }
  if (inbox.isLoading || requests.isLoading) {
    return <div className="py-10 text-center text-13 text-secondary">{t("loading")}</div>;
  }
  if (inbox.error || requests.error || !inbox.data || !requests.data) {
    return <div className="py-10 text-center text-13 text-secondary">{t("something_went_wrong")}</div>;
  }

  const tabs: { key: TTab; label: string }[] = [
    { key: "inbox", label: t("approvals.tab_inbox") },
    { key: "requests", label: t("approvals.tab_requests") },
    ...(canAdmin ? [{ key: "flows" as const, label: t("approvals.tab_flows") }] : []),
  ];

  const renderRequestList = (items: TApprovalRequest[], emptyTitle: string, emptyDescription: string) => {
    if (items.length === 0) {
      return (
        <div className="flex w-full items-center justify-center py-12">
          <DetailedEmptyState title={emptyTitle} description={emptyDescription} />
        </div>
      );
    }
    return (
      <ul className="flex flex-col gap-3">
        {items.map((item) => (
          <li key={item.id}>
            <button
              type="button"
              className="flex w-full flex-col gap-2 rounded-lg border border-subtle bg-layer-1 p-4 text-left transition-colors hover:bg-layer-2"
              data-testid="approval-request-row"
              onClick={() => setSelectedRequest(item)}
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="truncate text-14 font-medium text-primary">
                    {item.flow_name} · {item.subject_type}
                  </p>
                  <p className="mt-0.5 text-12 text-secondary">
                    {t("approvals.requester")}: {item.requested_by_name ?? "—"}
                    {item.project_name ? ` · ${item.project_name}` : ""}
                  </p>
                </div>
                <span className="rounded bg-layer-2 px-1.5 py-0.5 text-11 text-secondary">
                  {statusLabels[item.status] ?? item.status}
                </span>
              </div>
              {item.status === "pending" && (
                <p className="text-12 text-tertiary">
                  {t("approvals.current_step")}: {item.current_step}/{item.steps.length}
                  {" · "}
                  {getStepAssigneeLabel(
                    item.steps.find((step) => step.order === item.current_step) ?? item.steps[0],
                    "—"
                  )}
                </p>
              )}
            </button>
          </li>
        ))}
      </ul>
    );
  };

  const flowList = flows.data ?? [];

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-4">
      <p className="max-w-2xl text-13 text-secondary">{t("approvals.page_description")}</p>

      <div role="tablist" className="flex flex-wrap gap-1 border-b border-subtle pb-1">
        {tabs.map((item) => (
          <button
            key={item.key}
            type="button"
            role="tab"
            aria-selected={tab === item.key}
            className={`rounded-md px-3 py-1.5 text-13 transition-colors ${
              tab === item.key ? "bg-layer-2 font-medium text-primary" : "text-secondary hover:bg-layer-2"
            }`}
            onClick={() => setTab(item.key)}
          >
            {item.label}
          </button>
        ))}
      </div>

      {tab === "inbox" &&
        renderRequestList(inbox.data, t("approvals.inbox_empty_title"), t("approvals.inbox_empty_description"))}

      {tab === "requests" &&
        renderRequestList(
          requests.data,
          t("approvals.requests_empty_title"),
          t("approvals.requests_empty_description")
        )}

      {tab === "flows" && canAdmin && (
        <>
          <div className="flex flex-wrap items-start justify-between gap-2">
            <p className="max-w-2xl text-12 text-tertiary">{t("approvals.flows_description")}</p>
            <Button
              variant="primary"
              size="md"
              stretch="auto"
              label={t("approvals.add_flow")}
              icon={<AddOutline className="size-4" />}
              onClick={() => setEditingFlow({ open: true, flow: null })}
            />
          </div>
          {flows.error || !flows.data ? (
            <div className="py-10 text-center text-13 text-secondary">{t("something_went_wrong")}</div>
          ) : flowList.length === 0 ? (
            <div className="flex w-full items-center justify-center py-12">
              <DetailedEmptyState
                title={t("approvals.flows_empty_title")}
                description={t("approvals.flows_empty_description")}
                primaryButton={{
                  text: t("approvals.add_flow"),
                  prependIcon: <AddOutline className="size-4" />,
                  onClick: () => setEditingFlow({ open: true, flow: null }),
                }}
              />
            </div>
          ) : (
            <ul className="flex flex-col gap-3">
              {flowList.map((flow) => (
                <li
                  key={flow.id}
                  className="rounded-lg border border-subtle bg-layer-1 p-4"
                  data-testid="approval-flow-row"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="truncate text-14 font-medium text-primary">{flow.name}</span>
                        <span className="rounded bg-layer-2 px-1.5 py-0.5 text-11 text-secondary">
                          {flow.is_active ? t("approvals.active") : t("approvals.inactive")}
                        </span>
                      </div>
                      <p className="mt-1 text-12 text-secondary">
                        {t("approvals.subject_type")}: {flow.subject_type}
                        {" · "}
                        {t("approvals.steps_summary", { count: flow.steps_definition.length })}
                        {" · "}
                        {t("approvals.expiry_hours")}: {flow.expiry_hours}
                        {" · "}
                        {flow.allow_self_approval
                          ? t("approvals.allow_self_approval_yes")
                          : t("approvals.allow_self_approval_no")}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      <IconButton
                        variant="ghost"
                        size="sm"
                        icon={<Icon icon={EditOutline} />}
                        aria-label={t("edit")}
                        onClick={() => setEditingFlow({ open: true, flow })}
                      />
                      <IconButton
                        variant="ghost"
                        size="sm"
                        icon={<Icon icon={DeleteOutline} />}
                        aria-label={t("delete")}
                        onClick={() => setDeletingFlow(flow)}
                      />
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      )}

      <FlowModal
        isOpen={editingFlow.open}
        workspaceSlug={workspaceSlug}
        flow={editingFlow.flow}
        departments={departments.data ?? []}
        members={memberOptions}
        onClose={() => setEditingFlow({ open: false, flow: null })}
        onSaved={() => void flows.mutate()}
      />
      <RequestDetailModal
        isOpen={!!selectedRequest}
        workspaceSlug={workspaceSlug}
        request={selectedRequest}
        onClose={() => setSelectedRequest(null)}
        onUpdated={refreshRequests}
      />
      <ConfirmDialog
        isOpen={!!deletingFlow}
        handleClose={() => setDeletingFlow(null)}
        handleSubmit={handleDeleteFlow}
        isSubmitting={isDeletingFlow}
        title={t("approvals.flow_delete_title")}
        content={t("approvals.flow_delete_description")}
      />
    </div>
  );
});
