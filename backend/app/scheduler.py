"""Periodic background work: re-assess devices and refresh official tracker statuses."""

from __future__ import annotations

import logging
import threading
from datetime import timedelta

from sqlalchemy import or_, select

from app.core.config import Settings
from app.db.models import Device, utcnow
from app.db.session import session_scope
from app.services.jobs import JobManager
from app.services.resolution import refresh_tracker_statuses

log = logging.getLogger(__name__)


class Scheduler:
    def __init__(self, settings: Settings, jobs: JobManager, tick_seconds: float = 60.0):
        self.settings = settings
        self.jobs = jobs
        self.tick = tick_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_resolution_refresh = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="ug-scheduler", daemon=True)
            self._thread.start()
            log.info(
                "scheduler started (collection every %d min, resolution refresh every %d min)",
                self.settings.collection_interval_minutes,
                self.settings.resolution_refresh_interval_minutes,
            )

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(self.tick):
            try:
                self.run_once()
            except Exception as exc:  # the loop must survive transient failures
                log.error("scheduler tick failed: %s", exc)

    def run_once(self) -> None:
        now = utcnow()
        cutoff = now - timedelta(minutes=self.settings.collection_interval_minutes)
        with session_scope() as db:
            due = db.scalars(
                select(Device.id).where(Device.matching_profile.is_not(None), or_(Device.last_assessed_at.is_(None), Device.last_assessed_at < cutoff))
            ).all()
        for device_id in due:
            self.jobs.submit_assessment(device_id)
        interval = timedelta(minutes=self.settings.resolution_refresh_interval_minutes)
        if self._last_resolution_refresh is None or now - self._last_resolution_refresh >= interval:
            self._last_resolution_refresh = now

            def refresh() -> dict:
                with session_scope() as db:
                    return {"changed": refresh_tracker_statuses(db, self.jobs.pipeline.http)}

            self.jobs.submit("resolution_refresh", refresh)
