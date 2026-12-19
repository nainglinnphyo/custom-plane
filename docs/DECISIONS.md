# Custom Plane — Architecture Decisions

**Status**: Approved for implementation  
**Date**: 2026-11-19  
**Baseline**: v1.5.0 (commit `18caf808a3`)

---

## D1 — Where Custom Code Lives

**Decision**: New Django apps under `plane/custom/<module>/` with **additive migrations only** (no `ALTER` on core tables). Frontend code uses the 26 upstream extension seams exclusively.

**Rationale**:

- Backend has only **one seam** (`plane/utils/instance_config_variables/extended.py`) — registering a custom app requires two unavoidable core edits: one line in `INSTALLED_APPS` (`settings/common.py`) and one `path(...)` in `plane/urls.py`
- Frontend is well-covered with 26 purpose-built no-op extension points (empty arrays, pass-through components) — near-zero merge conflict
- Custom apps get their own `migrations_lockfile.txt` line → low conflict surface

**Implementation**:

```
plane/
├── custom/
│   ├── company/          # Module 1: Company & departments
│   ├── teams/            # Module 2: Teams & memberships
│   ├── rbac/             # Module 3: Custom RBAC
│   ├── milestones/       # Module 4: Milestones & timeline
│   ├── timesheets/       # Module 5: Timesheets & timer
│   ├── approvals/        # Module 6: Approval workflow
│   ├── reporting/        # Module 7: Advanced reporting
│   ├── workload/         # Module 8: Resource & workload planning
│   ├── risks/            # Module 9: Project risk management
│   ├── automation/       # Module 10: Recurring tasks & automation
│   ├── documents/        # Module 11: Document management
│   ├── notifications/    # Module 12: Notification center
│   ├── audit/            # Module 13: Audit logs
│   ├── okrs/             # Module 14: Company OKRs
│   └── ai/               # Module 15: AI assistant
```

---

## D2 — Company/Department Tier

**Decision**: **Option (a) + (b)** — `Company` as a grouping _alongside_ workspaces (for reporting rollups only); `Department` as a workspace-scoped entity. **NOT option (c)** — no true tier above Workspace.

**Rationale**:

- Plane is workspace-rooted end-to-end (slug in every route, every permission check)
- Option (c) touches the permission layer and every URL — highest architectural risk
- Option (a) + (b) uses existing Workspace as the tenant boundary; Company/Department are additive reporting/grouping layers
- Departments can be modeled as `Workspace`-scoped entities with a `department_type` field

**Implementation**:

- `Company` model: `name`, `slug`, `settings` (JSON), `created_at` — no FK to Workspace
- `CompanyWorkspace` join: `company`, `workspace`, `is_primary` — for rollup queries
- `Department` model: `workspace` (FK), `name`, `description`, `parent_department` (self-FK for hierarchy), `members` (M2M via `DepartmentMember`)

---

## D3 — RBAC Strategy

**Decision**: **Additive policy layer** evaluated _after_ the core `@allow_permission` check, able **only to further restrict** — never to grant above the user's `ROLE` (20/15/5).

**Rationale**:

- `ROLE` enum is structural (7 hard-coded locations); dynamic roles would require touching hundreds of call sites
- Two divergent permission layers exist (`plane/app/permissions/` vs `plane/utils/permissions/`) — a restrict-only wrapper keeps both intact
- Upstream merges stay clean: core permission checks unchanged

**Implementation**:

```python
# plane/custom/rbac/policies.py
class PolicyLayer:
    """Evaluated AFTER allow_permission() — only restricts, never grants."""

    @staticmethod
    def check(user, action, resource, context):
        # Returns: True (allow), False (deny), None (defer to core)
        pass

# Applied via middleware or decorator wrapper:
@allow_permission(allowed_roles=[ADMIN, MEMBER])
@policy_restrict(action="issue.delete", resource="Issue")
def delete_issue(request, issue_id): ...
```

---

## D4 — Upstream Sync Model

**Decision**: **Long-lived custom trunk** (`custom/main`) branching from release **tags**, merging `vX.Y.Z` tags only.

**Process**:

1. `git fetch upstream --tags`
2. `git merge vX.Y.Z` (release tag, never `preview`)
3. Resolve conflicts in custom-owned files only
4. Gate on: full backend suite + UAT compose deployment
5. Rehearse on RC tags (`vX.Y.Z-rcN`)

**Rationale**:

- Upstream cadence: release every 4–8 weeks, 1–3 RC tags beforehand
- `preview` is the default branch (where PRs land), `master` is stale — tags are stable sync points
- Seam strategy empirically validated: across `v1.4.3..v1.5.0` (192 commits, 4,465 files), seam files were **unchanged** while every core file custom code must edit **changed**

---

## D5 — Scope Realism

**Decision**: **Commit only to PRs 1–6**, re-plan after PR 6 ships.

**PR Order (revised based on evidence)**:

