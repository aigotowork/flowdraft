"""In-process asynchronous JobExecutor and per-job JobEventBus for SSE progress streaming."""

from __future__ import annotations

import queue
import threading
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterator

from .domain import Job, JobStatus, TaskStatus
from .repository import SqliteWorkspaceRepository

_STALE_TASK_ERROR = "服务重启时任务中断，状态未知；可通过 job.poll 尝试恢复或使用 include_unknown=true 重试"


@dataclass(frozen=True)
class JobEvent:
    """Typed lifecycle event emitted during asynchronous job execution."""

    type: str
    job_id: str
    data: dict[str, Any] = field(default_factory=dict)
    seq: int = 0
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_payload(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "job_id": self.job_id,
            "seq": self.seq,
            "timestamp": self.timestamp,
            **self.data,
        }


class JobEventBus:
    """Thread-safe in-process pub/sub event bus keyed by job_id with bounded replay history."""

    def __init__(self, *, max_history_per_job: int = 200, max_tracked_jobs: int = 256) -> None:
        self._lock = threading.RLock()
        self._max_history = max_history_per_job
        self._max_tracked_jobs = max_tracked_jobs
        self._history: dict[str, deque[JobEvent]] = {}
        self._job_order: deque[str] = deque()
        self._subscribers: dict[str, list[queue.Queue[JobEvent | None]]] = {}
        self._closed: set[str] = set()
        self._seq: dict[str, int] = {}

    def publish(
        self,
        job_id: str,
        event_type: str,
        data: dict[str, Any] | None = None,
        *,
        close: bool = False,
    ) -> JobEvent:
        with self._lock:
            seq = self._seq.get(job_id, 0) + 1
            self._seq[job_id] = seq
            event = JobEvent(type=event_type, job_id=job_id, data=dict(data or {}), seq=seq)
            if job_id not in self._history:
                self._history[job_id] = deque(maxlen=self._max_history)
                self._job_order.append(job_id)
                self._evict_oldest_closed_locked()
            self._history[job_id].append(event)
            subs = list(self._subscribers.get(job_id, ()))
            for q in subs:
                q.put(event)
            if close:
                self._closed.add(job_id)
                for q in subs:
                    q.put(None)
                self._subscribers.pop(job_id, None)
            return event

    def is_closed(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._closed

    def history(self, job_id: str) -> list[JobEvent]:
        with self._lock:
            return list(self._history.get(job_id, ()))

    def subscribe(
        self,
        job_id: str,
        *,
        replay: bool = True,
        heartbeat_interval: float | None = 15.0,
    ) -> Iterator[JobEvent]:
        q: queue.Queue[JobEvent | None] = queue.Queue()
        with self._lock:
            past = list(self._history.get(job_id, ())) if replay else []
            already_closed = job_id in self._closed
            if not already_closed:
                self._subscribers.setdefault(job_id, []).append(q)

        for ev in past:
            yield ev
        if already_closed:
            return

        try:
            while True:
                try:
                    item = q.get(timeout=heartbeat_interval)
                except queue.Empty:
                    yield JobEvent(type="heartbeat", job_id=job_id, data={})
                    continue
                if item is None:
                    break
                yield item
        finally:
            with self._lock:
                subs = self._subscribers.get(job_id)
                if subs and q in subs:
                    subs.remove(q)
                    if not subs:
                        self._subscribers.pop(job_id, None)

    def _evict_oldest_closed_locked(self) -> None:
        while len(self._history) > self._max_tracked_jobs and self._job_order:
            oldest = self._job_order[0]
            if oldest in self._subscribers:
                break
            self._job_order.popleft()
            self._history.pop(oldest, None)
            self._closed.discard(oldest)
            self._seq.pop(oldest, None)


class JobExecutor:
    """In-process ThreadPoolExecutor with cooperative cancellation, event streaming and stale-job recovery."""

    def __init__(self, *, max_workers: int = 4) -> None:
        self.bus = JobEventBus()
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="flowdraft-job")
        self._lock = threading.RLock()
        self._cancel_events: dict[str, threading.Event] = {}
        self._futures: dict[str, Future[dict[str, Any]]] = {}
        self._shutdown = False

    def is_cancelled(self, job_id: str) -> bool:
        with self._lock:
            ev = self._cancel_events.get(job_id)
            return bool(ev and ev.is_set())

    def is_running(self, job_id: str) -> bool:
        with self._lock:
            fut = self._futures.get(job_id)
            return bool(fut is not None and not fut.done())

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            ev = self._cancel_events.setdefault(job_id, threading.Event())
            ev.set()
            fut = self._futures.get(job_id)
            return bool(fut is not None and not fut.done())

    def submit(
        self,
        job_id: str,
        worker: Callable[[threading.Event], dict[str, Any]],
    ) -> Future[dict[str, Any]]:
        with self._lock:
            if self._shutdown:
                raise RuntimeError("JobExecutor 已关闭，无法提交新任务")
            cancel_event = self._cancel_events.setdefault(job_id, threading.Event())
            fut = self._pool.submit(worker, cancel_event)
            self._futures[job_id] = fut

        def _cleanup(_f: Future[dict[str, Any]]) -> None:
            with self._lock:
                if self._futures.get(job_id) is _f:
                    self._futures.pop(job_id, None)

        fut.add_done_callback(_cleanup)
        return fut

    def wait(self, job_id: str, timeout: float | None = None) -> dict[str, Any] | None:
        with self._lock:
            fut = self._futures.get(job_id)
        if fut is None:
            return None
        return fut.result(timeout=timeout)

    def recover_stale_jobs(self, repo: SqliteWorkspaceRepository | None = None) -> list[Job]:
        """Mark leftover SUBMITTING/PENDING tasks from a previous process as UNKNOWN on startup."""
        owns_repo = repo is None
        db = repo or SqliteWorkspaceRepository()
        recovered: list[Job] = []
        try:
            active_jobs = db.list_active_jobs()
            for job in active_jobs:
                if self.is_running(job.id):
                    continue
                changed = False
                with db.transaction():
                    for task in job.tasks:
                        if task.status in {TaskStatus.SUBMITTING, TaskStatus.PENDING}:
                            db.update_job_task(
                                task.id,
                                status=TaskStatus.UNKNOWN,
                                error=task.error or _STALE_TASK_ERROR,
                            )
                            changed = True
                    if changed or job.status == JobStatus.PENDING:
                        refreshed = db.get_job(job.id)
                        statuses = {t.status for t in refreshed.tasks}
                        if TaskStatus.UNKNOWN in statuses:
                            next_status = JobStatus.UNKNOWN
                        elif statuses == {TaskStatus.COMPLETED}:
                            next_status = JobStatus.COMPLETED
                        elif TaskStatus.CANCELLED in statuses:
                            next_status = JobStatus.CANCELLED
                        elif TaskStatus.COMPLETED in statuses:
                            next_status = JobStatus.PARTIAL
                        else:
                            next_status = JobStatus.FAILED
                        updated = db.update_job_status(job.id, next_status)
                        recovered.append(updated)
                        self.bus.publish(
                            job.id,
                            f"job.{updated.status.value}",
                            {"job": updated, "recovered": True},
                            close=True,
                        )
            return recovered
        finally:
            if owns_repo:
                db.close()

    def shutdown(self, *, wait: bool = True) -> None:
        with self._lock:
            self._shutdown = True
            for ev in self._cancel_events.values():
                ev.set()
        self._pool.shutdown(wait=wait, cancel_futures=not wait)


_DEFAULT_EXECUTOR_LOCK = threading.Lock()
_DEFAULT_EXECUTOR: JobExecutor | None = None


def get_default_job_executor() -> JobExecutor:
    global _DEFAULT_EXECUTOR
    with _DEFAULT_EXECUTOR_LOCK:
        if _DEFAULT_EXECUTOR is None or _DEFAULT_EXECUTOR._shutdown:
            _DEFAULT_EXECUTOR = JobExecutor()
        return _DEFAULT_EXECUTOR


def set_default_job_executor(executor: JobExecutor | None) -> None:
    global _DEFAULT_EXECUTOR
    with _DEFAULT_EXECUTOR_LOCK:
        _DEFAULT_EXECUTOR = executor
