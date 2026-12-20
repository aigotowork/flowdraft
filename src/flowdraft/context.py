"""Isolated, task-scoped Design Context Compiler for LLM/VLM Intelligence calls."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .domain import Artboard, Page, Project, StyleDNA, normalize_state_key


@dataclass(frozen=True)
class ProductContextSummary:
    """Compact product definition shared across stages without raw noise."""

    id: str
    name: str
    platform: str
    brief: str
    tagline: str = ""
    constraints: tuple[str, ...] = ()
    brand_keywords: tuple[str, ...] = ()
    modules_summary: tuple[str, ...] = ()
    journeys_summary: tuple[str, ...] = ()
    entities_summary: tuple[str, ...] = ()
    navigation_shells_summary: tuple[str, ...] = ()
    glossary: tuple[str, ...] = ()

    def to_prompt_text(self) -> str:
        lines = [
            f"Product: {self.name} ({self.platform})",
            f"Brief: {self.brief}",
        ]
        if self.tagline:
            lines.append(f"Tagline: {self.tagline}")
        if self.brand_keywords:
            lines.append(f"Brand Keywords: {', '.join(self.brand_keywords)}")
        if self.constraints:
            lines.append(f"Hard Constraints: {'; '.join(self.constraints)}")
        if self.entities_summary:
            lines.append(f"Domain Entities (OOUX): {'; '.join(self.entities_summary)}")
        if self.navigation_shells_summary:
            lines.append(f"Navigation Shells: {'; '.join(self.navigation_shells_summary)}")
        if self.glossary:
            lines.append(f"Terminology Glossary: {'; '.join(self.glossary)}")
        if self.modules_summary:
            lines.append(f"IA Modules: {'; '.join(self.modules_summary)}")
        if self.journeys_summary:
            lines.append(f"Core Journeys: {'; '.join(self.journeys_summary)}")
        return "\n".join(lines)


@dataclass(frozen=True)
class StyleContextSummary:
    """Compact visual language & DesignTokens summary."""

    name: str
    palette: tuple[str, ...] = ()
    aesthetic_summary: str = ""
    typography_rules: str = ""
    spacing_and_radius: str = ""
    icon_and_graphic_style: str = ""
    compiled_rules: str = ""
    dont_rules: tuple[str, ...] = ()

    def to_prompt_text(self) -> str:
        lines = [f"Active StyleDNA: {self.name}"]
        if self.palette:
            lines.append(f"Palette: {', '.join(self.palette)}")
        if self.aesthetic_summary:
            lines.append(f"Aesthetic: {self.aesthetic_summary}")
        if self.typography_rules:
            lines.append(f"Typography: {self.typography_rules}")
        if self.spacing_and_radius:
            lines.append(f"Spacing & Radius: {self.spacing_and_radius}")
        if self.icon_and_graphic_style:
            lines.append(f"Icon/Graphic Style: {self.icon_and_graphic_style}")
        if self.compiled_rules:
            lines.append(f"Compiled Visual Rules: {self.compiled_rules}")
        if self.dont_rules:
            lines.append(f"Strictly Avoid: {'; '.join(self.dont_rules)}")
        return "\n".join(lines)


@dataclass(frozen=True)
class SiteMapContextPacket:
    """Isolated context for planning/updating the project's Site Map."""

    product: ProductContextSummary
    existing_screens: tuple[dict[str, str], ...] = ()
    missing_screens: tuple[dict[str, str], ...] = ()
    idea: str = ""


@dataclass(frozen=True)
class ExploreContextPacket:
    """Isolated context for orthogonal visual direction exploration."""

    product: ProductContextSummary
    count: int = 3
    idea: str = ""
    parent_name: str | None = None
    parent_kind: str | None = None
    parent_image_path: str | None = None


@dataclass(frozen=True)
class StyleAnalysisContextPacket:
    """Isolated context for VLM extraction of structured DesignTokens (supports multi-screen aggregation)."""

    product: ProductContextSummary
    artboard_name: str
    artboard_kind: str
    width: int
    height: int
    image_path: str | None
    extra_reference_images: tuple[tuple[str, str], ...] = ()
    user_note: str = ""