1. **PR 1**: Custom Plane foundation & documentation (current)
2. **PR 2**: **Milestones & timeline** (moved up — most reuse, no blocker)
3. **PR 3**: Company organizational structure (depends on D2)
4. **PR 4**: Custom RBAC (policy layer)
5. **PR 5**: Approval workflow (needed for timesheets)
6. **PR 6**: Timesheet & timer (depends on approval engine)

**Deferred (re-plan after PR 6)**: Modules 7–15 (Reporting, Workload, Risks, Automation, Documents, Notifications, Audit, OKRs, AI)

**Rationale**:

- Modules 5, 6, 8, 9, 14, 15 are full builds from zero
- Milestones has substantial reuse (Cycles, dependency vocabulary, Gantt seams)
- Approval engine is prerequisite for timesheet submission flow

---

## D6 — AGPL-3.0 Network-Use Obligation

**Decision**: **Acknowledged as hard gate**. Custom modules in this repo are a derivative work of Plane (AGPL-3.0). Offering the result as a network service triggers the source-offer obligation (Section 13).

**Action Required**: Legal review **before PR 1 merges**. Options:

- Comply: Offer complete corresponding source to users (including custom modules)
- Dual-license: Negotiate commercial license with Plane (makeplane.io)
- Architectural separation: Ship custom modules as a separately licensed package (complex)

**Current Stance**: Proceed with implementation under AGPL-3.0 compliance assumption. Legal sign-off required before any production deployment.

---

## D7 — Production Kubernetes Strategy

**Decision**: **Author new Helm charts** (not fork `plane-ce`). The repo's `deployments/kubernetes/community/` is a README pointing to external chart `makeplane/plane-ce` on `helm.plane.so` — no manifests to extend.

**Rationale**:

- Forking `plane-ce` adds upstream sync burden for K8s configs
- Custom charts can reference upstream images, add custom modules as sidecars/init-containers
- Simpler to maintain: custom values file overlays upstream chart

**Implementation**:

```
deployments/kubernetes/custom/
├── Chart.yaml
├── values.yaml           # Custom overrides
├── templates/
│   ├── custom-api-deployment.yaml
│   ├── custom-worker-deployment.yaml
│   ├── custom-migrations-job.yaml
│   └── custom-ingress.yaml
└── charts/
    └── plane-ce-<version>.tgz  # Upstream chart as dependency
```

---

## Summary: Approved Decisions

| Decision | Choice                                              | PR Impact        |
| -------- | --------------------------------------------------- | ---------------- |
| D1       | `plane/custom/<module>/` apps                       | All PRs          |
| D2       | Company (reporting) + Department (workspace-scoped) | PR 3             |
| D3       | Restrict-only policy layer                          | PR 4             |
| D4       | Custom trunk + tag merges                           | Ongoing          |
| D5       | PRs 1–6 only, re-plan after                         | Roadmap          |
| D6       | AGPL-3.0 compliance (legal sign-off needed)         | Pre-PR1 merge    |
| D7       | Author new Helm charts                              | PR 1 scaffolding |

---

**Next**: PR 1 — Custom Plane foundation and documentation

---

## Errata (added during PR 2, 2026-11-21)

- **D1 "26 upstream extension seams"** was overstated: files named `*extended*` are not all no-op seams (several are real sidebar/header components). Verified seams are listed in `02-REPOSITORY-ANALYSIS.md` §4.1. No seam exists for project navigation tabs.
- **D1 "one line in `INSTALLED_APPS`"** was insufficient for multiple modules; replaced by `CUSTOM_INSTALLED_APPS` (`plane/custom/apps_list.py`), approved and implemented in PR 2.
- **D3 "7 hard-coded ROLE locations"** is not reproducible (about 364 references); see `02` §3.5.
- Upstream ships placeholders for a Milestones feature (see `02` §7a); revisit D5 if upstream releases it in CE.

---

## D8 — Teams use a separate table (PR 3, 2026-11-21)

**Decision**: Teams are a new `custom_teams` table (`CustomTeam` + `TeamMember`), not the dormant upstream `db.Team` (`teams` table).

**Rationale**: `db.Team` is defined but unused by upstream views, serializers and URLs, and upstream's paid edition has a different "Teamspaces" feature; building on it would couple custom code to a table upstream may change or remove. A separate table costs nothing in upstream-sync risk. This was decided by the assistant as a default while the question was open (`03` §13 Q1) and can be revisited.

**Also decided in PR 3**: Company is a reporting grouping only (a workspace is in at most one company); directory data (company, departments, teams) is writable by workspace admins and readable by admins and members, never guests.

---

## D9 — No Company entity: a workspace is the company (PR 3, 2026-11-21)

**Decision (product owner)**: remove `Company` and `CompanyWorkspace`. If a business needs to be split into several companies, it is split into several **workspaces**; Custom Plane does not group workspaces.

**Supersedes** the Company part of D2 (Option a: "Company as a grouping alongside workspaces"). Department remains a workspace-scoped entity (D2 option b). There is no cross-workspace roll-up; reporting (module 7) is per workspace.

