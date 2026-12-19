/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo, useState } from "react";
import type { TPartialProject } from "@plane/types";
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
import { SelectField } from "@makeplane/propel/components/select-field";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import type { TDepartment, TTeam } from "@/components/organization/types";
import { RbacService } from "@/services/rbac.service";
// local imports
import { getApiErrorMessage } from "./helpers";
import type { TPolicyRule, TRbacMeta, TScopeType, TSubjectType } from "./types";

const rbacService = new RbacService();

type Props = {
  isOpen: boolean;
  workspaceSlug: string;
  rule: TPolicyRule | null;
  meta: TRbacMeta;
  departments: TDepartment[];
  teams: TTeam[];
  projects: TPartialProject[];
  members: { value: string; label: string }[];
  onClose: () => void;
  onSaved: () => void;
};

/** Attach a subject (user, department, team or role) to a rule, optionally scoped to a project. */
export function AssignmentModal(props: Props) {
  const { isOpen, workspaceSlug, rule, meta, departments, teams, projects, members, onClose, onSaved } = props;
  return (
    <Dialog
      open={isOpen}
      disablePointerDismissal
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent size="md">
        <AssignmentForm
          key={rule?.id ?? "none"}
          workspaceSlug={workspaceSlug}
          rule={rule}
          meta={meta}
          departments={departments}
          teams={teams}
          projects={projects}
          members={members}
          onClose={onClose}
          onSaved={onSaved}
        />
      </DialogContent>
    </Dialog>
  );
}

function AssignmentForm(props: Omit<Props, "isOpen">) {
  const { workspaceSlug, rule, meta, departments, teams, projects, members, onClose, onSaved } = props;
  const { t } = useTranslation();
  const [subjectType, setSubjectType] = useState<TSubjectType>("role");
  const [subjectId, setSubjectId] = useState<string | null>(null);
  const [scopeType, setScopeType] = useState<TScopeType>("workspace");
  const [scopeId, setScopeId] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const subjectTypeOptions = useMemo(
    () =>
      meta.subject_types.map((option) => {
        const value = option.value as TSubjectType;
        const labels: Record<TSubjectType, string> = {
          user: t("rbac.subject_user"),
          department: t("rbac.subject_department"),
          team: t("rbac.subject_team"),
          role: t("rbac.subject_role"),
        };
        return { value, label: labels[value] ?? option.label };
      }),
    [meta.subject_types, t]
  );

  const subjectOptions = useMemo(() => {
    if (subjectType === "role") return meta.roles;
    if (subjectType === "user") return members;
    if (subjectType === "department") return departments.map((d) => ({ value: d.id, label: d.name }));
    return teams.map((team) => ({ value: team.id, label: team.name }));
  }, [subjectType, meta.roles, members, departments, teams]);

  const scopeOptions: { value: TScopeType; label: string }[] = [
    { value: "workspace", label: t("rbac.scope_workspace") },
    { value: "project", label: t("rbac.scope_project") },
  ];

  const projectOptions = useMemo(
    () => projects.map((project) => ({ value: project.id, label: project.name })),
    [projects]
  );

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!rule || !subjectId) return;
    if (scopeType === "project" && !scopeId) return;
    setIsSubmitting(true);
    try {
      await rbacService.createAssignment(workspaceSlug, {
        rule: rule.id,
        subject_type: subjectType,
        subject_id: subjectId,
        scope_type: scopeType,
        scope_id: scopeType === "project" ? scopeId : null,
      });
      setToast({ type: "success", title: t("success"), message: t("rbac.toast_saved") });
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
            <DialogTitle>
              {t("rbac.add_assignment")}
              {rule ? ` — ${rule.name}` : ""}
            </DialogTitle>
          </DialogHeading>
        </DialogHeader>
        <DialogBody tabIndex={0}>
          <div className="space-y-3">
            <SelectField<TSubjectType>
              size="lg"
              label={t("rbac.subject_type")}
              aria-label={t("rbac.subject_type")}
              value={subjectType}
              onValueChange={(value) => {
                if (!value) return;
                setSubjectType(value);
                setSubjectId(null);
              }}
              options={subjectTypeOptions}
            />
            <SelectField
              size="lg"
              label={t("rbac.subject")}
              aria-label={t("rbac.subject")}
              placeholder={t("rbac.select_subject")}
              value={subjectId}
              onValueChange={(value) => setSubjectId(value)}
              options={subjectOptions}
            />
            <SelectField<TScopeType>
              size="lg"
              label={t("rbac.scope")}
              aria-label={t("rbac.scope")}
              value={scopeType}
              onValueChange={(value) => {
                if (!value) return;
                setScopeType(value);
                setScopeId(null);
              }}
              options={scopeOptions}
            />
            {scopeType === "project" && (
              <SelectField
                size="lg"
                label={t("project")}
                aria-label={t("project")}
                placeholder={t("rbac.select_project")}
                value={scopeId}
                onValueChange={(value) => setScopeId(value)}
                options={projectOptions}
              />
            )}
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
          disabled={!subjectId || (scopeType === "project" && !scopeId)}
          loading={isSubmitting}
          label={isSubmitting ? t("saving") : t("save")}
        />
      </DialogActions>
    </form>
  );
}
