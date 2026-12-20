"""Structured LLM/VLM Design Intelligence Engine (OpenAI SDK + Isolated Context Packets + Offline Mock)."""

from __future__ import annotations

import base64
import io
import json
import os
import re
from pathlib import Path
from typing import Any, TypeVar

from openai import APITimeoutError, OpenAI
from PIL import Image, ImageDraw
from pydantic import BaseModel, ValidationError

from .config import resolve_effective_config
from .domain import normalize_state_key

from .context import (
    ArtboardAnalysisContextPacket,
    AssetContextPacket,
    ExploreContextPacket,
    FlowAuditContextPacket,
    IterateContextPacket,
    PrototypeContextPacket,
    SiteMapContextPacket,
    StateExpansionContextPacket,
    StyleAnalysisContextPacket,
)
from .contracts import (
    ArtboardSemantic,
    AssetCategory,
    AssetPlanOutput,
    ColorRoleToken,
    CritiqueIssue,
    DesignCritique,
    DesignTokens,
    DomainEntity,
    DomainEntityField,
    ExploreDirectionSpec,
    ExplorePlanOutput,
    FlowAuditIssue,
    FlowAuditOutput,
    HotspotTransition,
    HotspotTrigger,
    InteractiveHotspot,
    IteratePlanOutput,
    MissingScreenSuggestion,
    NavigationItem,
    NavigationShell,
    PlannedFeedbackPin,
    PlannedScreenItem,
    PlannedStateSpec,
    Platform,
    ProductModuleSpec,
    ProductSpec,
    PrototypePlanOutput,
    RecommendedAction,
    ScreenExtent,
    SiteMapNode,
    SiteMapSpec,
    StateExpansionPlanOutput,
    UIComponentNode,
    UserJourneySpec,
)
from .ports import DesignIntelligencePort, IntelligenceError

TModel = TypeVar("TModel", bound=BaseModel)

DEFAULT_GATEWAY_URL = "http://127.0.0.1:8317/v1"
DEFAULT_TEXT_MODEL = "gpt-6.2-sol"
DEFAULT_VISION_MODEL = "gemini-4-neon"


def _resolve_llm_credentials() -> tuple[str | None, str, str, str]:
    """Resolve (api_key, base_url, text_model, vision_model) from explicit credentials and Studio settings."""
    effective, _, _ = resolve_effective_config()
    cfg = effective.intelligence
    key = os.environ.get("FLOWDRAFT_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    return key, cfg.base_url.rstrip("/"), cfg.text_model, cfg.vision_model


def _overlay_coordinate_grid(img: Image.Image) -> Image.Image:
    """Draw subtle 10% percentage ruler lines & tick labels on a copy so VLM bounding boxes align accurately."""
    base = img.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    w, h = base.size
    line_color = (37, 99, 235, 72)
    badge_bg = (15, 23, 42, 175)
    badge_fg = (255, 255, 255, 235)
    for pct in range(10, 100, 10):
        x = int(round(w * pct / 100.0))
        y = int(round(h * pct / 100.0))
        draw.line([(x, 0), (x, h)], fill=line_color, width=1)
        draw.line([(0, y), (w, y)], fill=line_color, width=1)
        draw.rectangle((x + 2, 2, x + 22, 15), fill=badge_bg)
        draw.text((x + 4, 3), str(pct), fill=badge_fg)
        draw.rectangle((2, y + 2, 22, y + 15), fill=badge_bg)
        draw.text((4, y + 3), str(pct), fill=badge_fg)
    return Image.alpha_composite(base, overlay).convert("RGB")


def _encode_image_data_url(image_path: str | Path, *, max_side: int = 2048, with_grid: bool = False) -> str | None:
    """Resize large 4K artboards to a crisp VLM-friendly JPEG data URL, optionally with a 10% coordinate ruler grid."""
    path = Path(image_path)
    if not path.is_file():
        return None
    with Image.open(path) as img:
        rgb = img.convert("RGB")
        w, h = rgb.size
        if max(w, h) > max_side:
            scale = max_side / max(w, h)
            rgb = rgb.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
        if with_grid:
            rgb = _overlay_coordinate_grid(rgb)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=92)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _extract_json_object(text: str) -> str:
    """Extract the first balanced JSON object from raw model text."""
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        return fence.group(1)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


