"""StudioService mixin: Flow responsibilities."""

from __future__ import annotations

from ._common import *  # noqa: F401,F403


class FlowMixin:
    def _build_flow(
        self,
        project: Project,
        pages: list[Page],
        artboards: list[Artboard],
        links: list[PrototypeLink],
        *,
        entry_artboard: str | None = None,
    ) -> dict[str, Any]:
        """Primary-driven prototype graph: Page primaries + derived states + link-reachable product screens.

        Iteration candidates, exploration boards, sheets and archived boards never appear in the flow.
        """
        live = [b for b in artboards if b.status != "archived"]
        by_id = {b.id: b for b in live}
        page_by_id = {p.id: p for p in pages}
        product_kinds = {"screen", "state", "imported"}
        included: dict[str, Artboard] = {}
        order: list[str] = []

        def add(board: Artboard | None) -> bool:
            if board is None or board.id in included or board.status == "archived":
                return False
            if board.kind not in product_kinds:
                return False
            included[board.id] = board
            order.append(board.id)
            return True

        primary_ids: set[str] = set()
        for p in pages:
            prim = by_id.get(p.primary_artboard_id) if p.primary_artboard_id else None
            if prim and add(prim):
                primary_ids.add(prim.id)
            if prim:
                for b in live:
                    if b.kind == "state" and (b.parent_id == prim.id or (b.page_id == p.id and b.parent_id in (None, prim.id))):
                        add(b)

        # Link closure: include product screens/states reachable from included sources.
        changed = True
        while changed:
            changed = False
            for lnk in links:
                if lnk.source_artboard_id not in included:
                    continue
                tgt = by_id.get(lnk.target_artboard_id) if lnk.target_artboard_id else None
                if tgt is not None and add(tgt):
                    changed = True
                if tgt is None and lnk.target_page_id:
                    tp = page_by_id.get(lnk.target_page_id)
                    if tp and tp.primary_artboard_id and add(by_id.get(tp.primary_artboard_id)):
                        changed = True

        screens = [included[i] for i in order]
        included_ids = set(order)
        flow_links: list[PrototypeLink] = []
        unresolved: list[str] = []
        for lnk in links:
            if lnk.source_artboard_id not in included_ids:
                continue
            tid = lnk.target_artboard_id
            if tid and tid not in included_ids:
                normalized: str | None = None
                tgt = by_id.get(tid)
                if tgt and tgt.page_id:
                    tp = page_by_id.get(tgt.page_id)
                    if tp and tp.primary_artboard_id in included_ids and tp.primary_artboard_id != lnk.source_artboard_id:
                        normalized = tp.primary_artboard_id
                if normalized is None and lnk.target_page_id:
                    tp = page_by_id.get(lnk.target_page_id)
                    if tp and tp.primary_artboard_id in included_ids:
                        normalized = tp.primary_artboard_id
                tid = normalized
            if tid == lnk.source_artboard_id:
                tid = None
            normalized_link = lnk if tid == lnk.target_artboard_id else replace(lnk, target_artboard_id=tid)
            flow_links.append(normalized_link)
            if not normalized_link.target_artboard_id and normalized_link.target_screen_name:
                if normalized_link.target_screen_name not in unresolved:
                    unresolved.append(normalized_link.target_screen_name)

        entry: Artboard | None = None
        if entry_artboard and entry_artboard in included_ids:
            entry = included[entry_artboard]
        if entry is None:
            home_page = next(
                (p for p in pages if p.role == "home" and p.primary_artboard_id in included_ids), None
            ) or next(
                (p for p in pages if p.name == "今日概览" and p.primary_artboard_id in included_ids), None
            )
            if home_page is not None:
                entry = included[home_page.primary_artboard_id]
        if entry is None:
            entry = next((included[i] for i in order if included[i].kind == "screen"), None) or (
                screens[0] if screens else None
            )

        unresolved_details: list[dict[str, Any]] = []
        seen_missing: set[str] = set()
        for lnk in flow_links:
            if not lnk.target_artboard_id and lnk.target_screen_name and lnk.target_screen_name not in seen_missing:
                seen_missing.add(lnk.target_screen_name)
                unresolved_details.append({
                    "name": lnk.target_screen_name,
                    "source_artboard_id": lnk.source_artboard_id,
                    "triggered_by": lnk.label,
                })
        return {
            "entry_artboard_id": entry.id if entry else None,
            "screens": screens,
            "links": flow_links,
            "unresolved_screens": unresolved,
            "unresolved_details": unresolved_details,
        }

    def prototype_flow(self, req: PrototypeFlowRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        pages = self._ensure_pages(project)
        artboards = self.repo.list_artboards(project.id)
        links = self.repo.list_prototype_links(project.id)
        flow = self._build_flow(project, pages, artboards, links, entry_artboard=req.entry_artboard)
        flow["project"] = self._project_view(project)
        return flow

    def export_prototype(self, req: PrototypeExportRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        pages = self._ensure_pages(project)
        artboards = self.repo.list_artboards(project.id)
        links = self.repo.list_prototype_links(project.id)
        flow = self._build_flow(project, pages, artboards, links, entry_artboard=req.entry_artboard)
        style, _ = self._resolve_style(project, None)
        screens = flow["screens"]
        if not screens:
            raise ValueError("项目中暂无可导出的原型页面（需先生成并绑定页面主画板）")
        export_id = f"proto_{uuid4().hex[:10]}"
        export_dir = self.paths.export_dir(export_id)
        flows = self.repo.list_user_flows(project.id)
        blocks = self.repo.list_design_blocks(project.id)
        reviews = self.repo.list_design_reviews(project.id)
        lint_report = DesignLinter().lint(project, pages, flows).to_dict()
        res = HandoffExporter().export(
            project=project,
            style=style,
            screens=screens,
            links=flow["links"],
            entry_artboard_id=flow["entry_artboard_id"],
            export_dir=export_dir,
            pages=pages,
            flows=flows,
            lint_report=lint_report,
            blocks=blocks,
            reviews=reviews,
        )
        res["export_id"] = export_id
        res["prototype_url"] = f"/files/export/{export_id}/prototype.html"
        res["tokens_css_url"] = f"/files/export/{export_id}/design-tokens.css"
        res["tokens_w3c_url"] = f"/files/export/{export_id}/tokens.w3c.json"
        res["theme_tailwind_url"] = f"/files/export/{export_id}/theme.tailwind.css"
        res["design_ir_ts_url"] = f"/files/export/{export_id}/design-ir.d.ts"
        res["design_system_url"] = f"/files/export/{export_id}/design-system.html"
        res["handoff_url"] = f"/files/export/{export_id}/handoff.json"
        self.repo.record_deliverable(
            project_id=project.id,
            kind="prototype",
            export_id=export_id,
            format="prototype",
            path=res["html_path"],
            manifest_path=res["handoff_path"],
            summary={
                "prototype_url": res["prototype_url"],
                "tokens_css_url": res["tokens_css_url"],
                "tokens_w3c_url": res["tokens_w3c_url"],
                "theme_tailwind_url": res["theme_tailwind_url"],
                "design_ir_ts_url": res["design_ir_ts_url"],
                "design_system_url": res["design_system_url"],
                "handoff_url": res["handoff_url"],
                "screen_count": res["screen_count"],
                "link_count": res["link_count"],
            },
        )
        return res

    def upsert_prototype_link(self, req: PrototypeLinkUpsertRequest) -> PrototypeLink:
        project = self.repo.get_project(req.project)
        pages = self._ensure_pages(project)
        src = self.repo.get_artboard(req.source_artboard)
        if src.project_id != project.id:
            raise ValueError("源画板不属于该项目")
        target_name = req.target_screen_name
        target_page_id: str | None = None
        if req.target_artboard:
            tgt = self.repo.get_artboard(req.target_artboard)
            if tgt.project_id != project.id:
                raise ValueError("目标画板不属于该项目")
            target_name = target_name or tgt.name
            target_page_id = tgt.page_id
        if not target_page_id and target_name:
            mp = self._match_page(target_name, pages)
            if mp:
                target_page_id = mp.id
        hotspot_id = req.hotspot_id or f"hs_{uuid4().hex[:8]}"
        return self.repo.upsert_prototype_link(
            project_id=project.id,
            source_artboard_id=src.id,
            target_artboard_id=req.target_artboard,
            hotspot_id=hotspot_id,
            label=req.label,
            trigger=req.trigger.value,
            transition=req.transition.value,
            x_pct=req.x_pct,
            y_pct=req.y_pct,
            w_pct=req.w_pct,
            h_pct=req.h_pct,
            target_screen_name=target_name,
            target_page_id=target_page_id,
        )

    def delete_prototype_link(self, req: PrototypeLinkDeleteRequest) -> dict[str, Any]:
        self.repo.delete_prototype_link(req.link)
        return {"deleted": req.link}

    def _resolve_page_ref(self, ref: str | None, pages: list[Page]) -> Page | None:
        if not ref or not ref.strip():
            return None
        key = ref.strip()
        exact_id = next((p for p in pages if p.id == key), None)
        if exact_id:
            return exact_id
        return self._match_page(key, pages)

    def upsert_user_flow(self, req: FlowUpsertRequest) -> UserFlow:
        project = self.repo.get_project(req.project)
        pages = self._ensure_pages(project)
        entry = self._resolve_page_ref(req.entry_page, pages) if req.entry_page else None
        if req.entry_page and entry is None:
            raise ValueError(f"找不到入口页面: {req.entry_page}")
        transitions_payload: list[dict[str, Any]] | None = None
        if req.transitions is not None:
            transitions_payload = []
            for idx, tr in enumerate(req.transitions):
                src = self._resolve_page_ref(tr.source_page, pages)
                if src is None:
                    raise ValueError(f"流转源页面不存在: {tr.source_page}")
                tgt = self._resolve_page_ref(tr.target_page, pages) if tr.target_page else None
                if tr.target_page and tgt is None:
                    raise ValueError(f"流转目标页面不存在: {tr.target_page}")
                transitions_payload.append(
                    {
                        "id": tr.id,
                        "source_page_id": src.id,
                        "target_page_id": tgt.id if tgt else None,
                        "action_label": tr.action_label,
                        "trigger": tr.trigger.value,
                        "source_state_key": tr.source_state_key,
                        "target_state_key": tr.target_state_key,
                        "condition": tr.condition,
                        "data_payload": list(tr.data_payload),
                        "transition_kind": tr.transition_kind.value,
                        "order_index": idx,
                    }
                )
            if entry is None and transitions_payload:
                entry = self._resolve_page_ref(transitions_payload[0]["source_page_id"], pages)
        return self.repo.upsert_user_flow(
            project_id=project.id,
            flow_id=req.flow,
            name=req.name,
            goal=req.goal,
            persona=req.persona,
            priority=req.priority,
            entry_page_id=entry.id if entry else None,
            transitions=transitions_payload,
        )

    def list_user_flows(self, req: FlowListRequest) -> list[UserFlow]:
        self.repo.get_project(req.project)
        return self.repo.list_user_flows(req.project)

    def delete_user_flow(self, req: FlowDeleteRequest) -> dict[str, Any]:
        self.repo.delete_user_flow(req.flow)
        return {"deleted": req.flow}

    def lint_design(self, req: DesignLintRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        pages = self._ensure_pages(project)
        flows = self.repo.list_user_flows(project.id)
        report = DesignLinter().lint(project, pages, flows)
        return {"project": project.id, **report.to_dict()}

    def resolve_unresolved_links(self, req: PrototypeLinkResolveRequest) -> dict[str, Any]:
        """Make hotspots whose target screen does not exist actionable: create planned Pages or unbind them."""
        project = self.repo.get_project(req.project)
        pages = self._ensure_pages(project)
        links = self.repo.list_prototype_links(project.id)
        wanted = {t.strip().lower() for t in req.targets if str(t).strip()}
        unresolved = [
            lnk
            for lnk in links
            if not lnk.target_artboard_id
            and not lnk.target_page_id
            and lnk.target_screen_name
            and (not wanted or lnk.target_screen_name.strip().lower() in wanted)
        ]
        names: list[str] = []
        for lnk in unresolved:
            name = lnk.target_screen_name.strip()
            if name and name.lower() not in {n.lower() for n in names}:
                names.append(name)
        created_pages: list[Page] = []
        removed = 0
        if req.mode == "unbind":
            for lnk in unresolved:
                self.repo.delete_prototype_link(lnk.id)
                removed += 1
            return {
                "mode": req.mode,
                "targets": names,
                "created_pages": [],
                "bound_links": 0,
                "removed_links": removed,
            }
        for name in names:
            existing = self._match_page(name, pages)
            if existing is not None:
                continue
            triggers = sorted({lnk.label for lnk in unresolved if lnk.target_screen_name.strip().lower() == name.lower()})
            page = self.repo.upsert_page(
                project_id=project.id,
                name=name,
                module="待梳理",
                role="screen",
                extent="viewport",
                brief=f"由原型热区（{'、'.join(triggers[:2]) or '跳转'}）发现并补建的跳转目标页",
                key_actions=[],
                navigates_to=[],
                required_states=["empty", "loading", "error"],
            )
            created_pages.append(page)
            pages.append(page)
        bound = self._reconcile_unresolved_links(project.id)
        return {
            "mode": req.mode,
            "targets": names,
            "created_pages": created_pages,
            "bound_links": bound,
            "removed_links": removed,
        }

    @staticmethod
    def _match_target_artboard(
        target_id: str | None,
        target_name: str | None,
        siblings: list[Artboard],
    ) -> tuple[str | None, str | None]:
        by_id = {b.id: b for b in siblings}
        if target_id and target_id in by_id:
            return target_id, target_name or by_id[target_id].name
        if target_name:
            norm = target_name.strip().lower()
            for b in siblings:
                if b.name.strip().lower() == norm:
                    return b.id, b.name
        return None, target_name