**Implementation**: models, API (`company/`, `company/workspaces/`), UI section, five i18n keys and the related tests were removed before PR 3 merged, and the app's unmerged `0001_initial` migration was regenerated without them (no `0002` needed). The page now simply shows the workspace's departments and teams and is called **Organization** in the UI (`/:workspaceSlug/organization`, namespace `organization`); the backend app label `custom_company` is unchanged.

---

## D10 — RBAC implementation details (PR 4, 2026-12-19)

**Decision (product owner):** restrict-only RBAC (D3) is sufficient — confirmed while planning PR 4 (R2 resolved).

**Implementation choices made in PR 4** (details in `06-RBAC-PERMISSION-DESIGN.md`):

- **No Redis cache in this phase.** The original design proposed a per-user denied-set cache with a Celery invalidation task. PR 4 deliberately defers it: every hooked custom permission runs a single indexed `PolicyRule.exists()` fast-path query and only loads subjects/assignments when a matching rule exists. The public API and the deny-only semantics are unchanged, so a cache can be added later without migration or client changes.
- **Wiring uses explicit custom permission classes, not a decorator on core views.** `WorkspaceDirectoryPermission` and `MilestonePermission` call `policy_permits()` after the core role check; department/team/milestone views declare `policy_resource`. Core views are not touched.
- **Closed action enum** `custom.<resource>.<verb>` in `plane/custom/rbac/actions.py`. The initial version of 06 used examples such as `custom.milestone.edit`; the implemented enum maps reads to `view` and writes to `manage` (or `submit`/`act` for future modules). Actions for timesheets, approvals and reports are reserved until those modules are built.
- **`PolicyAssignment.subject_id` is `CharField(64)`**, not UUID, to store workspace role values (`20`/`15`/`5`) alongside user/department/team UUIDs. `effect` is DB-constrained to `"deny"`.
- **Conditions are stored/evaluated** (scalar equality or list IN against the request context) but the wired department/team/milestone endpoints do not yet pass extra context keys; they take effect when later modules supply them.
- **Admin UI** is `/:workspaceSlug/access-control` (route + sidebar seams), admin-only, with rules/assignments dialogs; RBAC admin endpoints are not policy-hooked so an admin cannot lock themselves out of managing rules.

---

## D11 — Approval engine implementation details (PR 5, 2026-12-19)

**Implementation choices made in PR 5** (details in `07-APPROVAL-WORKFLOW.md`, `03` §16, `04` §6):

- **Sequential steps only.** Parallel approval groups are not supported; a flow routes steps one after another, max 20 steps.
- **Self-approval is blocked by default** (`ApprovalFlow.allow_self_approval=False`) and applies to admins and requesters too; a flow can opt in. Workspace admins may override any active step when they are not the requester; the override is logged as `ApprovalAction.is_override=True`. Requester self-approval still requires the flow opt-in.
- **Approver rules:** `user` (active workspace member), `project_lead` (resolved from `Project.project_lead`, requires a request project), `role` (workspace role 20/15/5, any active member with that role may act), `department_head` (optional department; otherwise the requester's first department by name at submission; any department lead may act). Group steps require at least one eligible candidate excluding the requester unless self-approval is allowed. Step assignee targets are mutually exclusive by check constraint.
- **Submission/resubmission:** subject modules call `services.submit_request`; one pending request per subject is enforced by a partial unique constraint with a 409-style 400 message on duplicates. Resubmission after reject/cancel/expiry creates a **new** request (terminal requests are not reopened).
- **Terminal transitions and adapters:** submit calls `lock_subject` + `on_submit`; final approval calls `on_approved`; reject/cancel/expire call `unlock_subject` then `on_rejected`/`on_cancelled`/`on_expired`. Hooks run in the same transaction as the state change, so hook failure rolls the transition back. Added `on_cancelled` and `on_expired` to the adapter contract beyond the original `on_submit/on_approved/on_rejected/lock_subject`.
- **Notifications:** core `Notification` rows with `entity_name="custom_approval_request"`, `entity_identifier=request.pk`, senders `in_app:custom_approvals:requested` (step activation) and `in_app:custom_approvals:completed` (approved/rejected/cancelled/expired); actor and disallowed-self recipients are skipped. No email/notification-center integration yet.
- **Expiry:** hourly Celery beat entry `custom-approvals-expire-stale-requests` registered in `CustomApprovalsConfig.ready()`; task `plane.custom.approvals.tasks.expire_stale_requests`; no escalation reminders or delegation.
- **RBAC hook:** all approval endpoints use `ApprovalPermission` (`policy_resource="approval"`) requiring active ADMIN/MEMBER and passing through `policy_permits()` (`custom.approval.view` for reads, `custom.approval.act` for writes/actions); flow CRUD additionally requires workspace ADMIN. Flow deletion is refused while requests exist (soft-delete only).
- **UI/i18n:** page `/:workspaceSlug/approvals` (Inbox / All requests / Flows for admins), sidebar item for ADMIN/MEMBER; namespace `approvals` (77 keys) in 22 locales, non-English machine-authored.