class OpenAIDesignIntelligence(DesignIntelligencePort):
    """Production LLM/VLM design intelligence engine via OpenAI-compatible SDK with strict context isolation."""

    name = "openai"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        text_model: str | None = None,
        vision_model: str | None = None,
        timeout: float = 240.0,
    ):
        res_key, res_url, res_text, res_vision = _resolve_llm_credentials()
        self.api_key = api_key or res_key
        self.base_url = (base_url or res_url).rstrip("/")
        self.text_model = text_model or model or res_text
        self.vision_model = vision_model or model or res_vision
        self.model = self.text_model if self.text_model == self.vision_model else f"{self.text_model} + {self.vision_model}"
        if not self.api_key:
            raise IntelligenceError(
                "未找到 LLM API Key，请设置 FLOWDRAFT_LLM_API_KEY / OPENAI_API_KEY"
            )
        self.client = OpenAI(base_url=self.base_url, api_key=self.api_key, timeout=timeout, max_retries=0)

    def _invoke_structured(
        self,
        schema: type[TModel],
        system_prompt: str,
        user_text: str,
        *,
        image_paths: list[str] | None = None,
        with_grid: bool = False,
        temperature: float = 0.25,
        max_tokens: int | None = None,
    ) -> TModel:
        if max_tokens is None:
            effective, _, _ = resolve_effective_config()
            max_tokens = max(4096, effective.intelligence.max_tokens)
        user_content: Any
        encoded_images = [
            url
            for p in (image_paths or [])
            if p and (url := _encode_image_data_url(p, with_grid=with_grid)) is not None
        ]
        active_model = self.vision_model if encoded_images else self.text_model
        if encoded_images:
            user_content = [{"type": "text", "text": user_text}]
            for data_url in encoded_images:
                user_content.append({"type": "image_url", "image_url": {"url": data_url}})
        else:
            user_content = user_text

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]
        try:
            resp = self.client.beta.chat.completions.parse(
                model=active_model,
                messages=messages,
                response_format=schema,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            parsed = resp.choices[0].message.parsed
            if parsed is not None:
                return parsed
            raw = resp.choices[0].message.content or ""
            if raw:
                return schema.model_validate_json(_extract_json_object(raw))
        except APITimeoutError as timeout_exc:
            raise IntelligenceError(f"结构化智能调用超时 ({active_model}): {timeout_exc}") from timeout_exc
        except Exception as primary_exc:
            # If truncated by max_tokens, expand budget before falling back.
            is_truncated = "length limit" in str(primary_exc).lower() or "lengthfinishreason" in type(primary_exc).__name__.lower()
            fallback_max_tokens = min(65536, max_tokens * 2) if is_truncated else max_tokens
            try:
                schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
                fallback_sys = (
                    f"{system_prompt}\n\n"
                    "You MUST output ONLY a single valid JSON object strictly matching this JSON Schema:\n"
                    f"{schema_json}"
                )
                resp2 = self.client.chat.completions.create(
                    model=active_model,
                    messages=[
                        {"role": "system", "content": fallback_sys},
                        {"role": "user", "content": user_content},
                    ],
                    response_format={"type": "json_object"},
                    temperature=temperature,
                    max_tokens=fallback_max_tokens,
                )
                raw2 = resp2.choices[0].message.content or ""
                return schema.model_validate_json(_extract_json_object(raw2))
            except (ValidationError, Exception) as fallback_exc:
                raise IntelligenceError(
                    f"结构化智能调用失败 ({active_model}): {primary_exc} | fallback: {fallback_exc}"
                ) from fallback_exc
        raise IntelligenceError(f"模型 {active_model} 未返回有效结构化输出")

    def plan_product(self, idea: str, *, platform: Platform | None = None) -> ProductSpec:
        system = (
            "You are a Principal Product Architect & Design Director (OOUX & Interaction Architecture). "
            "Transform a rough user idea into a crisp, production-ready ProductSpec (in Chinese, keeping standard UI terms). "
            "Define concrete JTBD, 3-5 strict visual/UX constraints, core OOUX `domain_entities` (with consistent fields, units, sample values, lifecycle states, and banned synonyms), "
            "explicit `navigation_shells` (locking primary tab/sidebar items and secondary/immersive chrome rules), a cross-screen `glossary`, "
            "clear IA modules, end-to-end user journeys, and an initial `site_map` of core screens matching the product's real scope "
            "(each with id, name, module, role, extent, actionable UI brief, key_actions, navigates_to, and required_states). "
            "Avoid generic fluff; make every entity, navigation shell, screen name and constraint directly actionable for UI design."
        )
        plat_note = f"\nUser preferred platform: {platform.value}" if platform else ""
        user = f"User product idea:\n{idea}{plat_note}"
        return self._invoke_structured(ProductSpec, system, user, temperature=0.35)

    def plan_sitemap(self, ctx: SiteMapContextPacket) -> SiteMapSpec:
        system = (
            "You are a Principal Information Architect designing a production-grade Site Map in Chinese. "
            "Output the core screens across the product's IA modules. Reuse exact names of already-designed screens where they fit, "
            "and incorporate high-priority missing screens. Give each screen a clear, actionable `brief`, `key_actions`, `navigates_to`, and `required_states`."
        )
        existing_text = "\n".join(
            f"- {s['name']} (id={s['id']}, kind={s['kind']}, role={s.get('role', '')})" for s in ctx.existing_screens
        )
        missing_text = "\n".join(
            f"- {m['name']}: {m['brief']} (from {m['triggered_by']})" for m in ctx.missing_screens
        )
        user = (
            f"{ctx.product.to_prompt_text()}\n"
            f"Existing Screens:\n{existing_text or 'None yet'}\n"
            f"Discovered Missing Screens:\n{missing_text or 'None'}\n"
            f"Additional IA focus: {ctx.idea or 'Complete end-to-end product Site Map.'}"
        )
        return self._invoke_structured(SiteMapSpec, system, user, temperature=0.3)

    def plan_explore(self, ctx: ExploreContextPacket) -> ExplorePlanOutput:
        system = (
            "You are a Creative Director designing truly orthogonal visual exploration directions for a real digital product. "
            "Given the isolated product context, propose EXACTLY the requested count of radically distinct, high-taste aesthetic directions. "
            "CRITICAL ANTI-CONVERGENCE RULE: Do NOT just rearrange layout blocks using the same color palette or reuse the same wireframe skeleton! "
            "Across the directions, you MUST dramatically vary: (1) light vs dark polarity (include at least one dark or rich-colored surface when count >= 3), "
            "(2) primary hue & material metaphor (e.g. editorial paper, precision matte instrument, botanical/tactile, high-contrast Swiss poster, luminous dark telemetry), "
            "(3) typography personality & spatial density, "
            "(4) interaction metaphor & primary layout archetype (e.g. focused instrument hero vs modular card dashboard vs timeline/editorial feed — NEVER repeat the same screen wireframe across directions). "
            "Each direction's prompt_hint MUST specify concrete background hex/tone, accent color, typography voice, layout archetype, and visual mood ready for a 4K UI image compiler."
        )
        parent_note = f"Branching from parent artboard: {ctx.parent_name} ({ctx.parent_kind})" if ctx.parent_name else ""
        user = (
            f"{ctx.product.to_prompt_text()}\n"
            f"Requested direction count: {ctx.count}\n"
            f"User focus / idea: {ctx.idea or 'Auto-select the most compelling hero entry screen for exploration.'}\n"
            f"{parent_note}"
        )
        imgs = [ctx.parent_image_path] if ctx.parent_image_path else None
        res = self._invoke_structured(ExplorePlanOutput, system, user, image_paths=imgs, temperature=0.65)
        if len(res.directions) > ctx.count:
            res = res.model_copy(update={"directions": res.directions[: ctx.count]})
        return res

    def analyze_style(self, ctx: StyleAnalysisContextPacket) -> DesignTokens:
        system = (
            "You are a Design Systems Architect with expert visual perception. "
            "Inspect the attached UI artboard image(s) and extract a complete, rigorous DesignTokens specification. "
            "When multiple reference screens are provided, synthesize the shared cross-screen color system, typography scale, "
            "corner radius & spacing rhythm, elevation/border treatment, icon/graphic style, and explicit do/don't rules. "
            "Also synthesize `compiled_rules` as a tight English prompt paragraph "
            "that enforces 100% visual consistency across subsequent screens and assets."
        )
        extra_names = ", ".join(name for name, _ in ctx.extra_reference_images)
        user = (
            f"{ctx.product.to_prompt_text()}\n"
            f"Primary Anchor Artboard: {ctx.artboard_name} ({ctx.width}x{ctx.height}, kind={ctx.artboard_kind})\n"
            f"{f'Additional Reference Screens: {extra_names}' if extra_names else ''}\n"
            f"Additional user style note: {ctx.user_note or 'None'}"
        )
        imgs = [p for p in [ctx.image_path, *(path for _, path in ctx.extra_reference_images)] if p]
        return self._invoke_structured(DesignTokens, system, user, image_paths=imgs or None, temperature=0.2)

    def plan_prototype(self, ctx: PrototypeContextPacket) -> PrototypePlanOutput:
        system = (
            "You are a Staff Product Designer planning a cohesive multi-screen prototype batch. "
            "Given the isolated product context, active StyleDNA, planned SiteMap nodes, existing screens, missing screens, "
            "and any attached cross-page reference screens, plan EXACTLY the requested count (1-6) of screens that form a tight, "
            "clickable user flow without duplicating existing screens. "
            "If reference screen images are attached, explicitly carry over their navigation chrome, card data fields, and visual hierarchy into the new screens' briefs. "
            "Specify `extent`: use 'scroll' for feed/catalog/detail/course pages with vertical depth, and 'viewport' for dashboards/modals/focused tools. "
            "In each screen's `brief`, enumerate exact UI modules, key data points, and primary CTA buttons so the 4K image compiler renders production-grade UI."
        )
        style_text = ctx.style.to_prompt_text() if ctx.style else "No StyleDNA anchored yet."
        sitemap_text = "\n".join(
            f"- [{n['module']}] {n['name']} ({n['role']}, {n['extent']}): {n['brief']}"
            + (f" | Actions: {', '.join(n.get('key_actions') or [])}" if n.get("key_actions") else "")
            + (f" | Navigates to: {', '.join(n.get('navigates_to') or [])}" if n.get("navigates_to") else "")
            for n in ctx.planned_sitemap_nodes
        )
        existing_text = "\n".join(f"- {s['name']} (kind={s['kind']})" for s in ctx.existing_screens)
        missing_text = "\n".join(
            f"- {m['name']}: {m['brief']} (triggered by {m['triggered_by']})" for m in ctx.missing_screens
        )
        ref_text = "\n".join(
            f"- Ref {i + 1}: {r['name']} ({r['kind']}) — {r.get('summary') or 'see attached image'}" for i, r in enumerate(ctx.reference_screens)
        )
        user = (
            f"{ctx.product.to_prompt_text()}\n"
            f"{style_text}\n"
            f"Cross-Page Reference Screens (inherit their structure & data continuity):\n{ref_text or 'None'}\n"
            f"Planned Undesigned SiteMap Nodes:\n{sitemap_text or 'None'}\n"
            f"Existing Screens (do NOT duplicate):\n{existing_text or 'None yet'}\n"
            f"Known Missing Screens from Hotspot Analysis:\n{missing_text or 'None'}\n"
            f"User request / flow focus: {ctx.idea or 'Plan the highest-priority undesigned core user flow.'}\n"
            f"Requested screen count: {ctx.count}"
        )
        ref_imgs = [r["image_path"] for r in ctx.reference_screens if r.get("image_path")][:6]
        res = self._invoke_structured(PrototypePlanOutput, system, user, image_paths=ref_imgs or None, temperature=0.35)
        if len(res.screens) > ctx.count:
            res = res.model_copy(update={"screens": res.screens[: ctx.count]})
        return res

    def audit_flow(self, ctx: FlowAuditContextPacket) -> FlowAuditOutput:
        system = (
            "You are a Principal Product Design Director conducting a cross-screen flow & consistency audit. "
            "Compare ALL attached UI screens side-by-side (in order Image 1..N) against the product definition and StyleDNA. "
            "Identify:\n"
            "1) `visual_consistency_issues`: color/surface drift, inconsistent corner radii, mismatched typography scale, inconsistent header or bottom tab bar across screens.\n"
            "2) `navigation_and_data_gaps`: mismatched tab labels, missing back navigation, data/field discontinuity between list/overview and detail screens, dead ends.\n"
            "3) `recommended_actions`: concrete next operations (studio.batch_transform / studio.iterate / studio.prototype / studio.system)."
        )
        style_text = ctx.style.to_prompt_text() if ctx.style else "No StyleDNA anchored yet."
        screens_text = "\n".join(
            f"- Image {i + 1}: {s['name']} (role={s['role']}) — {s.get('summary') or 'see image'}" for i, s in enumerate(ctx.screens)
        )
        links_text = "\n".join(f"- {l}" for l in ctx.links_summary)
        user = (
            f"{ctx.product.to_prompt_text()}\n"
            f"{style_text}\n"
            f"Audited Screens (in image order):\n{screens_text}\n"
            f"Known Prototype Links:\n{links_text or 'None'}\n"
            f"Audit Focus: {ctx.goal or 'Full visual consistency, navigation chrome alignment, and cross-screen data continuity audit.'}"
        )
        imgs = [s["image_path"] for s in ctx.screens if s.get("image_path")][:8]
        return self._invoke_structured(FlowAuditOutput, system, user, image_paths=imgs or None, temperature=0.2)

    def plan_states(self, ctx: StateExpansionContextPacket) -> StateExpansionPlanOutput:
        system = (
            "You are a Staff Interaction Designer specializing in comprehensive UI state design. "
            "Inspect the attached target screen image along with the product definition, StyleDNA, and SiteMap state requirements. "
            "Design 2-5 concrete, deeply product-specific UI states for THIS exact screen (avoid generic boilerplate!). "
            "Skip states that already exist. For each state, specify: `state_key`, Chinese `title`, real `trigger_condition`, "
            "concrete `ui_changes` (exact Chinese copy, empty illustration/skeleton/error recovery CTA, or dark-surface token mapping), "
            "and `prompt_directive` (dense English instructions for our image compiler to transform ONLY the content/theme while keeping navigation chrome and StyleDNA 100% consistent)."
        )
        style_text = ctx.style.to_prompt_text() if ctx.style else "No StyleDNA anchored yet."
        user = (
            f"{ctx.product.to_prompt_text()}\n"
            f"{style_text}\n"
            f"Target Screen: {ctx.artboard_name} (role={ctx.screen_role}, {ctx.width}x{ctx.height})\n"
            f"Screen Summary: {ctx.screen_summary or 'Inspect attached image.'}\n"
            f"Known Components: {', '.join(ctx.components_summary) or 'Inspect attached image.'}\n"
            f"SiteMap Required States: {', '.join(ctx.sitemap_required_states) or 'empty, loading, error, dark'}\n"
            f"Already Generated States (skip these): {', '.join(ctx.existing_states) or 'None'}\n"
            f"Requested Priority States: {', '.join(ctx.requested_states) or 'Auto-select highest value states'}\n"
            f"User Idea: {ctx.idea or 'Cover essential real-world edge states and theme/completion states for this screen.'}"
        )
        imgs = [ctx.image_path] if ctx.image_path else None
        return self._invoke_structured(StateExpansionPlanOutput, system, user, image_paths=imgs, temperature=0.3)

    def analyze_artboard(self, ctx: ArtboardAnalysisContextPacket) -> ArtboardSemantic:
        system = (
            "You are a Senior Product Designer & Vision-Language UI Contract Verifier. "
            "Carefully examine the attached UI artboard image (with 10% percentage ruler overlay) against its Page Contract, Navigation Shell, Domain Glossary, and StyleDNA to produce a spatially accurate ArtboardSemantic object.\n"
            "CRITICAL COORDINATE & CONTRACT-GROUNDING RULES:\n"
            "- All coordinates (x_pct, y_pct, w_pct, h_pct) are percentages in [0, 100] relative to the full image width and height.\n"
            "- (x_pct, y_pct) is the TOP-LEFT corner of the bounding box; (w_pct, h_pct) is its width and height.\n"
            "- Tightly wrap actual visible interactive controls (buttons, bottom tab items, cards, back arrows, search bars, FABs) in `hotspots`.\n"
            "- Ground every expected action/navigation in the Page Contract onto its exact visible control; if a required control or navigation entry is NOT rendered on the image, list it in `missing_triggers`.\n"
            "- Report any navigation shell mismatch, wrong active tab highlight, glossary drift, or StyleDNA violation in `contract_violations`.\n"
            "- For each hotspot, if a matching target screen exists in the sibling artboard list, set `target_artboard_id` to its exact id AND `target_screen_name` to its name. "
            "If the target screen does not exist yet, prefer matching a name from Planned SiteMap Screens, set `target_artboard_id` to null, and add it to `missing_screens`.\n"
            "- Provide a candid, actionable `critique` with score (1-10) and spatially located `issues` (x_pct, y_pct at issue center).\n"
            "- Recommend 2-3 high-value `next_actions` using exact operation names (ai.plan_states / studio.iterate / studio.prototype / studio.anchor / studio.system / studio.assets)."
        )
        siblings_text = "\n".join(f"- id={s['id']} | name={s['name']} | kind={s['kind']}" for s in ctx.sibling_screens)
        style_text = ctx.style.to_prompt_text() if ctx.style else "No StyleDNA anchored yet."
        contract_text = (
            json.dumps(ctx.page_contract, ensure_ascii=False)
            if ctx.page_contract
            else "No bound Page contract yet."
        )
        user = (
            f"{ctx.product.to_prompt_text()}\n"
            f"{style_text}\n"
            f"Target Artboard: id={ctx.artboard_id}, name={ctx.artboard_name}, kind={ctx.artboard_kind}, size={ctx.width}x{ctx.height}\n"
            f"Bound Page Contract (verify these actions & navigations are visibly rendered):\n{contract_text}\n"
            f"Sibling Artboards available for prototype jump linking:\n{siblings_text or 'None yet'}\n"
            f"Planned SiteMap Screen Names: {', '.join(ctx.planned_sitemap_names) or 'None'}\n"
            f"Additional analysis focus: {ctx.goal or 'Full contract grounding, component detection, clickable hotspot mapping, UX critique, and missing screen discovery.'}"
        )
        imgs = [ctx.image_path] if ctx.image_path else None
        return self._invoke_structured(ArtboardSemantic, system, user, image_paths=imgs, with_grid=True, temperature=0.15)

    def plan_iterate(self, ctx: IterateContextPacket) -> IteratePlanOutput:
        system = (
            "You are a Senior UI Designer translating natural language revision feedback into precise Figma-style spatial pins and iteration instructions. "
            "Inspect the attached artboard image (with 10% percentage ruler overlay) and convert the user's feedback into:\n"
            "1) `rationale`: concise strategy explanation.\n"
            "2) `change`: refined overall directive (or null if purely localized pins).\n"
            "3) `pins`: spatially accurate (x_pct, y_pct) coordinates pointing to the exact UI regions to modify, with crisp actionable comments. Never delete protected existing navigation/hotspots unless explicitly requested.\n"
            "4) `states`: optional derived states (empty / error / loading / dark / success) ONLY if requested or clearly beneficial."
        )
        style_text = ctx.style.to_prompt_text() if ctx.style else ""
        sem_note = f"\nPrior VLM Critique: {json.dumps(ctx.prior_critique, ensure_ascii=False)[:4000]}" if ctx.prior_critique else ""
        protect_note = f"\nProtected Existing Links (keep intact): {', '.join(ctx.protected_links)}" if ctx.protected_links else ""
        user = (
            f"{ctx.product.to_prompt_text()}\n"
            f"{style_text}\n"
            f"Artboard: {ctx.artboard_name} ({ctx.width}x{ctx.height}, kind={ctx.artboard_kind}){protect_note}{sem_note}\n"
            f"User revision idea: {ctx.idea}"
        )
        imgs = [ctx.image_path] if ctx.image_path else None
        return self._invoke_structured(IteratePlanOutput, system, user, image_paths=imgs, with_grid=True, temperature=0.25)

    def plan_assets(self, ctx: AssetContextPacket) -> AssetPlanOutput:
        system = (
            "You are an Art Director planning a cohesive batch of isolated UI assets (icons, illustrations, tutorials, badges, widgets) "
            "to be rendered on a flat solid-color sprite sheet for automatic extraction and alpha matting. "
            "Output EXACTLY the requested count of concrete, visually distinct item names in Chinese, "
            "a cohesive `style_note` aligned with the project's StyleDNA, and a high-contrast `canvas_bg` hex color (usually #FFFFFF or #0F172A for light/white icons)."
        )
        style_text = ctx.style.to_prompt_text() if ctx.style else "No StyleDNA anchored yet."
        user = (
            f"{ctx.product.to_prompt_text()}\n"
            f"{style_text}\n"
            f"Existing Screens: {', '.join(ctx.screen_names) or 'None'}\n"
            f"Requested Category: {ctx.category or 'Auto-select best fit'}\n"
            f"Requested Count: {ctx.count}\n"
            f"User Asset Idea: {ctx.idea or 'Recommend the highest-impact cohesive asset pack for this product.'}"
        )
        res = self._invoke_structured(AssetPlanOutput, system, user, temperature=0.35)
        if len(res.items) > ctx.count:
            res = res.model_copy(update={"items": res.items[: ctx.count]})
        return res


def _mock_product_name(idea: str) -> str:
    """Deterministic short product name for the offline mock engine (never cut mid-word at a fixed length)."""
    text = re.split(r"[，,。；;！!？?\n]", idea.strip())[0].strip()
    if "的" in text:
        tail = text.split("的")[-1].strip()
        if len(tail) >= 2:
            text = tail
    text = re.sub(r"^(?:一款|一个|面向|为|做|打造|构建)\s*", "", text).strip()
    text = re.sub(r"\s*(?:小程序|APP|App|app|系统|平台|应用)$", "", text).strip()
    if len(text) > 16:
        text = text[:16].rstrip("与和及· ") + "…"
    return text or "灵感产品"


class MockDesignIntelligence(DesignIntelligencePort):
    """Deterministic offline intelligence engine for tests and zero-network development."""

    name = "mock"
    model = "mock-intelligence-v4"

    def plan_product(self, idea: str, *, platform: Platform | None = None) -> ProductSpec:
        clean = idea.strip()
        name = _mock_product_name(clean)
        plat = platform or (Platform.WEB if any(k in clean.lower() for k in ("web", "后台", "saas", "网页")) else Platform.MOBILE)
        return ProductSpec(
            name=name,
            tagline=f"{name} · 专注核心体验的高效产品",
            brief=clean,
            platform=plat,
            target_users=["核心高频用户", "追求效率与视觉质感的创作者"],
            core_jobs=["快速完成核心主任务", "随时查看进度与结构化反馈", "沉淀可复用的个人资产"],
            constraints=["首屏 3 秒内看清核心状态与主操作", "层级克制、留白透气、拒绝信息堆砌", "全流程保持一致的色彩与组件规范"],
            modules=[
                ProductModuleSpec(name="核心工作台", purpose="承接高频入口与今日概览", key_screens=["今日概览", "快捷执行"]),
                ProductModuleSpec(name="内容与计划", purpose="结构化浏览与深度执行", key_screens=["计划列表", "任务详情"]),
                ProductModuleSpec(name="洞察与个人", purpose="数据复盘与偏好配置", key_screens=["数据复盘", "个人中心"]),
            ],
            journeys=[
                UserJourneySpec(name="核心主闭环", goal="从首页直接启动并完成一次核心操作", steps=["今日概览", "任务详情", "数据复盘"]),
                UserJourneySpec(name="浏览与规划", goal="发现并安排后续计划", steps=["今日概览", "计划列表", "任务详情"]),
            ],
            brand_keywords=["克制", "精准", "高质感", "轻盈"],
            domain_entities=[
                DomainEntity(
                    id="ent_task",
                    name="核心计划",
                    description="用户创建并持续跟踪的核心计划对象",
                    fields=[
                        DomainEntityField(name="进度", type="number", unit="%", sample="68%"),
                        DomainEntityField(name="阶段", type="string", sample="第 4 周"),
                    ],
                    lifecycle_states=["planned", "active", "completed"],
                    glossary_banned=["待办项"],
                )
            ],
            navigation_shells=[
                NavigationShell(
                    id="shell_main_tabs",
                    name="主底栏导航",
                    pattern="tab_bar",
                    items=[
                        NavigationItem(label="今日概览", icon="home", target_screen="今日概览"),
                        NavigationItem(label="计划列表", icon="list", target_screen="计划列表"),
                        NavigationItem(label="数据复盘", icon="chart", target_screen="数据复盘"),
                    ],
                    chrome_rules="一级 Tab 页显示固定 3 项底栏；二级详情页隐藏底栏并显示左上角返回箭头",
                )
            ],
            glossary=["统一使用『核心计划』，禁用『待办项』"],
            site_map=[
                SiteMapNode(id="pg_home", name="今日概览", module="核心工作台", role="home", extent=ScreenExtent.VIEWPORT, brief="顶部状态概览、核心进度环、今日卡片与主行动按钮", key_actions=["启动核心任务", "切换计划", "查看复盘"], navigates_to=["计划列表", "数据复盘"], required_states=["empty", "loading", "dark"]),
                SiteMapNode(id="pg_plan", name="计划列表", module="内容与计划", role="feed", extent=ScreenExtent.SCROLL, brief="可向下滑动的多阶段计划卡片流、顶部分类筛选与进度标签", key_actions=["筛选分类", "查看详情"], navigates_to=["任务详情", "今日概览"], required_states=["empty", "loading", "error"]),
                SiteMapNode(id="pg_detail", name="任务详情", module="内容与计划", role="detail", extent=ScreenExtent.SCROLL, brief="步骤拆解卡片、关键指标与底部执行按钮", key_actions=["开始执行", "返回列表"], navigates_to=["计划列表", "数据复盘"], required_states=["loading", "completed"]),
                SiteMapNode(id="pg_analytics", name="数据复盘", module="洞察与个人", role="analytics", extent=ScreenExtent.VIEWPORT, brief="趋势折线图、周期切换与关键指标对比卡", key_actions=["切换周期", "返回首页"], navigates_to=["今日概览"], required_states=["empty", "dark"]),
            ],
        )

    def plan_sitemap(self, ctx: SiteMapContextPacket) -> SiteMapSpec:
        nodes = [
            SiteMapNode(id="pg_home", name="今日概览", module="核心工作台", role="home", extent=ScreenExtent.VIEWPORT, brief="核心状态总览与主行动入口", key_actions=["启动任务", "浏览计划"], navigates_to=["计划列表", "数据复盘"], required_states=["empty", "loading", "dark"]),
            SiteMapNode(id="pg_plan", name="计划列表", module="内容与计划", role="feed", extent=ScreenExtent.SCROLL, brief="多阶段计划与分类筛选长列表", key_actions=["筛选", "进入详情"], navigates_to=["任务详情"], required_states=["empty", "error"]),
            SiteMapNode(id="pg_detail", name="任务详情", module="内容与计划", role="detail", extent=ScreenExtent.SCROLL, brief="详细步骤指导与执行操作栏", key_actions=["完成任务", "返回"], navigates_to=["数据复盘"], required_states=["loading", "completed"]),
            SiteMapNode(id="pg_analytics", name="数据复盘", module="洞察与个人", role="analytics", extent=ScreenExtent.VIEWPORT, brief="核心趋势图与阶段对比", key_actions=["切换周期"], navigates_to=["今日概览"], required_states=["empty", "dark"]),
        ]
        existing_names = {n.name for n in nodes}
        for idx, ms in enumerate(ctx.missing_screens, start=1):
            if ms["name"] not in existing_names:
                nodes.append(
                    SiteMapNode(
                        id=f"pg_ext_{idx}",
                        name=ms["name"],
                        module="扩展闭环",
                        role="detail",
                        extent=ScreenExtent(ms.get("extent", "viewport")),
                        brief=ms.get("brief") or f"{ms['name']}核心功能与交互",
                        required_states=["empty", "loading"],
                    )
                )
        return SiteMapSpec(
            rationale=f"围绕「{ctx.product.name}」梳理端到端核心站点地图，覆盖主闭环与已发现的缺失页面。",
            nodes=nodes,
        )

    def plan_explore(self, ctx: ExploreContextPacket) -> ExplorePlanOutput:
        presets = [
            ExploreDirectionSpec(
                name="瑞士极简专业风",
                concept="高留白、强数字排版与单点品牌强调色，突出效率与信赖感",
                palette_hint="浅灰白底 #F8FAFC + 深石板文字 #0F172A + 钴蓝主色 #2563EB",
                layout_hint="顶部核心 KPI 焦点区 + 清晰模块化卡片列表",
                prompt_hint="Swiss editorial precision UI, crisp #F8FAFC canvas, #0F172A typography, #2563EB sharp accent, generous whitespace, high-legibility numeric hierarchy",
            ),
            ExploreDirectionSpec(
                name="温润触感编辑风",
                concept="暖纸质感底色与柔和圆角卡片，降低工具压迫感、增强陪伴感",
                palette_hint="暖米白底 #FAF7F2 + 炭棕文字 #292524 + 琥珀橙强调 #D97706",
                layout_hint="自然呼吸感双栏卡片与温和视觉引导",
                prompt_hint="Warm tactile editorial UI, soft warm paper #FAF7F2 background, rounded soft cards, earthy #D97706 amber accent, friendly organic balance",
            ),
            ExploreDirectionSpec(
                name="高能深色仪表风",
                concept="深邃暗色表面配合高对比数据发光层，强化专业数据张力",
                palette_hint="深炭底 #0F172A + 浮层卡片 #1E293B + 霓虹青强调 #10B981",
                layout_hint="高对比环形数据主视觉 + 紧凑数据仪表卡",
                prompt_hint="Sleek dark telemetry UI, deep #0F172A charcoal canvas, elevated #1E293B cards, luminous #10B981 emerald data accents, crisp pro metrics",
            ),
            ExploreDirectionSpec(
                name="通透空间轻质感",
                concept="轻盈微透层次与精致线性图标，展现现代空间感",
                palette_hint="淡蓝雾底 #F1F5F9 + 纯白浮卡 #FFFFFF + 靛紫主色 #4F46E5",
                layout_hint="层次分明的悬浮主卡与底部清晰导航",
                prompt_hint="Airy spatial UI, soft #F1F5F9 backdrop, crisp #FFFFFF layered cards, refined #4F46E5 indigo accent, delicate micro-icons",
            ),
        ]
        chosen = presets[: max(1, min(ctx.count, len(presets)))]
        return ExplorePlanOutput(
            rationale=f"围绕「{ctx.product.name}」的核心场景，从信息密度、明暗调性与质感隐喻正交拉开差异。",
            focus_prompt=ctx.idea or f"{ctx.product.name} 核心首页主视图与关键任务入口",
            directions=chosen,
        )

    def analyze_style(self, ctx: StyleAnalysisContextPacket) -> DesignTokens:
        return DesignTokens(
            style_name=f"{ctx.artboard_name} · 设计系统",
            aesthetic_summary="克制现代的数字界面语言，强调清晰的视觉层级、高对比核心操作与柔和的卡片层次。",
            color_roles=[
                ColorRoleToken(role="background", hex="#F8FAFC", usage="全局画布底色"),
                ColorRoleToken(role="surface", hex="#FFFFFF", usage="内容卡片与浮层容器"),
                ColorRoleToken(role="primary", hex="#2563EB", usage="主行动按钮与关键高亮"),
                ColorRoleToken(role="text", hex="#0F172A", usage="主标题与核心数据"),
                ColorRoleToken(role="muted", hex="#64748B", usage="辅助说明与次级标签"),
            ],
            typography_rules="无衬线现代字体；大号加粗等宽数字用于核心指标，正文 14px/1.5 行高，层级对比明确。",
            spacing_and_radius="8px 基准网格；外层卡片圆角 16px，按钮圆角 12px，区块间距 16-20px。",
            surface_and_elevation="浅灰底托起纯白卡片，配合 1px 低透明描边与克制柔影，避免厚重阴影。",
            icon_and_graphic_style="2px 等宽圆头线性图标，关键状态使用实心品牌色高亮。",
            do_rules=["保持单页只有一个高对比主 CTA", "卡片内部留白不小于 16px", "核心数字优先于装饰文案"],
            dont_rules=["禁止高饱和渐变背景", "禁止超过 3 种强调色混用", "禁止无意义的边框堆叠"],
            compiled_rules=(
                "Crisp #F8FAFC backdrop with #FFFFFF 16px-radius cards, 1px subtle border, "
                "#0F172A bold sans-serif typography, #2563EB primary CTA pill, 2px rounded stroke icons, "
                "strict 8px spacing grid, zero clutter." + (f" {ctx.user_note}" if ctx.user_note else "")
            ),
        )

    def plan_prototype(self, ctx: PrototypeContextPacket) -> PrototypePlanOutput:
        existing_names = {s["name"] for s in ctx.existing_screens}
        candidates: list[PlannedScreenItem] = []
        for n in ctx.planned_sitemap_nodes:
            name = n.get("name", "")
            if name and name not in existing_names and all(c.name != name for c in candidates):
                candidates.append(
                    PlannedScreenItem(
                        name=name,
                        role=n.get("role", "screen"),
                        brief=n.get("brief") or f"{name}核心功能与内容模块",
                        extent=ScreenExtent(n.get("extent", "viewport")),
                        key_actions=list(n.get("key_actions") or []) or ["主操作", "返回"],
                        navigates_to=list(n.get("navigates_to") or []),
                    )
                )
        for ms in ctx.missing_screens:
            name = ms.get("name", "")
            if name and name not in existing_names and all(c.name != name for c in candidates):
                candidates.append(
                    PlannedScreenItem(
                        name=name,
                        role="detail",
                        brief=ms.get("brief") or f"{name}核心功能与操作区",
                        extent=ScreenExtent(ms.get("extent", "viewport")),
                        key_actions=["返回上一页", "执行主操作"],
                    )
                )
        defaults = [
            PlannedScreenItem(name="今日概览", role="home", brief="顶部状态问候、核心进度环、今日核心任务卡片与底部主操作按钮", extent=ScreenExtent.VIEWPORT, key_actions=["开始核心任务", "查看计划列表"], navigates_to=["计划列表", "数据复盘"]),
            PlannedScreenItem(name="计划列表", role="feed", brief="可向下滚动的多阶段计划卡片流、顶部分类筛选标签与进度条", extent=ScreenExtent.SCROLL, key_actions=["筛选分类", "打开任务详情"], navigates_to=["任务详情", "今日概览"]),
            PlannedScreenItem(name="数据复盘", role="analytics", brief="本周趋势折线图、关键指标对比卡与历史记录列表", extent=ScreenExtent.VIEWPORT, key_actions=["切换周期", "返回首页"], navigates_to=["今日概览"]),
        ]
        for item in defaults:
            if item.name not in existing_names and all(c.name != item.name for c in candidates):
                candidates.append(item)
        chosen = candidates[: max(1, min(ctx.count, 6))] or defaults[: ctx.count]
        return PrototypePlanOutput(
            flow_name=ctx.idea[:18] if ctx.idea else f"{ctx.product.name} 核心闭环原型",
            rationale="优先依据产品 SiteMap 未设计节点与热区缺失页拆分画板，兼顾标准一屏与长滑屏深度。",
            screens=chosen,
        )

    def plan_states(self, ctx: StateExpansionContextPacket) -> StateExpansionPlanOutput:
        existing = {normalize_state_key(s) for s in ctx.existing_states}
        catalog = [
            PlannedStateSpec(
                state_key="empty",
                title="首次使用空状态",
                trigger_condition=f"用户首次进入「{ctx.artboard_name}」，尚未产生任何业务数据",
                ui_changes="保留顶部标题与底部导航，主体区域替换为轻盈线稿插画、清晰引导文案与单点高对比主行动按钮",
                prompt_directive=f"Transform the main content region of '{ctx.artboard_name}' into a calm, welcoming first-time empty state with a subtle line illustration, friendly Chinese onboarding copy, and one high-contrast primary CTA pill. Keep top bar and bottom navigation identical.",
            ),
            PlannedStateSpec(
                state_key="loading",
                title="数据加载骨架态",
                trigger_condition="弱网或首次拉取远程数据时展示",
                ui_changes="保持卡片轮廓与网格对齐，内部文字与图表替换为柔和脉冲灰底骨架占位条",
                prompt_directive=f"Transform the content cards of '{ctx.artboard_name}' into a crisp skeleton loading state with subtle rounded gray shimmer placeholders matching the exact card layout. Keep navigation chrome unchanged.",
            ),
            PlannedStateSpec(
                state_key="error",
                title="网络异常恢复态",
                trigger_condition="接口请求失败或离线无缓存时触发",
                ui_changes="展示克制的断网图标、简明原因说明与『重新加载』主按钮，避免刺眼红屏",
                prompt_directive=f"Transform the content area of '{ctx.artboard_name}' into a clean offline/error recovery state with a minimal icon, concise Chinese message, and a clear retry button matching the Style DNA.",
            ),
            PlannedStateSpec(
                state_key="dark",
                title="夜间深色模式",
                trigger_condition="用户开启系统深色外观或夜间使用场景",
                ui_changes="将浅色底切换为深炭灰表面层次，卡片微提亮，保持品牌强调色高对比可读性",
                prompt_directive=f"Convert '{ctx.artboard_name}' into a refined dark mode theme using deep charcoal background, elevated slate cards, crisp high-contrast light typography, and preserved brand accent colors while keeping layout 100% identical.",
            ),
            PlannedStateSpec(
                state_key="completed",
                title="任务完成反馈态",
                trigger_condition="用户完成当前页面的核心操作并成功保存结果后",
                ui_changes="保留页面骨架，展示明确的完成标记、关键结果摘要与下一步行动入口",
                prompt_directive=f"Transform '{ctx.artboard_name}' into a satisfying completed/success confirmation state with a clear checkmark, concise result summary and a primary next-step CTA. Keep navigation chrome and StyleDNA identical.",
            ),
        ]
        by_key = {normalize_state_key(s.state_key): s for s in catalog}
        requested = [str(s).strip() for s in ctx.requested_states if str(s).strip()]
        source = requested or [str(s).strip() for s in ctx.sitemap_required_states if str(s).strip()]
        specs: list[PlannedStateSpec] = []
        seen = set(existing)
        for raw in source:
            key = normalize_state_key(raw)
            if not key or key in seen:
                continue
            seen.add(key)
            spec = by_key.get(key)
            if spec is None:
                label = re.split(r"[：:·]", raw, maxsplit=1)[0].strip() or key
                spec = PlannedStateSpec(
                    state_key=key,
                    title=label,
                    trigger_condition=raw,
                    ui_changes=f"围绕「{ctx.artboard_name}」呈现「{raw}」状态：保留导航框架与品牌风格，清晰呈现该状态的主信息与可恢复操作。",
                    prompt_directive=f"Render the '{key}' state of '{ctx.artboard_name}': {raw}. Keep navigation chrome and visual identity identical; transform only the content region with realistic copy and a clear primary or recovery action.",
                )
            specs.append(spec)
        if not source:
            specs = [s for s in catalog[:3] if normalize_state_key(s.state_key) not in existing]
        return StateExpansionPlanOutput(
            screen_name=ctx.artboard_name,
            rationale=f"结合「{ctx.product.name}」的业务场景，为「{ctx.artboard_name}」补全关键异常与体验状态。",
            states=specs[:6],
        )

    def analyze_artboard(self, ctx: ArtboardAnalysisContextPacket) -> ArtboardSemantic:
        first_target = ctx.sibling_screens[0] if ctx.sibling_screens else None
        second_target = ctx.sibling_screens[1] if len(ctx.sibling_screens) > 1 else None
        missing_name = "任务详情" if not second_target else "个人设置"
        hotspots = [
            InteractiveHotspot(
                id="hs_primary_cta",
                label="点击主行动按钮",
                component_kind="button",
                x_pct=12.0,
                y_pct=78.0,
                w_pct=76.0,
                h_pct=10.0,
                trigger=HotspotTrigger.TAP,
                transition=HotspotTransition.PUSH,
                target_artboard_id=first_target["id"] if first_target else None,
                target_screen_name=first_target["name"] if first_target else missing_name,
                rationale="主 CTA 引导进入核心执行流程",
            ),
            InteractiveHotspot(
                id="hs_top_card",
                label="点击核心内容卡片",
                component_kind="card",
                x_pct=8.0,
                y_pct=30.0,
                w_pct=84.0,
                h_pct=18.0,
                trigger=HotspotTrigger.TAP,
                transition=HotspotTransition.PUSH,
                target_artboard_id=second_target["id"] if second_target else None,
                target_screen_name=second_target["name"] if second_target else missing_name,
                rationale="点击卡片进入对应详情页",
            ),
        ]
        missing = []
        if not second_target:
            missing.append(
                MissingScreenSuggestion(
                    name=missing_name,
                    brief=f"承接「{ctx.artboard_name}」核心卡片点击后的完整详情与操作页面",
                    extent=ScreenExtent.SCROLL,
                    triggered_by="点击核心内容卡片",
                )
            )
        return ArtboardSemantic(
            summary=f"「{ctx.artboard_name}」是 {ctx.product.name} 的核心界面画板，包含顶部视觉焦点区、模块化信息卡片与底部主操作入口。",
            screen_role="home" if "首页" in ctx.artboard_name or "概览" in ctx.artboard_name else ctx.artboard_kind,
            visual_style_notes="结构清晰，色彩层级分明，卡片边界整齐。",
            components=[
                UIComponentNode(id="cmp_hero", name="顶部焦点头图", kind="header", label=ctx.artboard_name, x_pct=6.0, y_pct=4.0, w_pct=88.0, h_pct=20.0, interactive=False),
                UIComponentNode(id="cmp_card_1", name="核心内容卡片", kind="card", label="主模块", x_pct=8.0, y_pct=30.0, w_pct=84.0, h_pct=18.0, interactive=True),
                UIComponentNode(id="cmp_cta", name="底部主行动按钮", kind="button", label="立即开始", x_pct=12.0, y_pct=78.0, w_pct=76.0, h_pct=10.0, interactive=True),
            ],
            hotspots=hotspots,
            critique=DesignCritique(
                score=8.4,
                strengths=["主操作入口位置清晰", "模块边界干净易扫视"],
                issues=[
                    CritiqueIssue(
                        severity="medium",
                        area="顶部焦点区",
                        x_pct=50.0,
                        y_pct=14.0,
                        problem="副标题与核心指标视觉权重接近",
                        suggestion="放大核心数值字号并弱化辅助说明文字对比度",
                    )
                ],
            ),
            missing_screens=missing,
            suggested_states=["empty", "loading", "dark"],
            next_actions=[
                RecommendedAction(title="AI 扩展页面关键状态", operation="ai.plan_states", reason="补齐首次空态、加载态与深色模式"),
                RecommendedAction(title="补全缺失关联页面", operation="studio.prototype", reason=f"生成「{missing_name}」完成可点击闭环"),
            ],
        )

    def audit_flow(self, ctx: FlowAuditContextPacket) -> FlowAuditOutput:
        names = [s["name"] for s in ctx.screens]
        return FlowAuditOutput(
            overall_score=8.1,
            summary=f"已对比审视「{' / '.join(names)}」共 {len(names)} 个页面，整体色彩与卡片语言基本一致，但在底部导航状态高亮与跨页返回路径上存在可优化空间。",
            visual_consistency_issues=[
                FlowAuditIssue(
                    category="navigation",
                    severity="medium",
                    affected_screens=names[:2],
                    problem="顶部标题字号与底部导航选中态强调色在多页间略有偏差",
                    suggestion="使用 studio.batch_transform 统一规范顶部安全间距与底部 Tab 选中态",
                )
            ],
            navigation_and_data_gaps=[
                FlowAuditIssue(
                    category="data_continuity",
                    severity="low",
                    affected_screens=names[-2:] if len(names) >= 2 else names,
                    problem="列表卡片展示的关键指标在下一级页面缺少明确返回入口",
                    suggestion="在次级页左上角统一补充返回按钮并保持核心指标文案一致",
                )
            ],
            recommended_actions=[
                RecommendedAction(title="批量统一视觉规范", operation="studio.batch_transform", reason="一键对齐所选页面的导航栏与深色/间距规范"),
                RecommendedAction(title="聚合提炼设计系统板", operation="studio.system", reason="将多页共享组件沉淀为统一规范板"),
            ],
        )

    def plan_iterate(self, ctx: IterateContextPacket) -> IteratePlanOutput:
        states = [s for s in ("empty", "error", "loading", "dark") if s in ctx.idea.lower() or (s == "empty" and "空" in ctx.idea) or (s == "dark" and "深色" in ctx.idea)]
        return IteratePlanOutput(
            rationale=f"将「{ctx.idea}」拆解为精准空间定位批注与局部强化指令，保持其余稳定布局不变。",
            change=ctx.idea,
            pins=[
                PlannedFeedbackPin(x_pct=50.0, y_pct=20.0, comment=f"顶部区域按需求优化：{ctx.idea[:24]}"),
                PlannedFeedbackPin(x_pct=50.0, y_pct=82.0, comment="强化底部主操作按钮对比度与可点击感"),
            ],
            states=states,
        )

    def plan_assets(self, ctx: AssetContextPacket) -> AssetPlanOutput:
        cat = AssetCategory(ctx.category) if ctx.category else (AssetCategory.TUTORIAL if "教学" in ctx.idea else AssetCategory.ICON)
        base_items = [
            "快速启动图标",
            "进度完成徽章",
            "数据趋势图标",
            "智能提醒铃铛",
            "空状态插画",
            "勋章成就贴纸",
        ]
        return AssetPlanOutput(
            rationale=f"为「{ctx.product.name}」补齐同风格 {cat.value} 视觉素材，统一视觉锚点质感。",
            category=cat,
            items=base_items[: max(1, min(ctx.count, len(base_items)))],
            style_note=f"严格继承 {ctx.style.name} 配色与圆润线条质感，纯白隔离底无阴影" if ctx.style else "极简现代线性填充风格，纯白隔离底",
            canvas_bg="#FFFFFF",
        )


class IntelligenceProviderFactory:
    """Selects OpenAI-compatible LAN Gateway / API intelligence or offline Mock."""

    def create(self, name: str | None = None) -> DesignIntelligencePort:
        effective, _, _ = resolve_effective_config()
        selected = (name or os.environ.get("FLOWDRAFT_INTELLIGENCE") or effective.intelligence.mode).lower()
        if selected == "mock":
            return MockDesignIntelligence()
        if selected in {"openai", "api", "gateway"}:
            return OpenAIDesignIntelligence()
        if selected == "auto":
            key, _, _, _ = _resolve_llm_credentials()
            if key:
                return OpenAIDesignIntelligence()
            return MockDesignIntelligence()
        raise IntelligenceError("FLOWDRAFT_INTELLIGENCE 必须为 auto、openai 或 mock")
