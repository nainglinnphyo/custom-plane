# 07 — Approval Workflow (IMPLEMENTED in PR 5)

## 1. Existing capability

None. A repo-wide search finds no approval/approver concept in `apps/api/plane` (only unrelated mentions in `settings/openapi.py`). `apps/web/components/workflow` is a small stub (`index.ts`, a drag-and-drop hook) and is not an approval engine. Intake (triage) is the closest existing review concept but is specific to inbound work items.

## 2. Design

A generic engine so timesheets (first subject, PR 6) and later modules (risks, documents, OKR changes) reuse it.

```
Subject (Timesheet) ──submit──► ApprovalRequest(pending, step 1)
   step approver approve ──► next step … ──► last step approve ──► Request approved ──► subject adapter.on_approved()
   any approver reject  ──► Request rejected ──► adapter.unlock_subject() + adapter.on_rejected()  (subject returns to draft)
   requester cancel     ──► cancelled ──► adapter.unlock_subject() + adapter.on_cancelled()
   deadline passed      ──► expired   ──► adapter.unlock_subject() + adapter.on_expired()
```

### State machine

`ApprovalRequest.status`: `pending → approved | rejected | cancelled | expired`. `ApprovalStep.status`: `pending → approved | rejected | skipped`. Pending steps are marked `skipped` on cancel and expiry.

- Only the active step's approver (or a workspace Admin override, logged as `ApprovalAction.is_override = true`) may approve/reject.
- The requester may cancel only while the request is pending; other pending steps become `skipped`.
- Every transition writes an append-only `ApprovalAction` (`submit | approve | reject | cancel | expire`) inside the same transaction as the state change. `act_on_request`, `cancel_request` and expiry use `select_for_update(of=("self",))` on the request row so two approvals cannot race; a second approve on a completed request is rejected.
- Adapter hooks run inside the same transaction, so a hook failure rolls the approval transition back.
- Submit is exposed to subject modules through `services.submit_request(flow, subject, requested_by, project=…)`; API clients configure flows and act on requests. Re-submission after rejection creates a **new** request (no reopen).

### Approver resolution (configurable per `ApprovalFlow.steps_definition`)

Maximum 20 steps per flow; the definition is validated and normalised on flow create/update and re-validated at submission.

| Rule type         | Payload                                              | Resolution at submission                                                                                                                                                                    |
| ----------------- | ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `user`            | `{"type":"user","user_id":<uuid>}`                   | Must be an active workspace member                                                                                                                                                          |
| `project_lead`    | `{"type":"project_lead"}`                            | `Project.project_lead` of the request project (request must carry a `project`; lead must be an active workspace member)                                                                     |
| `role`            | `{"type":"role","role":20\|15\|5}`                   | Group step: any active workspace member with that role may act; at least one eligible candidate (excluding the requester unless self-approval is allowed) is required                       |
| `department_head` | `{"type":"department_head","department_id"?:<uuid>}` | Group step: any lead of the department may act. With no `department_id`, resolves the requester's first department by name at submission; at least one eligible department lead is required |

Self-approval is **blocked by default** (`ApprovalFlow.allow_self_approval=False`), including for admins; a flow can opt in. A flow with the same name in a workspace is rejected case-insensitively, and one pending request per subject is enforced by a partial unique constraint.

### Subject adapters

Each subject registers an adapter in `plane/custom/approvals/registry.py` (`register_adapter(subject_type, adapter)`); timesheets register `"timesheet"` in PR 6. Hooks: `lock_subject`, `on_submit`, `on_approved`, `on_rejected`, `on_cancelled`, `on_expired`, `unlock_subject`. Missing adapter → submit fails with 400. Unused adapters can be soft-deleted only when no request references the flow; otherwise deactivate it.

### Notifications

Core `Notification` rows are created with `entity_name="custom_approval_request"`, `entity_identifier=<request uuid>`, workspace/project ids, and a `data.approval_request` snapshot:

- Step activation (submit and each next step): `sender="in_app:custom_approvals:requested"` to every eligible candidate of the step, excluding the actor and the requester when self-approval is disallowed.
- Final approval / reject: `sender="in_app:custom_approvals:completed"` to the requester, skipped when the requester performed the action.
- Cancel: `"...:completed"` to the active step's candidates (excluding actor).
- Expiry: `"...:completed"` to the requester.

