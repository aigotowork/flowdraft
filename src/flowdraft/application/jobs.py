"""StudioService mixin: Jobs responsibilities."""

from __future__ import annotations

import threading
from typing import Callable

from flowdraft.contracts import JobRetryRequest
from flowdraft.job_runner import JobExecutor, get_default_job_executor
from flowdraft.paths import atomic_write_bytes
from flowdraft.repository import SqliteWorkspaceRepository

from ._common import *  # noqa: F401,F403


class JobsMixin:
    def _job_executor(self) -> JobExecutor:
        executor = getattr(self, "job_executor", None)
        return executor if executor is not None else get_default_job_executor()

    def _submit_async_intelligence_job(
        self,
        *,
        project_id: str,
        operation: str,
        label: str,
        request_payload: dict[str, Any],
        runner: Callable[[Any], dict[str, Any]],
    ) -> dict[str, Any]:
        """Run an LLM/VLM planning or analysis operation asynchronously on the shared Job + SSE bus."""
        job = self.repo.create_job(
            project_id,
            operation,
            "intelligence",
            request_payload,
            [{"label": label, "kind": "intelligence", "prompt": label}],
        )
        executor = self._job_executor()
        executor.bus.publish(job.id, "job.created", {"job": job})
        use_isolated_repo = isinstance(self.repo, SqliteWorkspaceRepository)
        db_path = self.repo.db_path if use_isolated_repo else None
        task_id = job.tasks[0].id

        def _worker(cancel_event: threading.Event) -> dict[str, Any]:
            worker_repo = SqliteWorkspaceRepository(db_path) if use_isolated_repo else self.repo
            try:
                if use_isolated_repo:
                    worker_service = type(self)(
                        worker_repo,
                        self.providers,
                        vision=self.vision,
                        intelligence=self.intelligence,
                    )
                    worker_service.job_executor = executor
                else:
                    worker_service = self
                if cancel_event.is_set():
                    worker_repo.update_job_task(task_id, status=TaskStatus.CANCELLED, error="任务已取消")
                    updated = worker_repo.update_job_status(job.id, JobStatus.CANCELLED)
                    executor.bus.publish(job.id, "job.cancelled", {"job": updated}, close=True)
                    return {"job": updated}
                worker_repo.update_job_task(task_id, status=TaskStatus.SUBMITTING)
                executor.bus.publish(job.id, "task.submitting", {"task_id": task_id, "task_index": 0, "label": label})
                result = runner(worker_service)
                worker_repo.update_job_task(task_id, status=TaskStatus.COMPLETED)
                updated = worker_repo.update_job_status(job.id, JobStatus.COMPLETED)
                executor.bus.publish(job.id, "task.completed", {"task_id": task_id, "task_index": 0, "label": label})
                executor.bus.publish(job.id, "job.finished", {"job": updated}, close=True)
                return {"job": updated, "result": result}
            except Exception as exc:
                worker_repo.update_job_task(task_id, status=TaskStatus.FAILED, error=str(exc))
                updated = worker_repo.update_job_status(job.id, JobStatus.FAILED)
                executor.bus.publish(job.id, "job.failed", {"job": updated, "error": str(exc)}, close=True)
                return {"job": updated, "error": str(exc)}
            finally:
                if use_isolated_repo:
                    worker_repo.close()

        executor.submit(job.id, _worker)
        return {
            "job": job,
            "stream_url": f"/api/jobs/{job.id}/stream",
        }

    def import_artboard(self, req: ArtboardImportRequest) -> Artboard:
        self.repo.get_project(req.project)
        parsed = urlsplit(req.source)
        dest_dir = self.paths.upload_dir()
        dest = dest_dir / f"imp_{uuid4().hex[:10]}.png"
        source_url: str | None = None
        if parsed.scheme in {"http", "https"}:
            source_url = req.source
            resp = httpx.get(req.source, timeout=60, follow_redirects=True)
            resp.raise_for_status()
            atomic_write_bytes(dest, resp.content)
        else:
            src_path = Path(req.source).expanduser().resolve()
            if not src_path.is_file():
                raise ValueError(f"文件不存在: {req.source}")
            atomic_write_bytes(dest, src_path.read_bytes())
        return self._register_image_file(req.project, dest, req.name, req.kind.value, source_url=source_url)

    def import_uploaded_bytes(self, project_id: str, filename: str, content: bytes) -> Artboard:
        self.repo.get_project(project_id)
        ext = Path(filename).suffix.lower() or ".png"
        if ext not in {".png", ".jpg", ".jpeg", ".webp"}:
            ext = ".png"
        dest = self.paths.upload_dir() / f"up_{uuid4().hex[:10]}{ext}"
        atomic_write_bytes(dest, content)
        name = Path(filename).stem or "上传参考图"
        return self._register_image_file(project_id, dest, name, ArtboardKind.IMPORTED.value)

    def _register_image_file(
        self,
        project_id: str,
        path: Path,
        name: str,
        kind: str,
        source_url: str | None = None,
    ) -> Artboard:
        with PILImage.open(path) as img:
            w, h = img.size
        ax, ay = self._next_position(project_id, kind, None)
        return self.repo.create_artboard(
            project_id=project_id,
            parent_id=None,
            job_id=None,
            kind=kind,
            name=name,
            image_path=str(path),
            source_url=source_url,
            width=w,
            height=h,
            aspect_ratio=f"{w}:{h}",
            canvas_bg=None,
            prompt="Imported reference image",
            x=ax,
            y=ay,
            metadata={"imported": True},
        )

    def get_job(self, job_id: str) -> Job:
        return self.repo.get_job(job_id)

    def poll_job(self, job_id: str) -> dict[str, Any]:
        job = self.repo.get_job(job_id)
        provider = self.providers.create(job.provider)
        created: list[Artboard] = []
        for task in job.tasks:
            if task.status not in {TaskStatus.PENDING, TaskStatus.UNKNOWN} or not task.provider_task_id:
                continue
            try:
                sub = provider.poll(task.provider_task_id)
                board = self._apply_submission(job, task.id, task.task_index, task.payload, sub)
                if board:
                    created.append(board)
            except ProviderError as exc:
                self.repo.update_job_task(
                    task.id,
                    status=TaskStatus.UNKNOWN if exc.outcome_unknown else TaskStatus.FAILED,
                    error=str(exc),
                )
        updated_job = self._sync_job_status(job.id)
        return {"job": updated_job, "artboards": created}

    def retry_job(self, req: JobRetryRequest | str) -> dict[str, Any]:
        if isinstance(req, str):
            job_id = req
            include_unknown = False
        else:
            job_id = req.job
            include_unknown = req.include_unknown
        old_job = self.repo.get_job(job_id)
        retryable = {TaskStatus.FAILED}
        if include_unknown:
            retryable.add(TaskStatus.UNKNOWN)
        failed_payloads = [t.payload for t in old_job.tasks if t.status in retryable]
        if not failed_payloads:
            raise ValueError("该任务没有可重试的失败项")
        tasks = tuple(
            CompiledTask(
                index=idx,
                label=p["label"],
                kind=p["kind"],
                prompt=p["prompt"],
                image_size=p["image_size"],
                aspect_ratio=p["aspect_ratio"],
                canvas_bg=p.get("canvas_bg"),
                reference_paths=tuple(p.get("reference_paths", ())),
                reference_urls=tuple(p.get("reference_urls", ())),
                parent_artboard_id=p.get("parent_artboard_id"),
                expected_labels=tuple(p.get("expected_labels", ())),
                metadata=p.get("metadata", {}),
                page_id=p.get("page_id"),
                style_id=p.get("style_id"),
            )
            for idx, p in enumerate(failed_payloads)
        )
        plan = CompiledPlan(old_job.operation, old_job.project_id, old_job.request, tasks)
        return self._execute_plan(plan)

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        job = self.repo.get_job(job_id)
        executor = self._job_executor()
        executor.cancel(job_id)
        active_task_statuses = {TaskStatus.PLANNED, TaskStatus.SUBMITTING, TaskStatus.PENDING}
        cancelled_any = False
        tx_ctx = self.repo.transaction() if hasattr(self.repo, "transaction") else None
        if tx_ctx is not None:
            with tx_ctx:
                for task in job.tasks:
                    if task.status in active_task_statuses:
                        self.repo.update_job_task(task.id, status=TaskStatus.CANCELLED, error="任务已取消")
                        cancelled_any = True
                if cancelled_any or job.status in {JobStatus.PLANNED, JobStatus.PENDING}:
                    updated = self.repo.update_job_status(job_id, JobStatus.CANCELLED)
                else:
                    updated = self.repo.get_job(job_id)
        else:
            for task in job.tasks:
                if task.status in active_task_statuses:
                    self.repo.update_job_task(task.id, status=TaskStatus.CANCELLED, error="任务已取消")
                    cancelled_any = True
            if cancelled_any or job.status in {JobStatus.PLANNED, JobStatus.PENDING}:
                updated = self.repo.update_job_status(job_id, JobStatus.CANCELLED)
            else:
                updated = self.repo.get_job(job_id)
        if updated.status == JobStatus.CANCELLED:
            executor.bus.publish(job_id, "job.cancelled", {"job": updated}, close=True)
        return {"job": updated, "cancelled": updated.status == JobStatus.CANCELLED}

    def _execute_plan(
        self,
        plan: CompiledPlan,
        *,
        wait: bool = True,
        post_process: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        poll_interval: float = 2.5,
    ) -> dict[str, Any]:
        provider = self.providers.create()
        payloads = [t.to_provider_payload() | {"parent_artboard_id": t.parent_artboard_id} for t in plan.tasks]
        job = self.repo.create_job(plan.project_id, plan.operation, provider.name, plan.request, payloads)
        executor = self._job_executor()
        executor.bus.publish(job.id, "job.created", {"job": job})

        use_isolated_repo = isinstance(self.repo, SqliteWorkspaceRepository)
        db_path = self.repo.db_path if use_isolated_repo else None

        def _worker(cancel_event: threading.Event) -> dict[str, Any]:
            worker_repo = SqliteWorkspaceRepository(db_path) if use_isolated_repo else self.repo
            try:
                if use_isolated_repo:
                    worker_service = type(self)(
                        worker_repo,
                        self.providers,
                        vision=self.vision,
                        intelligence=self.intelligence,
                    )
                    worker_service.job_executor = executor
                else:
                    worker_service = self
                return worker_service._run_job_tasks(
                    job,
                    provider,
                    cancel_event=cancel_event,
                    executor=executor,
                    post_process=post_process,
                    poll_interval=poll_interval,
                )
            finally:
                if use_isolated_repo:
                    worker_repo.close()

        future = executor.submit(job.id, _worker)
        if wait:
            return future.result()
        return {
            "job": job,
            "artboards": [],
            "stream_url": f"/api/jobs/{job.id}/stream",
        }

    def _run_job_tasks(
        self,
        job: Job,
        provider: Any,
        *,
        cancel_event: threading.Event,
        executor: JobExecutor,
        post_process: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        poll_interval: float = 2.5,
    ) -> dict[str, Any]:
        created: list[Artboard] = []
        pending_tasks: list[tuple[str, int, dict[str, Any], str]] = []

        for task in job.tasks:
            if cancel_event.is_set():
                self.repo.update_job_task(task.id, status=TaskStatus.CANCELLED, error="任务已取消")
                executor.bus.publish(
                    job.id,
                    "task.cancelled",
                    {"task_id": task.id, "task_index": task.task_index, "label": task.label},
                )
                continue
            self.repo.update_job_task(task.id, status=TaskStatus.SUBMITTING)
            executor.bus.publish(
                job.id,
                "task.submitting",
                {"task_id": task.id, "task_index": task.task_index, "label": task.label},
            )
            try:
                sub = provider.submit(task.payload, task.idempotency_key)
                board = self._apply_submission(job, task.id, task.task_index, task.payload, sub)
                if board:
                    created.append(board)
                    executor.bus.publish(
                        job.id,
                        "task.completed",
                        {
                            "task_id": task.id,
                            "task_index": task.task_index,
                            "label": task.label,
                            "artboard_id": board.id,
                        },
                    )
                elif sub.status == TaskStatus.PENDING and sub.provider_task_id:
                    pending_tasks.append((task.id, task.task_index, task.payload, sub.provider_task_id))
                    executor.bus.publish(
                        job.id,
                        "task.pending",
                        {
                            "task_id": task.id,
                            "task_index": task.task_index,
                            "label": task.label,
                            "provider_task_id": sub.provider_task_id,
                        },
                    )
                else:
                    executor.bus.publish(
                        job.id,
                        f"task.{sub.status.value}",
                        {
                            "task_id": task.id,
                            "task_index": task.task_index,
                            "label": task.label,
                            "error": sub.error,
                        },
                    )
            except ProviderError as exc:
                status = TaskStatus.UNKNOWN if exc.outcome_unknown else TaskStatus.FAILED
                self.repo.update_job_task(task.id, status=status, error=str(exc))
                executor.bus.publish(
                    job.id,
                    f"task.{status.value}",
                    {
                        "task_id": task.id,
                        "task_index": task.task_index,
                        "label": task.label,
                        "error": str(exc),
                    },
                )

        # Auto-poll async provider tasks so 4K generation + auto_extract works seamlessly in one call
        deadline = time.monotonic() + 240.0
        while pending_tasks and time.monotonic() < deadline:
            if cancel_event.wait(timeout=poll_interval):
                for tid, tidx, payload, _ptask_id in pending_tasks:
                    self.repo.update_job_task(tid, status=TaskStatus.CANCELLED, error="任务已取消")
                    executor.bus.publish(
                        job.id,
                        "task.cancelled",
                        {"task_id": tid, "task_index": tidx, "label": payload.get("label", "")},
                    )
                pending_tasks = []
                break
            still_pending: list[tuple[str, int, dict[str, Any], str]] = []
            for tid, tidx, payload, ptask_id in pending_tasks:
                if cancel_event.is_set():
                    self.repo.update_job_task(tid, status=TaskStatus.CANCELLED, error="任务已取消")
                    executor.bus.publish(
                        job.id,
                        "task.cancelled",
                        {"task_id": tid, "task_index": tidx, "label": payload.get("label", "")},
                    )
                    continue
                try:
                    sub = provider.poll(ptask_id)
                    board = self._apply_submission(job, tid, tidx, payload, sub)
                    if board:
                        created.append(board)
                        executor.bus.publish(
                            job.id,
                            "task.completed",
                            {
                                "task_id": tid,
                                "task_index": tidx,
                                "label": payload.get("label", ""),
                                "artboard_id": board.id,
                            },
                        )
                    elif sub.status == TaskStatus.PENDING:
                        still_pending.append((tid, tidx, payload, ptask_id))
                    else:
                        executor.bus.publish(
                            job.id,
                            f"task.{sub.status.value}",
                            {
                                "task_id": tid,
                                "task_index": tidx,
                                "label": payload.get("label", ""),
                                "error": sub.error,
                            },
                        )
                except ProviderError as exc:
                    status = TaskStatus.UNKNOWN if exc.outcome_unknown else TaskStatus.FAILED
                    self.repo.update_job_task(tid, status=status, error=str(exc))
                    executor.bus.publish(
                        job.id,
                        f"task.{status.value}",
                        {
                            "task_id": tid,
                            "task_index": tidx,
                            "label": payload.get("label", ""),
                            "error": str(exc),
                        },
                    )
            pending_tasks = still_pending

        updated = self._sync_job_status(job.id)
        result: dict[str, Any] = {"job": updated, "artboards": created}
        if post_process is not None and updated.status not in {JobStatus.CANCELLED, JobStatus.FAILED}:
            result = post_process(result)
        executor.bus.publish(
            job.id,
            f"job.{updated.status.value}",
            {"job": updated, "artboard_ids": [b.id for b in created]},
            close=True,
        )
        return result

    def _apply_submission(
        self,
        job: Job,
        task_id: str,
        task_index: int,
        payload: dict[str, Any],
        sub: Any,
    ) -> Artboard | None:
        if sub.status == TaskStatus.COMPLETED and sub.artifacts:
            art = sub.artifacts[0]
            out_path = self.paths.job_dir(job.id) / f"{task_index:02d}.png"
            if art.content:
                atomic_write_bytes(out_path, art.content)
            with PILImage.open(out_path) as img:
                w, h = img.size
            parent_id = payload.get("parent_artboard_id")
            parent = self.repo.get_artboard(parent_id) if parent_id else None
            ax, ay = self._next_position(job.project_id, payload["kind"], parent)
            meta = {**payload.get("metadata", {})}
            if payload.get("expected_labels"):
                meta["expected_labels"] = payload["expected_labels"]
            # Page ownership is inherited only along page-scoped lineage (screen/state/imported -> screen/state/imported).
            # Sheets and exploration boards are never a page's artifact and must not leak a page onto their children.
            page_scoped = {ArtboardKind.SCREEN.value, ArtboardKind.STATE.value, ArtboardKind.IMPORTED.value}
            page_id = payload.get("page_id")
            if page_id is None and parent and payload["kind"] in page_scoped and parent.kind in page_scoped:
                page_id = parent.page_id
            style_id = payload.get("style_id") or (parent.style_id if parent else None)
            tx_ctx = self.repo.transaction() if hasattr(self.repo, "transaction") else None
            if tx_ctx is not None:
                with tx_ctx:
                    board = self._persist_completed_artboard(
                        job, task_id, payload, sub, out_path, art.url, w, h, parent_id, ax, ay, meta, page_id, style_id
                    )
            else:
                board = self._persist_completed_artboard(
                    job, task_id, payload, sub, out_path, art.url, w, h, parent_id, ax, ay, meta, page_id, style_id
                )
            return board
        self.repo.update_job_task(
            task_id,
            status=sub.status,
            provider_task_id=sub.provider_task_id,
            error=sub.error,
        )
        return None

    def _persist_completed_artboard(
        self,
        job: Job,
        task_id: str,
        payload: dict[str, Any],
        sub: Any,
        out_path: Path,
        source_url: str | None,
        w: int,
        h: int,
        parent_id: str | None,
        ax: float,
        ay: float,
        meta: dict[str, Any],
        page_id: str | None,
        style_id: str | None,
    ) -> Artboard:
        board = self.repo.create_artboard(
            project_id=job.project_id,
            parent_id=parent_id,
            job_id=job.id,
            kind=payload["kind"],
            name=payload["label"],
            image_path=str(out_path),
            source_url=source_url,
            width=w,
            height=h,
            aspect_ratio=payload["aspect_ratio"],
            canvas_bg=payload.get("canvas_bg"),
            prompt=payload["prompt"],
            x=ax,
            y=ay,
            metadata=meta,
            page_id=page_id,
            style_id=style_id,
        )
        if board.kind == ArtboardKind.SCREEN.value and not board.page_id:
            board = self._auto_bind_screen_to_page(board)
        if board.page_id:
            board = self._stamp_artboard_fingerprint(board)
        self.repo.update_job_task(
            task_id,
            status=TaskStatus.COMPLETED,
            provider_task_id=sub.provider_task_id,
            artboard_id=board.id,
        )
        return board

    def _sync_job_status(self, job_id: str) -> Job:
        job = self.repo.get_job(job_id)
        statuses = {t.status for t in job.tasks}
        if not statuses or statuses == {TaskStatus.COMPLETED}:
            status = JobStatus.COMPLETED
        elif TaskStatus.PENDING in statuses or TaskStatus.SUBMITTING in statuses:
            status = JobStatus.PENDING
        elif TaskStatus.CANCELLED in statuses:
            status = JobStatus.CANCELLED
        elif TaskStatus.UNKNOWN in statuses:
            status = JobStatus.UNKNOWN
        elif TaskStatus.COMPLETED in statuses:
            status = JobStatus.PARTIAL
        else:
            status = JobStatus.FAILED
        return self.repo.update_job_status(job_id, status)
