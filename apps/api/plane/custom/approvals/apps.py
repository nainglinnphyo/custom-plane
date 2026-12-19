# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.apps import AppConfig


class CustomApprovalsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "plane.custom.approvals"
    label = "custom_approvals"
    verbose_name = "Custom Plane Approvals"

    def ready(self):
        # Expire pending approval requests whose flow deadline has passed.
        # Beat uses DatabaseScheduler, which syncs app.conf.beat_schedule into the DB at start-up.
        from celery.schedules import crontab

        from plane.celery import app

        app.conf.beat_schedule["custom-approvals-expire-stale-requests"] = {
            "task": "plane.custom.approvals.tasks.expire_stale_requests",
            "schedule": crontab(minute=0),  # hourly
        }