@dataclass(frozen=True)
class PrototypeContextPacket:
    """Isolated context for planning a cohesive multi-screen prototype batch."""

    product: ProductContextSummary
    style: StyleContextSummary | None
    planned_sitemap_nodes: tuple[dict[str, Any], ...] = ()
    existing_screens: tuple[dict[str, str], ...] = ()
    missing_screens: tuple[dict[str, str], ...] = ()
    reference_screens: tuple[dict[str, Any], ...] = ()
    idea: str = ""
    count: int = 3


@dataclass(frozen=True)
class FlowAuditContextPacket:
    """Isolated context for multi-screen visual consistency & user-journey continuity audit."""

    product: ProductContextSummary
    style: StyleContextSummary | None
    screens: tuple[dict[str, Any], ...] = ()
    links_summary: tuple[str, ...] = ()
    goal: str = ""


@dataclass(frozen=True)
class StateExpansionContextPacket:
    """Isolated context for designing product-specific UI states of one target screen."""

    product: ProductContextSummary
    style: StyleContextSummary | None
    artboard_id: str
    artboard_name: str
    artboard_kind: str
    width: int
    height: int
    image_path: str | None
    screen_summary: str = ""
    screen_role: str = ""
    components_summary: tuple[str, ...] = ()
    sitemap_required_states: tuple[str, ...] = ()
    existing_states: tuple[str, ...] = ()
    requested_states: tuple[str, ...] = ()
    idea: str = ""


@dataclass(frozen=True)
class ArtboardAnalysisContextPacket:
    """Isolated context for VLM contract-first grounding, hotspot & critique analysis."""

    product: ProductContextSummary
    artboard_id: str
    artboard_name: str
    artboard_kind: str
    width: int
    height: int
    image_path: str | None
    style: StyleContextSummary | None = None
    page_contract: dict[str, Any] | None = None
    sibling_screens: tuple[dict[str, str], ...] = ()
    planned_sitemap_names: tuple[str, ...] = ()
    goal: str = ""


@dataclass(frozen=True)
class IterateContextPacket:
    """Isolated context for converting natural language feedback into spatial pins."""

    product: ProductContextSummary
    style: StyleContextSummary | None
    artboard_name: str
    artboard_kind: str
    width: int
    height: int
    image_path: str | None
    page_contract: dict[str, Any] | None = None
    protected_links: tuple[str, ...] = ()
    prior_critique: dict[str, Any] | None = None
    idea: str = ""


@dataclass(frozen=True)
class AssetContextPacket:
    """Isolated context for planning cohesive isolated UI/tutorial/icon assets."""

    product: ProductContextSummary
    style: StyleContextSummary | None
    screen_names: tuple[str, ...] = ()
    category: str | None = None
    count: int = 4
    idea: str = ""


