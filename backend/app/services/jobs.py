"""Background job execution for assessments.

Assessments run on a worker thread so API requests return immediately. A process-wide
lock serialises pipeline runs: they share reports and issues, and serial execution keeps
upserts race-free on both SQLite and PostgreSQL while staying within source rate limits.
"""

from __future__ import annotations

import logging
import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime

from app.db.models import Device, utcnow
from app.db.session import session_scope

log = logging.getLogger(__name__)


class JobCapacityError(RuntimeError):
    """Raised when the process-wide active job budget is exhausted."""


@dataclass
class Job:
    id: str
    kind: str
    device_id: str | None
    status: str = "queued"  # queued | running | succeeded | failed
    created_at: datetime = field(default_factory=utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result: dict | None = None
    error: str | None = None

    def public(self) -> dict:
        d = asdict(self)
        for k in ("created_at", "started_at", "finished_at"):
            d[k] = d[k].isoformat() if d[k] else None
        return d


class JobManager:
    def __init__(self, pipeline_factory, workers: int = 2, history: int = 500, max_active: int = 40):
        self._pipeline_factory = pipeline_factory
        self._pipeline = None
        self._executor = ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="ug-job")
        self._jobs: dict[str, Job] = {}
        self._active_by_device: dict[str, str] = {}
        self._lock = threading.Lock()
        self._run_lock = threading.Lock()
        self._history = history
        self._max_active = max(1, max_active)

    @property
    def pipeline(self):
        with self._lock:
            if self._pipeline is None:
                self._pipeline = self._pipeline_factory()
            return self._pipeline

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def submit_assessment(self, device_id: str, force: bool = False) -> Job:
        with self._lock:
            active = self._active_by_device.get(device_id)
            if active and self._jobs[active].status in ("queued", "running"):
                return self._jobs[active]
            busy = sum(1 for j in self._jobs.values() if j.status in ("queued", "running"))
            if busy >= self._max_active:
                raise JobCapacityError("too many assessments in progress; try again shortly")
            job = Job(id=str(uuid.uuid4()), kind="assess", device_id=device_id)
            self._jobs[job.id] = job
            self._active_by_device[device_id] = job.id
            self._trim()
        self._executor.submit(self._run_assessment, job, force)
        return job

    def submit(self, kind: str, fn) -> Job:
        job = Job(id=str(uuid.uuid4()), kind=kind, device_id=None)
        with self._lock:
            self._jobs[job.id] = job
            self._trim()
        self._executor.submit(self._run_generic, job, fn)
        return job

    def _trim(self) -> None:
        if len(self._jobs) > self._history:
            done = [j for j in self._jobs.values() if j.status in ("succeeded", "failed")]
            for j in sorted(done, key=lambda j: j.created_at)[: len(self._jobs) - self._history]:
                self._jobs.pop(j.id, None)

    def _run_assessment(self, job: Job, force: bool) -> None:
        def work() -> dict:
            pipeline = self.pipeline
            with session_scope() as db:
                device = db.get(Device, job.device_id)
                if device is None:
                    raise LookupError("device not found")
                summary = pipeline.assess_device(db, device, force_refresh=force)
                result = {
                    "assessed": summary.assessed,
                    "notifications": summary.notifications,
                    "discovery": summary.discovery,
                    "manual_checks": summary.manual_checks,
                }
                device.last_discovery = {**result, "at": utcnow().isoformat()}
                return result

        self._run_generic(job, work)

    def _run_generic(self, job: Job, fn) -> None:
        job.status = "running"
        job.started_at = utcnow()
        try:
            with self._run_lock:
                job.result = fn()
            job.status = "succeeded"
        except Exception as exc:
            log.error("job %s (%s) failed: %s\n%s", job.id, job.kind, exc, traceback.format_exc())
            job.status = "failed"
            job.error = f"{exc.__class__.__name__}: {exc}"[:500]
        finally:
            job.finished_at = utcnow()

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
