# 06 — RBAC & Permission Design (IMPLEMENTED in PR 4)

## 1. Existing mechanisms (verified)

- **Roles** are integers: `ADMIN=20`, `MEMBER=15`, `GUEST=5` on `WorkspaceMember.role` and `ProjectMember.role`.
- **Authentication**: session cookie (DB-backed session model), OAuth (Google/GitHub/GitLab/Gitea), email/password, magic code; `/api/v1` API tokens.
- **Authorization** (two parallel modules):
  - `plane/app/permissions/` — DRF classes + `@allow_permission(allowed_roles, level, creator, model)`; used by **69** modules.
  - `plane/utils/permissions/` — duplicated `ROLE` / `allow_permission`; used by **3** modules.
- `allow_permission` resolves workspace slug / project id from URL kwargs, checks active membership and role; with `creator=True, model=…` also lets an object's creator through.
- No object-level ACLs, no permission tables, no custom roles. ~364 references to `ROLE` across the backend → roles are structural.

## 2. Requirement gap

The brief asks for "Custom RBAC". The only approach that keeps upstream merges clean (D3) is a **restrict-only** layer. That means:

- ✅ Can: deny actions/resources to users, departments, teams or roles; scope denies to a project.
- ❌ Cannot: give someone _more_ than their Admin/Member/Guest allows (e.g. a "Finance viewer" who can read a project they're not a member of).

**Product-owner decision (R2, PR 4):** restrict-only is sufficient for the planned modules. Grants beyond Admin/Member/Guest would require a much larger core change and are out of scope.

## 3. Design (implemented)

```
request ──► core role check (custom permission class) ──► policy_permits() / PolicyLayer.check()
                 │ 403 if core denies                        │ deny rule matches? → 403
                 ▼                                           ▼ else → proceed
```

- `PolicyLayer.check(user, action, resource, context) -> bool | None` — returns `False` (deny) or `None` (defer to the core decision). It **never returns `True`** and never grants access the core role check denied.
- Rules (`PolicyRule`) are deny-only (`effect` is constrained to `"deny"` by a DB check constraint), may be inactive, and are evaluated ordered by `priority` ascending (then `created_at`). Any matching active deny wins; the `matching_rules()` helper returns all matches for the admin dry-run endpoint.
- **Subjects**: `user`, `department`, `team`, or `role` (workspace role value `20`/`15`/`5`). A subject matches when the target user has a direct assignment, is in the assigned department/team, or has the assigned workspace role. `PolicyAssignment.subject_id` is a string so it can store both UUIDs and role values.
- **Scope**: `workspace` (applies everywhere in the workspace, `scope_id` must be null) or `project` (`scope_id` must be an existing project of the same workspace). A project-scoped assignment only matches when the evaluation context carries that `project_id`; a workspace-scoped assignment also matches project requests.
- **Conditions**: optional JSON object compared against the evaluation context. Each key must be present; a scalar matches by string equality; a list uses IN semantics. Empty object matches everything. Keys are currently not populated by the wired department/team/milestone endpoints, so conditional rules take effect once later modules pass context keys (e.g. timesheets/approvals).
- **Action vocabulary** is a closed enum in `plane/custom/rbac/actions.py`: `custom.<resource>.<verb>` for resources `department`, `team`, `milestone`, `timesheet`, `approval`, `report`. Read/write mapping for the existing endpoints lives in `RESOURCE_ACTIONS` (`action_for(resource, write)`). Actions for modules not built yet (timesheet/report) are reserved in the vocabulary but have no endpoint hook until those PRs land; `approval` was hooked in PR 5 (`custom.approval.view` for reads, `custom.approval.act` for writes/actions and flow management, via `ApprovalPermission` in `plane/custom/approvals/permissions.py`).
- **Wiring**: custom permission classes call `policy_permits(request, resource, workspace_id, project_id)` **after** the core role check passes. The view declares `policy_resource` (`WorkspaceDirectoryPermission` for departments/teams, `MilestonePermission` for milestones). Every request maps `GET/HEAD/OPTIONS` to the `view` action and writes to `manage`/`submit`/`act` per `RESOURCE_ACTIONS`.
- **Caching: deliberately deferred.** Each hooked check runs a fast indexed `PolicyRule.objects.filter(...).exists()` query and returns immediately when the workspace has no matching rule; only when rules exist does it load the user's subjects and matching assignments. Caching (e.g. per-user deny-set in Redis with invalidation) can be added later without changing the API or the policy semantics.
- **Admin API**: `/api/custom/workspaces/<slug>/rbac/` (rules CRUD, assignments CRUD, `check/` dry-run, `meta/` vocabulary). ADMIN-only via `WorkspaceAdminPermission`; assigning rules can never lock admins out of managing rules because the RBAC admin endpoints are not themselves hooked by the policy layer.
- **Admin UI**: `/:workspaceSlug/access-control` via the `routes/extended.ts` seam, admin-only sidebar item, rule/assignment dialogs, i18n namespace `rbac`.

## 4. Module-level rules (apply to all custom endpoints)

1. Authenticate; resolve workspace by slug; require **active** `WorkspaceMember`.
2. Project-scoped: require active `ProjectMember` (guests read-only) — via the custom permission class.
3. Ownership: users edit only their own timers/entries/timesheets unless Admin.
4. Policy layer may further deny.
5. All denials logged to the audit module once it exists (until then, standard logger).

## 5. Security considerations

- Authorization in services as well as views so Celery tasks and the AI module cannot bypass checks.
- The AI assistant (module 15) must run with the **requesting user's** permissions, never a service account.
- Cross-tenant isolation: rule/assignment lookups are always filtered by the URL workspace slug; malformed or foreign subject/scope ids are rejected with generic 400 errors so admins cannot probe other workspaces. Objects of another workspace return 404 on detail routes.
- The health endpoint is unauthenticated; keep it free of version/config data.
- `GET /api/custom/*` must not leak cross-workspace existence (return 404).
- Admins cannot create assignments referencing inactive workspace members, deleted/foreign departments or teams, or foreign projects.

## 6. Tests (implemented in PR 4)

- Unit (`plane/tests/unit/custom/rbac/`): policy evaluation matrix — user/department/team/role subjects, workspace/project scope, conditions (scalar, list, missing key), inactive/other-action rules, priority ordering, unassigned rules; service validation for subjects/scopes/actions, duplicate assignments, cascade delete, and label resolution.
- Contract (`plane/tests/contract/custom/rbac/`): admin-only access matrix (anonymous, non-member, guest, member, inactive admin), rules CRUD + validation + name uniqueness, assignments CRUD + isolation, meta/check dry-run, and enforcement on department/team/milestone endpoints (deny blocks the call; a deny rule cannot grant a guest access; a policy denial on an admin does not lock them out of RBAC administration).
- Regression: `PolicyLayer.check` only ever returns `False` or `None` (asserted in unit tests); guest requests to custom endpoints remain 403 even with a deny rule assigned to the guest role.
