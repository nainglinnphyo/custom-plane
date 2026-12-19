/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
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
import { InputField } from "@makeplane/propel/components/input-field";
import { SelectField } from "@makeplane/propel/components/select-field";
import { TextAreaField } from "@makeplane/propel/components/text-area-field";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { RbacService } from "@/services/rbac.service";
// local imports
import { formatConditionsJson, getActionOptions, getApiErrorMessage, parseConditionsJson } from "./helpers";
import type { TPolicyRule, TRbacMeta } from "./types";

const rbacService = new RbacService();

type Props = {
  isOpen: boolean;
  workspaceSlug: string;
  meta: TRbacMeta;
  rule?: TPolicyRule | null;
  onClose: () => void;
  onSaved: () => void;
};

/** Create or edit a deny rule. Conditions are edited as a JSON object in a textarea. */
export function RuleModal(props: Props) {
  const { isOpen, workspaceSlug, meta, rule, onClose, onSaved } = props;
  return (
    <Dialog
      open={isOpen}
      disablePointerDismissal
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent size="md">
        {/* keyed so the form state resets between records */}
        <RuleForm
          key={rule?.id ?? "new"}
          workspaceSlug={workspaceSlug}
          meta={meta}
          rule={rule ?? null}
          onClose={onClose}
          onSaved={onSaved}
        />
      </DialogContent>
    </Dialog>
  );
}

function RuleForm(props: Omit<Props, "isOpen">) {
  const { workspaceSlug, meta, rule, onClose, onSaved } = props;
  const { t } = useTranslation();
  const actionOptions = getActionOptions(meta.actions);
  const [name, setName] = useState(rule?.name ?? "");
  const [action, setAction] = useState<string | null>(rule?.action ?? actionOptions[0]?.value ?? null);
  const [conditionsText, setConditionsText] = useState(formatConditionsJson(rule?.conditions));
  const [priority, setPriority] = useState(String(rule?.priority ?? 100));
  const [status, setStatus] = useState<"active" | "inactive">(rule && !rule.is_active ? "inactive" : "active");
  const [isSubmitting, setIsSubmitting] = useState(false);

  const selectedAction = meta.actions.find((item) => item.value === action);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!name.trim() || !action || !selectedAction) return;
    const parsed = parseConditionsJson(conditionsText);
    if (!parsed.ok) {
      setToast({ type: "error", title: t("error"), message: t("rbac.invalid_conditions") });
      return;
    }
    const parsedPriority = Number.parseInt(priority, 10);
    setIsSubmitting(true);
    try {
      const payload = {
        name: name.trim(),
        action,
        resource_type: selectedAction.resource_type,
        conditions: parsed.value,
        priority: Number.isFinite(parsedPriority) ? parsedPriority : 100,
        is_active: status === "active",
      };
      if (rule) await rbacService.updateRule(workspaceSlug, rule.id, payload);
      else await rbacService.createRule(workspaceSlug, payload);
      setToast({ type: "success", title: t("success"), message: t("rbac.toast_saved") });
      onSaved();
      onClose();
    } catch (error) {
      setToast({ type: "error", title: t("error"), message: getApiErrorMessage(error, t("something_went_wrong")) });
    } finally {
      setIsSubmitting(false);
    }
  };

  const statusOptions = [
    { value: "active", label: t("rbac.active") },
    { value: "inactive", label: t("rbac.inactive") },
  ];

  return (
    <form className="flex min-h-0 flex-1 flex-col" onSubmit={handleSubmit}>
      <DialogMain>
        <DialogHeader>
          <DialogHeading>
            <DialogTitle>{rule ? t("rbac.edit_rule") : t("rbac.add_rule")}</DialogTitle>
          </DialogHeading>
        </DialogHeader>
        <DialogBody tabIndex={0}>
          <div className="space-y-3">
            <InputField
              size="xl"
              orientation="vertical"
              name="name"
              type="text"
              placeholder={t("rbac.name_placeholder")}
              aria-label={t("rbac.name_placeholder")}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <SelectField
              size="lg"
              label={t("rbac.action")}
              aria-label={t("rbac.action")}
              value={action}
              onValueChange={(value) => setAction(value)}
              options={actionOptions}
            />
            <TextAreaField
              size="xl"
              autoResize
              maxRows={6}
              name="conditions"
              placeholder={t("rbac.conditions_placeholder")}
              aria-label={t("rbac.conditions")}
              description={t("rbac.conditions_help")}
              value={conditionsText}
              onChange={(e) => setConditionsText(e.target.value)}
            />
            <div className="flex flex-wrap gap-3">
              <div className="min-w-32 flex-1">
                <InputField
                  size="xl"
                  orientation="vertical"
                  name="priority"
                  type="number"
                  label={t("priority")}
                  placeholder="100"
                  value={priority}
                  onChange={(e) => setPriority(e.target.value)}
                />
              </div>
              <div className="min-w-32 flex-1">
                <SelectField
                  size="lg"
                  label={t("rbac.status")}
                  aria-label={t("rbac.status")}
                  value={status}
                  onValueChange={(value) => {
                    if (value === "active" || value === "inactive") setStatus(value);
                  }}
                  options={statusOptions}
                />
              </div>
            </div>
            <p className="text-12 text-secondary">{t("rbac.restrict_only_notice")}</p>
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
          disabled={!name.trim() || !action}
          loading={isSubmitting}
          label={isSubmitting ? t("saving") : t("save")}
        />
      </DialogActions>
    </form>
  );
}
