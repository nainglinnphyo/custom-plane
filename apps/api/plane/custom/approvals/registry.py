# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Subject adapter registry for the approval engine.

A subject module (timesheets in PR 6, later risks/documents/...) registers an adapter keyed by
``ApprovalFlow.subject_type``. The engine calls the adapter hooks inside the same DB transaction
as the state change, so a hook failure rolls the approval transition back.
"""

from __future__ import annotations


class ApprovalAdapter:
    """Default no-op adapter. Subject modules subclass it and override the hooks they need."""

    def lock_subject(self, request) -> None:
        """Lock the subject (and its rows) when a request is submitted."""

    def unlock_subject(self, request) -> None:
        """Unlock the subject when a request is rejected, cancelled or expired."""

    def on_submit(self, request) -> None:
        """Called after the request and its steps have been created."""

    def on_approved(self, request) -> None:
        """Called after the final step approves the request."""

    def on_rejected(self, request) -> None:
        """Called after any step rejects the request."""

    def on_cancelled(self, request) -> None:
        """Called after the requester cancels the request."""

    def on_expired(self, request) -> None:
        """Called after the expiry task marks the request expired."""


class AdapterNotRegistered(LookupError):
    """Raised when a flow's subject type has no registered adapter."""


_ADAPTERS: dict[str, ApprovalAdapter] = {}


def register_adapter(subject_type: str, adapter) -> None:
    """Register an adapter instance (or class, which is instantiated) for ``subject_type``."""
    if not isinstance(subject_type, str) or not subject_type.strip():
        raise ValueError("subject_type must be a non-empty string.")
    if isinstance(adapter, type):
        adapter = adapter()
    _ADAPTERS[subject_type.strip()] = adapter


def unregister_adapter(subject_type: str) -> None:
    _ADAPTERS.pop(subject_type, None)


def clear_adapters() -> None:
    """Remove every registered adapter (used by tests)."""
    _ADAPTERS.clear()


def has_adapter(subject_type: str) -> bool:
    return subject_type in _ADAPTERS


def get_adapter(subject_type: str) -> ApprovalAdapter:
    adapter = _ADAPTERS.get(subject_type)
    if adapter is None:
        raise AdapterNotRegistered(f"No approval adapter is registered for subject type '{subject_type}'.")
    return adapter
