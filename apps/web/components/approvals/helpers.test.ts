/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import {
  buildStepPayload,
  buildStepsPayload,
  getApiErrorMessage,
  getDefaultStepDraft,
  getStepAssigneeLabel,
  moveStep,
  ruleToStepDraft,
} from "./helpers";
import type { TApprovalStep } from "./types";

const step = (overrides: Partial<TApprovalStep> = {}): TApprovalStep => ({
  id: "step-1",
  order: 1,
  status: "pending",
  approver: null,
  approver_label: null,
  approver_role: null,
  approver_role_label: null,
  approver_department: null,
  approver_department_name: null,
  acted_at: null,
  acted_by: null,
  acted_by_label: null,
  ...overrides,
});

describe("approval step helpers", () => {
  it("defaults a new step to project lead", () => {
    expect(getDefaultStepDraft()).toEqual({
      type: "project_lead",
      userId: null,
      role: null,
      departmentId: null,
    });
  });

  it("round-trips stored rules into drafts", () => {
    expect(ruleToStepDraft({ type: "user", user_id: "u1" })).toEqual({
      type: "user",
      userId: "u1",
      role: null,
      departmentId: null,
    });
    expect(ruleToStepDraft({ type: "role", role: 20 })).toEqual({
      type: "role",
      userId: null,
      role: "20",
      departmentId: null,
    });
    expect(ruleToStepDraft({ type: "department_head", department_id: "d1" })).toEqual({
      type: "department_head",
      userId: null,
      role: null,
      departmentId: "d1",
    });
  });

  it("builds each rule payload and rejects incomplete steps", () => {
    expect(buildStepPayload({ type: "user", userId: "u1", role: null, departmentId: null })).toEqual({
      type: "user",
      user_id: "u1",
    });
    expect(buildStepPayload({ type: "user", userId: null, role: null, departmentId: null })).toBeNull();
    expect(buildStepPayload({ type: "role", userId: null, role: "15", departmentId: null })).toEqual({
      type: "role",
      role: 15,
    });
    expect(buildStepPayload({ type: "role", userId: null, role: "abc", departmentId: null })).toBeNull();
    expect(buildStepPayload({ type: "project_lead", userId: null, role: null, departmentId: null })).toEqual({
      type: "project_lead",
    });
    expect(buildStepPayload({ type: "department_head", userId: null, role: null, departmentId: null })).toEqual({
      type: "department_head",
    });
    expect(buildStepPayload({ type: "department_head", userId: null, role: null, departmentId: "d1" })).toEqual({
      type: "department_head",
      department_id: "d1",
    });
  });

  it("builds the whole list only when every step is complete", () => {
    expect(buildStepsPayload([])).toBeNull();
    expect(
      buildStepsPayload([
        { type: "project_lead", userId: null, role: null, departmentId: null },
        { type: "role", userId: null, role: "20", departmentId: null },
      ])
    ).toEqual([{ type: "project_lead" }, { type: "role", role: 20 }]);
    expect(
      buildStepsPayload([
        { type: "project_lead", userId: null, role: null, departmentId: null },
        { type: "user", userId: null, role: null, departmentId: null },
      ])
    ).toBeNull();
  });

  it("reorders steps without mutating the input", () => {
    const steps = [
      { type: "project_lead" as const, userId: null, role: null, departmentId: null },
      { type: "role" as const, userId: null, role: "20", departmentId: null },
    ];
    expect(moveStep(steps, 0, 1).map((item) => item.type)).toEqual(["role", "project_lead"]);
    expect(moveStep(steps, 1, 1)).toBe(steps);
    expect(moveStep(steps, 0, -1)).toBe(steps);
    expect(steps[0].type).toBe("project_lead");
  });

  it("prefers the resolved assignee label", () => {
    expect(getStepAssigneeLabel(step({ approver_label: "Ada" }), "n/a")).toBe("Ada");
    expect(getStepAssigneeLabel(step({ approver_role_label: "Admin" }), "n/a")).toBe("Admin");
    expect(getStepAssigneeLabel(step({ approver_department_name: "Engineering" }), "n/a")).toBe("Engineering");
    expect(getStepAssigneeLabel(step(), "n/a")).toBe("n/a");
  });

  it("extracts API error messages from field, error and nested shapes", () => {
    expect(getApiErrorMessage({ error: "Nope" }, "fallback")).toBe("Nope");
    expect(getApiErrorMessage({ name: ["Already exists"] }, "fallback")).toBe("Already exists");
    expect(getApiErrorMessage({ detail: "Bad" }, "fallback")).toBe("Bad");
    expect(getApiErrorMessage(null, "fallback")).toBe("fallback");
    expect(getApiErrorMessage({}, "fallback")).toBe("fallback");
  });
});
