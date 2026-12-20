"""StudioService mixin: First-class DesignBlock (business blocks/components) & DesignReview (decision memory)."""

from __future__ import annotations

from ._common import *  # noqa: F401,F403


class BlocksReviewsMixin:
    def _stamp_artboard_fingerprint(self, board: Artboard) -> Artboard:
        """Compute and persist the current upstream compile_fingerprint for a page-bound artboard."""
        if not board.page_id:
            return board
        try:
            project = self.repo.get_project(board.project_id)
            page = self.repo.get_page(board.page_id)
        except KeyError:
            return board
        styles = self.repo.list_styles(project.id)
        active_style = next((s for s in styles if project.is_active_style(s.id)), None)
        style = active_style
        if board.style_id:
            style = next((s for s in styles if s.id == board.style_id), active_style)
        fp = DesignStalenessAnalyzer.compute_fingerprint(
            page=page,
            style=style,
            blocks=self.repo.list_design_blocks(project.id),
            reviews=self.repo.list_design_reviews(project.id),
        )
        return self.repo.update_artboard(board.id, compile_fingerprint=fp)

    def stale_nodes(self, req: DesignStaleNodesRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        pages = self._ensure_pages(project)
        styles = self.repo.list_styles(project.id)
        active_style = next((s for s in styles if project.is_active_style(s.id)), None)
        report = DesignStalenessAnalyzer().analyze(
            project=project,
            pages=pages,
            artboards=self.repo.list_artboards(project.id),
            active_style=active_style,
            blocks=self.repo.list_design_blocks(project.id),
            reviews=self.repo.list_design_reviews(project.id),
        )
        return report.to_dict()

    def recompile_stale(self, req: DesignRecompileStaleRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        pages = self._ensure_pages(project)
        styles = self.repo.list_styles(project.id)
        active_style = next((s for s in styles if project.is_active_style(s.id)), None)
        report = DesignStalenessAnalyzer().analyze(
            project=project,
            pages=pages,
            artboards=self.repo.list_artboards(project.id),
            active_style=active_style,
            blocks=self.repo.list_design_blocks(project.id),
            reviews=self.repo.list_design_reviews(project.id),
        )
        target_items = list(report.items)
        if req.pages:
            wanted = {p.strip().lower() for p in req.pages if p.strip()}
            target_items = [
                it
                for it in target_items
                if it.page_id.lower() in wanted or it.page_name.strip().lower() in wanted
            ]
        if req.dry_run or not target_items:
            return {
                "project_id": project.id,
                "dry_run": req.dry_run,
                "planned_count": len(target_items),
                "recompiled": [],
                "items": [it.to_dict() for it in target_items],
            }
        recompiled: list[dict[str, Any]] = []
        for item in target_items:
            reason_text = "；".join(item.details)
            instruction = (
                f"增量重编同步上游变更（{reason_text}）：严格按最新页面蓝图、业务块视觉真源、StyleDNA "
                "与已拍板设计决策更新界面，保持页面主结构稳定与视觉一致。"
            )
            res = self.iterate(
                IterateRequest(
                    artboard=item.artboard_id,
                    change=instruction,
                    execute=True,
                    async_mode=req.async_mode,
                )
            )
            new_boards = res.get("artboards") or []
            adopted_id: str | None = None
            if new_boards and not req.async_mode:
                nb = new_boards[0]
                nb_id = nb.id if hasattr(nb, "id") else nb.get("id")
                if nb_id:
                    self.adopt_page(PageAdoptRequest(page=item.page_id, artboard=nb_id))
                    adopted_id = nb_id
            recompiled.append(
                {
                    "page_id": item.page_id,
                    "page_name": item.page_name,
                    "previous_artboard_id": item.artboard_id,
                    "adopted_artboard_id": adopted_id,
                    "reasons": list(item.reasons),
                    "job_id": res["job"].id if res.get("job") else None,
                }
            )
        return {
            "project_id": project.id,
            "dry_run": False,
            "planned_count": len(target_items),
            "recompiled_count": len(recompiled),
            "recompiled": recompiled,
        }

    def resolve_critiques_macro(self, req: DesignResolveCritiquesRequest) -> dict[str, Any]:
        """Macro workflow: batch-iterate every artboard with open critiques, adopt primary & mark resolved."""
        project = self.repo.get_project(req.project)
        pages = self._ensure_pages(project)
        page_by_id = {p.id: p for p in pages}
        open_critiques = self.repo.list_design_reviews(project.id, status="open", kind="critique")

        grouped: dict[str, list[DesignReview]] = {}
        for rev in open_critiques:
            bid = rev.artboard_id
            if not bid and rev.page_id and rev.page_id in page_by_id:
                bid = page_by_id[rev.page_id].primary_artboard_id
            if not bid:
                continue
            grouped.setdefault(bid, []).append(rev)

        if req.artboards:
            wanted = set(req.artboards)
            grouped = {bid: revs for bid, revs in grouped.items() if bid in wanted}

        plan_items = [
            {
                "artboard_id": bid,
                "critique_count": len(revs),
                "review_ids": [r.id for r in revs],
                "summaries": [r.summary for r in revs],
            }
            for bid, revs in grouped.items()
        ]
        if req.dry_run or not plan_items:
            return {
                "project_id": project.id,
                "dry_run": req.dry_run,
                "planned_artboards": len(plan_items),
                "resolved_reviews": 0,
                "items": plan_items,
            }

        results: list[dict[str, Any]] = []
        total_resolved = 0
        for bid, revs in grouped.items():
            board = self.repo.get_artboard(bid)
            pins = [
                {"x_pct": float(r.x_pct), "y_pct": float(r.y_pct), "comment": r.summary}
                for r in revs
                if r.x_pct is not None and r.y_pct is not None
            ]
            lines = [f"{idx + 1}. {r.summary}" + (f"（{r.rationale}）" if r.rationale else "") for idx, r in enumerate(revs)]
            change = "集中修复以下已记录视觉评审问题：\n" + "\n".join(lines)
            res = self.iterate(
                IterateRequest(
                    artboard=bid,
                    change=change,
                    pins=pins,
                    execute=True,
                    async_mode=req.async_mode,
                )
            )
            new_board_id: str | None = None
            if not req.async_mode and res.get("artboards"):
                nb = res["artboards"][0]
                new_board_id = nb.id if hasattr(nb, "id") else nb.get("id")
                if req.auto_adopt and new_board_id and board.page_id:
                    self.adopt_page(PageAdoptRequest(page=board.page_id, artboard=new_board_id))
                if new_board_id:
                    for r in revs:
                        self.repo.resolve_design_review(
                            r.id,
                            status="resolved",
                            resolved_by_artboard_id=new_board_id,
                        )
                        total_resolved += 1
            results.append(
                {
                    "source_artboard_id": bid,
                    "new_artboard_id": new_board_id,
                    "critiques_addressed": len(revs),
                    "job_id": res["job"].id if res.get("job") else None,
                }
            )
        return {
            "project_id": project.id,
            "dry_run": False,
            "planned_artboards": len(plan_items),
            "resolved_reviews": total_resolved,
            "results": results,
        }

    def create_design_snapshot(self, req: SnapshotCreateRequest) -> DesignSnapshot:
        project = self.repo.get_project(req.project)
        pages = self._ensure_pages(project)
        styles = self.repo.list_styles(project.id)
        active_style = next((s for s in styles if project.is_active_style(s.id)), None)
        payload, summary = DesignSnapshotEngine.capture(
            project=project,
            active_style=active_style,
            pages=pages,
            flows=self.repo.list_user_flows(project.id),
            blocks=self.repo.list_design_blocks(project.id),
            artboards=self.repo.list_artboards(project.id),
        )
        return self.repo.create_design_snapshot(
            project_id=project.id,
            label=req.label,
            note=req.note,
            summary=summary,
            payload=payload,
        )

    def list_design_snapshots(self, req: SnapshotListRequest) -> list[dict[str, Any]]:
        self.repo.get_project(req.project)
        return [
            {
                "id": s.id,
                "project_id": s.project_id,
                "label": s.label,
                "note": s.note,
                "summary": s.summary,
                "created_at": s.created_at,
            }
            for s in self.repo.list_design_snapshots(req.project)
        ]

    def diff_design_snapshots(self, req: SnapshotDiffRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        base = self.repo.get_design_snapshot(req.base_snapshot)
        if base.project_id != project.id:
            raise ValueError("基线快照不属于该项目")
        if req.target_snapshot:
            target = self.repo.get_design_snapshot(req.target_snapshot)
            if target.project_id != project.id:
                raise ValueError("目标快照不属于该项目")
            target_label = target.label
            target_payload = target.payload
        else:
            pages = self._ensure_pages(project)
            styles = self.repo.list_styles(project.id)
            active_style = next((s for s in styles if project.is_active_style(s.id)), None)
            target_payload, _ = DesignSnapshotEngine.capture(
                project=project,
                active_style=active_style,
                pages=pages,
                flows=self.repo.list_user_flows(project.id),
                blocks=self.repo.list_design_blocks(project.id),
                artboards=self.repo.list_artboards(project.id),
            )
            target_label = "working-tree"
        report = DesignSnapshotEngine.diff(
            base_label=base.label,
            base_payload=base.payload,
            target_label=target_label,
            target_payload=target_payload,
        )
        return report.to_dict()

    def restore_design_snapshot(self, req: SnapshotRestoreRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        snap = self.repo.get_design_snapshot(req.snapshot)
        if snap.project_id != project.id:
            raise ValueError("目标快照不属于该项目")
        payload = snap.payload or {}
        snap_style_id = (payload.get("project") or {}).get("active_style_id")
        if snap_style_id:
            try:
                self.repo.get_style(snap_style_id)
                self.repo.set_active_style(project.id, snap_style_id)
            except KeyError:
                pass
        restored_pages = 0
        existing_boards = {b.id for b in self.repo.list_artboards(project.id)}
        for pdata in payload.get("pages") or []:
            pid = pdata.get("id")
            if not pid:
                continue
            page = self.repo.upsert_page(
                project_id=project.id,
                page_id=pid,
                name=pdata.get("name", "页面"),
                module=pdata.get("module", ""),
                role=pdata.get("role", ""),
                extent=pdata.get("extent", "viewport"),
                brief=pdata.get("brief", ""),
                key_actions=list(pdata.get("key_actions") or []),
                navigates_to=list(pdata.get("navigates_to") or []),
                required_states=list(pdata.get("required_states") or []),
                blueprint=pdata.get("blueprint"),
            )
            prim_id = pdata.get("primary_artboard_id")
            if prim_id and prim_id in existing_boards:
                self.repo.set_page_primary(page.id, prim_id, status=pdata.get("status") or "designed")
            restored_pages += 1
        return {
            "project_id": project.id,
            "restored_snapshot_id": snap.id,
            "label": snap.label,
            "restored_pages": restored_pages,
            "active_style_id": snap_style_id,
        }

    def verify_implementation(self, req: ReviewVerifyImplementationRequest) -> dict[str, Any]:
        """Compare a real frontend screenshot against the Page's primary artboard via VLM."""
        project = self.repo.get_project(req.project)
        pages = self._ensure_pages(project)
        page = self._resolve_page_ref(req.page, pages)
        if page is None:
            raise ValueError(f"找不到逻辑页面: {req.page}")
        if not page.primary_artboard_id:
            raise ValueError(f"页面「{page.name}」尚未生成主画板，无法比对还原度")
        design_board = self.repo.get_artboard(page.primary_artboard_id)
        impl_path = Path(req.image_path).expanduser().resolve()
        if not impl_path.is_file():
            raise ValueError(f"前端实现截屏不存在: {req.image_path}")
        with PILImage.open(impl_path) as img:
            iw, ih = img.size

        impl_board = Artboard(
            id=f"impl_{page.id}",
            project_id=project.id,
            parent_id=design_board.id,
            job_id=None,
            kind=ArtboardKind.IMPORTED.value,
            name=f"{page.name}（前端实现截屏）",
            status="candidate",
            image_path=str(impl_path),
            source_url=None,
            width=iw,
            height=ih,
            aspect_ratio=f"{iw}:{ih}",
            canvas_bg=None,
            prompt="live frontend implementation screenshot",
            x=0.0,
            y=0.0,
            metadata={"role": "implementation_screenshot"},
            created_at=design_board.created_at,
            page_id=page.id,
            style_id=design_board.style_id,
        )
        style, _ = self._resolve_style(project, None)
        engine = self.intelligence.create()
        verify_goal = (
            f"前端实现还原度验收：第 1 张为设计稿真源「{page.name}」，第 2 张为真实前端实现截屏。"
            "请严格比对配色、字号层级、布局对齐、卡片间距、关键组件与文案缺失。"
            + (f" 重点关注：{req.goal}" if req.goal else "")
        )
        ctx = self.context_compiler.for_flow_audit(
            project,
            style,
            [design_board, impl_board],
            [f"设计稿真源({design_board.name}) ==[视觉还原度比对]==> 前端实现截屏({impl_path.name})"],
            goal=verify_goal,
        )
        report = engine.audit_flow(ctx)
        all_issues = [
            *report.visual_consistency_issues,
            *report.navigation_and_data_gaps,
        ]
        recorded_ids: list[str] = []
        if req.record_critiques:
            for issue in all_issues[:6]:
                rev = self.repo.create_design_review(
                    project_id=project.id,
                    artboard_id=design_board.id,
                    page_id=page.id,
                    author="vlm",
                    kind="critique",
                    severity=issue.severity.value if hasattr(issue.severity, "value") else str(issue.severity),
                    status="open",
                    summary=f"[实现还原度] {issue.problem}",
                    rationale=issue.suggestion,
                )
                recorded_ids.append(rev.id)
        return {
            "engine": engine.name,
            "model": engine.model,
            "project_id": project.id,
            "page_id": page.id,
            "page_name": page.name,
            "design_artboard_id": design_board.id,
            "implementation_image": str(impl_path),
            "dimensions": {
                "design": [design_board.width, design_board.height],
                "implementation": [iw, ih],
            },
            "overall_score": report.overall_score,
            "summary": report.summary,
            "issues_count": len(all_issues),
            "issues": [i.model_dump(mode="json") for i in all_issues],
            "recorded_review_ids": recorded_ids,
        }

    def upsert_design_block(self, req: BlockUpsertRequest) -> DesignBlock:
        project = self.repo.get_project(req.project)
        ref_board: Artboard | None = None
        if req.reference_artboard:
            ref_board = self.repo.get_artboard(req.reference_artboard)
            if ref_board.project_id != project.id:
                raise ValueError("视觉真源画板不属于该项目")
        crop_path: str | None = None
        clean_bbox: dict[str, float] | None = None
        if req.crop_bbox and ref_board and ref_board.image_path and Path(ref_board.image_path).is_file():
            xp = max(0.0, min(99.0, float(req.crop_bbox.get("x_pct", 0.0))))
            yp = max(0.0, min(99.0, float(req.crop_bbox.get("y_pct", 0.0))))
            wp = max(1.0, min(100.0 - xp, float(req.crop_bbox.get("w_pct", 100.0))))
            hp = max(1.0, min(100.0 - yp, float(req.crop_bbox.get("h_pct", 100.0))))
            clean_bbox = {"x_pct": round(xp, 2), "y_pct": round(yp, 2), "w_pct": round(wp, 2), "h_pct": round(hp, 2)}
            with PILImage.open(ref_board.image_path) as img:
                iw, ih = img.size
                left = int(round(iw * xp / 100.0))
                top = int(round(ih * yp / 100.0))
                right = max(left + 16, min(iw, int(round(iw * (xp + wp) / 100.0))))
                bottom = max(top + 16, min(ih, int(round(ih * (yp + hp) / 100.0))))
                out_dir = self.paths.output / "blocks"
                out_dir.mkdir(parents=True, exist_ok=True)
                out_file = out_dir / f"blk_{uuid4().hex[:10]}.png"
                img.crop((left, top, right, bottom)).save(out_file, format="PNG")
                crop_path = str(out_file)
        return self.repo.upsert_design_block(
            project_id=project.id,
            block_id=req.block,
            name=req.name,
            category=req.category,
            description=req.description,
            bound_entities=list(req.bound_entities),
            slots=list(req.slots),
            variants=list(req.variants),
            states=list(req.states),
            usage_rules=req.usage_rules,
            reference_artboard_id=ref_board.id if ref_board else None,
            crop_bbox=clean_bbox,
            crop_image_path=crop_path,
            status=req.status,
        )

    def list_design_blocks(self, req: BlockListRequest) -> list[DesignBlock]:
        self.repo.get_project(req.project)
        return self.repo.list_design_blocks(req.project, status=req.status)

    def delete_design_block(self, req: BlockDeleteRequest) -> dict[str, Any]:
        self.repo.delete_design_block(req.block)
        return {"deleted": req.block}

    def record_design_review(self, req: ReviewRecordRequest) -> DesignReview:
        project = self.repo.get_project(req.project)
        artboard_id: str | None = None
        page_id: str | None = None
        if req.artboard:
            board = self.repo.get_artboard(req.artboard)
            if board.project_id != project.id:
                raise ValueError("关联画板不属于该项目")
            artboard_id = board.id
            if board.page_id:
                page_id = board.page_id
        if req.page:
            pages = self._ensure_pages(project)
            matched = self._resolve_page_ref(req.page, pages)
            if matched is None:
                raise ValueError(f"找不到关联页面: {req.page}")
            page_id = matched.id
        block_id: str | None = None
        if req.block:
            blk = self.repo.get_design_block(req.block)
            if blk.project_id != project.id:
                raise ValueError("关联业务块不属于该项目")
            block_id = blk.id
        # Decisions/preferences/directives are persisted as active (open) memory until superseded.
        return self.repo.create_design_review(
            project_id=project.id,
            summary=req.summary,
            artboard_id=artboard_id,
            page_id=page_id,
            block_id=block_id,
            author=req.author,
            kind=req.kind,
            severity=req.severity,
            status="open",
            rationale=req.rationale,
            x_pct=req.x_pct,
            y_pct=req.y_pct,
        )

    def list_design_reviews(self, req: ReviewListRequest) -> list[DesignReview]:
        self.repo.get_project(req.project)
        page_id = req.page
        if req.page and not req.page.startswith("pg_"):
            pages = self._ensure_pages(self.repo.get_project(req.project))
            matched = self._resolve_page_ref(req.page, pages)
            page_id = matched.id if matched else req.page
        return self.repo.list_design_reviews(
            req.project,
            status=req.status,
            kind=req.kind,
            artboard_id=req.artboard,
            page_id=page_id,
        )

    def resolve_design_review(self, req: ReviewResolveRequest) -> DesignReview:
        existing = self.repo.get_design_review(req.review)
        resolved_board_id: str | None = None
        if req.resolved_by_artboard:
            board = self.repo.get_artboard(req.resolved_by_artboard)
            if board.project_id != existing.project_id:
                raise ValueError("解决画板不属于该项目")
            resolved_board_id = board.id
        return self.repo.resolve_design_review(
            req.review,
            status=req.status,
            resolved_by_artboard_id=resolved_board_id,
            rationale=req.rationale,
        )
