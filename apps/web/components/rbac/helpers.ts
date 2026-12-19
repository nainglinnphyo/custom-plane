/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TRbacActionMeta } from "./types";

export type TParsedConditions = { ok: true; value: Record<string, unknown> } | { ok: false };

/**
 * Parse the conditions textarea. Empty input means "no conditions" -> `{}`.
 * Mirrors the backend: the value must be a JSON object whose values are scalars or lists of scalars.
 */
export const parseConditionsJson = (text: string): TParsedConditions => {
  const trimmed = text.trim();
  if (!trimmed) return { ok: true, value: {} };
  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    return { ok: false };
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return { ok: false };
  for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
    if (!key) return { ok: false };
    if (value !== null && typeof value === "object" && !Array.isArray(value)) return { ok: false };
    if (Array.isArray(value) && value.some((item) => item !== null && typeof item === "object")) {
      return { ok: false };
    }
  }
  return { ok: true, value: parsed as Record<string, unknown> };
};

/** Format stored conditions for the textarea; empty conditions render as an empty string. */
export const formatConditionsJson = (conditions: Record<string, unknown> | null | undefined): string => {
  if (!conditions || Object.keys(conditions).length === 0) return "";
  return JSON.stringify(conditions, null, 2);
};

/** Action dropdown options from the API metadata, ordered by label for stable rendering. */
export const getActionOptions = (actions: TRbacActionMeta[]): { value: string; label: string }[] => {
  // oxlint-disable-next-line unicorn/no-array-sort -- toSorted is not in this app's TS lib target
  const sorted = [...actions].sort((a, b) => a.label.localeCompare(b.label));
  return sorted.map((action) => ({ value: action.value, label: `${action.label} (${action.value})` }));
};

/** The API reports problems as `{field: [messages]}`, `{error: message}` or nested DRF errors. */
export const getApiErrorMessage = (error: unknown, fallback: string): string => {
  if (!error || typeof error !== "object") return fallback;
  const record = error as Record<string, unknown>;
  if (typeof record.error === "string") return record.error;
  const first = Object.values(record)[0];
  if (typeof first === "string") return first;
  if (Array.isArray(first) && typeof first[0] === "string") return first[0];
  return fallback;
};
