/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useState } from "react";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
import { TextAreaField } from "@makeplane/propel/components/text-area-field";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { renderFormattedDate, renderFormattedTime } from "@plane/utils";
import { ApprovalsService } from "@/services/approvals.service";
// local imports
import { getApiErrorMessage, getStepAssigneeLabel } from "./helpers";
import type { TApprovalRequest, TApprovalRequestStatus, TApprovalStepStatus } from "./types";

const approvalsService = new ApprovalsService();

type Props = {
  isOpen: boolean;
  workspaceSlug: string;
  request: TApprovalRequest | null;
  onClose: () => void;
  onUpdated: () => void;
};

const formatDateTime = (value: string | null): string => {
  if (!value) return "";
  const date = renderFormattedDate(value);
  const time = renderFormattedTime(value);
  return [date, time].filter(Boolean).join(" ");
};

/** Request detail with its ordered steps, action history and approve/reject/cancel actions. */
export function RequestDetailModal(props: Props) {
  const { isOpen, workspaceSlug, request, onClose, onUpdated } = props;
  return (
    <Dialog
      open={isOpen}
      disablePointerDismissal
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent size="lg">
        {request && (
          <RequestDetailBody
            key={request.id}
            workspaceSlug={workspaceSlug}
            request={request}
            onClose={onClose}
            onUpdated={onUpdated}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function RequestDetailBody(props: {
  workspaceSlug: string;
  request: TApprovalRequest;
  onClose: () => void;
  onUpdated: () => void;
}) {
  const { workspaceSlug, request, onClose, onUpdated } = props;
  const { t } = useTranslation();
  const [comment, setComment] = useState("");
  const [busyAction, setBusyAction] = useState<"approve" | "reject" | "cancel" | null>(null);

  useEffect(() => {
    setComment("");
  }, [request.id]);

  const statusLabels: Record<TApprovalRequestStatus, string> = {
    pending: t("approvals.status_pending"),
    approved: t("approvals.status_approved"),
    rejected: t("approvals.status_rejected"),
    cancelled: t("approvals.status_cancelled"),
    expired: t("approvals.status_expired"),
  };
  const stepStatusLabels: Record<TApprovalStepStatus, string> = {
    pending: t("approvals.status_pending"),
    approved: t("approvals.status_approved"),
    rejected: t("approvals.status_rejected"),
    skipped: t("approvals.step_skipped"),
  };
  const actionLabels = {
    submit: t("approvals.action_submit"),
    approve: t("approvals.status_approved"),
    reject: t("approvals.status_rejected"),
    cancel: t("approvals.status_cancelled"),
    expire: t("approvals.status_expired"),
  } as const;

  const runAction = async (action: "approve" | "reject" | "cancel") => {
    setBusyAction(action);
    try {
      if (action === "approve") await approvalsService.approveRequest(workspaceSlug, request.id, comment);
      else if (action === "reject") await approvalsService.rejectRequest(workspaceSlug, request.id, comment);
      else await approvalsService.cancelRequest(workspaceSlug, request.id);
      setToast({ type: "success", title: t("success"), message: t("approvals.toast_action_done") });
      onUpdated();
      onClose();
    } catch (error) {
      setToast({ type: "error", title: t("error"), message: getApiErrorMessage(error, t("something_went_wrong")) });
    } finally {
      setBusyAction(null);
    }
  };

  return (
    <>
      <DialogMain>
        <DialogHeader>
          <DialogHeading>
            <DialogTitle>{request.flow_name || t("approvals.request_details")}</DialogTitle>
          </DialogHeading>
        </DialogHeader>
        <DialogBody tabIndex={0}>
          <div className="space-y-4">
            <div className="grid grid-cols-1 gap-2 text-12 sm:grid-cols-2">
              <div>
                <span className="text-tertiary">{t("approvals.status")}: </span>
                <span className="font-medium text-primary" data-testid="approval-request-status">
                  {statusLabels[request.status] ?? request.status}
                </span>
              </div>
              <div>
                <span className="text-tertiary">{t("approvals.requester")}: </span>
                <span className="text-primary">{request.requested_by_name ?? "—"}</span>
              </div>
              <div>
                <span className="text-tertiary">{t("approvals.subject_type")}: </span>
                <span className="text-primary">{request.subject_type}</span>
              </div>
              <div>
                <span className="text-tertiary">{t("approvals.subject")}: </span>
                <span className="font-mono text-primary">{request.subject_id.slice(0, 8)}</span>
              </div>
              {request.project_name && (
                <div>
                  <span className="text-tertiary">{t("approvals.project")}: </span>
                  <span className="text-primary">{request.project_name}</span>
                </div>
              )}
              <div>
                <span className="text-tertiary">{t("approvals.expires_at")}: </span>
                <span className="text-primary">
                  {request.expires_at ? formatDateTime(request.expires_at) : t("approvals.no_expiry")}
                </span>
              </div>
              <div>
                <span className="text-tertiary">{t("approvals.current_step")}: </span>
                <span className="text-primary">
                  {request.current_step}/{request.steps.length}
                </span>
              </div>
              <div>
                <span className="text-tertiary">{t("approvals.created_at")}: </span>
                <span className="text-primary">{formatDateTime(request.created_at)}</span>
              </div>
              {request.completed_at && (
                <div>
                  <span className="text-tertiary">{t("approvals.completed_at")}: </span>
                  <span className="text-primary">{formatDateTime(request.completed_at)}</span>
                </div>
              )}
            </div>

            <div>
              <h3 className="mb-2 text-12 font-medium text-secondary">{t("approvals.steps")}</h3>
              <ol className="flex flex-col gap-2">
                {request.steps.map((step) => (
                  <li
                    key={step.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-subtle bg-layer-1 px-3 py-2"
                  >
                    <span className="text-12 text-primary">
                      <span className="mr-2 text-tertiary">{t("approvals.step", { index: step.order })}</span>
                      {getStepAssigneeLabel(step, "—")}
                      {step.order === request.current_step && request.status === "pending" && (
                        <span className="ml-2 rounded bg-layer-2 px-1.5 py-0.5 text-11 text-secondary">
                          {t("approvals.current_step")}
                        </span>
                      )}
                    </span>
                    <span className="text-11 text-secondary">{stepStatusLabels[step.status] ?? step.status}</span>
                  </li>
                ))}
              </ol>
            </div>

            <div>
              <h3 className="mb-2 text-12 font-medium text-secondary">{t("approvals.history")}</h3>
              <ul className="flex flex-col gap-1.5">
                {request.actions.map((action) => (
                  <li key={action.id} className="text-12 text-secondary">
                    <span className="text-primary">{actionLabels[action.action] ?? action.action}</span>
                    {" · "}
                    <span>{action.actor_label ?? "—"}</span>
                    {" · "}
                    <span className="text-tertiary">{formatDateTime(action.created_at)}</span>
                    {action.is_override && (
                      <span className="ml-2 rounded bg-layer-2 px-1.5 py-0.5 text-11 text-secondary">
                        {t("approvals.override_badge")}
                      </span>
                    )}
                    {action.comment && <p className="mt-0.5 whitespace-pre-wrap text-primary">{action.comment}</p>}
                  </li>
                ))}
              </ul>
            </div>

            {request.can_act && (
              <div className="space-y-2">
                <TextAreaField
                  size="xl"
                  autoResize
                  maxRows={5}
                  name="comment"
                  label={t("approvals.comment")}
                  placeholder={t("approvals.comment_placeholder")}
                  aria-label={t("approvals.comment")}
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                />
                <p className="text-11 text-tertiary">{t("approvals.admin_override_note")}</p>
              </div>
            )}
          </div>
        </DialogBody>
      </DialogMain>
      <DialogActions>
        {request.can_cancel && request.status === "pending" && (
          <Button
            variant="danger"
            size="md"
            stretch="auto"
            disabled={busyAction !== null}
            loading={busyAction === "cancel"}
            label={t("approvals.cancel_request")}
            onClick={() => void runAction("cancel")}
          />
        )}
        <Button variant="secondary" size="md" stretch="auto" onClick={onClose} label={t("close")} />
        {request.can_act && (
          <>
            <Button
              variant="danger"
              size="md"
              stretch="auto"
              disabled={busyAction !== null}
              loading={busyAction === "reject"}
              label={t("approvals.reject")}
              onClick={() => void runAction("reject")}
            />
            <Button
              variant="primary"
              size="md"
              stretch="auto"
              disabled={busyAction !== null}
              loading={busyAction === "approve"}
              label={t("approvals.approve")}
              onClick={() => void runAction("approve")}
            />
          </>
        )}
      </DialogActions>
    </>
  );
}
