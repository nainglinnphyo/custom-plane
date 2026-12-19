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
import type { TDepartment, TTeam } from "@/components/organization/types";
// hooks
import { useMember } from "@/hooks/store/use-member";
import { useUserPermissions } from "@/hooks/store/user";
// services
import { OrganizationService } from "@/services/organization.service";
import { ProjectService } from "@/services/project/project.service";
import { RbacService } from "@/services/rbac.service";
// local imports
import { AssignmentModal } from "./assignment-modal";
import { getApiErrorMessage } from "./helpers";
import { RuleModal } from "./rule-modal";
import type { TPolicyAssignment, TPolicyRule, TRbacMeta } from "./types";

const rbacService = new RbacService();
const organizationService = new OrganizationService();
const projectService = new ProjectService();

type Props = { workspaceSlug: string };

export const RbacRoot = observer(function RbacRoot(props: Props) {
  const { workspaceSlug } = props;
  const { t } = useTranslation();
  const { allowPermissions } = useUserPermissions();
  const {
    workspace: { workspaceMemberIds, fetchWorkspaceMembers },
    getUserDetails,
  } = useMember();
  const [editingRule, setEditingRule] = useState<{ open: boolean; rule: TPolicyRule | null }>({
    open: false,
    rule: null,
  });
  const [deletingRule, setDeletingRule] = useState<TPolicyRule | null>(null);
  const [assigningTo, setAssigningTo] = useState<TPolicyRule | null>(null);
  const [isDeletingRule, setIsDeletingRule] = useState(false);

  const canAdmin = allowPermissions([EUserWorkspaceRoles.ADMIN], EUserPermissionsLevel.WORKSPACE, workspaceSlug);

  const meta = useSWR(canAdmin ? ["custom-rbac-meta", workspaceSlug] : null, () => rbacService.getMeta(workspaceSlug));
  const rules = useSWR(canAdmin ? ["custom-rbac-rules", workspaceSlug] : null, () =>
    rbacService.getRules(workspaceSlug)
  );
  const assignments = useSWR(canAdmin ? ["custom-rbac-assignments", workspaceSlug] : null, () =>
    rbacService.getAssignments(workspaceSlug)
  );
  const departments = useSWR(canAdmin && !!assigningTo ? ["custom-departments", workspaceSlug] : null, () =>
    organizationService.getDepartments(workspaceSlug)
  );
  const teams = useSWR(canAdmin && !!assigningTo ? ["custom-teams", workspaceSlug] : null, () =>
    organizationService.getTeams(workspaceSlug)
  );
  const projects = useSWR(canAdmin && !!assigningTo ? ["custom-rbac-projects", workspaceSlug] : null, () =>
    projectService.getProjectsLite(workspaceSlug)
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

  if (!canAdmin) {
    return <div className="py-10 text-center text-13 text-secondary">{t("something_went_wrong")}</div>;
  }
  if (meta.isLoading || rules.isLoading || assignments.isLoading) {
    return <div className="py-10 text-center text-13 text-secondary">{t("loading")}</div>;
  }
  if (meta.error || rules.error || assignments.error || !meta.data || !rules.data || !assignments.data) {
    return <div className="py-10 text-center text-13 text-secondary">{t("something_went_wrong")}</div>;
  }

  const metaData: TRbacMeta = meta.data;
  const ruleList = rules.data;
  const assignmentsByRule = new Map<string, TPolicyAssignment[]>();
  for (const assignment of assignments.data) {
    const list = assignmentsByRule.get(assignment.rule) ?? [];
    list.push(assignment);
    assignmentsByRule.set(assignment.rule, list);
  }
  const actionLabel = (value: string) => metaData.actions.find((a) => a.value === value)?.label ?? value;

  const refreshAll = () => {
    void rules.mutate();
    void assignments.mutate();
  };

  const deleteAssignment = async (assignment: TPolicyAssignment) => {
    try {
      await rbacService.deleteAssignment(workspaceSlug, assignment.id);
      await assignments.mutate();
      setToast({ type: "success", title: t("success"), message: t("rbac.toast_deleted") });
    } catch (error) {
      setToast({ type: "error", title: t("error"), message: getApiErrorMessage(error, t("something_went_wrong")) });
    }
  };

  const handleDeleteRule = async () => {
    if (!deletingRule) return;
    setIsDeletingRule(true);
    try {
      await rbacService.deleteRule(workspaceSlug, deletingRule.id);
      setToast({ type: "success", title: t("success"), message: t("rbac.toast_deleted") });
      refreshAll();
      setDeletingRule(null);
    } catch (error) {
      setToast({ type: "error", title: t("error"), message: getApiErrorMessage(error, t("something_went_wrong")) });
    } finally {
      setIsDeletingRule(false);
    }
  };

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="max-w-2xl text-13 text-secondary">{t("rbac.page_description")}</p>
        {ruleList.length > 0 && (
          <Button
            variant="primary"
            size="md"
            stretch="auto"
            label={t("rbac.add_rule")}
            icon={<AddOutline className="size-4" />}
            onClick={() => setEditingRule({ open: true, rule: null })}
          />
        )}
      </div>

      {ruleList.length === 0 ? (
        <div className="flex w-full items-center justify-center py-12">
          <DetailedEmptyState
            title={t("rbac.empty_title")}
            description={t("rbac.empty_description")}
            primaryButton={{
              text: t("rbac.add_rule"),
              prependIcon: <AddOutline className="size-4" />,
              onClick: () => setEditingRule({ open: true, rule: null }),
            }}
          />
        </div>
      ) : (
        <ul className="flex flex-col gap-3">
          {ruleList.map((rule) => {
            const ruleAssignments = assignmentsByRule.get(rule.id) ?? [];
            const conditionKeys = Object.keys(rule.conditions ?? {});
            return (
              <li key={rule.id} className="rounded-lg border border-subtle bg-layer-1 p-4" data-testid="rbac-rule-row">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="truncate text-14 font-medium text-primary">{rule.name}</span>
                      <span className="rounded bg-layer-2 px-1.5 py-0.5 text-11 text-secondary">
                        {rule.is_active ? t("rbac.active") : t("rbac.inactive")}
                      </span>
                      <span className="text-11 text-tertiary">
                        {t("priority")}: {rule.priority}
                      </span>
                    </div>
                    <p className="mt-1 text-12 text-secondary">
                      {t("rbac.deny")} · {actionLabel(rule.action)} ({rule.action})
                    </p>
                    {conditionKeys.length > 0 && (
                      <p className="mt-1 text-12 break-all text-tertiary">
                        {t("rbac.conditions")}: {JSON.stringify(rule.conditions)}
                      </p>
                    )}
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    <IconButton
                      variant="ghost"
                      size="sm"
                      icon={<Icon icon={EditOutline} />}
                      aria-label={t("edit")}
                      onClick={() => setEditingRule({ open: true, rule })}
                    />
                    <IconButton
                      variant="ghost"
                      size="sm"
                      icon={<Icon icon={DeleteOutline} />}
                      aria-label={t("delete")}
                      onClick={() => setDeletingRule(rule)}
                    />
                  </div>
                </div>

                <div className="mt-3 border-t border-subtle pt-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-12 font-medium text-secondary">{t("rbac.assignments")}</span>
                    <Button
                      variant="secondary"
                      size="sm"
                      stretch="auto"
                      label={t("rbac.add_assignment")}
                      icon={<AddOutline className="size-3.5" />}
                      onClick={() => setAssigningTo(rule)}
                    />
                  </div>
                  {ruleAssignments.length === 0 ? (
                    <p className="mt-2 text-12 text-tertiary">{t("rbac.no_assignments")}</p>
                  ) : (
                    <ul className="mt-2 flex flex-col divide-y divide-subtle">
                      {ruleAssignments.map((assignment) => (
                        <li key={assignment.id} className="flex items-center justify-between gap-2 py-1.5">
                          <span className="truncate text-12 text-primary">
                            <span className="text-tertiary">{assignment.subject_type}:</span> {assignment.subject_label}
                            <span className="ml-2 text-tertiary">
                              (
                              {assignment.scope_type === "project"
                                ? `${t("rbac.scope_project")} ${assignment.scope_id ?? ""}`
                                : t("rbac.scope_workspace")}
                              )
                            </span>
                          </span>
                          <IconButton
                            variant="ghost"
                            size="sm"
                            icon={<Icon icon={DeleteOutline} />}
                            aria-label={t("remove")}
                            onClick={() => void deleteAssignment(assignment)}
                          />
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}

      <RuleModal
        isOpen={editingRule.open}
        workspaceSlug={workspaceSlug}
        meta={metaData}
        rule={editingRule.rule}
        onClose={() => setEditingRule({ open: false, rule: null })}
        onSaved={refreshAll}
      />
      {assigningTo && (
        <AssignmentModal
          isOpen
          workspaceSlug={workspaceSlug}
          rule={assigningTo}
          meta={metaData}
          departments={(departments.data as TDepartment[] | undefined) ?? []}
          teams={(teams.data as TTeam[] | undefined) ?? []}
          projects={projects.data ?? []}
          members={memberOptions}
          onClose={() => setAssigningTo(null)}
          onSaved={() => void assignments.mutate()}
        />
      )}
      <ConfirmDialog
        isOpen={!!deletingRule}
        handleClose={() => setDeletingRule(null)}
        handleSubmit={handleDeleteRule}
        isSubmitting={isDeletingRule}
        title={t("rbac.delete_rule_title")}
        content={t("rbac.delete_rule_description")}
      />
    </div>
  );
});
