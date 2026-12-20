"""Prompt & Canvas Compiler: translates product design intent into 4K sheet-first model specifications."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

from .contracts import (
    ArtboardKind,
    AspectRatio,
    AssetCategory,
    AssetSheetRequest,
    BatchTransformRequest,
    ExploreRequest,
    FeedbackPin,
    IterateRequest,
    Platform,
    PrototypeRequest,
    ScreenExtent,
    ScreenSpec,
    SystemBoardRequest,
)
from .domain import Artboard, CompiledPlan, CompiledTask, DesignBlock, DesignReview, Page, Project, StyleDNA


class CanvasPolicy:
    """Selects optimal supported model aspect ratios for 4K sheets, single screens, scroll pages, and assets."""

    RATIOS: ClassVar[dict[AspectRatio, float]] = {
        AspectRatio.SQUARE: 1.0,
        AspectRatio.LANDSCAPE: 1.5,
        AspectRatio.PORTRAIT: 2 / 3,
        AspectRatio.FOUR_THREE: 4 / 3,
        AspectRatio.THREE_FOUR: 0.75,
        AspectRatio.FIVE_FOUR: 1.25,
        AspectRatio.FOUR_FIVE: 0.8,
        AspectRatio.WIDE: 16 / 9,
        AspectRatio.PHONE: 9 / 16,
        AspectRatio.PANORAMA: 2.0,
        AspectRatio.TALL_PORTRAIT: 0.5,
        AspectRatio.ULTRAWIDE: 21 / 9,
        AspectRatio.TALL: 9 / 21,
    }

    @classmethod
    def nearest(cls, width: float, height: float) -> AspectRatio:
        desired = width / max(1.0, height)
        return min(cls.RATIOS, key=lambda r: abs(cls.RATIOS[r] - desired))

    @classmethod
    def screen_dimensions(cls, platform: Platform, spec: ScreenSpec) -> tuple[int, int]:
        if spec.width and spec.height:
            return spec.width, spec.height
        if platform == Platform.MOBILE:
            return (390, 1480) if spec.extent == ScreenExtent.SCROLL else (390, 844)
        return (1440, 1800) if spec.extent == ScreenExtent.SCROLL else (1440, 900)

    @classmethod
    def for_single_screen(cls, platform: Platform, spec: ScreenSpec) -> AspectRatio:
        if spec.extent == ScreenExtent.SCROLL:
            return AspectRatio.TALL if platform == Platform.MOBILE else AspectRatio.FOUR_FIVE
        w, h = cls.screen_dimensions(platform, spec)
        return cls.nearest(w, h)

    @classmethod
    def for_explore_sheet(cls, platform: Platform, count: int) -> AspectRatio:
        if platform == Platform.MOBILE:
            if count <= 2:
                return AspectRatio.FOUR_THREE
            if count == 3:
                return AspectRatio.WIDE
            return AspectRatio.ULTRAWIDE
        return AspectRatio.WIDE if count <= 4 else AspectRatio.ULTRAWIDE

    @classmethod
    def for_flow_sheet(cls, platform: Platform, screens: list[ScreenSpec]) -> AspectRatio:
        dims = [cls.screen_dimensions(platform, s) for s in screens]
        total_w = sum(w for w, _ in dims) + 120 * (len(dims) + 1)
        max_h = max(h for _, h in dims) + 180
        # Mobile 3+ screens in a horizontal row must never fall into 1:1 square (which produces 1:2.9 ultra-narrow strips).
        if platform == Platform.MOBILE and len(screens) >= 3:
            ratio_val = total_w / max(1.0, max_h)
            if ratio_val < 1.45:
                return AspectRatio.LANDSCAPE if len(screens) == 3 else AspectRatio.WIDE
        return cls.nearest(total_w, max_h)

    @classmethod
    def for_asset_sheet(cls, count: int) -> AspectRatio:
        if count <= 2:
            return AspectRatio.LANDSCAPE
        if count <= 4:
            return AspectRatio.SQUARE
        if count <= 6:
            return AspectRatio.FOUR_THREE
        if count <= 9:
            return AspectRatio.SQUARE
        return AspectRatio.WIDE


class RefRole(StrEnum):
    """Explicit semantic role for every visual reference passed to image/VLM models."""

    HOST_BACKGROUND = "HOST_BACKGROUND"
    STYLE_ANCHOR = "STYLE_ANCHOR"
    NAV_SHELL = "NAV_SHELL"
    FLOW_PREDECESSOR = "FLOW_PREDECESSOR"
    ITERATE_PARENT = "ITERATE_PARENT"
    COMPONENT_PATTERN = "COMPONENT_PATTERN"
    MOODBOARD = "MOODBOARD"


@dataclass(frozen=True)
class VisualReference:
    """Role-tagged reference image paired with explicit inherit/ignore rules (eliminates Image 1 conflicts)."""

    index: int
    role: RefRole
    label: str
    image_path: str | None
    source_url: str | None
    inherit_rules: str
    ignore_rules: str


class PromptCompiler:
    """Compiles high-level design intent + StyleDNA + role-tagged references + spatial pins into prompts."""

    QUALITY_CORE: ClassVar[str] = (
        "Ultra-crisp 4K production UI craftsmanship, real legible Chinese/English interface copy where appropriate, "
        "balanced spacing, coherent visual hierarchy. Strictly flat 2D digital UI artwork—NO hand-held phone photos, "
        "NO 3D perspective angles, NO studio props, NO watermarks."
    )

    @staticmethod
    def _style_block(style: StyleDNA | None) -> str:
        if not style:
            return ""
        parts = [f"Strictly follow the anchored Style DNA '{style.name}'."]
        if style.palette:
            parts.append(f"Brand color palette: {', '.join(style.palette)}.")
        tokens = style.tokens or {}
        if tokens.get("compiled_rules"):
            parts.append(f"Design Tokens Rules: {tokens['compiled_rules']}")
        elif style.rules:
            parts.append(f"Visual rules: {style.rules}.")
        if tokens.get("typography_rules"):
            parts.append(f"Typography: {tokens['typography_rules']}")
        if tokens.get("spacing_and_radius"):
            parts.append(f"Spacing & Radius: {tokens['spacing_and_radius']}")
        if tokens.get("dont_rules"):
            parts.append(f"STRICTLY AVOID: {'; '.join(tokens['dont_rules'])}.")
        return " ".join(parts)

    @staticmethod
    def _domain_and_shell_block(project: Project) -> str:
        spec = project.product_spec if isinstance(project.product_spec, dict) else {}
        parts: list[str] = []
        shells = [sh for sh in (spec.get("navigation_shells") or []) if isinstance(sh, dict) and sh.get("name")]
        if shells:
            sh_lines: list[str] = []
            for sh in shells:
                items = [str(it.get("label")) for it in (sh.get("items") or []) if isinstance(it, dict) and it.get("label")]
                rule = f" ({sh['chrome_rules']})" if sh.get("chrome_rules") else ""
                sh_lines.append(f"{sh['name']}[{sh.get('pattern', 'tab_bar')}]: [{' | '.join(items)}]{rule}")
            parts.append(f"NAVIGATION SHELL LOCK: {'; '.join(sh_lines)}.")
        entities = [e for e in (spec.get("domain_entities") or []) if isinstance(e, dict) and e.get("name")]
        if entities:
            ent_lines: list[str] = []
            for e in entities:
                flds = [
                    f"{f.get('name', '')}{('=' + f['sample']) if f.get('sample') else ''}"
                    for f in (e.get("fields") or [])
                    if isinstance(f, dict) and f.get("name")
                ]
                banned = [str(b) for b in (e.get("glossary_banned") or []) if b]
                txt = f"{e['name']}({', '.join(flds)})" if flds else str(e["name"])
                if banned:
                    txt += f" [NEVER say: {', '.join(banned)}]"
                ent_lines.append(txt)
            parts.append(f"DOMAIN DATA & GLOSSARY: {'; '.join(ent_lines)}.")
        glossary = [str(g).strip() for g in (spec.get("glossary") or []) if str(g).strip()]
        if glossary:
            parts.append(f"TERMINOLOGY RULES: {'; '.join(glossary)}.")
        return " ".join(parts)

    @staticmethod
    def _blocks_and_decisions_block(
        blocks: list[DesignBlock] | None = None,
        decisions: list[DesignReview] | None = None,
    ) -> str:
        parts: list[str] = []
        canonical_blocks = [b for b in (blocks or []) if b.status == "canonical"]
        if canonical_blocks:
            blk_lines: list[str] = []
            for b in canonical_blocks[:6]:
                slots = f" slots=[{', '.join(b.slots[:5])}]" if b.slots else ""
                ents = f" entities=[{', '.join(b.bound_entities[:3])}]" if b.bound_entities else ""
                rules = f" ({b.usage_rules})" if b.usage_rules else ""
                blk_lines.append(f"{b.name}<{b.category}>{ents}{slots}{rules}")
            parts.append(f"REUSABLE BUSINESS BLOCKS: {'; '.join(blk_lines)}.")
        active_dec = [r for r in (decisions or []) if r.status == "open" and r.kind in {"decision", "preference", "directive"}]
        if active_dec:
            dec_lines = [f"[{r.kind}] {r.summary}" for r in active_dec[:6]]
            parts.append(f"PERSISTED DESIGN DECISIONS (MUST OBEY): {'; '.join(dec_lines)}.")
        return " ".join(parts)

    @staticmethod
    def _screen_contract_clause(screen: ScreenSpec) -> str:
        parts = [screen.brief]
        if screen.key_actions:
            dedup_actions: list[str] = []
            seen_norm: set[str] = set()
            for act in screen.key_actions:
                norm = str(act).strip()
                low = norm.lower()
                if norm and low not in seen_norm:
                    seen_norm.add(low)
                    dedup_actions.append(norm)
            parts.append(
                f"MUST render clickable controls: {', '.join(dedup_actions)} (deduplicated, NEVER duplicate action bars; at most ONE primary solid CTA, secondary/destructive actions use outline or ghost styles)"
            )
        if screen.navigates_to:
            parts.append(f"Navigation entries to: {', '.join(screen.navigates_to)}")
        if screen.active_nav_item:
            parts.append(f"ACTIVE highlighted nav item: '{screen.active_nav_item}'")
        if screen.forbidden_elements:
            parts.append(f"FORBIDDEN on this screen: {', '.join(screen.forbidden_elements)}")
        return "; ".join(parts)

    @staticmethod
    def _assemble_visual_refs(
        specs: list[tuple[Artboard | None, RefRole, str, str]],
        *,
        limit: int = 4,
    ) -> tuple[tuple[VisualReference, ...], tuple[str, ...], tuple[str, ...]]:
        """Deduplicate by artboard id/path and assign 1-based Reference Image indices matching provider input order."""
        refs: list[VisualReference] = []
        paths: list[str] = []
        urls: list[str] = []
        seen_ids: set[str] = set()
        seen_media: set[str] = set()
        for board, role, inherit_rules, ignore_rules in specs:
            if not board or board.id in seen_ids:
                continue
            media_key = board.image_path or board.source_url
            if not media_key or media_key in seen_media:
                continue
            if len(refs) >= limit:
                break
            seen_ids.add(board.id)
            seen_media.add(media_key)
            idx = len(refs) + 1
            refs.append(
                VisualReference(
                    index=idx,
                    role=role,
                    label=board.name,
                    image_path=board.image_path,
                    source_url=board.source_url,
                    inherit_rules=inherit_rules,
                    ignore_rules=ignore_rules,
                )
            )
            if board.image_path:
                paths.append(board.image_path)
            if board.source_url:
                urls.append(board.source_url)
        return tuple(refs), tuple(paths), tuple(urls)

    @staticmethod
    def _format_ref_manifest(refs: tuple[VisualReference, ...]) -> str:
        if not refs:
            return ""
        entries = [
            f"Reference Image {r.index} [{r.role.value}: {r.label}] -> INHERIT: {r.inherit_rules}; IGNORE: {r.ignore_rules}."
            for r in refs
        ]
        return "VISUAL REFERENCE MANIFEST: " + " ".join(entries)

    @staticmethod
    def _collect_refs(artboards: list[Artboard | None]) -> tuple[tuple[str, ...], tuple[str, ...]]:
        paths: list[str] = []
        urls: list[str] = []
        for board in artboards:
            if not board:
                continue
            if board.image_path and board.image_path not in paths:
                paths.append(board.image_path)
            if board.source_url and board.source_url not in urls:
                urls.append(board.source_url)
        return tuple(paths), tuple(urls)

    @staticmethod
    def _describe_pin_location(pin: FeedbackPin) -> str:
        v = "top" if pin.y_pct < 33 else ("middle" if pin.y_pct < 67 else "bottom")
        h = "left" if pin.x_pct < 33 else ("center" if pin.x_pct < 67 else "right")
        return f"{v}-{h} area ({pin.x_pct:.0f}% from left, {pin.y_pct:.0f}% from top)"

    def compile_explore(
        self,
        project: Project,
        request: ExploreRequest,
        parent: Artboard | None = None,
        extra_refs: list[Artboard] | None = None,
    ) -> CompiledPlan:
        platform = Platform(project.platform)
        constraints = f" Product constraints: {'; '.join(project.constraints)}." if project.constraints else ""
        focus = f" Specific exploration focus: {request.prompt}." if request.prompt else ""
        spec = project.product_spec if isinstance(project.product_spec, dict) else {}
        brand_keywords = [str(k).strip() for k in (spec.get("brand_keywords") or []) if str(k).strip()]
        brand_note = f" Brand keywords: {', '.join(brand_keywords)}." if brand_keywords else ""

        ref_boards: list[Artboard] = []
        seen_ref_ids: set[str] = set()
        for board in [parent, *(extra_refs or [])]:
            if board and board.id not in seen_ref_ids:
                seen_ref_ids.add(board.id)
                ref_boards.append(board)
        ref_boards = ref_boards[:4]
        ref_paths, ref_urls = self._collect_refs(ref_boards)
        ref_paths, ref_urls = ref_paths[:4], ref_urls[:4]

        if len(ref_boards) > 1:
            names = ", ".join(b.name for b in ref_boards)
            branch_note = (
                f" Moodboard fusion across {len(ref_boards)} attached reference images ({names}): "
                "blend their strongest palette, surface craft, typography, and layout cues into cohesive yet clearly distinct visual directions."
            )
        elif parent:
            branch_note = " Evolve from Reference Image 1 while exploring clearly distinct visual directions."
        elif ref_boards:
            branch_note = (
                f" Draw visual inspiration from the attached reference image ({ref_boards[0].name}) "
                "while exploring clearly distinct visual directions."
            )
        else:
            branch_note = ""

        # 4K Sheet-first mode: pack multiple distinct directions into 1 cost-efficient 4K canvas
        if request.mode == "sheet" and request.count > 1:
            ratio = CanvasPolicy.for_explore_sheet(platform, request.count)
            labels = [f"方向 {idx + 1}" for idx in range(request.count)]
            if request.hints:
                specs = [f"Artboard {idx + 1}: {request.hints[idx]}" for idx in range(request.count)]
                direction_clause = (
                    "CRITICAL ANTI-HOMOGENIZATION: Each artboard MUST look like it was designed by a completely different studio "
                    "with its OWN distinct background color/polarity, accent palette, typography personality, and visual craft—"
                    f"NEVER reuse the same palette across artboards. Directions from left to right: {' | '.join(specs)}."
                )
            else:
                direction_clause = (
                    f"Diverge into {request.count} radically orthogonal visual directions tailored specifically to this product's domain, "
                    "brief, and brand personality—each artboard MUST use a completely different color polarity (mix light, warm-tinted, and dark/bold surfaces), "
                    "distinct accent hue, typography voice, and spatial composition from left to right rather than repeating the same palette with minor layout swaps."
                )
            prompt = (
                f"Create a flat 2D UI design exploration sheet on a UNIFORM SOLID {request.canvas_bg} background. "
                f"Place {request.count} completely separate {platform.value} primary screen artboards side-by-side in one neat horizontal row, "
                f"separated by wide empty {request.canvas_bg} gutters (at least 8% canvas width gap between every artboard) and clean outer {request.canvas_bg} margins. "
                "Keep each screen cleanly separated from its neighbors with NO titles or labels outside the artboards, "
                "while embracing expressive surface depth, creative visual craft, and bold layout experimentation inside each screen. "
                f"Product: '{project.name}' — {project.brief}.{brand_note}{constraints}{focus}{branch_note} "
                f"{direction_clause} "
                f"{self.QUALITY_CORE}"
            )
            task = CompiledTask(
                index=0,
                label=f"{project.name} · {request.count} 方向探索板 (4K)",
                kind=ArtboardKind.EXPLORE_SHEET.value,
                prompt=prompt,
                image_size=request.image_size.value,
                aspect_ratio=ratio.value,
                canvas_bg=request.canvas_bg,
                reference_paths=ref_paths,
                reference_urls=ref_urls,
                parent_artboard_id=parent.id if parent else None,
                expected_labels=tuple(labels),
                metadata={
                    "mode": "sheet",
                    "count": request.count,
                    "reference_artboards": [b.id for b in ref_boards],
                },
            )
            return CompiledPlan("studio.explore", project.id, request.model_dump(mode="json"), (task,))

        # Individual mode
        ratio = AspectRatio.PHONE if platform == Platform.MOBILE else AspectRatio.WIDE
        platform_label = {
            Platform.MOBILE: "mobile app primary screen (390x844 logical viewport)",
            Platform.DESKTOP: "desktop application main workspace (1440x900 logical viewport)",
            Platform.WEB: "modern web application home screen (1440x900 logical viewport)",
        }[platform]
        tasks: list[CompiledTask] = []
        for idx in range(request.count):
            label = f"{project.name} · 方向 {idx + 1}"
            if request.hints:
                hint = request.hints[idx]
                direction_clause = f"Visual direction: {hint}"
            else:
                hint = ""
                direction_clause = (
                    f"Creative exploration #{idx + 1} of {request.count}: invent an original, domain-authentic visual direction "
                    "rooted in the product brief and brand keywords, with distinctive palette mood, surface craft, typography voice, and composition."
                )
            prompt = (
                f"Design a flat, edge-to-edge {platform_label} for '{project.name}'. "
                f"Product brief: {project.brief}.{brand_note}{constraints}{focus}{branch_note} "
                f"{direction_clause} "
                "Fill the entire canvas edge-to-edge with the screen UI itself—no outer presentation margin—while embracing expressive visual depth and creative craft inside the UI. "
                f"{self.QUALITY_CORE}"
            )
            tasks.append(
                CompiledTask(
                    index=idx,
                    label=label,
                    kind=ArtboardKind.EXPLORATION.value,
                    prompt=prompt,
                    image_size=request.image_size.value,
                    aspect_ratio=ratio.value,
                    canvas_bg=None,
                    reference_paths=ref_paths,
                    reference_urls=ref_urls,
                    parent_artboard_id=parent.id if parent else None,
                    metadata={
                        "hint": hint,
                        "reference_artboards": [b.id for b in ref_boards],
                    },
                )
            )
        return CompiledPlan("studio.explore", project.id, request.model_dump(mode="json"), tuple(tasks))

    def compile_prototype(
        self,
        project: Project,
        request: PrototypeRequest,
        style: StyleDNA | None,
        anchor_board: Artboard | None,
        extra_refs: list[Artboard] | None = None,
        pages: list[Page] | None = None,
        block_refs: list[tuple[Artboard, str]] | None = None,
        blocks: list[DesignBlock] | None = None,
        decisions: list[DesignReview] | None = None,
        host_background: Artboard | None = None,
    ) -> CompiledPlan:
        platform = Platform(project.platform)
        # Mobile portrait screens pack cleanly into a 4K horizontal sheet; desktop/web widescreen screens
        # default to individual artboards in auto mode to preserve true 16:10 / 4:5 proportions.
        use_sheet = request.mode == "sheet" or (
            request.mode == "auto" and platform == Platform.MOBILE and len(request.screens) > 1
        )
        # Page ownership is resolved explicitly by exact logical-page name. The style anchor is a visual
        # reference only — never a lineage parent that could leak its own page_id into newly designed pages.
        page_by_name = {
            p.name.strip().lower(): p.id for p in (pages or []) if p.name and p.name.strip()
        }
        anchor_role_note = (
            "layout-neutral Style Tile (swatches, typography, cards, buttons, icons)"
            if anchor_board and anchor_board.kind == ArtboardKind.SYSTEM_BOARD.value
            else "visual style tokens ONLY — STRICTLY FORBIDDEN to copy its hero timer, widgets, headers, or layout skeleton"
        )
        ref_specs: list[tuple[Artboard | None, RefRole, str, str]] = []
        if host_background is not None:
            ref_specs.append(
                (
                    host_background,
                    RefRole.HOST_BACKGROUND,
                    "EXACT underlying host screen background dimmed beneath a 45%-55% dark translucent scrim overlay",
                    "do NOT replace the background with any other screen; render ONLY the requested overlay/bottom_sheet/modal surface on top",
                )
            )
        ref_specs.append(
            (
                anchor_board,
                RefRole.STYLE_ANCHOR,
                f"exact color palette, surface elevation, corner radius, typography scale, and icon stroke ({anchor_role_note})",
                "ANY screen layout skeleton, hero module, widget structure, background map, or unrelated copy from this reference",
            )
        )
        for blk_board, blk_label in (block_refs or []):
            ref_specs.append(
                (
                    blk_board,
                    RefRole.COMPONENT_PATTERN,
                    f"exact reusable business block anatomy, slot alignment, and card chrome for '{blk_label}'",
                    "unrelated surrounding page sections",
                )
            )
        for idx_ref, rb in enumerate(extra_refs or []):
            role = RefRole.NAV_SHELL if idx_ref == 0 else RefRole.FLOW_PREDECESSOR
            inherit = (
                "exact top bar height, bottom tab bar items/order, card geometry, and header rhythm"
                if role == RefRole.NAV_SHELL
                else "entity terminology, sample data continuity, and card styling"
            )
            ref_specs.append((rb, role, inherit, "its page-specific body content"))
        visual_refs, ref_paths, ref_urls = self._assemble_visual_refs(ref_specs, limit=4)
        ref_manifest = self._format_ref_manifest(visual_refs)
        style_text = self._style_block(style)
        domain_shell_text = self._domain_and_shell_block(project)
        blocks_decisions_text = self._blocks_and_decisions_block(blocks, decisions)
        constraints = f" Constraints: {'; '.join(project.constraints)}." if project.constraints else ""

        if use_sheet:
            ratio = CanvasPolicy.for_flow_sheet(platform, request.screens)
            board_specs = []
            labels = []
            for idx, screen in enumerate(request.screens, start=1):
                w, h = CanvasPolicy.screen_dimensions(platform, screen)
                height_tag = (
                    "TALL vertically-scrolling screen (extends noticeably taller downwards)"
                    if screen.extent == ScreenExtent.SCROLL
                    else "standard viewport screen"
                )
                board_specs.append(
                    f"Artboard {idx} [{screen.name}] ({w}x{h}px, {height_tag}): {self._screen_contract_clause(screen)}"
                )
                labels.append(screen.name)
            prompt = (
                f"Create a flat 2D Figma-style UI prototype board on a STRICTLY FLAT UNIFORM SOLID {request.canvas_bg} canvas background. "
                f"Arrange EXACTLY {len(request.screens)} distinct {platform.value} screen artboards side-by-side in a SINGLE horizontal row, "
                f"TOP-ALIGNED, with wide completely empty {request.canvas_bg} vertical gutters between every artboard and generous outer {request.canvas_bg} margins. "
                f"Artboards have DIFFERENT heights as specified (tall scrolling screens extend further downward cleanly). "
                f"CRITICAL CUTTING RULES: "
                f"1) Every artboard must be a sharp rectangular UI screen with crisp boundaries. "
                f"2) NO drop shadows bleeding into the {request.canvas_bg} background, NO device frames/bezels, NO connecting arrows, NO text captions or titles outside the artboards. "
                f"3) All {len(request.screens)} screens must share 100% consistent brand visual language, color system, header/tab-bar style, and typography. "
                f"Product: '{project.name}' — {project.brief}.{constraints} {ref_manifest} {style_text} {domain_shell_text} {blocks_decisions_text} "
                f"Artboards from left to right: {' | '.join(board_specs)}. "
                f"{self.QUALITY_CORE}"
            )
            task = CompiledTask(
                index=0,
                label=f"4K 多画板原型 ({' / '.join(labels[:3])}{'...' if len(labels) > 3 else ''})",
                kind=ArtboardKind.FLOW_SHEET.value,
                prompt=prompt,
                image_size=request.image_size.value,
                aspect_ratio=ratio.value,
                canvas_bg=request.canvas_bg,
                reference_paths=ref_paths,
                reference_urls=ref_urls,
                parent_artboard_id=None,
                expected_labels=tuple(labels),
                metadata={
                    "mode": "sheet",
                    "screens": [s.model_dump(mode="json") for s in request.screens],
                    "target_pages": [
                        page_by_name.get(s.name.strip().lower()) for s in request.screens
                    ],
                },
                style_id=style.id if style else None,
            )
            return CompiledPlan("studio.prototype", project.id, request.model_dump(mode="json"), (task,))

        tasks: list[CompiledTask] = []
        for idx, screen in enumerate(request.screens):
            w, h = CanvasPolicy.screen_dimensions(platform, screen)
            ratio = CanvasPolicy.for_single_screen(platform, screen)
            extent_note = (
                "Render as a vertically scrolling long screen with natural readable typography and multi-section vertical flow."
                if screen.extent == ScreenExtent.SCROLL
                else "Render as one complete visible viewport screen."
            )
            prompt = (
                f"Design a flat, edge-to-edge {platform.value} screen '{screen.name}' ({w}x{h}px logical canvas). "
                f"{extent_note} Screen contract: {self._screen_contract_clause(screen)}. "
                f"Product: '{project.name}' — {project.brief}.{constraints} {ref_manifest} {style_text} {domain_shell_text} {blocks_decisions_text} "
                f"Fill edge-to-edge with the screen UI, zero device frame, zero margin. {self.QUALITY_CORE}"
            )
            tasks.append(
                CompiledTask(
                    index=idx,
                    label=screen.name,
                    kind=ArtboardKind.SCREEN.value,
                    prompt=prompt,
                    image_size=request.image_size.value,
                    aspect_ratio=ratio.value,
                    canvas_bg=None,
                    reference_paths=ref_paths,
                    reference_urls=ref_urls,
                    parent_artboard_id=None,
                    metadata={"screen": screen.model_dump(mode="json")},
                    page_id=page_by_name.get(screen.name.strip().lower()),
                    style_id=style.id if style else None,
                )
            )
        return CompiledPlan("studio.prototype", project.id, request.model_dump(mode="json"), tuple(tasks))

    def compile_iterate(
        self,
        project: Project,
        source: Artboard,
        request: IterateRequest,
        style: StyleDNA | None = None,
        anchor_board: Artboard | None = None,
        protected_hotspots: list[str] | None = None,
        decisions: list[DesignReview] | None = None,
    ) -> CompiledPlan:
        ref_specs: list[tuple[Artboard | None, RefRole, str, str]] = [
            (
                source,
                RefRole.ITERATE_PARENT,
                "exact layout structure, navigation chrome, scale, and every unaffected UI element verbatim",
                "the specific areas explicitly marked for revision",
            )
        ]
        has_style_drift = bool(style and source.style_id != style.id)
        if anchor_board and anchor_board.id != source.id and has_style_drift:
            ref_specs.append(
                (
                    anchor_board,
                    RefRole.STYLE_ANCHOR,
                    "target color palette, surface treatment, corner radius, typography scale, and icon stroke",
                    "its screen layout and copy",
                )
            )
        visual_refs, ref_paths, ref_urls = self._assemble_visual_refs(ref_specs, limit=2)
        ref_manifest = self._format_ref_manifest(visual_refs)
        style_text = self._style_block(style)
        style_suffix = f" {style_text}" if style_text else ""
        decisions_text = self._blocks_and_decisions_block(decisions=decisions)
        decisions_suffix = f" {decisions_text}" if decisions_text else ""
        protect_note = (
            f" PRESERVE EXISTING INTERACTIVE CONTROLS (do NOT remove): {', '.join(protected_hotspots[:8])}."
            if protected_hotspots
            else ""
        )
        tasks: list[CompiledTask] = []
        idx = 0
        if request.change or request.pins:
            directives: list[str] = []
            if request.change:
                directives.append(f"Overall revision: {request.change}.")
            for i, pin in enumerate(request.pins, start=1):
                loc = self._describe_pin_location(pin)
                directives.append(f"Targeted feedback #{i} at {loc}: {pin.comment}.")
            prompt = (
                f"Revise the exact UI screen shown in Reference Image 1 ('{source.name}'). "
                f"{ref_manifest} Preserve its navigation structure, scale, and every unaffected area verbatim.{protect_note} "
                f"Apply ONLY these targeted revisions: {' '.join(directives)}{style_suffix}{decisions_suffix} "
                f"Render flat edge-to-edge with no outer frame. {self.QUALITY_CORE}"
            )
            tag = f"批注迭代 ({len(request.pins)}处)" if request.pins and not request.change else "修订版"
            tasks.append(
                CompiledTask(
                    index=idx,
                    label=f"{source.name} · {tag}",
                    kind=source.kind,
                    prompt=prompt,
                    image_size=request.image_size.value,
                    aspect_ratio=source.aspect_ratio,
                    canvas_bg=source.canvas_bg,
                    reference_paths=ref_paths,
                    reference_urls=ref_urls,
                    parent_artboard_id=source.id,
                    metadata={
                        "change": request.change,
                        "pins": [p.model_dump(mode="json") for p in request.pins],
                    },
                    page_id=source.page_id,
                    style_id=style.id if style else source.style_id,
                )
            )
            idx += 1

        state_names = {
            "empty": "空状态",
            "error": "错误状态",
            "loading": "加载骨架态",
            "dark": "深色模式",
            "success": "成功反馈态",
            "offline": "离线状态",
            "completed": "完成状态",
            "active": "进行中状态",
        }
        for spec in request.state_specs:
            cn = spec.title or state_names.get(spec.state_key.lower(), spec.state_key)
            prompt = (
                f"Create the '{spec.state_key}' ({cn}) UI state of the exact screen shown in Reference Image 1 ('{source.name}'). "
                f"Keep the exact same navigation chrome, typography scale, spacing rhythm, and brand visual identity. "
                f"State transformation instructions: {spec.prompt_directive}.{style_suffix} "
                f"Render flat edge-to-edge. {self.QUALITY_CORE}"
            )
            tasks.append(
                CompiledTask(
                    index=idx,
                    label=f"{source.name} · {cn}",
                    kind=ArtboardKind.STATE.value,
                    prompt=prompt,
                    image_size=request.image_size.value,
                    aspect_ratio=source.aspect_ratio,
                    canvas_bg=source.canvas_bg,
                    reference_paths=ref_paths,
                    reference_urls=ref_urls,
                    parent_artboard_id=source.id,
                    metadata={"state": spec.state_key, "state_title": cn},
                    page_id=source.page_id,
                    style_id=style.id if style else source.style_id,
                )
            )
            idx += 1

        covered_keys = {s.state_key.lower() for s in request.state_specs}
        for state in request.states:
            if state.lower() in covered_keys:
                continue
            cn = state_names.get(state.lower(), state)
            prompt = (
                f"Create the '{state}' UI state of the exact screen shown in Reference Image 1 ('{source.name}'). "
                f"Keep the exact same navigation chrome, typography, spacing, and visual identity; "
                f"transform the content region cleanly to represent the '{state}' state with a helpful user action.{style_suffix} "
                f"Render flat edge-to-edge. {self.QUALITY_CORE}"
            )
            tasks.append(
                CompiledTask(
                    index=idx,
                    label=f"{source.name} · {cn}",
                    kind=ArtboardKind.STATE.value,
                    prompt=prompt,
                    image_size=request.image_size.value,
                    aspect_ratio=source.aspect_ratio,
                    canvas_bg=source.canvas_bg,
                    reference_paths=ref_paths,
                    reference_urls=ref_urls,
                    parent_artboard_id=source.id,
                    metadata={"state": state},
                    page_id=source.page_id,
                    style_id=style.id if style else source.style_id,
                )
            )
            idx += 1
        return CompiledPlan("studio.iterate", project.id, request.model_dump(mode="json"), tuple(tasks))

    def compile_system(
        self,
        project: Project,
        request: SystemBoardRequest,
        source: Artboard | None,
        style: StyleDNA | None,
        extra_refs: list[Artboard] | None = None,
    ) -> CompiledPlan:
        ref_paths, ref_urls = self._collect_refs([source, *(extra_refs or [])])
        ref_paths, ref_urls = ref_paths[:4], ref_urls[:4]
        style_text = self._style_block(style)
        sections = ", ".join(request.sections)
        multi_note = (
            f" Synthesize reusable components across all {len(ref_paths)} attached product screens so the system covers every recurring pattern."
            if len(ref_paths) > 1
            else ""
        )
        prompt = (
            f"Create a crisp, publication-grade UI Design System Reference Sheet on a clean solid #F8F9FB background "
            f"for '{project.name}'. Organize clearly separated sections for: {sections}. "
            f"Show color swatches with hex labels, typography scale, primary/secondary/disabled buttons, data cards, form controls, and matching icon set.{multi_note} "
            f"{style_text} Keep every component cleanly spaced with generous whitespace and zero overlapping. {self.QUALITY_CORE}"
        )
        task = CompiledTask(
            index=0,
            label=f"{project.name} · 设计系统规范板",
            kind=ArtboardKind.SYSTEM_BOARD.value,
            prompt=prompt,
            image_size=request.image_size.value,
            aspect_ratio=AspectRatio.FOUR_THREE.value,
            canvas_bg="#F8F9FB",
            reference_paths=ref_paths,
            reference_urls=ref_urls,
            parent_artboard_id=source.id if source else None,
            metadata={"sections": request.sections},
            style_id=style.id if style else None,
        )
        return CompiledPlan("studio.system", project.id, request.model_dump(mode="json"), (task,))

    def compile_batch_transform(
        self,
        project: Project,
        sources: list[Artboard],
        request: BatchTransformRequest,
        style: StyleDNA | None,
        anchor_board: Artboard | None = None,
    ) -> CompiledPlan:
        platform = Platform(project.platform)
        style_text = self._style_block(style)
        style_suffix = f" {style_text}" if style_text else ""
        state_names = {
            "empty": "空状态",
            "error": "错误状态",
            "loading": "加载骨架态",
            "dark": "深色模式",
            "success": "成功反馈态",
            "offline": "离线状态",
        }
        tag = state_names.get((request.state or "").lower(), request.state) if request.state else "批量变换"
        directive_parts = []
        if request.state:
            directive_parts.append(f"Transform every screen into its '{request.state}' ({tag}) UI state.")
        if request.change:
            directive_parts.append(f"Apply this exact global modification identically across every screen: {request.change}.")
        directive = " ".join(directive_parts)
        use_sheet = request.mode == "sheet" and len(sources) > 1
        needs_style_anchor = bool(
            anchor_board
            and style
            and not request.state
            and any(b.style_id != style.id for b in sources)
            and all(b.id != anchor_board.id for b in sources)
        )

        if use_sheet:
            ref_specs: list[tuple[Artboard | None, RefRole, str, str]] = []
            if needs_style_anchor and len(sources) <= 3:
                ref_specs.append(
                    (
                        anchor_board,
                        RefRole.STYLE_ANCHOR,
                        "target color palette, surface elevation, corner radius, typography scale, and icon stroke for ALL transformed screens",
                        "its screen layout and copy",
                    )
                )
            for b in sources[:4]:
                ref_specs.append(
                    (
                        b,
                        RefRole.ITERATE_PARENT,
                        "its layout structure, content hierarchy, and unaffected areas",
                        "its old color palette/style when restyling to the active StyleDNA",
                    )
                )
            visual_refs, ref_paths, ref_urls = self._assemble_visual_refs(ref_specs, limit=4)
            ref_manifest = self._format_ref_manifest(visual_refs)
            ref_index_by_path = {r.image_path: r.index for r in visual_refs if r.image_path}
            specs = [
                ScreenSpec(
                    name=f"{b.name} · {tag}",
                    brief=b.name,
                    extent=ScreenExtent.SCROLL if b.height > b.width * 2.1 else ScreenExtent.VIEWPORT,
                )
                for b in sources
            ]
            ratio = CanvasPolicy.for_flow_sheet(platform, specs)
            labels = [s.name for s in specs]
            mapping = " | ".join(
                f"Artboard {i + 1} [{labels[i]}]: transformed version of Reference Image {ref_index_by_path.get(b.image_path, i + 1)} ('{b.name}')"
                for i, b in enumerate(sources)
            )
            prompt = (
                f"Create a flat 2D Figma-style batch transformation sheet on a STRICTLY FLAT UNIFORM SOLID {request.canvas_bg} background. "
                f"Arrange EXACTLY {len(sources)} transformed {platform.value} screen artboards side-by-side in ONE horizontal row, TOP-ALIGNED, "
                f"with wide empty {request.canvas_bg} gutters between every artboard and clean outer {request.canvas_bg} margins. "
                f"CRITICAL RULES: 1) Every artboard is a sharp rectangular screen with NO drop shadows bleeding onto {request.canvas_bg}, NO bezels, NO outside text. "
                f"2) Preserve each source screen's layout, content, and unaffected areas faithfully while applying the transformation with 100% cross-screen visual consistency. "
                f"{ref_manifest} TRANSFORMATION: {directive}{style_suffix} "
                f"Mapping from left to right: {mapping}. {self.QUALITY_CORE}"
            )
            task = CompiledTask(
                index=0,
                label=f"4K 批量变换 ({tag} · {len(sources)} 页)",
                kind=ArtboardKind.FLOW_SHEET.value,
                prompt=prompt,
                image_size=request.image_size.value,
                aspect_ratio=ratio.value,
                canvas_bg=request.canvas_bg,
                reference_paths=ref_paths,
                reference_urls=ref_urls,
                parent_artboard_id=sources[0].id,
                expected_labels=tuple(labels),
                metadata={
                    "mode": "sheet",
                    "batch_transform": True,
                    "state": request.state,
                    "change": request.change,
                    "source_artboard_ids": [b.id for b in sources],
                    "screens": [s.model_dump(mode="json") for s in specs],
                },
                style_id=style.id if style else None,
            )
            return CompiledPlan("studio.batch_transform", project.id, request.model_dump(mode="json"), (task,))

        tasks: list[CompiledTask] = []
        target_kind = ArtboardKind.STATE.value if request.state else ArtboardKind.SCREEN.value
        for idx, b in enumerate(sources):
            single_specs: list[tuple[Artboard | None, RefRole, str, str]] = [
                (
                    b,
                    RefRole.ITERATE_PARENT,
                    "its navigation structure, layout, content hierarchy, and unaffected regions",
                    "its old color palette/style when restyling to the active StyleDNA",
                )
            ]
            if anchor_board and style and not request.state and b.style_id != style.id and anchor_board.id != b.id:
                single_specs.append(
                    (
                        anchor_board,
                        RefRole.STYLE_ANCHOR,
                        "target color palette, surface elevation, corner radius, typography scale, and icon stroke",
                        "its screen layout and copy",
                    )
                )
            single_refs, ref_paths, ref_urls = self._assemble_visual_refs(single_specs, limit=2)
            ref_manifest = self._format_ref_manifest(single_refs)
            prompt = (
                f"Transform the exact UI screen shown in Reference Image 1 ('{b.name}'). "
                f"{ref_manifest} Preserve its navigation structure, layout, and unaffected regions faithfully. "
                f"{directive}{style_suffix} Render flat edge-to-edge with no outer frame. {self.QUALITY_CORE}"
            )
            tasks.append(
                CompiledTask(
                    index=idx,
                    label=f"{b.name} · {tag}",
                    kind=target_kind,
                    prompt=prompt,
                    image_size=request.image_size.value,
                    aspect_ratio=b.aspect_ratio,
                    canvas_bg=b.canvas_bg,
                    reference_paths=ref_paths,
                    reference_urls=ref_urls,
                    parent_artboard_id=b.id,
                    metadata={"batch_transform": True, "state": request.state, "change": request.change},
                    page_id=b.page_id,
                    style_id=style.id if style else b.style_id,
                )
            )
        return CompiledPlan("studio.batch_transform", project.id, request.model_dump(mode="json"), tuple(tasks))

    def compile_assets(
        self,
        project: Project,
        request: AssetSheetRequest,
        style: StyleDNA | None,
        anchor_board: Artboard | None,
        extra_ref: Artboard | None,
    ) -> CompiledPlan:
        ratio = CanvasPolicy.for_asset_sheet(len(request.items))
        ref_paths, ref_urls = self._collect_refs([extra_ref, anchor_board])
        style_text = self._style_block(style)
        category_rules = {
            AssetCategory.ICON: "standalone UI icons with crisp silhouettes, consistent stroke/fill weight, centered inside generous empty space",
            AssetCategory.WIDGET: "compact modular UI mini-widgets / micro-cards with clean self-contained borders",
            AssetCategory.ILLUSTRATION: "spot illustrations with cohesive palette and clean self-contained silhouettes",
            AssetCategory.TUTORIAL: "clear instructional / exercise / onboarding demonstration figures with clean anatomy, directional motion cues, and cohesive visual style",
            AssetCategory.COMPONENT: "reusable UI components (buttons, badges, pills, toggles, mini-cards) rendered at consistent scale",
            AssetCategory.STICKER: "die-cut achievement badges/stickers with cohesive graphic personality and crisp outer edges",
            AssetCategory.OBJECT: "isolated 3D/2D product objects with clean contours and balanced lighting",
        }[request.category]
        extra_style = f" Specific asset style: {request.style_note}." if request.style_note else ""
        numbered = ", ".join(f"({i + 1}) {item}" for i, item in enumerate(request.items))
        prompt = (
            f"Create a clean 4K asset sprite sheet containing EXACTLY {len(request.items)} separate {category_rules}, "
            f"arranged in a neat evenly-spaced grid with wide empty margins between every item on a STRICTLY FLAT UNIFORM SOLID {request.canvas_bg} background. "
            f"Items in reading order (left-to-right, top-to-bottom): {numbered}. "
            f"CRITICAL EXTRACTION RULES: "
            f"1) Background MUST be 100% flat solid {request.canvas_bg} with NO gradients, NO cast floor shadows, NO grid lines, NO boxes around items. "
            f"2) Every item must be completely disconnected with wide {request.canvas_bg} breathing room around it so automated vision cropping separates them cleanly. "
            f"3) Include NO text captions, NO numbers, NO labels under or around the items. "
            f"{style_text}{extra_style} {self.QUALITY_CORE}"
        )
        task = CompiledTask(
            index=0,
            label=f"{request.category.value} 素材板 ({len(request.items)} 项)",
            kind=ArtboardKind.ASSET_SHEET.value,
            prompt=prompt,
            image_size=request.image_size.value,
            aspect_ratio=ratio.value,
            canvas_bg=request.canvas_bg,
            reference_paths=ref_paths,
            reference_urls=ref_urls,
            parent_artboard_id=(extra_ref or anchor_board).id if (extra_ref or anchor_board) else None,
            expected_labels=tuple(request.items),
            metadata={"category": request.category.value, "items": list(request.items)},
            style_id=style.id if style else None,
        )
        return CompiledPlan("studio.assets", project.id, request.model_dump(mode="json"), (task,))
