"""StudioService mixin: Generation responsibilities."""

from __future__ import annotations

from typing import Callable

from flowdraft.repository import SqliteWorkspaceRepository

from ._common import *  # noqa: F401,F403


class GenerationMixin:
    def _wrap_post_process(
        self,
        fn: Callable[[Any, dict[str, Any]], dict[str, Any]],
    ) -> Callable[[dict[str, Any]], dict[str, Any]]:
        """Wrap a post-process callback so it runs with a thread-isolated SQLite repo in background workers."""
        use_isolated_repo = isinstance(self.repo, SqliteWorkspaceRepository)
        db_path = self.repo.db_path if use_isolated_repo else None
        svc_cls = type(self)
        providers = self.providers
        vision = self.vision
        intelligence = self.intelligence
        executor = self._job_executor()

        def _callback(result: dict[str, Any]) -> dict[str, Any]:
            if use_isolated_repo:
                worker_repo = SqliteWorkspaceRepository(db_path)
                try:
                    worker_svc = svc_cls(
                        worker_repo,
                        providers,
                        vision=vision,
                        intelligence=intelligence,
                    )
                    worker_svc.job_executor = executor
                    return fn(worker_svc, result)
                finally:
                    worker_repo.close()
            return fn(self, result)

        return _callback

    @staticmethod
    def _async_envelope(result: dict[str, Any], **extra: Any) -> dict[str, Any]:
        job = result["job"]
        return {
            "job": job,
            "async": True,
            "stream_url": result.get("stream_url", f"/api/jobs/{job.id}/stream"),
            "artboards": [],
            "extracted_artboards": [],
            **extra,
        }

    def explore(self, req: ExploreRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        parent = self.repo.get_artboard(req.parent_artboard) if req.parent_artboard else None
        if parent and parent.project_id != project.id:
            raise ValueError("父画板不属于该项目")
        extra_refs = self._resolve_project_artboards(project.id, list(req.reference_artboards))
        plan = self.compiler.compile_explore(project, req, parent=parent, extra_refs=extra_refs)
        if not req.execute:
            return {"plan": plan}

        def _post(svc: Any, result: dict[str, Any]) -> dict[str, Any]:
            extracted_artboards: list[Artboard] = []
            if req.mode == "sheet" and req.auto_extract:
                for board in result["artboards"]:
                    if board.kind == ArtboardKind.EXPLORE_SHEET.value and board.image_path:
                        labels = list(board.metadata.get("expected_labels", []))
                        ext = svc.extract(
                            ExtractRequest(
                                artboard=board.id,
                                target="artboards",
                                labels=labels or None,
                                remove_bg=False,
                                tolerance=26,
                                min_area_ratio=0.02,
                            ),
                            child_kind=ArtboardKind.EXPLORATION.value,
                        )
                        extracted_artboards.extend(ext["artboards"])
            result["extracted_artboards"] = extracted_artboards
            return result

        result = self._execute_plan(
            plan,
            wait=not req.async_mode,
            post_process=self._wrap_post_process(_post),
        )
        if req.async_mode:
            return self._async_envelope(result)
        result.setdefault("extracted_artboards", [])
        return result

    def _resolve_project_artboards(self, project_id: str, artboard_ids: list[str]) -> list[Artboard]:
        boards: list[Artboard] = []
        seen: set[str] = set()
        for aid in artboard_ids:
            if aid in seen:
                continue
            seen.add(aid)
            b = self.repo.get_artboard(aid)
            if b.project_id != project_id:
                raise ValueError(f"画板 {aid} 不属于该项目")
            boards.append(b)
        return boards

    def prototype(self, req: PrototypeRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        style, anchor = self._resolve_style(project, req.style_dna)
        pages = self._ensure_pages(project)
        blocks = self.repo.list_design_blocks(project.id)
        reviews = self.repo.list_design_reviews(project.id, status="open")
        extra_refs = self._resolve_project_artboards(project.id, list(req.reference_artboards))
        block_refs: list[tuple[Artboard, str]] = []
        host_background: Artboard | None = None
        if pages:
            all_boards = self.repo.list_artboards(project.id)
            flows = self.repo.list_user_flows(project.id)
            links = self.repo.list_prototype_links(project.id)
            styles = self.repo.list_styles(project.id)
            graph = DesignContextGraph(project, pages, flows, styles, all_boards, links, blocks=blocks, reviews=reviews)
            page_by_name = {p.name.strip().lower(): p for p in pages}
            auto_ids: list[str] = []
            seen_block_board_ids: set[str] = set()
            for scr in req.screens:
                matched = page_by_name.get(scr.name.strip().lower())
                if not matched:
                    continue
                bp = matched.blueprint_model()
                if host_background is None and bp and bp.surface_type in {"bottom_sheet", "modal", "drawer"} and bp.host_screen:
                    host_page = page_by_name.get(bp.host_screen.strip().lower())
                    if host_page and host_page.primary_artboard_id:
                        host_background = graph.board_by_id.get(host_page.primary_artboard_id)
                for ref in graph.resolve_references_for_page(matched.id, limit=4):
                    if ref.role == "COMPONENT_PATTERN" and ref.artboard_id not in seen_block_board_ids:
                        blk_board = graph.board_by_id.get(ref.artboard_id)
                        if blk_board is not None:
                            # Prefer isolated cropped component PNG when the canonical DesignBlock has crop_image_path.
                            cropped_blk = next(
                                (
                                    b
                                    for b in blocks
                                    if b.status == "canonical"
                                    and b.reference_artboard_id == ref.artboard_id
                                    and b.crop_image_path
                                    and Path(b.crop_image_path).is_file()
                                ),
                                None,
                            )
                            if cropped_blk is not None:
                                blk_board = replace(blk_board, image_path=cropped_blk.crop_image_path, name=cropped_blk.name)
                            seen_block_board_ids.add(ref.artboard_id)
                            block_refs.append((blk_board, ref.name))
                    elif not extra_refs and ref.role != "STYLE_ANCHOR" and ref.artboard_id not in auto_ids:
                        auto_ids.append(ref.artboard_id)
            if not extra_refs and auto_ids:
                extra_refs = self._resolve_project_artboards(project.id, auto_ids[:3])
        plan = self.compiler.compile_prototype(
            project,
            req,
            style,
            anchor,
            extra_refs=extra_refs,
            pages=pages,
            block_refs=block_refs[:2],
            blocks=blocks,
            decisions=reviews,
            host_background=host_background,
        )
        if not req.execute:
            return {"plan": plan}

        project_id = project.id
        screen_labels = [s.name for s in req.screens]

        def _post(svc: Any, result: dict[str, Any]) -> dict[str, Any]:
            extracted_artboards: list[Artboard] = []
            if req.auto_extract:
                for board in result["artboards"]:
                    if board.kind == ArtboardKind.FLOW_SHEET.value and board.image_path:
                        ext = svc.extract(
                            ExtractRequest(
                                artboard=board.id,
                                target="artboards",
                                labels=screen_labels,
                                remove_bg=False,
                                tolerance=26,
                                min_area_ratio=0.02,
                            ),
                            child_kind=ArtboardKind.SCREEN.value,
                        )
                        extracted_artboards.extend(ext["artboards"])
            result["extracted_artboards"] = extracted_artboards
            if extracted_artboards or result["artboards"]:
                svc._sync_pages_from_artboards(project_id)
                svc._reconcile_unresolved_links(project_id)
            return result

        result = self._execute_plan(
            plan,
            wait=not req.async_mode,
            post_process=self._wrap_post_process(_post),
        )
        if req.async_mode:
            return self._async_envelope(result)
        result.setdefault("extracted_artboards", [])
        return result

    def iterate(self, req: IterateRequest) -> dict[str, Any]:
        source = self.repo.get_artboard(req.artboard)
        project = self.repo.get_project(source.project_id)
        style, anchor = self._resolve_style(project, None)
        existing_links = [
            f"{lnk.label} -> {lnk.target_screen_name or 'target'}"
            for lnk in self.repo.list_prototype_links(project.id)
            if lnk.source_artboard_id == source.id
        ]
        active_decisions = [
            r
            for r in self.repo.list_design_reviews(project.id, status="open")
            if r.kind in {"decision", "preference", "directive"} and r.page_id in (None, source.page_id)
        ]
        plan = self.compiler.compile_iterate(
            project,
            source,
            req,
            style=style,
            anchor_board=anchor,
            protected_hotspots=existing_links,
            decisions=active_decisions,
        )
        if not req.execute:
            return {"plan": plan}

        source_id = source.id
        existing_pins = list(source.metadata.get("feedback_pins") or [])

        def _post(svc: Any, result: dict[str, Any]) -> dict[str, Any]:
            # Mark unresolved pins as resolved if they were used in this iteration
            if req.pins and existing_pins:
                updated_pins = [{**p, "resolved": True} for p in existing_pins]
                svc.repo.update_artboard(source_id, metadata={"feedback_pins": updated_pins})
            return result

        result = self._execute_plan(
            plan,
            wait=not req.async_mode,
            post_process=self._wrap_post_process(_post),
        )
        if req.async_mode:
            return self._async_envelope(result)
        return result

    def system_board(self, req: SystemBoardRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        style, anchor = self._resolve_style(project, None)
        extra_refs = self._resolve_project_artboards(project.id, list(req.reference_artboards))
        source = self.repo.get_artboard(req.artboard) if req.artboard else (extra_refs[0] if extra_refs else anchor)
        if source and source.project_id != project.id:
            raise ValueError("来源画板不属于该项目")
        plan = self.compiler.compile_system(project, req, source, style, extra_refs=extra_refs)
        if not req.execute:
            return {"plan": plan}

        def _post(svc: Any, result: dict[str, Any]) -> dict[str, Any]:
            extracted_assets: list[Asset] = []
            if req.auto_extract_components and result["artboards"]:
                ext = svc.extract(
                    ExtractRequest(
                        artboard=result["artboards"][0].id,
                        target="assets",
                        remove_bg=True,
                        tolerance=24,
                    )
                )
                extracted_assets.extend(ext["assets"])
            result["extracted_assets"] = extracted_assets
            return result

        result = self._execute_plan(
            plan,
            wait=not req.async_mode,
            post_process=self._wrap_post_process(_post),
        )
        if req.async_mode:
            return self._async_envelope(result, extracted_assets=[])
        result.setdefault("extracted_assets", [])
        return result

    def asset_sheet(self, req: AssetSheetRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        style, anchor = self._resolve_style(project, req.style_dna)
        extra_ref = self.repo.get_artboard(req.reference_artboard) if req.reference_artboard else None
        if extra_ref and extra_ref.project_id != project.id:
            raise ValueError("参考画板不属于该项目")
        plan = self.compiler.compile_assets(project, req, style, anchor, extra_ref)
        if not req.execute:
            return {"plan": plan}

        item_labels = list(req.items)

        def _post(svc: Any, result: dict[str, Any]) -> dict[str, Any]:
            extracted_assets: list[Asset] = []
            if req.auto_extract:
                for board in result["artboards"]:
                    if board.image_path:
                        ext = svc.extract(
                            ExtractRequest(
                                artboard=board.id,
                                target="assets",
                                labels=item_labels,
                                remove_bg=req.remove_bg,
                                tolerance=24,
                            )
                        )
                        extracted_assets.extend(ext["assets"])
            result["extracted_assets"] = extracted_assets
            return result

        result = self._execute_plan(
            plan,
            wait=not req.async_mode,
            post_process=self._wrap_post_process(_post),
        )
        if req.async_mode:
            return self._async_envelope(result, extracted_assets=[])
        result.setdefault("extracted_assets", [])
        return result

    def detect(self, req: DetectRequest) -> dict[str, Any]:
        source = self.repo.get_artboard(req.artboard)
        if not source.image_path or not Path(source.image_path).is_file():
            raise ValueError("该画板没有本地图片文件")
        labels = list(source.metadata.get("expected_labels", [])) or None
        layout = "artboard_row" if source.kind in {ArtboardKind.FLOW_SHEET.value, ArtboardKind.EXPLORE_SHEET.value} else "free"
        boxes = self.vision.detect_regions(
            Path(source.image_path),
            tolerance=req.tolerance,
            min_area_ratio=req.min_area_ratio,
            labels=labels,
            layout=layout,
        )
        return {
            "artboard": source.id,
            "width": source.width,
            "height": source.height,
            "boxes": boxes,
        }

    def extract(self, req: ExtractRequest, *, child_kind: str | None = None) -> dict[str, Any]:
        source = self.repo.get_artboard(req.artboard)
        if not source.image_path or not Path(source.image_path).is_file():
            raise ValueError("该画板没有本地图片文件，无法执行拆解")
        img_path = Path(source.image_path)
        labels = list(req.labels) if req.labels else list(source.metadata.get("expected_labels", []))
        if req.boxes:
            boxes = [BoundingBox(b.name, b.x, b.y, b.width, b.height) for b in req.boxes]
        else:
            layout = "artboard_row" if source.kind in {ArtboardKind.FLOW_SHEET.value, ArtboardKind.EXPLORE_SHEET.value} else "free"
            boxes = self.vision.detect_regions(
                img_path,
                tolerance=req.tolerance,
                min_area_ratio=req.min_area_ratio,
                labels=labels or None,
                layout=layout,
            )
        mode = req.target
        if mode == "auto":
            mode = (
                "artboards"
                if source.kind in {ArtboardKind.FLOW_SHEET.value, ArtboardKind.EXPLORE_SHEET.value}
                else "assets"
            )

        out_dir = self.paths.extracted_dir(source.id)
        created_artboards: list[Artboard] = []
        created_assets: list[Asset] = []

        if mode == "artboards":
            target_kind = child_kind or (
                ArtboardKind.EXPLORATION.value
                if source.kind == ArtboardKind.EXPLORE_SHEET.value
                else ArtboardKind.SCREEN.value
            )
            for idx, box in enumerate(boxes):
                file_path = out_dir / f"screen_{idx:02d}_{uuid4().hex[:6]}.png"
                w, h = self.vision.crop_region(img_path, box, file_path, pad=0)
                ratio = f"{w}:{h}"
                ax, ay = self._next_position(source.project_id, target_kind, source)
                board = self.repo.create_artboard(
                    project_id=source.project_id,
                    parent_id=source.id,
                    job_id=source.job_id,
                    kind=target_kind,
                    name=box.name,
                    image_path=str(file_path),
                    source_url=None,
                    width=w,
                    height=h,
                    aspect_ratio=ratio,
                    canvas_bg=None,
                    prompt=f"Extracted from {source.name} ({box.x},{box.y},{box.width}x{box.height})",
                    x=ax,
                    y=ay,
                    metadata={"source_bbox": box.__dict__, "extracted_from": source.id},
                    style_id=source.style_id,
                )
                if target_kind == ArtboardKind.SCREEN.value:
                    board = self._auto_bind_screen_to_page(board)
                if board.page_id:
                    board = self._stamp_artboard_fingerprint(board)
                created_artboards.append(board)
        else:
            category = str(source.metadata.get("category") or "component")
            for idx, box in enumerate(boxes):
                raw_path = out_dir / f"asset_{idx:02d}_{uuid4().hex[:6]}_raw.png"
                w, h = self.vision.crop_region(img_path, box, raw_path, pad=4)
                transparent_path: str | None = None
                if req.remove_bg:
                    trans_file = out_dir / f"asset_{idx:02d}_{uuid4().hex[:6]}_alpha.png"
                    self.vision.remove_background(raw_path, trans_file, tolerance=req.tolerance)
                    transparent_path = str(trans_file)
                asset = self.repo.create_asset(
                    project_id=source.project_id,
                    source_artboard_id=source.id,
                    category=category,
                    name=box.name,
                    raw_path=str(raw_path),
                    transparent_path=transparent_path,
                    width=w,
                    height=h,
                    bbox={"x": box.x, "y": box.y, "width": box.width, "height": box.height},
                    metadata={"extracted_from": source.name},
                    style_id=source.style_id,
                )
                created_assets.append(asset)

        return {
            "source_artboard": source.id,
            "detected_count": len(boxes),
            "boxes": boxes,
            "artboards": created_artboards,
            "assets": created_assets,
        }

    def matting(self, req: MattingRequest) -> dict[str, Any]:
        if req.asset:
            asset = self.repo.get_asset(req.asset)
            src = Path(asset.raw_path)
            out = src.with_name(f"{src.stem}_alpha_{uuid4().hex[:5]}.png")
            self.vision.remove_background(src, out, tolerance=req.tolerance, feather=req.feather)
            updated = self.repo.update_asset_transparent(asset.id, str(out))
            return {"asset": updated}
        assert req.artboard is not None
        board = self.repo.get_artboard(req.artboard)
        if not board.image_path or not Path(board.image_path).is_file():
            raise ValueError("画板没有本地图片")
        src = Path(board.image_path)
        out_dir = self.paths.extracted_dir(board.id)
        out = out_dir / f"{board.id}_alpha_{uuid4().hex[:5]}.png"
        self.vision.remove_background(src, out, tolerance=req.tolerance, feather=req.feather)
        asset = self.repo.create_asset(
            project_id=board.project_id,
            source_artboard_id=board.id,
            category=str(board.metadata.get("category") or "component"),
            name=f"{board.name} (透明)",
            raw_path=str(src),
            transparent_path=str(out),
            width=board.width,
            height=board.height,
            bbox={"x": 0, "y": 0, "width": board.width, "height": board.height},
            metadata={"full_artboard_matting": True},
        )
        return {"asset": asset}

    def export(self, req: ExportRequest) -> dict[str, Any]:
        self.repo.get_project(req.project)
        all_assets = self.repo.list_assets(req.project)
        selected = [a for a in all_assets if a.id in set(req.assets)] if req.assets else all_assets
        if not selected:
            raise ValueError("没有可导出的素材，请先生成并提取素材")
        items = []
        for asset in selected:
            use_trans = bool(req.prefer_transparent and asset.transparent_path and Path(asset.transparent_path).is_file())
            items.append(
                {
                    "id": asset.id,
                    "name": asset.name,
                    "category": asset.category,
                    "path": asset.transparent_path if use_trans else asset.raw_path,
                    "transparent": use_trans,
                }
            )
        export_id = f"exp_{uuid4().hex[:10]}"
        export_dir = self.paths.export_dir(export_id)
        if req.format == "sprite":
            res = self.vision.export_sprite(items, export_dir, cell_size=req.cell_size, columns=req.columns)
            res["export_id"] = export_id
            res["download_url"] = f"/files/export/{export_id}/sprite-atlas.png"
            res["manifest_url"] = f"/files/export/{export_id}/sprite-atlas.json"
            artifact_path, manifest_path = res["sprite_path"], res["manifest_path"]
            count = len(res.get("frames") or [])
        else:
            res = self.vision.export_bundle(items, export_dir)
            res["export_id"] = export_id
            res["download_url"] = f"/files/export/{export_id}/assets-bundle.zip"
            res["manifest_url"] = f"/files/export/{export_id}/manifest.json"
            artifact_path, manifest_path = res["zip_path"], res["manifest_path"]
            count = int(res.get("count") or 0)
        self.repo.record_deliverable(
            project_id=req.project,
            kind="assets",
            export_id=export_id,
            format=req.format,
            path=artifact_path,
            manifest_path=manifest_path,
            summary={
                "download_url": res["download_url"],
                "manifest_url": res["manifest_url"],
                "count": count,
            },
        )
        return res

    def plan_product(self, req: PlanProductRequest) -> dict[str, Any]:
        if req.async_mode and (req.project or req.create_project):
            target_project_id = req.project
            stub_project: Project | None = None
            if not target_project_id:
                stub_project = self.repo.create_project(
                    req.name or "AI 架构规划中",
                    req.idea[:240],
                    (req.platform.value if req.platform else "mobile"),
                    [],
                )
                target_project_id = stub_project.id
            sync_req = req.model_copy(update={"project": target_project_id, "create_project": False, "async_mode": False})
            queued = self._submit_async_intelligence_job(
                project_id=target_project_id,
                operation="ai.plan_product",
                label="AI 产品架构与站点地图规划",
                request_payload=req.model_dump(mode="json"),
                runner=lambda svc: svc.plan_product(sync_req),
            )
            if stub_project is not None:
                queued["project"] = self._project_view(stub_project)
            return queued
        engine = self.intelligence.create()
        spec = engine.plan_product(req.idea, platform=req.platform)
        if req.name:
            spec = spec.model_copy(update={"name": req.name})
        spec_dict = spec.model_dump(mode="json")
        project: Project | None = None
        if req.project:
            project = self.repo.update_project_spec(req.project, spec_dict)
            pages = self._hydrate_pages_from_spec(project.id, spec_dict)
            self._hydrate_flows_from_spec(project.id, spec_dict, pages)
        elif req.create_project:
            project = self.repo.create_project(
                spec.name,
                spec.brief,
                spec.platform.value,
                list(spec.constraints),
                product_spec=spec_dict,
            )
            pages = self._hydrate_pages_from_spec(project.id, spec_dict)
            self._hydrate_flows_from_spec(project.id, spec_dict, pages)
        return {
            "engine": engine.name,
            "model": engine.model,
            "spec": spec,
            "project": self._project_view(project) if project else None,
        }

    def plan_explore(self, req: PlanExploreRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        parent = self.repo.get_artboard(req.parent_artboard) if req.parent_artboard else None
        if parent and parent.project_id != project.id:
            raise ValueError("父画板不属于该项目")
        engine = self.intelligence.create()
        ctx = self.context_compiler.for_explore(project, idea=req.idea, count=req.count, parent=parent)
        plan = engine.plan_explore(ctx)
        execution: dict[str, Any] | None = None
        if req.execute_generation and plan.directions:
            hints = [f"{d.name}: {d.prompt_hint}" for d in plan.directions]
            execution = self.explore(
                ExploreRequest(
                    project=project.id,
                    prompt=plan.focus_prompt,
                    count=len(hints),
                    mode=req.mode,
                    auto_extract=req.mode == "sheet",
                    parent_artboard=req.parent_artboard,
                    hints=hints,
                    async_mode=req.async_mode,
                )
            )
        return {
            "engine": engine.name,
            "model": engine.model,
            "plan": plan,
            "execution": execution,
        }

    def plan_states(self, req: PlanStatesRequest) -> dict[str, Any]:
        board = self.repo.get_artboard(req.artboard)
        project = self.repo.get_project(board.project_id)
        pages = self._ensure_pages(project)
        page = next((p for p in pages if p.id == board.page_id), None) if board.page_id else None
        if not page:
            norm = board.name.split(" · ")[0].strip().lower()
            page = next((p for p in pages if p.name.strip().lower() == norm), None)
        style, _ = self._resolve_style(project, None)
        all_boards = self.repo.list_artboards(project.id)
        engine = self.intelligence.create()
        ctx = self.context_compiler.for_state_expansion(
            project,
            style,
            board,
            all_boards,
            page=page,
            idea=req.idea,
            requested_states=list(req.states),
        )
        plan = engine.plan_states(ctx)
        # Contract guarantee: when caller explicitly supplies req.states, treat it as a strict whitelist so
        # unrequested extra states are never generated; always skip already-covered states.
        existing_keys = {normalize_state_key(s) for s in ctx.existing_states}
        requested_keys = [normalize_state_key(r) for r in req.states if normalize_state_key(r)]
        requested_set = set(requested_keys)
        planned: list[PlannedStateSpec] = []
        covered: set[str] = set(existing_keys)
        for state in plan.states:
            key = normalize_state_key(state.state_key)
            if not key or key in covered:
                continue
            if requested_set and key not in requested_set:
                continue
            covered.add(key)
            planned.append(state.model_copy(update={"state_key": key}))
        for raw in req.states:
            key = normalize_state_key(raw)
            if not key or key in covered:
                continue
            label = re.split(r"[：:·]", str(raw), maxsplit=1)[0].strip() or key
            planned.append(
                PlannedStateSpec(
                    state_key=key,
                    title=label,
                    trigger_condition=str(raw),
                    ui_changes=f"围绕「{board.name}」呈现「{raw}」状态：保留导航框架与品牌风格，清晰呈现该状态的主信息与可恢复操作。",
                    prompt_directive=f"Render the '{key}' state of '{board.name}': {raw}. Keep navigation chrome and visual identity identical; transform only the content region with realistic copy and a clear primary or recovery action.",
                )
            )
            covered.add(key)
        if planned != list(plan.states):
            plan = plan.model_copy(update={"states": planned})
        execution: dict[str, Any] | None = None
        if req.execute_generation and plan.states:
            state_specs = [
                StateDirectiveInput(
                    state_key=s.state_key,
                    title=s.title,
                    prompt_directive=s.prompt_directive,
                )
                for s in plan.states
            ]
            execution = self.iterate(
                IterateRequest(
                    artboard=board.id,
                    state_specs=state_specs,
                    async_mode=req.async_mode,
                )
            )
        return {
            "engine": engine.name,
            "model": engine.model,
            "plan": plan,
            "execution": execution,
        }

    def layout_canvas(self, req: StudioLayoutRequest) -> dict[str, Any]:
        self.repo.get_project(req.project)
        artboards = self.repo.list_artboards(req.project)
        coords = CanvasLayoutEngine.compute(artboards, stage=req.stage)
        updated: list[Artboard] = []
        for b in artboards:
            if b.id in coords:
                nx, ny = coords[b.id]
                updated.append(self.repo.update_artboard(b.id, x=nx, y=ny))
        return {
            "project": req.project,
            "stage": req.stage,
            "updated_count": len(updated),
            "artboards": updated,
        }

    def analyze_style(self, req: AnalyzeStyleRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        board = self.repo.get_artboard(req.artboard)
        if board.project_id != project.id:
            raise ValueError("画板不属于该项目")
        engine = self.intelligence.create()
        extra_refs = self._resolve_project_artboards(project.id, list(req.reference_artboards))
        ctx = self.context_compiler.for_style_analysis(project, board, extra_refs=extra_refs, user_note=req.name)
        tokens = engine.analyze_style(ctx)
        tokens_dict = tokens.model_dump(mode="json")
        target_style_id = req.style_id or project.active_style_id
        if target_style_id:
            style = self.repo.update_style_tokens(
                target_style_id,
                tokens_dict,
                rules=tokens.compiled_rules,
                name=req.name or tokens.style_name,
            )
        else:
            palette = (
                self.vision.extract_palette(Path(board.image_path), count=6)
                if board.image_path and Path(board.image_path).is_file()
                else [c.hex for c in tokens.color_roles[:6]]
            )
            style = self.repo.create_style(
                project.id,
                req.name or tokens.style_name,
                board.id,
                tokens.compiled_rules,
                palette,
                tokens=tokens_dict,
            )
            self.repo.set_active_style(project.id, style.id)
            self.repo.update_artboard(board.id, status="pinned")
        return {
            "engine": engine.name,
            "model": engine.model,
            "style": style,
            "tokens": tokens,
        }

    @staticmethod
    def _derive_nav_constraints(project: Project, screen_name: str, role: str) -> tuple[str | None, list[str]]:
        """Derive active_nav_item & forbidden_elements deterministically from ProductSpec.navigation_shells."""
        spec = project.product_spec if isinstance(project.product_spec, dict) else {}
        shells = [sh for sh in (spec.get("navigation_shells") or []) if isinstance(sh, dict)]
        if not shells:
            return None, []
        norm = screen_name.strip().lower()
        for sh in shells:
            for item in sh.get("items") or []:
                if not isinstance(item, dict):
                    continue
                target = str(item.get("target_screen") or "").strip().lower()
                label = str(item.get("label") or "").strip()
                if (target and target == norm) or (label and label.lower() == norm):
                    return label or screen_name, []
        # Any non-root screen not listed in the primary tab_bar destinations must not render the bottom tab bar.
        has_tab_shell = any(sh.get("pattern", "tab_bar") == "tab_bar" for sh in shells)
        has_declared_targets = any(
            bool(str(it.get("target_screen") or it.get("label") or "").strip())
            for sh in shells
            if sh.get("pattern", "tab_bar") == "tab_bar"
            for it in (sh.get("items") or [])
            if isinstance(it, dict)
        )
        role_norm = role.strip().lower()
        if has_tab_shell and (
            role_norm in {"detail", "form", "modal", "immersive", "bottom_sheet", "drawer"}
            or (has_declared_targets and role_norm != "home")
        ):
            return None, ["bottom tab bar"]
        return None, []

    def _build_screen_spec(self, project: Project, item: PlannedScreenItem, page: Page | None = None) -> ScreenSpec:
        active_nav, forbidden = self._derive_nav_constraints(project, item.name, item.role)
        brief = item.brief
        if page is not None:
            bp = page.blueprint_model()
            if bp is not None:
                if bp.active_nav_item:
                    active_nav = bp.active_nav_item
                if bp.forbidden_elements:
                    forbidden = list(dict.fromkeys([*forbidden, *bp.forbidden_elements]))
                if bp.zones:
                    zone_parts = [
                        f"{z.zone}({z.layout or 'auto'}): {', '.join(z.content_copy[:3] + z.triggers[:3])}"
                        for z in bp.zones
                    ]
                    brief = f"{brief} | Blueprint zones: {'; '.join(zone_parts)}"
                if bp.surface_type != "screen":
                    brief = f"[{bp.surface_type} overlay on {bp.host_screen or 'host'}] {brief}"
        return ScreenSpec(
            name=item.name,
            brief=brief,
            role=item.role,
            extent=item.extent,
            key_actions=list(item.key_actions),
            navigates_to=list(item.navigates_to),
            active_nav_item=active_nav,
            forbidden_elements=forbidden,
        )

    def plan_prototype(self, req: PlanPrototypeRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        pages = self._ensure_pages(project)
        style, _ = self._resolve_style(project, None)
        if req.pages:
            selected: list[Page] = []
            for pid in dict.fromkeys(req.pages):
                page = next((p for p in pages if p.id == pid), None)
                if page is None:
                    raise ValueError(f"页面不属于该项目: {pid}")
                selected.append(page)
            plan = PrototypePlanOutput(
                flow_name=f"{project.name} · 指定页面原型",
                rationale="按指定 Page 列表精确生成主视觉原型，生成后自动绑定为对应页面的主版本。",
                screens=[
                    PlannedScreenItem(
                        name=p.name,
                        role=p.role or "screen",
                        brief=p.brief or f"{p.name}核心功能与内容模块",
                        extent=ScreenExtent(p.extent) if p.extent in {e.value for e in ScreenExtent} else ScreenExtent.VIEWPORT,
                        key_actions=list(p.key_actions) or ["主操作", "返回"],
                        navigates_to=list(p.navigates_to),
                    )
                    for p in selected[:6]
                ],
            )
            execution: dict[str, Any] | None = None
            if req.execute_generation and plan.screens:
                page_by_name = {p.name.strip().lower(): p for p in selected}
                execution = self.prototype(
                    PrototypeRequest(
                        project=project.id,
                        screens=[
                            self._build_screen_spec(project, s, page_by_name.get(s.name.strip().lower()))
                            for s in plan.screens
                        ],
                        mode="auto",
                        reference_artboards=list(req.reference_artboards),
                        auto_extract=True,
                        async_mode=req.async_mode,
                    )
                )
            return {"engine": "sitemap", "model": "deterministic", "plan": plan, "execution": execution}

        existing = self.repo.list_artboards(project.id)
        ref_boards = self._resolve_project_artboards(project.id, list(req.reference_artboards))
        engine = self.intelligence.create()
        ctx = self.context_compiler.for_prototype(
            project,
            style,
            existing,
            pages=pages,
            reference_artboards=ref_boards,
            idea=req.idea,
            count=req.count,
        )
        plan = engine.plan_prototype(ctx)
        execution = None
        if req.execute_generation and plan.screens:
            page_by_name = {p.name.strip().lower(): p for p in pages}
            screens = [
                self._build_screen_spec(project, s, page_by_name.get(s.name.strip().lower()))
                for s in plan.screens[:6]
            ]
            execution = self.prototype(
                PrototypeRequest(
                    project=project.id,
                    screens=screens,
                    mode="auto",
                    reference_artboards=list(req.reference_artboards),
                    auto_extract=True,
                    async_mode=req.async_mode,
                )
            )
        return {
            "engine": engine.name,
            "model": engine.model,
            "plan": plan,
            "execution": execution,
        }

    def analyze_artboard(self, req: AnalyzeArtboardRequest) -> dict[str, Any]:
        board = self.repo.get_artboard(req.artboard)
        if req.async_mode:
            sync_req = req.model_copy(update={"async_mode": False})
            return self._submit_async_intelligence_job(
                project_id=board.project_id,
                operation="ai.analyze_artboard",
                label=f"VLM 视觉解析 · {board.name}",
                request_payload=req.model_dump(mode="json"),
                runner=lambda svc: svc.analyze_artboard(sync_req),
            )
        project = self.repo.get_project(board.project_id)
        pages = self._ensure_pages(project)
        all_boards = self.repo.list_artboards(project.id)
        product_kinds = {"screen", "state", "imported"}
        primary_ids = {p.primary_artboard_id for p in pages if p.primary_artboard_id}
        siblings = sorted(
            [
                b
                for b in all_boards
                if b.id != board.id and b.kind in product_kinds and b.status != "archived"
            ],
            key=lambda b: (0 if b.id in primary_ids else 1, b.created_at),
        )
        style, _ = self._resolve_style(project, None)
        engine = self.intelligence.create()
        ctx = self.context_compiler.for_artboard_analysis(
            project, board, all_boards, pages=pages, style=style, goal=req.goal
        )
        semantic = engine.analyze_artboard(ctx)

        # Auto-resolve hotspot targets against logical Pages (primary_artboard_id) and sibling artboards
        resolved_hotspots = []
        hotspot_page_ids: dict[str, str | None] = {}
        for hs in semantic.hotspots:
            matched_page = self._match_page(hs.target_screen_name, pages)
            if matched_page and matched_page.primary_artboard_id and matched_page.primary_artboard_id != board.id:
                tid, tname = matched_page.primary_artboard_id, matched_page.name
            else:
                tid, tname = self._match_target_artboard(hs.target_artboard_id, hs.target_screen_name, siblings)
                if not matched_page and tid:
                    tgt_b = next((b for b in siblings if b.id == tid), None)
                    if tgt_b and tgt_b.page_id:
                        matched_page = next((p for p in pages if p.id == tgt_b.page_id), None)
            hotspot_page_ids[hs.id] = matched_page.id if matched_page else None
            resolved_hotspots.append(hs.model_copy(update={"target_artboard_id": tid, "target_screen_name": tname}))
        semantic = semantic.model_copy(update={"hotspots": resolved_hotspots})
        sem_dict = semantic.model_dump(mode="json")
        updated_board = self.repo.update_artboard(board.id, semantic=sem_dict)

        synced_links: list[PrototypeLink] = []
        if req.sync_links:
            flows = self.repo.list_user_flows(project.id)
            src_page_id = board.page_id

            def _match_transition_id(target_pid: str | None, label: str) -> str | None:
                if not src_page_id or not target_pid:
                    return None
                cands = [
                    tr
                    for fl in flows
                    for tr in fl.transitions
                    if tr.source_page_id == src_page_id and tr.target_page_id == target_pid
                ]
                if not cands:
                    return None
                lbl = label.strip().lower()
                for tr in cands:
                    al = tr.action_label.strip().lower()
                    if al and (al in lbl or lbl in al):
                        return tr.id
                return cands[0].id

            link_payloads = [
                {
                    "hotspot_id": hs.id,
                    "label": hs.label,
                    "trigger": hs.trigger.value,
                    "transition": hs.transition.value,
                    "x_pct": hs.x_pct,
                    "y_pct": hs.y_pct,
                    "w_pct": hs.w_pct,
                    "h_pct": hs.h_pct,
                    "target_artboard_id": hs.target_artboard_id,
                    "target_screen_name": hs.target_screen_name,
                    "target_page_id": hotspot_page_ids.get(hs.id),
                    "transition_id": _match_transition_id(hotspot_page_ids.get(hs.id), hs.label),
                }
                for hs in resolved_hotspots
            ]
            synced_links = self.repo.replace_artboard_links(project.id, board.id, link_payloads)
        self._sync_pages_from_artboards(project.id)

        return {
            "engine": engine.name,
            "model": engine.model,
            "artboard": updated_board,
            "semantic": semantic,
            "links": synced_links,
        }

    def plan_iterate(self, req: PlanIterateRequest) -> dict[str, Any]:
        board = self.repo.get_artboard(req.artboard)
        project = self.repo.get_project(board.project_id)
        style, _ = self._resolve_style(project, None)
        pages = self._ensure_pages(project)
        page = next((p for p in pages if p.id == board.page_id), None) if board.page_id else None
        protected_links = [
            f"{lnk.label} -> {lnk.target_screen_name or 'target'}"
            for lnk in self.repo.list_prototype_links(project.id)
            if lnk.source_artboard_id == board.id
        ]
        engine = self.intelligence.create()
        ctx = self.context_compiler.for_iterate(
            project, style, board, page=page, protected_links=protected_links, idea=req.idea
        )
        plan = engine.plan_iterate(ctx)
        execution: dict[str, Any] | None = None
        if req.execute_generation:
            pins = [{"x_pct": p.x_pct, "y_pct": p.y_pct, "comment": p.comment} for p in plan.pins]
            execution = self.iterate(
                IterateRequest(
                    artboard=board.id,
                    change=plan.change,
                    pins=pins,
                    states=plan.states,
                    async_mode=req.async_mode,
                )
            )
        return {
            "engine": engine.name,
            "model": engine.model,
            "plan": plan,
            "execution": execution,
        }

    def plan_assets(self, req: PlanAssetsRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        style, _ = self._resolve_style(project, None)
        artboards = self.repo.list_artboards(project.id)
        engine = self.intelligence.create()
        ctx = self.context_compiler.for_assets(
            project,
            style,
            artboards,
            idea=req.idea,
            category=req.category.value if req.category else None,
            count=req.count,
        )
        plan = engine.plan_assets(ctx)
        execution: dict[str, Any] | None = None
        if req.execute_generation and plan.items:
            execution = self.asset_sheet(
                AssetSheetRequest(
                    project=project.id,
                    category=plan.category,
                    items=plan.items,
                    style_note=plan.style_note,
                    canvas_bg=plan.canvas_bg if plan.canvas_bg.startswith("#") and len(plan.canvas_bg) == 7 else "#FFFFFF",
                    auto_extract=True,
                    remove_bg=True,
                    async_mode=req.async_mode,
                )
            )
        return {
            "engine": engine.name,
            "model": engine.model,
            "plan": plan,
            "execution": execution,
        }

    def audit_flow(self, req: AuditFlowRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        style, _ = self._resolve_style(project, None)
        boards = self._resolve_project_artboards(project.id, list(req.artboards))
        selected_ids = {b.id for b in boards}
        name_by_id = {b.id: b.name for b in boards}
        links_summary = [
            f"{name_by_id.get(l.source_artboard_id, l.source_artboard_id)} --[{l.label}]--> {l.target_screen_name or name_by_id.get(l.target_artboard_id or '', '未绑定')}"
            for l in self.repo.list_prototype_links(project.id)
            if l.source_artboard_id in selected_ids
        ]
        engine = self.intelligence.create()
        ctx = self.context_compiler.for_flow_audit(project, style, boards, links_summary, goal=req.goal)
        report = engine.audit_flow(ctx)
        return {
            "engine": engine.name,
            "model": engine.model,
            "audited_artboards": [{"id": b.id, "name": b.name} for b in boards],
            "report": report,
        }

    def batch_transform(self, req: BatchTransformRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        style, anchor = self._resolve_style(project, None)
        sources = self._resolve_project_artboards(project.id, list(req.artboards))
        plan = self.compiler.compile_batch_transform(project, sources, req, style, anchor_board=anchor)
        if not req.execute:
            return {"plan": plan}

        project_id = project.id
        style_id = style.id if style else None

        def _post(svc: Any, result: dict[str, Any]) -> dict[str, Any]:
            extracted_artboards: list[Artboard] = []
            target_kind = ArtboardKind.STATE.value if req.state else ArtboardKind.SCREEN.value
            if req.mode == "sheet" and len(sources) > 1 and req.auto_extract:
                for board in result["artboards"]:
                    if board.kind == ArtboardKind.FLOW_SHEET.value and board.image_path:
                        labels = list(board.metadata.get("expected_labels", []))
                        ext = svc.extract(
                            ExtractRequest(
                                artboard=board.id,
                                target="artboards",
                                labels=labels or None,
                                remove_bg=False,
                                tolerance=26,
                                min_area_ratio=0.02,
                            ),
                            child_kind=target_kind,
                        )
                        # Re-attach each sliced board to its corresponding source artboard's page & state metadata
                        for idx, child in enumerate(ext["artboards"]):
                            if idx < len(sources):
                                src = sources[idx]
                                meta_update: dict[str, Any] = {"batch_source_id": src.id}
                                if req.state:
                                    meta_update["state"] = req.state
                                child = svc.repo.update_artboard(
                                    child.id,
                                    page_id=src.page_id,
                                    style_id=style_id or src.style_id,
                                    metadata=meta_update,
                                )
                            extracted_artboards.append(child)
            result["extracted_artboards"] = extracted_artboards
            produced = extracted_artboards if extracted_artboards else result["artboards"]
            adopted_pages: list[dict[str, Any]] = []
            if req.adopt and not req.state:
                for idx, new_board in enumerate(produced):
                    page_id = new_board.page_id or (sources[idx].page_id if idx < len(sources) else None)
                    if page_id:
                        adopted_pages.append(svc.adopt_page(PageAdoptRequest(artboard=new_board.id, page=page_id)))
            result["adopted"] = adopted_pages
            svc._sync_pages_from_artboards(project_id)
            return result

        result = self._execute_plan(
            plan,
            wait=not req.async_mode,
            post_process=self._wrap_post_process(_post),
        )
        if req.async_mode:
            return self._async_envelope(result, adopted=[])
        result.setdefault("extracted_artboards", [])
        result.setdefault("adopted", [])
        return result

    def batch_artboard_action(self, req: BatchArtboardActionRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        boards = self._resolve_project_artboards(project.id, list(req.artboards))
        processed: list[dict[str, Any]] = []
        if req.action == "analyze" and len(boards) > 1 and isinstance(self.repo, SqliteWorkspaceRepository):
            from concurrent.futures import ThreadPoolExecutor

            db_path = self.repo.db_path
            svc_cls = type(self)
            providers = self.providers
            vision = self.vision
            intelligence = self.intelligence

            def _analyze_one(board_obj: Artboard) -> dict[str, Any]:
                worker_repo = SqliteWorkspaceRepository(db_path)
                try:
                    worker_svc = svc_cls(worker_repo, providers, vision=vision, intelligence=intelligence)
                    res = worker_svc.analyze_artboard(AnalyzeArtboardRequest(artboard=board_obj.id, sync_links=True))
                    return {
                        "artboard_id": board_obj.id,
                        "name": board_obj.name,
                        "links": len(res["links"]),
                        "score": res["semantic"].critique.score if res["semantic"].critique else None,
                    }
                finally:
                    worker_repo.close()

            with ThreadPoolExecutor(max_workers=min(3, len(boards))) as pool:
                processed = list(pool.map(_analyze_one, boards))
        else:
            for b in boards:
                if req.action == "analyze":
                    res = self.analyze_artboard(AnalyzeArtboardRequest(artboard=b.id, sync_links=True))
                    processed.append({
                        "artboard_id": b.id,
                        "name": b.name,
                        "links": len(res["links"]),
                        "score": res["semantic"].critique.score if res["semantic"].critique else None,
                    })
                else:
                    status_map = {"archive": "archived", "pin": "pinned", "candidate": "candidate"}
                    updated = self.repo.update_artboard(b.id, status=status_map[req.action])
                    processed.append({"artboard_id": updated.id, "name": updated.name, "status": updated.status})
        return {
            "project": project.id,
            "action": req.action,
            "count": len(processed),
            "results": processed,
        }