The notification center (module 12) and email delivery are not built yet; these rows appear through the core notification API.

### Background tasks

`plane.custom.approvals.tasks.expire_stale_requests` (task name `plane.custom.approvals.tasks.expire_stale_requests`) expires pending requests whose `expires_at` has passed, marks pending steps `skipped`, writes an `expire` action, calls adapter `unlock_subject` + `on_expired` and notifies the requester. It is scheduled hourly via `app.conf.beat_schedule["custom-approvals-expire-stale-requests"]` in `CustomApprovalsConfig.ready()` (verified on the beat schedule; `DatabaseScheduler` syncs the entry). Flow `expiry_hours` defaults to 168 (7 days), range 1–8760; `expires_at` is set at submission.

## 3. API

Implemented under `/api/custom/workspaces/<slug>/approvals/` (see 05 §3):

- `GET/POST flows/`, `GET/PATCH/DELETE flows/<uuid>/` — ADMIN only; `DELETE` refused (400) if the flow has requests. `steps_definition` validated/normalised.
- `GET inbox/` — pending requests the caller can act on now (active step candidate or admin override).
- `GET requests/` (optional `?status=` and `?subject_type=` filters), `GET requests/<uuid>/` — visible requests, 404 for other workspaces, 403 when visible-check fails.
- `POST requests/<uuid>/approve/`, `.../reject/` (body `{comment?}`, max 2000 chars), `.../cancel/`.
- Convenience aliases `/<uuid>/`, `/<uuid>/approve|reject|cancel/` matching the original 05 plan.

Request payload includes resolved steps (with user/role/department labels), ordered actions (with actor labels and `is_override`) and computed `can_act` / `can_cancel`.

## 4. Authorization

`ApprovalPermission` (`policy_resource = "approval"`): active workspace `ADMIN` or `MEMBER` only (guests and non-members denied); flow endpoints set `requires_workspace_admin = True`; every approval endpoint then passes through the restrict-only RBAC policy layer (`GET` → `custom.approval.view`, writes/actions → `custom.approval.act`; a deny rule can block even flow management for an admin).

Visibility: workspace admins see all workspace requests; members see their own requests and any request where they are a step candidate (specific approver, role member, department lead); foreign-workspace requests return 404. Self-approval check applies to candidates and admin overrides alike unless the flow allows it; a non-requester admin acting on a step they are not a candidate for is allowed and logged as an override.

Frontend: `/:workspaceSlug/approvals` via the `routes/extended.ts` seam, **Approvals** sidebar item visible to ADMIN/MEMBER (`packages/constants/src/custom-workspace-navigation.ts`), tabs Inbox / All requests / Flows (admin), request detail modal with approve/reject/cancel + comment, flow create/edit modal with ordered approver steps, i18n namespace `approvals` (77 keys, 22 locales; non-English strings are machine-authored and need native review).

## 5. Testing

Implemented in `plane/tests/unit/custom/approvals/test_engine.py` (40 test functions) and `plane/tests/contract/custom/approvals/test_approvals_api.py` (18 test functions; 67 collected cases) — every state transition and illegal transition, rule resolution and validation, self-approval and admin override, cancel/expiry, duplicate-pending, adapter rollback, double-approve rejection, notifications, beat schedule, visibility/inbox, admin-only flow matrix, validation/isolation, RBAC deny enforcement. Frontend Vitest tests cover the pure step/edit helpers (7 cases).

## 6. Resolved open questions (PR 5 defaults)

- **Sequential steps only** — parallel approval groups are not supported; a flow with several steps routes them one after another.
- **Self-approval** — blocked by default, configurable per flow; applies to admins and requesters too.
- **Resubmission** — creates a new request; rejected/cancelled/expired requests are terminal.
- **Delegation / escalation** — not implemented; expiry is enforced by the hourly beat task.
- **Visibility / notifications** — requester, approvers and admins; core notifications only, email deferred until the notification stack is verified.

## 7. Remaining open questions

Delegation, escalation timers, parallel approvals, audit retention.
