/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo, useState } from "react";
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
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { InputField } from "@makeplane/propel/components/input-field";
import { SelectField } from "@makeplane/propel/components/select-field";
import { AddOutline, ArrowDownOutline, ArrowUpOutline, CloseOutline } from "@makeplane/propel/icons";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import type { TDepartment } from "@/components/organization/types";
import { ApprovalsService } from "@/services/approvals.service";
// local imports
import {
  APPROVER_RULE_TYPES,
  buildStepsPayload,
  getApiErrorMessage,
  getDefaultStepDraft,
  moveStep,
  ruleToStepDraft,
} from "./helpers";
import type { TApprovalFlow, TApproverRuleType, TStepDraft } from "./types";

const approvalsService = new ApprovalsService();

type MemberOption = { value: string; label: string };

type StepRow = TStepDraft & { rowKey: string };

let nextStepRowKey = 0;
const toStepRow = (draft: TStepDraft): StepRow => ({
  ...draft,
  rowKey: `approval-step-${nextStepRowKey++}`,
});

type Props = {
  isOpen: boolean;
  workspaceSlug: string;
  flow?: TApprovalFlow | null;
  departments: TDepartment[];
  members: MemberOption[];
  onClose: () => void;
  onSaved: () => void;
};

/** Create or edit an approval flow and its ordered approver steps. */
export function FlowModal(props: Props) {
  const { isOpen, workspaceSlug, flow, departments, members, onClose, onSaved } = props;
  return (
    <Dialog
      open={isOpen}
      disablePointerDismissal
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent size="lg">
        <FlowForm
          key={flow?.id ?? "new"}
          workspaceSlug={workspaceSlug}
          flow={flow ?? null}
          departments={departments}
          members={members}
          onClose={onClose}
          onSaved={onSaved}
        />
      </DialogContent>
    </Dialog>
  );
}

