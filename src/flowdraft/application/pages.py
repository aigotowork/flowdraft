"""StudioService mixin: Pages responsibilities."""

from __future__ import annotations

from ._common import *  # noqa: F401,F403


class PagesMixin:
    def upsert_page(self, req: PageUpsertRequest) -> Page:
        self.repo.get_project(req.project)
        page = self.repo.upsert_page(
            project_id=req.project,
            page_id=req.page,
            name=req.name,
            module=req.module,
            role=req.role,
            extent=req.extent.value,
            brief=req.brief,
            key_actions=list(req.key_actions),
            navigates_to=list(req.navigates_to),
            required_states=list(req.required_states),
            blueprint=req.blueprint.model_dump(mode="json") if req.blueprint else None,
        )
        self._sync_pages_from_artboards(req.project)
        return page

    def list_pages(self, req: PageListRequest) -> list[Page]:
        project = self.repo.get_project(req.project)
        return self._ensure_pages(project)

    def adopt_page(self, req: PageAdoptRequest) -> dict[str, Any]:
        """Adopt an artboard as the canonical primary version of a logical Page and re-target all incoming links."""
        board = self.repo.get_artboard(req.artboard)
        project = self.repo.get_project(board.project_id)
        pages = self._ensure_pages(project)

        page: Page | None = None
        if req.page:
            page = self.repo.get_page(req.page)
            if page.project_id != project.id:
                raise ValueError("页面不属于该项目")
        elif board.page_id:
            page = next((p for p in pages if p.id == board.page_id), None)
        if not page:
            page = self._match_page(board.name.split(" · ")[0].strip(), pages)
        if not page:
            page = self.repo.upsert_page(
                project_id=project.id,
                name=board.name.split(" · ")[0].strip() or board.name,
                module="核心模块",
                role=str((board.semantic or {}).get("screen_role") or "screen"),
                extent="scroll" if board.height > board.width * 2.1 else "viewport",
                brief=str((board.semantic or {}).get("summary") or ""),
                key_actions=[],
                navigates_to=[],
                required_states=["empty", "loading", "error"],
                primary_artboard_id=board.id,
            )

        old_primary_id = page.primary_artboard_id
        if old_primary_id and old_primary_id != board.id:
            try:
                old_board = self.repo.get_artboard(old_primary_id)
                if old_board.status != "archived":
                    self.repo.update_artboard(old_primary_id, status="archived")
            except KeyError:
                pass

        updated_board = self.repo.update_artboard(board.id, page_id=page.id, status="pinned")
        next_status = "approved" if req.approve else ("reviewed" if updated_board.semantic else "designed")
        updated_page = self.repo.set_page_primary(page.id, updated_board.id, status=next_status)

        # Auto-retarget all PrototypeLinks pointing to this logical Page (or old primary artboard)
        retargeted = 0
        for lnk in self.repo.list_prototype_links(project.id):
            matches_page = lnk.target_page_id == page.id
            matches_old = old_primary_id is not None and lnk.target_artboard_id == old_primary_id
            matches_name = (
                not lnk.target_page_id
                and lnk.target_screen_name
                and lnk.target_screen_name.strip().lower() == page.name.strip().lower()
            )
            if (matches_page or matches_old or matches_name) and lnk.source_artboard_id != updated_board.id:
                if lnk.target_artboard_id != updated_board.id or lnk.target_page_id != page.id:
                    self.repo.upsert_prototype_link(
                        project_id=project.id,
                        source_artboard_id=lnk.source_artboard_id,
                        target_artboard_id=updated_board.id,
                        hotspot_id=lnk.hotspot_id,
                        label=lnk.label,
                        trigger=lnk.trigger,
                        transition=lnk.transition,
                        x_pct=lnk.x_pct,
                        y_pct=lnk.y_pct,
                        w_pct=lnk.w_pct,
                        h_pct=lnk.h_pct,
                        target_screen_name=page.name,
                        target_page_id=page.id,
                    )
                    retargeted += 1

        self._sync_pages_from_artboards(project.id)
        needs_analysis = not bool(updated_board.semantic)
        return {
            "page": updated_page,
            "artboard": updated_board,
            "retargeted_links": retargeted,
            "needs_semantic_analysis": needs_analysis,
            "next_hint": (
                f"已采纳主版本，但画板 {updated_board.id} 尚未完成 VLM 热区解析，导出原型前请先调用 ai.analyze_artboard(artboard='{updated_board.id}', sync_links=True)。"
                if needs_analysis
                else ""
            ),
        }

    def plan_sitemap(self, req: PlanSiteMapRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        pages = self._ensure_pages(project)
        artboards = self.repo.list_artboards(project.id)
        engine = self.intelligence.create()
        ctx = self.context_compiler.for_sitemap(project, artboards, pages=pages, idea=req.idea)
        sitemap = engine.plan_sitemap(ctx)
        screen_pool = [b for b in artboards if b.kind in {"screen", "imported"} and b.status != "archived"]
        exploration_names = {
            b.name.strip().lower() for b in artboards if b.kind == "exploration" and b.status != "archived"
        }
        synced_nodes = []
        persisted_pages: list[Page] = []
        for node in sitemap.nodes:
            name_key = node.name.strip().lower()
            tid, _ = self._match_target_artboard(node.linked_artboard_id, node.name, screen_pool)
            existing = self._match_page(node.name, pages)
            if name_key in exploration_names and existing is None and not tid:
                # Exploration directions are visual references, never product pages.
                continue
            if req.sync_to_project:
                primary = existing.primary_artboard_id if (existing and existing.primary_artboard_id) else tid
                if existing and existing.status == "approved" and existing.primary_artboard_id == primary:
                    status = "approved"
                elif primary and any(b.id == primary and b.semantic for b in screen_pool):
                    status = "reviewed"
                elif primary:
                    status = "designed"
                else:
                    status = "planned"
                page = self.repo.upsert_page(
                    project_id=project.id,
                    name=node.name,
                    module=node.module,
                    role=node.role,
                    extent=node.extent.value,
                    brief=node.brief,
                    key_actions=list(node.key_actions),
                    navigates_to=list(node.navigates_to),
                    required_states=list(node.required_states),
                    primary_artboard_id=primary,
                    status=status,
                )
                persisted_pages.append(page)
                pages = [page if p.id == page.id else p for p in pages]
                if not any(p.id == page.id for p in pages):
                    pages.append(page)
                if primary and primary == tid:
                    board = next((b for b in screen_pool if b.id == tid), None)
                    if board and board.page_id != page.id:
                        self.repo.update_artboard(tid, page_id=page.id)
                synced_nodes.append(
                    node.model_copy(update={"id": page.id, "linked_artboard_id": page.primary_artboard_id, "status": page.status})
                )
            else:
                status = (
                    "reviewed"
                    if (tid and any(b.id == tid and b.semantic for b in screen_pool))
                    else ("designed" if tid else "planned")
                )
                synced_nodes.append(node.model_copy(update={"linked_artboard_id": tid, "status": status}))
        sitemap = sitemap.model_copy(update={"nodes": synced_nodes})
        if req.sync_to_project:
            self._sync_pages_from_artboards(project.id)
            persisted_pages = self.repo.list_pages(project.id)
            project = self.repo.get_project(project.id)
        return {
            "engine": engine.name,
            "model": engine.model,
            "sitemap": sitemap,
            "pages": persisted_pages,
            "project": self._project_view(project),
        }

    @staticmethod
    def _match_page(name: str | None, pages: list[Page]) -> Page | None:
        """Exact logical page match (case-insensitive). No fuzzy rebinding: 今日概览 never binds to 今日概览详情."""
        if not name or not pages:
            return None
        norm = name.strip().lower()
        for p in pages:
            if p.name.strip().lower() == norm:
                return p
        return None

    def _auto_bind_screen_to_page(self, board: Artboard) -> Artboard:
        project = self.repo.get_project(board.project_id)
        pages = self._ensure_pages(project)
        page = self._match_page(board.name, pages)
        if not page:
            return board
        updated = self.repo.update_artboard(board.id, page_id=page.id)
        if not page.primary_artboard_id:
            self.repo.set_page_primary(page.id, updated.id, status="designed")
            updated = self.repo.update_artboard(updated.id, status="pinned")
        return updated

    def _reconcile_unresolved_links(self, project_id: str) -> int:
        """Bind unresolved links once an exact-named product screen exists or the target Page has a primary."""
        project = self.repo.get_project(project_id)
        pages = self._ensure_pages(project)
        boards = [
            b
            for b in self.repo.list_artboards(project_id)
            if b.kind in {"screen", "state", "imported"} and b.status != "archived"
        ]
        primaries = {p.primary_artboard_id for p in pages if p.primary_artboard_id}
        links = self.repo.list_prototype_links(project_id)
        bound = 0
        for lnk in links:
            if lnk.target_artboard_id or not (lnk.target_screen_name or lnk.target_page_id):
                continue
            page = next((p for p in pages if p.id == lnk.target_page_id), None) if lnk.target_page_id else self._match_page(lnk.target_screen_name, pages)
            tid: str | None = None
            tname = lnk.target_screen_name
            if page and page.primary_artboard_id and page.primary_artboard_id != lnk.source_artboard_id:
                tid, tname = page.primary_artboard_id, page.name
            elif lnk.target_screen_name:
                norm = lnk.target_screen_name.strip().lower()
                candidates = sorted(
                    [b for b in boards if b.id != lnk.source_artboard_id],
                    key=lambda b: (0 if b.id in primaries else 1, b.created_at),
                )
                for b in candidates:
                    if b.name.strip().lower() == norm:
                        tid, tname = b.id, b.name
                        break
            if tid:
                self.repo.upsert_prototype_link(
                    project_id=project_id,
                    source_artboard_id=lnk.source_artboard_id,
                    target_artboard_id=tid,
                    hotspot_id=lnk.hotspot_id,
                    label=lnk.label,
                    trigger=lnk.trigger,
                    transition=lnk.transition,
                    x_pct=lnk.x_pct,
                    y_pct=lnk.y_pct,
                    w_pct=lnk.w_pct,
                    h_pct=lnk.h_pct,
                    target_screen_name=tname,
                    target_page_id=page.id if page else lnk.target_page_id,
                )
                bound += 1
        return bound

    def resync_pages(self, project_id: str) -> dict[str, int]:
        """Public maintenance entry: re-align Page primaries, exact-name bindings and unresolved link targets."""
        pages = self._sync_pages_from_artboards(project_id)
        bound = self._reconcile_unresolved_links(project_id)
        return {"pages": len(pages), "reconciled_links": bound}

    def _sync_pages_from_artboards(self, project_id: str) -> list[Page]:
        """Keep Page rows aligned with their primary artboards. product_spec.site_map is a read-only projection."""
        project = self.repo.get_project(project_id)
        pages = self._ensure_pages(project)
        all_boards = self.repo.list_artboards(project_id)
        screens = [b for b in all_boards if b.kind in {"screen", "imported"}]
        screen_by_id = {b.id: b for b in screens}
        for p in pages:
            tid = p.primary_artboard_id if (p.primary_artboard_id in screen_by_id) else None
            if not tid and not p.primary_artboard_id:
                # Only exact-name product screens can become the first primary of an undesigned Page.
                candidates = [
                    b for b in screens
                    if b.status != "archived" and (b.page_id is None or b.page_id == p.id)
                ]
                tid, _ = self._match_target_artboard(None, p.name, candidates)
            prim = screen_by_id.get(tid) if tid else None
            if prim and (prim.page_id is None or prim.page_id == p.id):
                if prim.page_id is None:
                    self.repo.update_artboard(prim.id, page_id=p.id)
                if prim.status not in {"pinned", "archived"}:
                    self.repo.update_artboard(prim.id, status="pinned")
            if p.status == "approved" and tid and tid == p.primary_artboard_id:
                next_status = "approved"
            elif prim and prim.semantic:
                next_status = "reviewed"
            elif tid:
                next_status = "designed"
            else:
                next_status = "planned"
            if tid != p.primary_artboard_id or next_status != p.status:
                self.repo.set_page_primary(p.id, tid, status=next_status)
        return self.repo.list_pages(project_id)
