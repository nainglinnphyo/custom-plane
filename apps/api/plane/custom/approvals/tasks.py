# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from celery import shared_task

from plane.utils.exception_logger import log_exception

from .services import expire_stale_requests


@shared_task(name="plane.custom.approvals.tasks.expire_stale_requests")
def expire_stale_requests_task():
    """Hourly: expire pending approval requests past their flow deadline."""
    try:
        return expire_stale_requests()
    except Exception as e:
        log_exception(e)
        return 0