function FlowForm(props: Omit<Props, "isOpen">) {
  const { workspaceSlug, flow, departments, members, onClose, onSaved } = props;
  const { t } = useTranslation();
  const [name, setName] = useState(flow?.name ?? "");
  const [subjectType, setSubjectType] = useState(flow?.subject_type ?? "");
  const [expiryHours, setExpiryHours] = useState(String(flow?.expiry_hours ?? 168));
  const [allowSelfApproval, setAllowSelfApproval] = useState<"yes" | "no">(flow?.allow_self_approval ? "yes" : "no");
  const [flowStatus, setFlowStatus] = useState<"active" | "inactive">(flow && !flow.is_active ? "inactive" : "active");
  const [steps, setSteps] = useState<StepRow[]>(() =>
    flow && flow.steps_definition.length > 0
      ? flow.steps_definition.map((rule) => toStepRow(ruleToStepDraft(rule)))
      : [toStepRow(getDefaultStepDraft())]
  );
  const [isSubmitting, setIsSubmitting] = useState(false);

  const typeOptions = useMemo(
    () =>
      APPROVER_RULE_TYPES.map((value) => ({
        value,
        label: {
          user: t("approvals.approver_user"),
          project_lead: t("approvals.approver_project_lead"),
          role: t("approvals.approver_role"),
          department_head: t("approvals.approver_department_head"),
        }[value],
      })),
    [t]
  );

  const roleOptions = useMemo(
    () => [
      { value: "20", label: t("approvals.role_admin") },
      { value: "15", label: t("approvals.role_member") },
      { value: "5", label: t("approvals.role_guest") },
    ],
    [t]
  );

  const departmentOptions = useMemo(
    () => departments.map((department) => ({ value: department.id, label: department.name })),
    [departments]
  );

  const selfApprovalOptions = useMemo(
    () => [
      { value: "no", label: t("approvals.allow_self_approval_no") },
      { value: "yes", label: t("approvals.allow_self_approval_yes") },
    ],
    [t]
  );

  const statusOptions = useMemo(
    () => [
      { value: "active", label: t("approvals.active") },
      { value: "inactive", label: t("approvals.inactive") },
    ],
    [t]
  );

  const updateStep = (index: number, patch: Partial<TStepDraft>) => {
    setSteps((current) => current.map((item, itemIndex) => (itemIndex === index ? { ...item, ...patch } : item)));
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const stepsDefinition = buildStepsPayload(steps);
    const parsedExpiry = Number.parseInt(expiryHours, 10);
    if (
      !name.trim() ||
      !subjectType.trim() ||
      !stepsDefinition ||
      !Number.isFinite(parsedExpiry) ||
      parsedExpiry < 1 ||
      parsedExpiry > 8760
    ) {
      setToast({ type: "error", title: t("error"), message: t("approvals.invalid_flow") });
      return;
    }
    setIsSubmitting(true);
    try {
      const payload = {
        name: name.trim(),
        subject_type: subjectType.trim().toLowerCase(),
        steps_definition: stepsDefinition,
        is_active: flowStatus === "active",
        allow_self_approval: allowSelfApproval === "yes",
        expiry_hours: parsedExpiry,
      };
      if (flow) await approvalsService.updateFlow(workspaceSlug, flow.id, payload);
      else await approvalsService.createFlow(workspaceSlug, payload);
      setToast({ type: "success", title: t("success"), message: t("approvals.flow_toast_saved") });
      onSaved();
      onClose();
    } catch (error) {
      setToast({ type: "error", title: t("error"), message: getApiErrorMessage(error, t("something_went_wrong")) });
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <form className="flex min-h-0 flex-1 flex-col" onSubmit={handleSubmit}>
      <DialogMain>
        <DialogHeader>
          <DialogHeading>
            <DialogTitle>{flow ? t("approvals.edit_flow") : t("approvals.add_flow")}</DialogTitle>
          </DialogHeading>
        </DialogHeader>
        <DialogBody tabIndex={0}>
          <div className="space-y-3">
            <InputField
              size="xl"
              orientation="vertical"
              name="name"
              type="text"
              label={t("approvals.flow_name")}
              placeholder={t("approvals.flow_name_placeholder")}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <InputField
              size="xl"
              orientation="vertical"
              name="subject_type"
              type="text"
              label={t("approvals.subject_type")}
              placeholder={t("approvals.subject_type_placeholder")}
              description={t("approvals.subject_type_help")}
              value={subjectType}
              onChange={(e) => setSubjectType(e.target.value)}
            />

            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-13 font-medium text-primary">{t("approvals.steps")}</span>
                <Button
                  variant="secondary"
                  size="sm"
                  stretch="auto"
                  label={t("approvals.add_step")}
                  icon={<AddOutline className="size-3.5" />}
                  onClick={() => setSteps((current) => [...current, toStepRow(getDefaultStepDraft())])}
                />
              </div>
              <ul className="flex flex-col gap-2">
                {steps.map((step, index) => (
                  <li
                    key={step.rowKey}
                    className="rounded-lg border border-subtle bg-layer-1 p-3"
                    data-testid="approval-flow-step-row"
                  >
                    <div className="mb-2 flex items-center justify-between gap-2">
                      <span className="text-12 font-medium text-secondary">
                        {t("approvals.step", { index: index + 1 })}
                      </span>
                      <div className="flex items-center gap-1">
                        <IconButton
                          variant="ghost"
                          size="sm"
                          disabled={index === 0}
                          icon={<Icon icon={ArrowUpOutline} />}
                          aria-label={t("approvals.move_step_up")}
                          onClick={() => setSteps((current) => moveStep(current, index, -1))}
                        />
                        <IconButton
                          variant="ghost"
                          size="sm"
                          disabled={index === steps.length - 1}
                          icon={<Icon icon={ArrowDownOutline} />}
                          aria-label={t("approvals.move_step_down")}
                          onClick={() => setSteps((current) => moveStep(current, index, 1))}
                        />
                        <IconButton
                          variant="ghost"
                          size="sm"
                          disabled={steps.length === 1}
                          icon={<Icon icon={CloseOutline} />}
                          aria-label={t("approvals.remove_step")}
                          onClick={() => setSteps((current) => current.filter((_, itemIndex) => itemIndex !== index))}
                        />
                      </div>
                    </div>
                    <div className="space-y-2">
                      <SelectField<TApproverRuleType>
                        size="lg"
                        label={t("approvals.approver_type")}
                        aria-label={t("approvals.approver_type")}
                        value={step.type}
                        onValueChange={(value) => {
                          if (value) updateStep(index, { type: value, userId: null, role: null, departmentId: null });
                        }}
                        options={typeOptions}
                      />
                      {step.type === "user" && (
                        <SelectField
                          size="lg"
                          label={t("approvals.approver_user")}
                          aria-label={t("approvals.approver_user")}
                          placeholder={t("approvals.select_user")}
                          value={step.userId}
                          onValueChange={(value) => updateStep(index, { userId: value ?? null })}
                          options={members}
                        />
                      )}
                      {step.type === "role" && (
                        <SelectField
                          size="lg"
                          label={t("approvals.approver_role")}
                          aria-label={t("approvals.approver_role")}
                          placeholder={t("approvals.select_role")}
                          value={step.role}
                          onValueChange={(value) => updateStep(index, { role: value ?? null })}
                          options={roleOptions}
                        />
                      )}
                      {step.type === "department_head" && (
                        <SelectField
                          size="lg"
                          label={t("approvals.approver_department_head")}
                          aria-label={t("approvals.approver_department_head")}
                          placeholder={t("approvals.requester_department")}
                          description={t("approvals.department_optional_help")}
                          value={step.departmentId}
                          onValueChange={(value) => updateStep(index, { departmentId: value ?? null })}
                          options={departmentOptions}
                        />
                      )}
                      {step.type === "project_lead" && (
                        <p className="text-12 text-tertiary">{t("approvals.project_lead_help")}</p>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </div>

            <div className="flex flex-wrap gap-3">
              <div className="min-w-32 flex-1">
                <InputField
                  size="xl"
                  orientation="vertical"
                  name="expiry_hours"
                  type="number"
                  min={1}
                  max={8760}
                  label={t("approvals.expiry_hours")}
                  value={expiryHours}
                  onChange={(e) => setExpiryHours(e.target.value)}
                />
              </div>
              <div className="min-w-32 flex-1">
                <SelectField
                  size="lg"
                  label={t("approvals.status")}
                  aria-label={t("approvals.status")}
                  value={flowStatus}
                  onValueChange={(value) => {
                    if (value === "active" || value === "inactive") setFlowStatus(value);
                  }}
                  options={statusOptions}
                />
              </div>
            </div>
            <SelectField
              size="lg"
              label={t("approvals.allow_self_approval")}
              aria-label={t("approvals.allow_self_approval")}
              value={allowSelfApproval}
              onValueChange={(value) => {
                if (value === "yes" || value === "no") setAllowSelfApproval(value);
              }}
              options={selfApprovalOptions}
            />
          </div>
        </DialogBody>
      </DialogMain>
      <DialogActions>
        <Button variant="secondary" size="md" stretch="auto" onClick={onClose} label={t("cancel")} />
        <Button
          variant="primary"
          size="md"
          stretch="auto"
          type="submit"
          disabled={!name.trim() || !subjectType.trim()}
          loading={isSubmitting}
          label={isSubmitting ? t("saving") : t("save")}
        />
      </DialogActions>
    </form>
  );
}
