/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { formatConditionsJson, getActionOptions, getApiErrorMessage, parseConditionsJson } from "./helpers";

describe("parseConditionsJson", () => {
  it("treats empty input as no conditions", () => {
    expect(parseConditionsJson("")).toEqual({ ok: true, value: {} });
    expect(parseConditionsJson("   ")).toEqual({ ok: true, value: {} });
  });

  it("accepts scalar and array values", () => {
    expect(parseConditionsJson('{"environment": ["prod", "uat"], "priority": 1}')).toEqual({
      ok: true,
      value: { environment: ["prod", "uat"], priority: 1 },
    });
  });

  it("rejects invalid JSON, non-objects and nested values", () => {
    expect(parseConditionsJson("{")).toEqual({ ok: false });
    expect(parseConditionsJson("[1, 2]")).toEqual({ ok: false });
    expect(parseConditionsJson('"prod"')).toEqual({ ok: false });
    expect(parseConditionsJson('{"a": {"b": 1}}')).toEqual({ ok: false });
    expect(parseConditionsJson('{"a": [{"b": 1}]}')).toEqual({ ok: false });
    expect(parseConditionsJson('{"": "x"}')).toEqual({ ok: false });
  });
});

describe("formatConditionsJson", () => {
  it("renders empty conditions as an empty string", () => {
    expect(formatConditionsJson({})).toBe("");
    expect(formatConditionsJson(undefined)).toBe("");
  });

  it("round-trips through parseConditionsJson", () => {
    const text = formatConditionsJson({ environment: "prod", priority: ["high"] });
    expect(parseConditionsJson(text)).toEqual({ ok: true, value: { environment: "prod", priority: ["high"] } });
  });
});

describe("getActionOptions", () => {
  it("sorts by label and includes the action value", () => {
    const options = getActionOptions([
      { value: "custom.team.view", label: "View teams", resource_type: "team" },
      { value: "custom.department.view", label: "View departments", resource_type: "department" },
    ]);
    expect(options.map((o) => o.value)).toEqual(["custom.department.view", "custom.team.view"]);
    expect(options[0].label).toBe("View departments (custom.department.view)");
  });
});

describe("getApiErrorMessage", () => {
  it("extracts the error or first field message and falls back otherwise", () => {
    expect(getApiErrorMessage({ error: "Nope" }, "fallback")).toBe("Nope");
    expect(getApiErrorMessage({ name: ["Already exists"] }, "fallback")).toBe("Already exists");
    expect(getApiErrorMessage({ conditions: ["Invalid"] }, "fallback")).toBe("Invalid");
    expect(getApiErrorMessage(null, "fallback")).toBe("fallback");
  });
});