class DesignContextCompiler:
    """Builds minimal, strictly scoped context packets per intelligence operation."""

    @staticmethod
    def summarize_product(project: Project) -> ProductContextSummary:
        spec = project.product_spec or {}
        modules = tuple(
            f"{m.get('name', '')}({', '.join(m.get('key_screens', []))})"
            for m in (spec.get("modules") or [])
            if isinstance(m, dict)
        )
        journeys = tuple(
            f"{j.get('name', '')}: {' -> '.join(j.get('steps', []))}"
            for j in (spec.get("journeys") or [])
            if isinstance(j, dict)
        )
        entities: list[str] = []
        for ent in (spec.get("domain_entities") or []):
            if not isinstance(ent, dict) or not ent.get("name"):
                continue
            flds = [
                f"{f.get('name', '')}{('(' + f['sample'] + ')') if f.get('sample') else ''}"
                for f in (ent.get("fields") or [])
                if isinstance(f, dict) and f.get("name")
            ]
            banned = [str(b) for b in (ent.get("glossary_banned") or []) if b]
            desc = f"{ent['name']}[{', '.join(flds)}]" if flds else str(ent["name"])
            if banned:
                desc += f" (ban: {', '.join(banned)})"
            entities.append(desc)
        shells: list[str] = []
        for sh in (spec.get("navigation_shells") or []):
            if not isinstance(sh, dict) or not sh.get("name"):
                continue
            items = [str(it.get("label")) for it in (sh.get("items") or []) if isinstance(it, dict) and it.get("label")]
            part = f"{sh.get('id') or sh['name']}({sh.get('pattern', 'tab_bar')}): [{' | '.join(items)}]"
            if sh.get("chrome_rules"):
                part += f" — {sh['chrome_rules']}"
            shells.append(part)
        glossary = tuple(str(g).strip() for g in (spec.get("glossary") or []) if str(g).strip())
        return ProductContextSummary(
            id=project.id,
            name=project.name,
            platform=project.platform,
            brief=project.brief,
            tagline=str(spec.get("tagline") or ""),
            constraints=tuple(project.constraints),
            brand_keywords=tuple(spec.get("brand_keywords") or ()),
            modules_summary=modules,
            journeys_summary=journeys,
            entities_summary=tuple(entities),
            navigation_shells_summary=tuple(shells),
            glossary=glossary,
        )

    @staticmethod
    def summarize_style(style: StyleDNA | None) -> StyleContextSummary | None:
        if not style:
            return None
        tok = style.tokens or {}
        return StyleContextSummary(
            name=style.name,
            palette=tuple(style.palette),
            aesthetic_summary=str(tok.get("aesthetic_summary") or ""),
            typography_rules=str(tok.get("typography_rules") or ""),
            spacing_and_radius=str(tok.get("spacing_and_radius") or ""),
            icon_and_graphic_style=str(tok.get("icon_and_graphic_style") or ""),
            compiled_rules=str(tok.get("compiled_rules") or style.rules or ""),
            dont_rules=tuple(tok.get("dont_rules") or ()),
        )

    @staticmethod
    def _collect_missing_screens(artboards: list[Artboard]) -> tuple[dict[str, str], ...]:
        seen: set[str] = set()
        items: list[dict[str, str]] = []
        for b in artboards:
            for ms in (b.semantic or {}).get("missing_screens", []):
                name = str(ms.get("name") or "").strip()
                if not name or name in seen:
                    continue
                seen.add(name)
                items.append(
                    {
                        "name": name,
                        "brief": str(ms.get("brief") or ""),
                        "extent": str(ms.get("extent") or "viewport"),
                        "triggered_by": str(ms.get("triggered_by") or b.name),
                    }
                )
        return tuple(items[:8])

    def for_sitemap(
        self,
        project: Project,
        artboards: list[Artboard],
        *,
        pages: list[Page] | None = None,
        idea: str = "",
    ) -> SiteMapContextPacket:
        seen_names: set[str] = set()
        existing_list: list[dict[str, str]] = []
        for p in (pages or []):
            if p.name not in seen_names:
                seen_names.add(p.name)
                existing_list.append({
                    "id": p.primary_artboard_id or p.id,
                    "name": p.name,
                    "kind": "page",
                    "role": p.role,
                })
        for b in artboards:
            # Exploration boards are visual references, never product screens: keep them out of IA context.
            if b.kind in {"screen", "imported"} and b.status != "archived" and b.name not in seen_names:
                seen_names.add(b.name)
                existing_list.append({"id": b.id, "name": b.name, "kind": b.kind, "role": str((b.semantic or {}).get("screen_role") or "")})
        return SiteMapContextPacket(
            product=self.summarize_product(project),
            existing_screens=tuple(existing_list[:10]),
            missing_screens=self._collect_missing_screens(artboards),
            idea=idea,
        )

    def for_explore(
        self,
        project: Project,
        *,
        idea: str = "",
        count: int = 3,
        parent: Artboard | None = None,
    ) -> ExploreContextPacket:
        return ExploreContextPacket(
            product=self.summarize_product(project),
            count=count,
            idea=idea,
            parent_name=parent.name if parent else None,
            parent_kind=parent.kind if parent else None,
            parent_image_path=parent.image_path if parent else None,
        )

    def for_style_analysis(
        self,
        project: Project,
        artboard: Artboard,
        *,
        extra_refs: list[Artboard] | None = None,
        user_note: str = "",
    ) -> StyleAnalysisContextPacket:
        extra_imgs = tuple(
            (b.name, b.image_path)
            for b in (extra_refs or [])
            if b.id != artboard.id and b.image_path
        )[:3]
        return StyleAnalysisContextPacket(
            product=self.summarize_product(project),
            artboard_name=artboard.name,
            artboard_kind=artboard.kind,
            width=artboard.width,
            height=artboard.height,
            image_path=artboard.image_path,
            extra_reference_images=extra_imgs,
            user_note=user_note,
        )

    def for_prototype(
        self,
        project: Project,
        style: StyleDNA | None,
        artboards: list[Artboard],
        *,
        pages: list[Page] | None = None,
        reference_artboards: list[Artboard] | None = None,
        idea: str = "",
        count: int = 3,
    ) -> PrototypeContextPacket:
        if pages:
            planned_nodes = tuple(
                {
                    "name": p.name,
                    "module": p.module,
                    "role": p.role,
                    "extent": p.extent,
                    "brief": p.brief,
                    "key_actions": list(p.key_actions),
                    "navigates_to": list(p.navigates_to),
                    "required_states": list(p.required_states),
                }
                for p in pages
                if not p.primary_artboard_id
            )
        else:
            spec = project.product_spec or {}
            planned_nodes = tuple(
                {
                    "name": n.get("name", ""),
                    "module": n.get("module", ""),
                    "role": n.get("role", "screen"),
                    "extent": n.get("extent", "viewport"),
                    "brief": n.get("brief", ""),
                    "key_actions": list(n.get("key_actions") or []),
                    "navigates_to": list(n.get("navigates_to") or []),
                    "required_states": list(n.get("required_states") or []),
                }
                for n in (spec.get("site_map") or [])
                if isinstance(n, dict) and n.get("status", "planned") == "planned"
            )
        existing = tuple(
            {"id": b.id, "name": b.name, "kind": b.kind}
            for b in artboards
            if b.kind in {"screen", "state"} and b.status != "archived"
        )
        ref_screens = tuple(
            {
                "id": b.id,
                "name": b.name,
                "kind": b.kind,
                "summary": str((b.semantic or {}).get("summary") or ""),
                "image_path": b.image_path,
            }
            for b in (reference_artboards or [])[:3]
        )
        return PrototypeContextPacket(
            product=self.summarize_product(project),
            style=self.summarize_style(style),
            planned_sitemap_nodes=planned_nodes,
            existing_screens=existing,
            missing_screens=self._collect_missing_screens(artboards),
            reference_screens=ref_screens,
            idea=idea,
            count=count,
        )

    def for_flow_audit(
        self,
        project: Project,
        style: StyleDNA | None,
        artboards: list[Artboard],
        links_summary: list[str],
        *,
        goal: str = "",
    ) -> FlowAuditContextPacket:
        screens = tuple(
            {
                "id": b.id,
                "name": b.name,
                "kind": b.kind,
                "role": str((b.semantic or {}).get("screen_role") or b.kind),
                "summary": str((b.semantic or {}).get("summary") or ""),
                "image_path": b.image_path,
            }
            for b in artboards[:8]
        )
        return FlowAuditContextPacket(
            product=self.summarize_product(project),
            style=self.summarize_style(style),
            screens=screens,
            links_summary=tuple(links_summary[:24]),
            goal=goal,
        )

    def for_state_expansion(
        self,
        project: Project,
        style: StyleDNA | None,
        artboard: Artboard,
        all_artboards: list[Artboard],
        *,
        page: Page | None = None,
        idea: str = "",
        requested_states: list[str] | None = None,
    ) -> StateExpansionContextPacket:
        sem = artboard.semantic or {}
        components = tuple(
            f"{c.get('name', '')}({c.get('kind', '')})"
            for c in (sem.get("components") or [])[:12]
            if isinstance(c, dict)
        )
        existing_states = tuple(
            normalize_state_key(str(b.metadata.get("state") or b.name.split(" · ")[-1]))
            for b in all_artboards
            if b.kind == "state"
            and b.status != "archived"
            and (b.parent_id == artboard.id or (artboard.page_id and b.page_id == artboard.page_id))
        )
        sitemap_states: list[str] = list(page.required_states) if page else []
        if not sitemap_states:
            for node in (project.product_spec or {}).get("site_map") or []:
                if isinstance(node, dict) and (
                    node.get("linked_artboard_id") == artboard.id
                    or str(node.get("name", "")).strip() == artboard.name.strip()
                ):
                    sitemap_states = [str(s) for s in (node.get("required_states") or [])]
                    break
        return StateExpansionContextPacket(
            product=self.summarize_product(project),
            style=self.summarize_style(style),
            artboard_id=artboard.id,
            artboard_name=artboard.name,
            artboard_kind=artboard.kind,
            width=artboard.width,
            height=artboard.height,
            image_path=artboard.image_path,
            screen_summary=str(sem.get("summary") or (page.brief if page else "")),
            screen_role=str(sem.get("screen_role") or (page.role if page else artboard.kind)),
            components_summary=components,
            sitemap_required_states=tuple(sitemap_states),
            existing_states=existing_states,
            requested_states=tuple(requested_states or ()),
            idea=idea,
        )

    def for_artboard_analysis(
        self,
        project: Project,
        artboard: Artboard,
        all_artboards: list[Artboard],
        *,
        pages: list[Page] | None = None,
        style: StyleDNA | None = None,
        goal: str = "",
    ) -> ArtboardAnalysisContextPacket:
        primary_ids = {p.primary_artboard_id for p in (pages or []) if p.primary_artboard_id}
        siblings = tuple(
            {"id": b.id, "name": b.name, "kind": b.kind}
            for b in sorted(
                (
                    b
                    for b in all_artboards
                    if b.id != artboard.id
                    and b.kind in {"screen", "state", "imported"}
                    and b.status != "archived"
                ),
                key=lambda b: (0 if b.id in primary_ids else 1, b.created_at),
            )
        )
        matched_page: Page | None = None
        if pages:
            planned_names = tuple(p.name for p in pages)
            if artboard.page_id:
                matched_page = next((p for p in pages if p.id == artboard.page_id), None)
            if matched_page is None:
                norm = artboard.name.split(" · ")[0].strip().lower()
                matched_page = next((p for p in pages if p.name.strip().lower() == norm), None)
        else:
            planned_names = tuple(
                str(n.get("name"))
                for n in ((project.product_spec or {}).get("site_map") or [])
                if isinstance(n, dict) and n.get("name")
            )
        page_contract = (
            {
                "id": matched_page.id,
                "name": matched_page.name,
                "module": matched_page.module,
                "role": matched_page.role,
                "extent": matched_page.extent,
                "brief": matched_page.brief,
                "key_actions": list(matched_page.key_actions),
                "navigates_to": list(matched_page.navigates_to),
                "required_states": list(matched_page.required_states),
            }
            if matched_page
            else None
        )
        return ArtboardAnalysisContextPacket(
            product=self.summarize_product(project),
            artboard_id=artboard.id,
            artboard_name=artboard.name,
            artboard_kind=artboard.kind,
            width=artboard.width,
            height=artboard.height,
            image_path=artboard.image_path,
            style=self.summarize_style(style),
            page_contract=page_contract,
            sibling_screens=siblings,
            planned_sitemap_names=planned_names,
            goal=goal,
        )

    def for_iterate(
        self,
        project: Project,
        style: StyleDNA | None,
        artboard: Artboard,
        *,
        page: Page | None = None,
        protected_links: list[str] | None = None,
        idea: str,
    ) -> IterateContextPacket:
        sem = artboard.semantic or {}
        page_contract = (
            {
                "name": page.name,
                "role": page.role,
                "brief": page.brief,
                "key_actions": list(page.key_actions),
                "navigates_to": list(page.navigates_to),
            }
            if page
            else None
        )
        prior_critique: dict[str, Any] | None = None
        if isinstance(sem.get("critique"), dict) or sem.get("missing_triggers") or sem.get("contract_violations"):
            prior_critique = {
                **(sem.get("critique") if isinstance(sem.get("critique"), dict) else {}),
                **({"missing_triggers": list(sem["missing_triggers"])} if sem.get("missing_triggers") else {}),
                **({"contract_violations": list(sem["contract_violations"])} if sem.get("contract_violations") else {}),
            }
        return IterateContextPacket(
            product=self.summarize_product(project),
            style=self.summarize_style(style),
            artboard_name=artboard.name,
            artboard_kind=artboard.kind,
            width=artboard.width,
            height=artboard.height,
            image_path=artboard.image_path,
            page_contract=page_contract,
            protected_links=tuple(protected_links or ()),
            prior_critique=prior_critique,
            idea=idea,
        )

    def for_assets(
        self,
        project: Project,
        style: StyleDNA | None,
        artboards: list[Artboard],
        *,
        idea: str = "",
        category: str | None = None,
        count: int = 4,
    ) -> AssetContextPacket:
        names = tuple(
            dict.fromkeys(b.name for b in artboards if b.kind in {"screen", "exploration"})
        )
        return AssetContextPacket(
            product=self.summarize_product(project),
            style=self.summarize_style(style),
            screen_names=names,
            category=category,
            count=count,
            idea=idea,
        )
