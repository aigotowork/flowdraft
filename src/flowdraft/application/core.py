"""StudioService mixin: Core responsibilities."""

from __future__ import annotations

from ._common import *  # noqa: F401,F403


class CoreMixin:
    def __init__(
        self,
        repository: WorkspaceRepository,
        providers: ProviderFactory,
        vision: VisionEnginePort | None = None,
        intelligence: IntelligenceFactory | None = None,
    ):
        self.repo = repository
        self.providers = providers
        self.vision = vision or VisionEngineFactory.create()
        self.intelligence = intelligence or IntelligenceProviderFactory()
        self.compiler = PromptCompiler()
        self.context_compiler = DesignContextCompiler()
        self.paths = WorkspacePaths.resolve().ensure()

    def playbook(self) -> dict[str, Any]:
        return PLAYBOOK

    def create_project(self, req: ProjectCreate) -> Project:
        proj = self.repo.create_project(
            req.name,
            req.brief,
            req.platform.value,
            list(req.constraints),
            product_spec=req.product_spec,
        )
        if req.product_spec:
            pages = self._hydrate_pages_from_spec(proj.id, req.product_spec)
            self._hydrate_flows_from_spec(proj.id, req.product_spec, pages)
        return self._project_view(proj)

    def list_projects(self) -> list[Project]:
        return [self._project_view(p) for p in self.repo.list_projects()]

    def _project_view(self, project: Project) -> Project:
        """Read-only view where product_spec.site_map is projected from the first-class Page table (never written back)."""
        spec = project.product_spec
        if spec is None:
            return project
        pages = self.repo.list_pages(project.id)
        if not pages:
            return project
        projected = [
            {
                "id": p.id,
                "name": p.name,
                "module": p.module,
                "role": p.role,
                "extent": p.extent,
                "brief": p.brief,
                "key_actions": list(p.key_actions),
                "navigates_to": list(p.navigates_to),
                "required_states": list(p.required_states),
                "linked_artboard_id": p.primary_artboard_id,
                "status": p.status,
            }
            for p in pages
        ]
        return replace(project, product_spec={**spec, "site_map": projected})

    def _ensure_pages(self, project: Project) -> list[Page]:
        pages = self.repo.list_pages(project.id)
        if not pages and project.product_spec and project.product_spec.get("site_map"):
            pages = self._hydrate_pages_from_spec(project.id, project.product_spec)
        return pages

    def _hydrate_pages_from_spec(self, project_id: str, spec: dict[str, Any]) -> list[Page]:
        nodes = spec.get("site_map") or []
        if not nodes:
            return self.repo.list_pages(project_id)
        artboards = self.repo.list_artboards(project_id)
        screen_pool = [b for b in artboards if b.kind in {"screen", "imported"} and not b.is_archived]
        exploration_names = {b.name.strip().lower() for b in artboards if b.kind == "exploration"}
        existing_by_name = {p.name.strip().lower(): p for p in self.repo.list_pages(project_id)}
        for node in nodes:
            if not isinstance(node, dict) or not node.get("name"):
                continue
            name = str(node["name"]).strip()
            tid, _ = self._match_target_artboard(node.get("linked_artboard_id"), name, screen_pool)
            existing = existing_by_name.get(name.lower())
            if not tid and not existing and name.lower() in exploration_names:
                # Legacy specs that captured exploration directions are not product pages.
                continue
            primary = existing.primary_artboard_id if (existing and existing.is_designed) else tid
            if existing and existing.is_approved and existing.primary_artboard_id == primary:
                status = "approved"
            elif primary and any(b.id == primary and b.semantic for b in screen_pool):
                status = "reviewed"
            elif primary:
                status = "designed"
            else:
                status = "planned"
            initial_bp = existing.blueprint if existing else None
            if not initial_bp:
                role_str = str(node.get("role") or "screen")
                role_low = role_str.strip().lower()
                surface = role_low if role_low in {"modal", "bottom_sheet", "drawer", "immersive"} else "screen"
                shells = [sh for sh in (spec.get("navigation_shells") or []) if isinstance(sh, dict)]
                shell_id: str | None = None
                active_nav: str | None = None
                forbidden: list[str] = []
                norm_name = name.strip().lower()
                for sh in shells:
                    for it in sh.get("items") or []:
                        if not isinstance(it, dict):
                            continue
                        tgt = str(it.get("target_screen") or "").strip().lower()
                        lbl = str(it.get("label") or "").strip()
                        if (tgt and tgt == norm_name) or (lbl and lbl.lower() == norm_name):
                            shell_id = str(sh.get("id") or sh.get("name") or "") or None
                            active_nav = lbl or name
                            break
                    if shell_id:
                        break
                if not shell_id and any(sh.get("pattern", "tab_bar") == "tab_bar" for sh in shells):
                    if surface != "screen" or role_low in {"detail", "form"}:
                        forbidden = ["bottom tab bar"]
                initial_bp = {
                    "surface_type": surface,
                    "shell_id": shell_id,
                    "active_nav_item": active_nav,
                    "forbidden_elements": forbidden,
                }
            page = self.repo.upsert_page(
                project_id=project_id,
                name=name,
                module=str(node.get("module") or "核心模块"),
                role=str(node.get("role") or "screen"),
                extent=str(node.get("extent") or "viewport"),
                brief=str(node.get("brief") or ""),
                key_actions=[str(x) for x in (node.get("key_actions") or [])],
                navigates_to=[str(x) for x in (node.get("navigates_to") or [])],
                required_states=[str(x) for x in (node.get("required_states") or ["empty", "loading", "error"])],
                primary_artboard_id=primary,
                status=status,
                blueprint=initial_bp,
            )
            existing_by_name[page.name.lower()] = page
            if tid:
                board = next((b for b in screen_pool if b.id == tid), None)
                if board and not board.page_id:
                    self.repo.update_artboard(board.id, page_id=page.id)
        return self.repo.list_pages(project_id)

    def _hydrate_flows_from_spec(self, project_id: str, spec: dict[str, Any], pages: list[Page]) -> list[UserFlow]:
        """Auto-bootstrap first-class UserFlows from ProductSpec.journeys when none exist yet."""
        existing = self.repo.list_user_flows(project_id)
        if existing:
            return existing
        journeys = spec.get("journeys") or []
        if not journeys or not pages:
            return existing
        page_by_name = {p.name.strip().lower(): p for p in pages if p.name and p.name.strip()}
        created: list[UserFlow] = []
        for idx, j in enumerate(journeys):
            if not isinstance(j, dict) or not j.get("name"):
                continue
            steps = [str(s).strip() for s in (j.get("steps") or []) if str(s).strip()]
            matched: list[Page] = []
            for step in steps:
                p = page_by_name.get(step.lower())
                if p is None:
                    p = next((cand for cname, cand in page_by_name.items() if cname in step.lower()), None)
                if p and (not matched or matched[-1].id != p.id):
                    matched.append(p)
            # Never start a cross-module bootstrapped UserFlow on an overlay (modal/bottom_sheet/drawer).
            while len(matched) > 1:
                bp0 = matched[0].blueprint_model()
                if (bp0 and bp0.surface_type in {"modal", "bottom_sheet", "drawer"}) or matched[0].role.lower() in {"modal", "bottom_sheet", "drawer"}:
                    matched.pop(0)
                else:
                    break
            if not matched:
                continue
            transitions = [
                {
                    "source_page_id": matched[i].id,
                    "target_page_id": matched[i + 1].id,
                    "action_label": f"前往「{matched[i + 1].name}」",
                    "trigger": "tap",
                    "transition_kind": "push",
                    "order_index": i,
                }
                for i in range(len(matched) - 1)
            ]
            flow = self.repo.upsert_user_flow(
                project_id=project_id,
                name=str(j["name"]).strip(),
                goal=str(j.get("goal") or "").strip(),
                priority="P0" if idx == 0 else "P1",
                entry_page_id=matched[0].id,
                transitions=transitions,
            )
            created.append(flow)
            # Align source pages' navigates_to with bootstrapped journey transitions so initial design.lint is clean.
            for i in range(len(matched) - 1):
                src_p = self.repo.get_page(matched[i].id)
                tgt_name = matched[i + 1].name
                if not any(n.strip().lower() == tgt_name.strip().lower() for n in src_p.navigates_to):
                    self.repo.upsert_page(
                        project_id=project_id,
                        page_id=src_p.id,
                        name=src_p.name,
                        module=src_p.module,
                        role=src_p.role,
                        extent=src_p.extent,
                        brief=src_p.brief,
                        key_actions=list(src_p.key_actions),
                        navigates_to=[*src_p.navigates_to, tgt_name],
                        required_states=list(src_p.required_states),
                    )
        return created

    def snapshot(self, project_id: str) -> WorkspaceSnapshot:
        project = self.repo.get_project(project_id)
        pages = self._ensure_pages(project)
        flows = self.repo.list_user_flows(project_id)
        blocks = self.repo.list_design_blocks(project_id)
        reviews = self.repo.list_design_reviews(project_id)
        return WorkspaceSnapshot(
            project=self._project_view(project),
            styles=tuple(self.repo.list_styles(project_id)),
            artboards=tuple(self.repo.list_artboards(project_id)),
            assets=tuple(self.repo.list_assets(project_id)),
            jobs=tuple(self.repo.list_jobs(project_id)),
            links=tuple(self.repo.list_prototype_links(project_id)),
            pages=tuple(pages),
            deliverables=tuple(self.repo.list_deliverables(project_id)),
            flows=tuple(flows),
            blocks=tuple(blocks),
            reviews=tuple(reviews),
        )

    def project_summary(self, req: ProjectSummaryRequest) -> dict[str, Any]:
        """Compact, high-signal project digest + Readiness gates (G1-G5) with executable NextActions."""
        project = self.repo.get_project(req.project)
        pages = self._ensure_pages(project)
        styles = self.repo.list_styles(req.project)
        artboards = self.repo.list_artboards(req.project)
        assets = self.repo.list_assets(req.project)
        links = self.repo.list_prototype_links(req.project)
        deliverables = self.repo.list_deliverables(req.project)
        jobs = self.repo.list_jobs(req.project)
        flows = self.repo.list_user_flows(req.project)
        blocks = self.repo.list_design_blocks(req.project)
        reviews = self.repo.list_design_reviews(req.project)
        lint_report = DesignLinter().lint(project, pages, flows)

        active_style = next((s for s in styles if project.is_active_style(s.id)), None)
        board_by_id = {b.id: b for b in artboards}

        flow = self._build_flow(project, pages, artboards, links)

        states_by_page: dict[str, int] = {}
        states_by_parent: dict[str, int] = {}
        for b in artboards:
            if b.kind == ArtboardKind.STATE.value and not b.is_archived:
                if b.page_id:
                    states_by_page[b.page_id] = states_by_page.get(b.page_id, 0) + 1
                if b.parent_id:
                    states_by_parent[b.parent_id] = states_by_parent.get(b.parent_id, 0) + 1

        # Candidate versions already rendered in the active style: the cheapest way to clear a drifted page.
        active_candidates: dict[str, list[str]] = {}
        if active_style:
            for b in artboards:
                if (
                    b.kind == ArtboardKind.SCREEN.value
                    and b.status == "candidate"
                    and b.style_id == active_style.id
                    and b.page_id
                ):
                    active_candidates.setdefault(b.page_id, []).append(b.id)

        style_drift: list[dict[str, Any]] = []
        page_items = []
        for p in pages:
            prim = board_by_id.get(p.primary_artboard_id) if p.primary_artboard_id else None
            st_count = max(states_by_page.get(p.id, 0), states_by_parent.get(p.primary_artboard_id or "", 0))
            if active_style and prim and prim.style_id != active_style.id:
                style_drift.append({
                    "page_id": p.id,
                    "page_name": p.name,
                    "artboard_id": prim.id,
                    "artboard_style_id": prim.style_id,
                    "active_candidates": active_candidates.get(p.id, [])[:4],
                })
            page_items.append({
                "id": p.id,
                "name": p.name,
                "module": p.module,
                "status": p.status,
                "extent": p.extent,
                "primary_artboard_id": p.primary_artboard_id,
                "style_id": prim.style_id if prim else None,
                "state_count": st_count,
                "required_states": list(p.required_states),
            })

        sitemap_summary = {
            "total": len(pages),
            "approved": sum(1 for p in pages if p.is_approved),
            "reviewed": sum(1 for p in pages if p.status == "reviewed"),
            "designed": sum(1 for p in pages if p.status == "designed"),
            "planned": sum(1 for p in pages if p.status == "planned"),
            "nodes": page_items,
        }

        readiness = ProjectReadinessEvaluator().evaluate(
            project=project,
            pages=pages,
            styles=styles,
            active_style=active_style,
            artboards=artboards,
            links=links,
            assets=assets,
            deliverables=deliverables,
            flow=flow,
            style_drift=style_drift,
            flows=flows,
            lint_report=lint_report,
        )

        # Board digest: bounded by logical structure, never by the number of historic/candidate versions.
        # Keep pinned/primary/anchor boards plus every board a gate references in evidence or next actions.
        referenced_ids: set[str] = set()

        def _collect_board_refs(value: Any) -> None:
            if isinstance(value, str):
                if value in board_by_id:
                    referenced_ids.add(value)
            elif isinstance(value, dict):
                for item in value.values():
                    _collect_board_refs(item)
            elif isinstance(value, (list, tuple)):
                for item in value:
                    _collect_board_refs(item)

        for gate in readiness.gates:
            _collect_board_refs(gate.evidence)
            for action in gate.next_actions:
                _collect_board_refs(action.payload)
        structural_ids = {
            b.id
            for b in artboards
            if b.is_pinned
            or (b.kind == ArtboardKind.EXPLORATION.value and not b.is_archived)
        }
        structural_ids.update(p.primary_artboard_id for p in pages if p.is_designed)
        if active_style and active_style.anchor_artboard_id:
            structural_ids.add(active_style.anchor_artboard_id)
        sheet_kinds = {ArtboardKind.EXPLORE_SHEET.value, ArtboardKind.FLOW_SHEET.value, ArtboardKind.ASSET_SHEET.value}
        visible_boards = [b for b in artboards if req.include_sheets or b.kind not in sheet_kinds]
        digest_boards = [
            b for b in visible_boards if b.is_pinned or b.id in structural_ids or b.id in referenced_ids
        ]
        board_items = [
            {
                "id": b.id,
                "kind": b.kind,
                "name": b.name,
                "status": b.status,
                "page_id": b.page_id,
                "image_url": f"/files/artboard/{b.id}" if b.image_path else None,
                "score": b.critique_score,
            }
            for b in digest_boards
        ]

        cat_counts: dict[str, int] = {}
        for a in assets:
            cat_counts[a.category] = cat_counts.get(a.category, 0) + 1

        active_jobs = [
            {
                "id": j.id,
                "operation": j.operation,
                "status": j.effective_status,
                "created_at": j.created_at,
            }
            for j in jobs
            if j.is_active
        ]
        quality_warnings = list(readiness.gate("G3").evidence.get("quality_warnings") or [])
        design_memory_digest = {
            "blocks_total": len(blocks),
            "canonical_blocks": sum(1 for b in blocks if b.status == "canonical"),
            "open_critiques": sum(1 for r in reviews if r.status == "open" and r.kind == "critique"),
            "active_decisions": sum(1 for r in reviews if r.status == "open" and r.kind in {"decision", "preference", "directive"}),
        }
        staleness_report = DesignStalenessAnalyzer().analyze(
            project=project,
            pages=pages,
            artboards=artboards,
            active_style=active_style,
            blocks=blocks,
            reviews=reviews,
        )
        staleness_compact = {
            "stale_count": staleness_report.stale_count,
            "fresh_count": staleness_report.fresh_count,
            "stale_artboard_ids": [it.artboard_id for it in staleness_report.items[:12]],
        }

        if req.detail == "index":
            # Bound sitemap nodes in index mode (designed + first unplanned up to 12) to guarantee <4KB on 20+ page products.
            designed_nodes = [item for item in page_items if item["primary_artboard_id"]]
            planned_nodes = [item for item in page_items if not item["primary_artboard_id"]]
            selected_nodes = [*designed_nodes, *planned_nodes][:12]
            index_nodes = [
                {
                    "id": item["id"],
                    "name": item["name"],
                    "status": item["status"],
                    "primary_artboard_id": item["primary_artboard_id"],
                }
                for item in selected_nodes
            ]
            omitted_nodes = max(0, len(page_items) - len(index_nodes))
            compact_readiness = {
                "completion": readiness.completion,
                "current_stage": readiness.current_stage,
                "gates": [
                    {"key": g.key, "title": g.title, "status": g.status, "summary": g.summary}
                    for g in readiness.gates
                ],
            }
            compact_warnings = [
                {
                    "page_id": w.get("page_id"),
                    "page_name": w.get("page_name"),
                    "artboard_id": w.get("artboard_id"),
                    "score": w.get("score"),
                    "high_issues_count": w.get("high_issues_count", 0),
                }
                for w in quality_warnings[:3]
            ]
            return {
                "project": {
                    "id": project.id,
                    "name": project.name,
                    "platform": project.platform,
                    "has_product_spec": project.has_product_spec,
                },
                "active_style": {
                    "id": active_style.id,
                    "name": active_style.name,
                    "has_tokens": active_style.has_tokens,
                    "anchor_artboard_id": active_style.anchor_artboard_id,
                }
                if active_style
                else None,
                "sitemap": {
                    "total": sitemap_summary["total"],
                    "approved": sitemap_summary["approved"],
                    "reviewed": sitemap_summary["reviewed"],
                    "designed": sitemap_summary["designed"],
                    "planned": sitemap_summary["planned"],
                    "nodes": index_nodes,
                    **({"omitted_nodes": omitted_nodes} if omitted_nodes else {}),
                },
                "artboards": [
                    {"id": b["id"], "kind": b["kind"], "name": b["name"], "status": b["status"], "page_id": b["page_id"]}
                    for b in board_items
                ],
                "artboards_total": len(visible_boards),
                "assets": {"count": len(assets), "by_category": cat_counts},
                "prototype": {
                    "entry_artboard_id": flow["entry_artboard_id"],
                    "screen_count": len(flow["screens"]),
                    "total_links": len(links),
                    "bound_links": sum(1 for l in flow["links"] if l.target_artboard_id),
                },
                "active_jobs": active_jobs,
                "quality_warnings_count": len(quality_warnings),
                "quality_warnings": compact_warnings,
                "design_memory": design_memory_digest,
                "staleness": staleness_compact,
                "deliverables": [self._deliverable_item(d) for d in deliverables[-4:]],
                "readiness": compact_readiness,
                "next_recommended_steps": [a.to_dict() for a in readiness.next_steps[:3]],
            }

        return {
            "project": {
                "id": project.id,
                "name": project.name,
                "platform": project.platform,
                "brief": project.brief,
                "constraints": list(project.constraints),
                "has_product_spec": project.has_product_spec,
            },
            "active_style": {
                "id": active_style.id,
                "name": active_style.name,
                "palette": list(active_style.palette),
                "has_tokens": active_style.has_tokens,
                "anchor_artboard_id": active_style.anchor_artboard_id,
            }
            if active_style
            else None,
            "sitemap": sitemap_summary,
            "style_drift": style_drift,
            "artboards": board_items,
            "artboards_total": len(visible_boards),
            "assets": {"count": len(assets), "by_category": cat_counts},
            "prototype": {
                "entry_artboard_id": flow["entry_artboard_id"],
                "screen_count": len(flow["screens"]),
                "total_links": len(links),
                "bound_links": sum(1 for l in flow["links"] if l.target_artboard_id),
                "unresolved_screens": list(flow["unresolved_screens"])[:10],
            },
            "active_jobs": active_jobs,
            "quality_warnings": quality_warnings,
            "design_memory": design_memory_digest,
            "staleness": staleness_report.to_dict(),
            "deliverables": [self._deliverable_item(d) for d in deliverables[-8:]],
            "readiness": readiness.to_dict(),
            "next_recommended_steps": [a.to_dict() for a in readiness.next_steps],
        }

    @staticmethod
    def _deliverable_item(d: Deliverable) -> dict[str, Any]:
        summary = d.summary or {}
        return {
            "id": d.id,
            "kind": d.kind,
            "export_id": d.export_id,
            "format": d.format,
            "url": summary.get("prototype_url") or summary.get("download_url"),
            "created_at": d.created_at,
        }

    def anchor_style(self, req: AnchorStyleRequest) -> dict[str, Any]:
        project = self.repo.get_project(req.project)
        board = self.repo.get_artboard(req.artboard)
        if board.project_id != project.id:
            raise ValueError("画板不属于该项目")
        palette: list[str] = []
        if board.image_path and Path(board.image_path).is_file():
            palette = self.vision.extract_palette(Path(board.image_path), count=6)
        tokens_dict: dict[str, Any] | None = None
        rules = req.rules
        name = req.name
        if req.analyze:
            engine = self.intelligence.create()
            ctx = self.context_compiler.for_style_analysis(project, board, user_note=req.rules)
            tokens = engine.analyze_style(ctx)
            tokens_dict = tokens.model_dump(mode="json")
            if not rules:
                rules = tokens.compiled_rules
            if name == "主视觉方向" and tokens.style_name:
                name = tokens.style_name
        style = self.repo.create_style(project.id, name, board.id, rules, palette, tokens=tokens_dict)
        project = self.repo.set_active_style(project.id, style.id)
        board = self.repo.update_artboard(board.id, status="pinned")
        return {"project": self._project_view(project), "style": style, "artboard": board}

    def accept_style(self, req: AcceptStyleRequest) -> dict[str, Any]:
        """Explicitly accept listed Pages' current primaries as conforming to the active StyleDNA."""
        project = self.repo.get_project(req.project)
        active = next((s for s in self.repo.list_styles(project.id) if project.is_active_style(s.id)), None)
        if active is None:
            raise ValueError("项目尚未锚定 StyleDNA，无法接受页面为同风格")
        accepted: list[dict[str, Any]] = []
        for page_id in dict.fromkeys(req.pages):
            page = self.repo.get_page(page_id)
            if page.project_id != project.id:
                raise ValueError(f"页面 {page_id} 不属于该项目")
            if not page.primary_artboard_id:
                raise ValueError(f"页面「{page.name}」尚未生成主版本画板，无法接受为同风格")
            board = self.repo.get_artboard(page.primary_artboard_id)
            if board.style_id != active.id:
                board = self.repo.update_artboard(board.id, style_id=active.id)
            accepted.append({
                "page_id": page.id,
                "page_name": page.name,
                "artboard_id": board.id,
                "style_id": board.style_id,
            })
        return {
            "project": project.id,
            "style_id": active.id,
            "count": len(accepted),
            "accepted": accepted,
        }

    def add_feedback(self, req: FeedbackAddRequest) -> Artboard:
        board = self.repo.get_artboard(req.artboard)
        pins = list(board.metadata.get("feedback_pins", []))
        pins.append(
            {
                "id": f"pin_{uuid4().hex[:8]}",
                "x_pct": req.x_pct,
                "y_pct": req.y_pct,
                "comment": req.comment,
                "author": req.author,
                "resolved": False,
            }
        )
        return self.repo.update_artboard(board.id, metadata={"feedback_pins": pins})

    def _resolve_style(self, project: Project, style_id: str | None) -> tuple[StyleDNA | None, Artboard | None]:
        sid = style_id or project.active_style_id
        if not sid:
            return None, None
        style = self.repo.get_style(sid)
        anchor = self.repo.get_artboard(style.anchor_artboard_id)
        # Prefer a layout-neutral Style Tile (system_board bound to this StyleDNA) over a business screen
        # to eliminate hero/layout leakage (e.g. timer screen leaking into a form screen).
        neutral_tile = next(
            (
                b
                for b in reversed(self.repo.list_artboards(project.id))
                if b.kind == ArtboardKind.SYSTEM_BOARD.value
                and not b.is_archived
                and b.style_id == style.id
                and b.image_path
            ),
            None,
        )
        return style, (neutral_tile or anchor)

    def _next_position(self, project_id: str, kind: str, parent: Artboard | None) -> tuple[float, float]:
        existing = [b for b in self.repo.list_artboards(project_id) if b.kind == kind]
        base_x, base_y, spacing = STAGE_POS.get(kind, (80.0, 90.0, 280.0))
        x = base_x + len(existing) * spacing
        return x, base_y

    def update_artboard(self, req: ArtboardUpdateRequest) -> Artboard:
        return self.repo.update_artboard(
            req.artboard,
            name=req.name,
            status=req.status.value if req.status else None,
            x=req.x,
            y=req.y,
        )
