"""Standalone Clickable Prototype HTML & Design Handoff Exporter."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
import html
import io
import json
from pathlib import Path
import re
from typing import Any

from PIL import Image

from .domain import Artboard, DesignBlock, DesignReview, Page, Project, PrototypeLink, StyleDNA, UserFlow
from .linter import DesignLinter, LintReport


def _b64_data_url(path_str: str | None, *, max_side: int = 1440) -> str:
    if not path_str:
        return ""
    p = Path(path_str)
    if not p.is_file():
        return ""
    with Image.open(p) as img:
        rgb = img.convert("RGB")
        w, h = rgb.size
        if max(w, h) > max_side:
            scale = max_side / max(w, h)
            rgb = rgb.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=88, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _sanitize_css_comment(text: str) -> str:
    return " ".join(str(text).replace("*/", "* /").split())


def _sanitize_css_slug(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", raw.strip().lower())
    slug = re.sub(r"-+", "-", slug).strip("-")
    return slug


def _normalize_px(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        num = int(round(value))
        return f"{num}px"
    text = str(value).strip()
    if not text:
        return None
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(px|pt|rem|em|%)?", text, flags=re.IGNORECASE)
    if not match:
        return text
    num_str, unit = match.group(1), (match.group(2) or "px").lower()
    if unit == "pt":
        unit = "px"
    num = float(num_str)
    rendered = str(int(num)) if num.is_integer() else f"{num:g}"
    return f"{rendered}{unit}"


def _parse_px_int(value: str | None) -> int | None:
    if not value:
        return None
    match = re.match(r"(\d+(?:\.\d+)?)\s*(?:px|pt)", value.strip(), flags=re.IGNORECASE)
    if not match:
        return None
    return int(round(float(match.group(1))))


def _hex_luminance(hex_color: str | None) -> float | None:
    if not hex_color:
        return None
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) == 3 and all(c in "0123456789abcdefABCDEF" for c in cleaned):
        cleaned = "".join(c * 2 for c in cleaned)
    if len(cleaned) != 6 or not all(c in "0123456789abcdefABCDEF" for c in cleaned):
        return None
    r = int(cleaned[0:2], 16) / 255.0
    g = int(cleaned[2:4], 16) / 255.0
    b = int(cleaned[4:6], 16) / 255.0
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


@dataclass(frozen=True)
class CssTokenEntry:
    """Single CSS custom property declaration shared by CSS and JSON handoff."""

    name: str
    value: str
    comment: str = ""

    def to_css_line(self) -> str:
        if self.comment:
            return f"  {self.name}: {self.value}; /* {_sanitize_css_comment(self.comment)} */"
        return f"  {self.name}: {self.value};"


@dataclass(frozen=True)
class CompiledDesignTokens:
    """Single source of truth for compiled design system CSS custom properties."""

    project_name: str
    style_name: str | None = None
    colors: tuple[CssTokenEntry, ...] = ()
    typography: tuple[CssTokenEntry, ...] = ()
    spacing: tuple[CssTokenEntry, ...] = ()
    radius: tuple[CssTokenEntry, ...] = ()
    elevation: tuple[CssTokenEntry, ...] = ()
    notes: dict[str, str] = field(default_factory=dict)

    def all_entries(self) -> tuple[CssTokenEntry, ...]:
        return self.colors + self.typography + self.spacing + self.radius + self.elevation

    def to_dict(self) -> dict[str, Any]:
        return {
            "colors": {entry.name: entry.value for entry in self.colors},
            "typography": {entry.name: entry.value for entry in self.typography},
            "spacing": {entry.name: entry.value for entry in self.spacing},
            "radius": {entry.name: entry.value for entry in self.radius},
            "elevation": {entry.name: entry.value for entry in self.elevation},
            "flat": {entry.name: entry.value for entry in self.all_entries()},
            "notes": dict(self.notes),
        }

    def to_w3c_tokens_json(self) -> dict[str, Any]:
        """Export tokens in W3C Design Tokens Community Group (DTCG) format ($type / $value / $description)."""
        color_group: dict[str, Any] = {}
        css_var_to_w3c_key: dict[str, str] = {}
        for entry in self.colors:
            key = entry.name[len("--color-"):] if entry.name.startswith("--color-") else entry.name.lstrip("-")
            css_var_to_w3c_key[entry.name] = key
        for entry in self.colors:
            key = css_var_to_w3c_key[entry.name]
            val = entry.value
            var_match = re.fullmatch(r"var\((--[a-z0-9-]+)\)", val)
            if var_match and var_match.group(1) in css_var_to_w3c_key:
                val = f"{{color.{css_var_to_w3c_key[var_match.group(1)]}}}"
            node: dict[str, Any] = {"$type": "color", "$value": val}
            if entry.comment:
                node["$description"] = entry.comment
            color_group[key] = node

        typography_group: dict[str, Any] = {}
        if self.notes.get("typography_rules"):
            typography_group["$description"] = self.notes["typography_rules"]
        for entry in self.typography:
            key = entry.name.lstrip("-")
            if entry.name.startswith("--font-family-"):
                t_type, t_val = "fontFamily", entry.value
            elif entry.name.startswith("--font-size-"):
                t_type, t_val = "dimension", entry.value
            elif entry.name.startswith("--font-weight-"):
                t_type = "fontWeight"
                t_val = int(entry.value) if entry.value.isdigit() else entry.value
            elif entry.name.startswith("--line-height-"):
                if re.fullmatch(r"\d+(?:\.\d+)?", entry.value):
                    t_type = "number"
                    num = float(entry.value)
                    t_val = int(num) if num.is_integer() else num
                else:
                    t_type, t_val = "dimension", entry.value
            else:
                t_type, t_val = "string", entry.value
            node = {"$type": t_type, "$value": t_val}
            if entry.comment:
                node["$description"] = entry.comment
            typography_group[key] = node

        spacing_group: dict[str, Any] = {}
        if self.notes.get("spacing_and_radius"):
            spacing_group["$description"] = self.notes["spacing_and_radius"]
        for entry in self.spacing:
            key = entry.name[len("--space-"):] if entry.name.startswith("--space-") else entry.name.lstrip("-")
            node = {"$type": "dimension", "$value": entry.value}
            if entry.comment:
                node["$description"] = entry.comment
            spacing_group[key] = node

        radius_group: dict[str, Any] = {}
        if self.notes.get("spacing_and_radius"):
            radius_group["$description"] = self.notes["spacing_and_radius"]
        for entry in self.radius:
            key = entry.name[len("--radius-"):] if entry.name.startswith("--radius-") else entry.name.lstrip("-")
            node = {"$type": "dimension", "$value": entry.value}
            if entry.comment:
                node["$description"] = entry.comment
            radius_group[key] = node

        shadow_group: dict[str, Any] = {}
        border_group: dict[str, Any] = {}
        if self.notes.get("surface_and_elevation"):
            shadow_group["$description"] = self.notes["surface_and_elevation"]
        for entry in self.elevation:
            if entry.name.startswith("--shadow-"):
                key = entry.name[len("--shadow-"):]
                node = {"$type": "shadow", "$value": entry.value}
                if entry.comment:
                    node["$description"] = entry.comment
                shadow_group[key] = node
            elif entry.name.startswith("--border-width-"):
                key = entry.name[len("--border-"):]
                node = {"$type": "dimension", "$value": entry.value}
                if entry.comment:
                    node["$description"] = entry.comment
                border_group[key] = node
            elif entry.name.startswith("--border-color-"):
                key = entry.name[len("--border-"):]
                node = {"$type": "color", "$value": entry.value}
                if entry.comment:
                    node["$description"] = entry.comment
                border_group[key] = node
            else:
                key = entry.name.lstrip("-")
                node = {"$type": "shadow", "$value": entry.value}
                if entry.comment:
                    node["$description"] = entry.comment
                shadow_group[key] = node

        result_doc: dict[str, Any] = {
            "$description": f"W3C Design Tokens for {self.project_name}",
            "$extensions": {
                "flowdraft": {
                    "schema_version": "6.0",
                    "project_name": self.project_name,
                    "style_name": self.style_name,
                    "notes": dict(self.notes),
                }
            },
            "color": color_group,
            "typography": typography_group,
            "spacing": spacing_group,
            "borderRadius": radius_group,
            "shadow": shadow_group,
        }
        if border_group:
            result_doc["border"] = border_group
        return result_doc

    def to_css(self) -> str:
        header = f"/* Design Tokens for {_sanitize_css_comment(self.project_name)} (generated by FlowDraft v5) */"
        lines: list[str] = [header]
        if self.style_name:
            lines.append(f"/* Style DNA: {_sanitize_css_comment(self.style_name)} */")
        lines.append(":root {")

        sections: list[tuple[str, tuple[CssTokenEntry, ...], str | None]] = [
            ("Color Tokens", self.colors, None),
            ("Typography Tokens", self.typography, self.notes.get("typography_rules")),
            ("Spacing Tokens", self.spacing, self.notes.get("spacing_and_radius")),
            ("Radius Tokens", self.radius, None),
            ("Elevation & Surface Tokens", self.elevation, self.notes.get("surface_and_elevation")),
        ]
        for title, entries, note in sections:
            if not entries and not note:
                continue
            lines.append(f"  /* {title} */")
            if note:
                lines.append(f"  /* Source Rule: {_sanitize_css_comment(note)} */")
            for entry in entries:
                lines.append(entry.to_css_line())
            lines.append("")

        if self.notes.get("icon_and_graphic_style"):
            lines.append(
                f"  /* Icon & Graphic Style: {_sanitize_css_comment(self.notes['icon_and_graphic_style'])} */"
            )
            lines.append("")

        if lines and lines[-1] == "":
            lines.pop()
        lines.append("}")
        return "\n".join(lines) + "\n"

    def to_tailwind_v4_css(self) -> str:
        """Emit a Tailwind CSS v4 @theme block ready for direct @import in frontend repos."""
        lines: list[str] = [
            f"/* Tailwind CSS v4 @theme for {_sanitize_css_comment(self.project_name)} (FlowDraft v7) */",
            "@theme {",
        ]
        for entry in self.colors:
            if entry.value.startswith("var("):
                continue
            lines.append(f"  {entry.name}: {entry.value};")
        for entry in self.spacing:
            key = entry.name[len("--space-"):] if entry.name.startswith("--space-") else entry.name.lstrip("-")
            lines.append(f"  --spacing-{key}: {entry.value};")
        for entry in self.radius:
            lines.append(f"  {entry.name}: {entry.value};")
        for entry in self.elevation:
            if entry.name.startswith("--shadow-"):
                lines.append(f"  {entry.name}: {entry.value};")
        lines.append("}")
        return "\n".join(lines) + "\n"


class DesignTokenCssCompiler:
    """Compiles StyleDNA + DesignTokens into structured CSS custom properties and JSON tokens."""

    _ROLE_CANONICAL_MAP: dict[str, str] = {
        "background": "background",
        "bg": "background",
        "canvas": "background",
        "page-bg": "background",
        "backdrop": "background",
        "背景": "background",
        "底色": "background",
        "surface": "surface",
        "card": "surface",
        "card-bg": "surface",
        "panel": "surface",
        "表面": "surface",
        "卡片": "surface",
        "容器": "surface",
        "primary": "primary",
        "brand": "primary",
        "cta": "primary",
        "primary-cta": "primary",
        "主色": "primary",
        "品牌色": "primary",
        "accent": "accent",
        "highlight": "accent",
        "强调色": "accent",
        "强调": "accent",
        "text": "text",
        "foreground": "text",
        "fg": "text",
        "ink": "text",
        "text-primary": "text",
        "文字": "text",
        "主文字": "text",
        "muted": "muted",
        "text-secondary": "muted",
        "secondary-text": "muted",
        "subtext": "muted",
        "caption": "muted",
        "辅助文字": "muted",
        "次级文字": "muted",
        "border": "border",
        "divider": "border",
        "stroke": "border",
        "描边": "border",
        "边框": "border",
        "danger": "danger",
        "error": "danger",
        "destructive": "danger",
        "危险": "danger",
        "错误": "danger",
        "success": "success",
        "positive": "success",
        "成功": "success",
        "warning": "warning",
        "caution": "warning",
        "警告": "warning",
    }

    _SEMANTIC_ALIASES: tuple[tuple[str, str], ...] = (
        ("background", "--bg-canvas"),
        ("surface", "--bg-surface"),
        ("primary", "--brand-primary"),
        ("accent", "--brand-accent"),
        ("text", "--text-primary"),
        ("muted", "--text-muted"),
    )

    _KNOWN_SANS_FONTS: tuple[str, ...] = (
        "SF Pro Display",
        "SF Pro Text",
        "SF Pro",
        "Plus Jakarta Sans",
        "IBM Plex Sans",
        "Source Han Sans",
        "Noto Sans SC",
        "PingFang SC",
        "Helvetica Neue",
        "DM Sans",
        "Inter",
        "Manrope",
        "Outfit",
        "Poppins",
        "Roboto",
        "Geist",
        "DIN",
    )

    _KNOWN_SERIF_FONTS: tuple[str, ...] = (
        "Playfair Display",
        "Noto Serif SC",
        "Source Han Serif",
        "Merriweather",
        "Georgia",
    )

    _KNOWN_MONO_FONTS: tuple[str, ...] = (
        "JetBrains Mono",
        "SF Mono",
        "IBM Plex Mono",
        "Fira Code",
        "Geist Mono",
        "Menlo",
    )

    _DEFAULT_SANS_STACK = '-apple-system, BlinkMacSystemFont, "PingFang SC", "Inter", "Helvetica Neue", sans-serif'
    _DEFAULT_SERIF_STACK = '"Playfair Display", "Noto Serif SC", Georgia, serif'
    _DEFAULT_MONO_STACK = 'ui-monospace, "SF Mono", "JetBrains Mono", Menlo, monospace'

    def __init__(self, project: Project, style: StyleDNA | None):
        self.project = project
        self.style = style
        self.tokens: dict[str, Any] = dict(style.tokens) if (style and isinstance(style.tokens, dict)) else {}

    def compile(self) -> CompiledDesignTokens:
        colors, bg_hex = self._compile_colors()
        typography = self._compile_typography()
        spacing = self._compile_spacing()
        radius = self._compile_radius()
        elevation = self._compile_elevation(bg_hex)
        notes: dict[str, str] = {}
        for key in ("typography_rules", "spacing_and_radius", "surface_and_elevation", "icon_and_graphic_style"):
            val = str(self.tokens.get(key) or "").strip()
            if val:
                notes[key] = val
        return CompiledDesignTokens(
            project_name=self.project.name,
            style_name=self.style.name if self.style else None,
            colors=colors,
            typography=typography,
            spacing=spacing,
            radius=radius,
            elevation=elevation,
            notes=notes,
        )

    def to_w3c_tokens_json(self) -> dict[str, Any]:
        return self.compile().to_w3c_tokens_json()

    def _resolve_canonical_role(self, raw_role: str) -> str | None:
        cleaned = raw_role.strip().lower()
        if cleaned in self._ROLE_CANONICAL_MAP:
            return self._ROLE_CANONICAL_MAP[cleaned]
        slug = _sanitize_css_slug(cleaned)
        if slug in self._ROLE_CANONICAL_MAP:
            return self._ROLE_CANONICAL_MAP[slug]
        for token, canonical in self._ROLE_CANONICAL_MAP.items():
            if not token.isascii() and token in raw_role:
                return canonical
        return None

    def _compile_colors(self) -> tuple[tuple[CssTokenEntry, ...], str | None]:
        if not self.style:
            return (), None

        entries: list[CssTokenEntry] = []
        seen_names: set[str] = set()
        canonical_vars: dict[str, str] = {}
        bg_hex: str | None = None

        def _append(name: str, value: str, comment: str = "") -> None:
            if name not in seen_names:
                seen_names.add(name)
                entries.append(CssTokenEntry(name=name, value=value, comment=comment))

        color_roles = self.tokens.get("color_roles") or []
        if color_roles:
            for idx, item in enumerate(color_roles, start=1):
                if not isinstance(item, dict):
                    continue
                raw_role = str(item.get("role", "")).strip()
                hex_val = str(item.get("hex", "")).strip()
                usage = str(item.get("usage", "")).strip()
                if not hex_val:
                    continue
                canonical = self._resolve_canonical_role(raw_role)
                slug = _sanitize_css_slug(raw_role) or canonical or f"color-{idx}"
                var_name = f"--color-{slug}"
                _append(var_name, hex_val, usage)
                if canonical:
                    canonical_var = f"--color-{canonical}"
                    if canonical_var not in seen_names:
                        _append(canonical_var, f"var({var_name})", f"Normalized alias for {raw_role}")
                    canonical_vars.setdefault(canonical, canonical_var)
                    if canonical == "background" and bg_hex is None:
                        bg_hex = hex_val
            for canonical, alias_name in self._SEMANTIC_ALIASES:
                target_var = canonical_vars.get(canonical)
                if target_var:
                    _append(alias_name, f"var({target_var})")
        else:
            for idx, hex_val in enumerate(self.style.palette, start=1):
                val = str(hex_val).strip()
                if val:
                    _append(f"--palette-{idx}", val)
                    if idx == 1 and bg_hex is None:
                        bg_hex = val

        return tuple(entries), bg_hex

    @staticmethod
    def _extract_labeled_px(text: str, labels: tuple[str, ...]) -> int | None:
        if not text:
            return None
        for label in labels:
            pattern = label if label.startswith("(?") else re.escape(label)
            forward = re.search(
                rf"(?:{pattern})[^\d\n,，;；。]{{0,14}}(\d+(?:\.\d+)?)\s*(?:px|pt)",
                text,
                flags=re.IGNORECASE,
            )
            if forward:
                return int(round(float(forward.group(1))))
            backward = re.search(
                rf"(\d+(?:\.\d+)?)\s*(?:px|pt)\s*(?:的)?\s*(?:{pattern})",
                text,
                flags=re.IGNORECASE,
            )
            if backward:
                return int(round(float(backward.group(1))))
        return None

    @staticmethod
    def _detect_font_family(text: str, candidates: tuple[str, ...]) -> str | None:
        for font in candidates:
            if re.search(rf"(?<![A-Za-z]){re.escape(font)}(?![A-Za-z])", text, flags=re.IGNORECASE):
                return font
        return None

    def _compile_typography(self) -> tuple[CssTokenEntry, ...]:
        structured = self.tokens.get("typography") if isinstance(self.tokens.get("typography"), dict) else {}
        raw_rules = str(self.tokens.get("typography_rules") or "")
        compiled_rules = str(self.tokens.get("compiled_rules") or "")
        search_text = f"{raw_rules} {compiled_rules}".strip()

        # Font families
        sans_custom = structured.get("font_family_sans") or structured.get("font_family") or structured.get("sans")
        if isinstance(sans_custom, str) and sans_custom.strip():
            font_sans = sans_custom.strip()
        else:
            detected_sans = self._detect_font_family(search_text, self._KNOWN_SANS_FONTS)
            detected_serif = self._detect_font_family(search_text, self._KNOWN_SERIF_FONTS)
            is_serif_style = (
                detected_serif is not None
                or ("衬线" in raw_rules and "无衬线" not in raw_rules)
                or (bool(re.search(r"\bserif\b", raw_rules, re.IGNORECASE)) and not re.search(r"sans[-\s]?serif", raw_rules, re.IGNORECASE))
            )
            if detected_sans:
                quoted = f'"{detected_sans}"' if " " in detected_sans else detected_sans
                font_sans = f"{quoted}, {self._DEFAULT_SANS_STACK}"
            elif is_serif_style:
                if detected_serif:
                    quoted = f'"{detected_serif}"' if " " in detected_serif else detected_serif
                    font_sans = f"{quoted}, {self._DEFAULT_SERIF_STACK}"
                else:
                    font_sans = self._DEFAULT_SERIF_STACK
            else:
                font_sans = self._DEFAULT_SANS_STACK

        mono_custom = structured.get("font_family_mono") or structured.get("mono")
        if isinstance(mono_custom, str) and mono_custom.strip():
            font_mono = mono_custom.strip()
        else:
            detected_mono = self._detect_font_family(search_text, self._KNOWN_MONO_FONTS)
            if detected_mono:
                quoted = f'"{detected_mono}"' if " " in detected_mono else detected_mono
                font_mono = f"{quoted}, {self._DEFAULT_MONO_STACK}"
            else:
                font_mono = self._DEFAULT_MONO_STACK

        # Font size ladder (px) with monotonic fallback
        sizes_obj = structured.get("sizes") if isinstance(structured.get("sizes"), dict) else {}
        body_px = (
            _parse_px_int(_normalize_px(structured.get("font_size_body") or structured.get("body") or sizes_obj.get("body")))
            or self._extract_labeled_px(raw_rules, ("正文", "body", "基础字号", "默认字号", "内容"))
            or 14
        )
        caption_px = (
            _parse_px_int(_normalize_px(structured.get("font_size_caption") or structured.get("caption") or sizes_obj.get("caption")))
            or self._extract_labeled_px(raw_rules, ("辅助", "次级", "标签", "说明", "小字", "caption", "footnote", "label"))
            or max(11, body_px - 2)
        )
        title_px = (
            _parse_px_int(_normalize_px(structured.get("font_size_title") or structured.get("title") or structured.get("heading") or sizes_obj.get("title")))
            or self._extract_labeled_px(raw_rules, ("主标题", "页面标题", "(?<![超大副])标题", "title", "heading", "h1", "h2"))
            or max(body_px + 4, int(round((body_px * 1.43) / 2.0) * 2))
        )
        display_px = (
            _parse_px_int(_normalize_px(structured.get("font_size_display") or structured.get("display") or sizes_obj.get("display")))
            or self._extract_labeled_px(raw_rules, ("大数字", "核心指标", "超大标题", "展示", "大标题", "display", "hero", "kpi"))
            or max(title_px + 8, int(round((body_px * 2.28) / 2.0) * 2))
        )

        # Ensure strict monotonic ladder
        if caption_px >= body_px:
            caption_px = max(10, body_px - 2)
        if title_px <= body_px:
            title_px = body_px + 4
        if display_px <= title_px:
            display_px = title_px + 8

        # Font weights
        weight_heading = str(structured.get("font_weight_heading") or structured.get("heading_weight") or "").strip()
        if not weight_heading:
            if any(k in raw_rules.lower() for k in ("800", "extrabold", "特粗", "超粗")):
                weight_heading = "800"
            elif any(k in raw_rules.lower() for k in ("700", "bold", "加粗", "粗体")):
                weight_heading = "700"
            elif any(k in raw_rules.lower() for k in ("500", "medium", "中等")):
                weight_heading = "500"
            else:
                weight_heading = "600"

        weight_body = str(structured.get("font_weight_body") or structured.get("body_weight") or "400").strip() or "400"

        # Line heights
        lh_body = str(structured.get("line_height_body") or structured.get("line_height") or "").strip()
        if not lh_body:
            slash_match = re.search(r"\d+(?:\.\d+)?\s*(?:px|pt)\s*/\s*(\d+(?:\.\d+)?)(px|pt)?", raw_rules, flags=re.IGNORECASE)
            explicit_lh = re.search(r"(?:行高|line-height)\s*[:：]?\s*(\d+(?:\.\d+)?)(px|pt)?", raw_rules, flags=re.IGNORECASE)
            lh_match = slash_match or explicit_lh
            if lh_match:
                num = float(lh_match.group(1))
                unit = (lh_match.group(2) or "").lower()
                if unit in ("px", "pt"):
                    lh_body = f"{int(round(num))}px"
                elif 1.0 <= num <= 2.5:
                    lh_body = f"{num:g}"
        if not lh_body:
            lh_body = "1.5"
        lh_heading = str(structured.get("line_height_heading") or "1.25").strip() or "1.25"

        return (
            CssTokenEntry("--font-family-sans", font_sans),
            CssTokenEntry("--font-family-mono", font_mono),
            CssTokenEntry("--font-size-display", f"{display_px}px"),
            CssTokenEntry("--font-size-title", f"{title_px}px"),
            CssTokenEntry("--font-size-body", f"{body_px}px"),
            CssTokenEntry("--font-size-caption", f"{caption_px}px"),
            CssTokenEntry("--font-weight-heading", weight_heading),
            CssTokenEntry("--font-weight-body", weight_body),
            CssTokenEntry("--line-height-heading", lh_heading),
            CssTokenEntry("--line-height-body", lh_body),
        )

    def _compile_spacing(self) -> tuple[CssTokenEntry, ...]:
        structured = self.tokens.get("spacing") if isinstance(self.tokens.get("spacing"), dict) else {}
        raw_rules = str(self.tokens.get("spacing_and_radius") or "")

        base_grid = _parse_px_int(_normalize_px(structured.get("base") or structured.get("grid")))
        if base_grid is None:
            base_grid = self._extract_labeled_px(raw_rules, ("基准网格", "基础网格", "网格", "grid", "spacing grid", "base"))
        if base_grid is None or base_grid < 2 or base_grid > 16:
            base_grid = 8

        if base_grid == 4:
            defaults = {"xs": "4px", "sm": "8px", "md": "12px", "lg": "16px", "xl": "24px"}
        elif base_grid == 8:
            defaults = {"xs": "4px", "sm": "8px", "md": "16px", "lg": "24px", "xl": "32px"}
        else:
            defaults = {
                "xs": f"{max(2, base_grid // 2)}px",
                "sm": f"{base_grid}px",
                "md": f"{base_grid * 2}px",
                "lg": f"{base_grid * 3}px",
                "xl": f"{base_grid * 4}px",
            }

        entries: list[CssTokenEntry] = []
        for step in ("xs", "sm", "md", "lg", "xl"):
            val = _normalize_px(structured.get(step)) or defaults[step]
            entries.append(CssTokenEntry(f"--space-{step}", val))
        return tuple(entries)

    def _compile_radius(self) -> tuple[CssTokenEntry, ...]:
        structured = self.tokens.get("radius") if isinstance(self.tokens.get("radius"), dict) else {}
        raw_rules = str(self.tokens.get("spacing_and_radius") or "")

        card_r = self._extract_labeled_px(
            raw_rules,
            ("外层卡片圆角", "卡片圆角", "容器圆角", "弹窗圆角", "card radius", "card-radius", "卡片", "容器"),
        )
        btn_r = self._extract_labeled_px(
            raw_rules,
            ("按钮圆角", "控件圆角", "输入框圆角", "button radius", "input radius", "按钮", "输入"),
        )
        small_r = self._extract_labeled_px(
            raw_rules,
            ("小圆角", "标签圆角", "徽章圆角", "badge radius", "chip radius", "tag radius"),
        )
        generic_matches: list[int] = []
        for m in re.finditer(
            r"(?:圆角|radius)[^\d\n,，;；。]{0,8}(\d+(?:\.\d+)?)\s*(?:px|pt)|(\d+(?:\.\d+)?)\s*(?:px|pt)\s*(?:-?\s*radius|圆角)",
            raw_rules,
            flags=re.IGNORECASE,
        ):
            raw_num = m.group(1) or m.group(2)
            if raw_num:
                generic_matches.append(int(round(float(raw_num))))

        lg_px = _parse_px_int(_normalize_px(structured.get("lg")))
        md_px = _parse_px_int(_normalize_px(structured.get("md")))
        sm_px = _parse_px_int(_normalize_px(structured.get("sm")))

        if lg_px is None:
            if card_r is not None:
                lg_px = card_r
            elif generic_matches:
                lg_px = max(generic_matches)
            elif btn_r is not None:
                lg_px = btn_r + 4
            else:
                lg_px = 16

        if md_px is None:
            if btn_r is not None:
                md_px = btn_r
            elif len(generic_matches) >= 2:
                sorted_vals = sorted(set(generic_matches))
                md_px = sorted_vals[-2] if len(sorted_vals) >= 2 else max(0, int(round(lg_px * 0.75)))
            else:
                md_px = 0 if lg_px == 0 else max(4, int(round((lg_px * 0.75) / 2.0) * 2))

        if sm_px is None:
            if small_r is not None:
                sm_px = small_r
            else:
                sm_px = 0 if md_px == 0 else max(2, int(round((md_px * 0.65) / 2.0) * 2))

        # Keep non-decreasing order sm <= md <= lg
        if sm_px > md_px:
            sm_px = md_px
        if md_px > lg_px:
            lg_px = md_px

        pill_val = _normalize_px(structured.get("pill") or structured.get("full")) or "9999px"
        return (
            CssTokenEntry("--radius-sm", f"{sm_px}px"),
            CssTokenEntry("--radius-md", f"{md_px}px"),
            CssTokenEntry("--radius-lg", f"{lg_px}px"),
            CssTokenEntry("--radius-pill", pill_val),
        )

    def _compile_elevation(self, bg_hex: str | None) -> tuple[CssTokenEntry, ...]:
        structured = self.tokens.get("elevation") if isinstance(self.tokens.get("elevation"), dict) else {}
        raw_rules = str(self.tokens.get("surface_and_elevation") or "")
        lower = raw_rules.lower()
        lum = _hex_luminance(bg_hex)
        is_dark = lum is not None and lum < 0.25

        is_flat = bool(re.search(r"无阴影|扁平无影|no\s+shadow|flat\s+surface", lower))
        has_heavy = bool(
            re.search(r"(?<!避免)(?<!不要)(?<!禁止)(?:厚重阴影|深阴影|强阴影|strong\s+shadow|deep\s+shadow)", lower)
        )

        if is_dark:
            default_card = "none" if is_flat else ("0 8px 24px rgba(0, 0, 0, 0.45)" if has_heavy else "0 4px 14px rgba(0, 0, 0, 0.32)")
            default_float = "0 10px 24px rgba(0, 0, 0, 0.40)" if is_flat else ("0 20px 44px rgba(0, 0, 0, 0.58)" if has_heavy else "0 16px 36px rgba(0, 0, 0, 0.48)")
            default_border = "rgba(255, 255, 255, 0.12)"
        else:
            default_card = "none" if is_flat else ("0 6px 20px rgba(15, 23, 42, 0.14)" if has_heavy else "0 2px 8px rgba(15, 23, 42, 0.06)")
            default_float = "0 6px 16px rgba(15, 23, 42, 0.10)" if is_flat else ("0 18px 40px rgba(15, 23, 42, 0.20)" if has_heavy else "0 12px 28px rgba(15, 23, 42, 0.12)")
            default_border = "rgba(15, 23, 42, 0.08)"

        border_w_match = re.search(r"(\d+(?:\.\d+)?)\s*px[^\n,，;；。]{0,8}(?:描边|边框|border)", raw_rules, flags=re.IGNORECASE)
        default_border_width = f"{border_w_match.group(1)}px" if border_w_match else "1px"

        shadow_card = str(structured.get("shadow_card") or structured.get("card") or default_card).strip()
        shadow_float = str(structured.get("shadow_float") or structured.get("float") or default_float).strip()
        border_width = _normalize_px(structured.get("border_width")) or default_border_width
        border_color = str(structured.get("border_color") or default_border).strip()

        return (
            CssTokenEntry("--shadow-card", shadow_card),
            CssTokenEntry("--shadow-float", shadow_float),
            CssTokenEntry("--border-width-hairline", border_width),
            CssTokenEntry("--border-color-subtle", border_color),
        )


def _build_tokens_css(project: Project, style: StyleDNA | None) -> str:
    return DesignTokenCssCompiler(project, style).compile().to_css()


def _sanitize_inline_style_tag(css_text: str) -> str:
    """Prevent embedded CSS from prematurely closing a <style> tag."""
    return re.sub(r"</style", "<\\/style", css_text, flags=re.IGNORECASE)


class LiveDesignSystemRenderer:
    """Renders a self-contained offline HTML Design System spec page from CompiledDesignTokens."""

    _STATUS_LABELS: dict[str, str] = {
        "planned": "规划中",
        "designed": "已设计",
        "reviewed": "已评审",
        "approved": "已定稿",
    }

    def __init__(
        self,
        *,
        project: Project,
        style: StyleDNA | None,
        compiled_tokens: CompiledDesignTokens,
        pages: list[dict[str, Any]],
        screens: list[Artboard],
    ) -> None:
        self.project = project
        self.style = style
        self.compiled_tokens = compiled_tokens
        self.pages = pages
        self.screens = screens
        self.style_tokens: dict[str, Any] = (
            dict(style.tokens) if (style and isinstance(style.tokens, dict)) else {}
        )
        self._flat_tokens: dict[str, str] = {
            entry.name: entry.value for entry in compiled_tokens.all_entries()
        }

    def render(self) -> str:
        css_text = self.compiled_tokens.to_css()
        safe_css = _sanitize_inline_style_tag(css_text)
        title = html.escape(f"{self.project.name} · Design System", quote=True)

        overview_html = self._render_overview()
        colors_html = self._render_colors()
        typography_html = self._render_typography()
        spacing_radius_html = self._render_spacing_and_radius()
        elevation_html = self._render_elevation()
        pages_html = self._render_pages()

        return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{title}</title>
  <style id="design-tokens-css">
{safe_css}  </style>
  <style>
    :root {{
      --ds-bg: #f8fafc;
      --ds-surface: #ffffff;
      --ds-surface-muted: #f1f5f9;
      --ds-ink: #0f172a;
      --ds-ink-muted: #475569;
      --ds-ink-dim: #64748b;
      --ds-border: rgba(15, 23, 42, 0.09);
      --ds-border-strong: rgba(15, 23, 42, 0.16);
      --ds-accent: #2563eb;
      --ds-ok: #059669;
      --ds-ok-bg: #ecfdf5;
      --ds-ok-border: #a7f3d0;
      --ds-danger: #dc2626;
      --ds-danger-bg: #fef2f2;
      --ds-danger-border: #fecaca;
      --ds-font-ui: -apple-system, BlinkMacSystemFont, "PingFang SC", "Inter", "Helvetica Neue", sans-serif;
      --ds-font-mono: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, monospace;
    }}
    * {{ box-sizing: border-box; }}
    html, body {{
      margin: 0;
      padding: 0;
      background: var(--ds-bg);
      color: var(--ds-ink);
      font-family: var(--ds-font-ui);
      line-height: 1.55;
      -webkit-font-smoothing: antialiased;
    }}
    .ds-shell {{
      max-width: 1120px;
      margin: 0 auto;
      padding: 36px 24px 80px;
    }}
    .ds-topbar {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding-bottom: 18px;
      margin-bottom: 28px;
      border-bottom: 1px solid var(--ds-border);
    }}
    .ds-brand {{
      display: flex;
      align-items: center;
      gap: 10px;
      font-size: 13px;
      font-weight: 600;
      color: var(--ds-ink-muted);
      letter-spacing: 0.02em;
    }}
    .ds-brand-dot {{
      width: 10px;
      height: 10px;
      border-radius: 9999px;
      background: var(--color-primary, var(--palette-1, var(--ds-accent)));
      box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12);
    }}
    .ds-nav {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }}
    .ds-nav a {{
      text-decoration: none;
      color: var(--ds-ink-muted);
      font-size: 12.5px;
      padding: 5px 10px;
      border-radius: 9999px;
      transition: background 0.15s, color 0.15s;
    }}
    .ds-nav a:hover {{
      background: var(--ds-surface-muted);
      color: var(--ds-ink);
    }}
    .ds-hero {{
      background: var(--ds-surface);
      border: 1px solid var(--ds-border);
      border-radius: 20px;
      padding: 28px 30px;
      box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
      margin-bottom: 28px;
    }}
    .ds-hero-head {{
      display: flex;
      flex-wrap: wrap;
      align-items: flex-start;
      justify-content: space-between;
      gap: 18px;
    }}
    .ds-badges {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 10px;
    }}
    .ds-badge {{
      display: inline-flex;
      align-items: center;
      gap: 5px;
      font-size: 11.5px;
      font-weight: 600;
      padding: 3px 10px;
      border-radius: 9999px;
      background: var(--ds-surface-muted);
      color: var(--ds-ink-muted);
      border: 1px solid var(--ds-border);
    }}
    .ds-badge-style {{
      background: rgba(37, 99, 235, 0.08);
      color: #1d4ed8;
      border-color: rgba(37, 99, 235, 0.18);
    }}
    .ds-hero h1 {{
      margin: 0 0 8px;
      font-size: 28px;
      font-weight: 700;
      letter-spacing: -0.02em;
      line-height: 1.2;
    }}
    .ds-summary {{
      margin: 0;
      max-width: 68ch;
      color: var(--ds-ink-muted);
      font-size: 14.5px;
    }}
    .ds-actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      align-items: center;
    }}
    .ds-btn {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 9px 14px;
      border-radius: 10px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      text-decoration: none;
      border: 1px solid var(--ds-border-strong);
      background: var(--ds-surface);
      color: var(--ds-ink);
      transition: transform 0.12s, background 0.15s, border-color 0.15s;
    }}
    .ds-btn:hover {{
      background: var(--ds-surface-muted);
      transform: translateY(-1px);
    }}
    .ds-btn-primary {{
      background: var(--ds-ink);
      color: #ffffff;
      border-color: var(--ds-ink);
    }}
    .ds-btn-primary:hover {{
      background: #1e293b;
    }}
    .ds-rules-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
      gap: 14px;
      margin-top: 22px;
      padding-top: 20px;
      border-top: 1px solid var(--ds-border);
    }}
    .ds-rule-card {{
      border-radius: 14px;
      padding: 14px 16px;
      border: 1px solid var(--ds-border);
    }}
    .ds-rule-card.is-do {{
      background: var(--ds-ok-bg);
      border-color: var(--ds-ok-border);
    }}
    .ds-rule-card.is-dont {{
      background: var(--ds-danger-bg);
      border-color: var(--ds-danger-border);
    }}
    .ds-rule-title {{
      font-size: 12px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      margin: 0 0 8px;
    }}
    .ds-rule-card.is-do .ds-rule-title {{ color: var(--ds-ok); }}
    .ds-rule-card.is-dont .ds-rule-title {{ color: var(--ds-danger); }}
    .ds-rule-list {{
      margin: 0;
      padding-left: 18px;
      font-size: 13px;
      color: var(--ds-ink);
    }}
    .ds-rule-list li {{ margin: 4px 0; }}
    .ds-section {{
      background: var(--ds-surface);
      border: 1px solid var(--ds-border);
      border-radius: 20px;
      padding: 26px 28px;
      margin-bottom: 22px;
      box-shadow: 0 1px 3px rgba(15, 23, 42, 0.03);
    }}
    .ds-section-head {{
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      justify-content: space-between;
      gap: 10px;
      margin-bottom: 18px;
    }}
    .ds-section-head h2 {{
      margin: 0;
      font-size: 18px;
      font-weight: 700;
      letter-spacing: -0.01em;
    }}
    .ds-section-sub {{
      font-size: 12.5px;
      color: var(--ds-ink-dim);
    }}
    .ds-note {{
      margin: 0 0 16px;
      padding: 10px 14px;
      border-radius: 10px;
      background: var(--ds-surface-muted);
      color: var(--ds-ink-muted);
      font-size: 12.5px;
    }}
    .ds-swatch-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
      gap: 14px;
    }}
    .ds-swatch {{
      display: flex;
      flex-direction: column;
      text-align: left;
      padding: 0;
      overflow: hidden;
      border-radius: 14px;
      border: 1px solid var(--ds-border);
      background: var(--ds-surface);
      cursor: pointer;
      transition: transform 0.14s, box-shadow 0.14s, border-color 0.14s;
    }}
    .ds-swatch:hover {{
      transform: translateY(-2px);
      border-color: var(--ds-border-strong);
      box-shadow: 0 8px 20px rgba(15, 23, 42, 0.08);
    }}
    .ds-swatch-chip {{
      height: 78px;
      width: 100%;
      position: relative;
      border-bottom: 1px solid var(--ds-border);
    }}
    .ds-swatch-copy-hint {{
      position: absolute;
      right: 8px;
      bottom: 8px;
      font-size: 10.5px;
      font-weight: 600;
      padding: 2px 7px;
      border-radius: 9999px;
      background: rgba(15, 23, 42, 0.72);
      color: #ffffff;
      opacity: 0;
      transition: opacity 0.14s;
    }}
    .ds-swatch:hover .ds-swatch-copy-hint {{ opacity: 1; }}
    .ds-swatch-body {{
      padding: 12px 14px;
      display: flex;
      flex-direction: column;
      gap: 4px;
    }}
    .ds-code {{
      font-family: var(--ds-font-mono);
      font-size: 12px;
      font-weight: 600;
      color: var(--ds-ink);
      word-break: break-all;
    }}
    .ds-hex {{
      font-family: var(--ds-font-mono);
      font-size: 11.5px;
      color: var(--ds-ink-dim);
    }}
    .ds-usage {{
      font-size: 12px;
      color: var(--ds-ink-muted);
      margin-top: 2px;
    }}
    .ds-alias-wrap {{
      margin-top: 16px;
      padding-top: 14px;
      border-top: 1px dashed var(--ds-border);
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }}
    .ds-alias-pill {{
      display: inline-flex;
      align-items: center;
      gap: 7px;
      padding: 6px 11px;
      border-radius: 9999px;
      border: 1px solid var(--ds-border);
      background: var(--ds-surface-muted);
      font-family: var(--ds-font-mono);
      font-size: 11.5px;
      color: var(--ds-ink);
      cursor: pointer;
      transition: border-color 0.14s, background 0.14s;
    }}
    .ds-alias-pill:hover {{
      border-color: var(--ds-border-strong);
      background: var(--ds-surface);
    }}
    .ds-alias-dot {{
      width: 12px;
      height: 12px;
      border-radius: 9999px;
      border: 1px solid rgba(15, 23, 42, 0.16);
      flex-shrink: 0;
    }}
    .ds-type-list {{
      display: flex;
      flex-direction: column;
      gap: 14px;
    }}
    .ds-type-row {{
      display: grid;
      grid-template-columns: 220px 1fr;
      gap: 18px;
      align-items: baseline;
      padding: 16px 18px;
      border-radius: 14px;
      border: 1px solid var(--ds-border);
      background: var(--color-surface, #ffffff);
      color: var(--color-text, #0f172a);
    }}
    .ds-type-meta {{
      display: flex;
      flex-direction: column;
      gap: 4px;
      color: var(--ds-ink-dim);
      font-family: var(--ds-font-ui);
    }}
    .ds-type-meta-card {{
      background: rgba(255, 255, 255, 0.88);
      border: 1px solid var(--ds-border);
      border-radius: 10px;
      padding: 8px 10px;
      color: var(--ds-ink);
    }}
    .ds-type-label {{
      font-size: 12px;
      font-weight: 700;
      color: var(--ds-ink);
    }}
    .ds-type-spec {{
      font-family: var(--ds-font-mono);
      font-size: 11px;
      color: var(--ds-ink-dim);
    }}
    .ds-type-sample {{
      margin: 0;
      word-break: break-word;
    }}
    .ds-two-col {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
      gap: 20px;
    }}
    .ds-sub-title {{
      margin: 0 0 12px;
      font-size: 13.5px;
      font-weight: 700;
      color: var(--ds-ink-muted);
    }}
    .ds-space-list {{
      display: flex;
      flex-direction: column;
      gap: 10px;
    }}
    .ds-space-row {{
      display: grid;
      grid-template-columns: 110px 52px 1fr;
      align-items: center;
      gap: 10px;
      padding: 8px 12px;
      border-radius: 10px;
      background: var(--ds-surface-muted);
    }}
    .ds-space-track {{
      height: 14px;
      border-radius: 6px;
      background: rgba(15, 23, 42, 0.06);
      display: flex;
      align-items: center;
      overflow: hidden;
    }}
    .ds-space-bar {{
      height: 100%;
      border-radius: 6px;
      background: var(--color-primary, var(--palette-1, var(--ds-accent)));
      min-width: 4px;
    }}
    .ds-radius-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
      gap: 12px;
    }}
    .ds-radius-card {{
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 8px;
      padding: 14px 10px;
      border-radius: 12px;
      background: var(--ds-surface-muted);
      text-align: center;
    }}
    .ds-radius-box {{
      width: 64px;
      height: 44px;
      background: var(--ds-surface);
      border: 2px solid var(--color-primary, var(--palette-1, var(--ds-accent)));
    }}
    .ds-elev-stage {{
      padding: 28px;
      border-radius: 16px;
      background: var(--color-background, #f8fafc);
      border: 1px solid var(--ds-border);
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 20px;
    }}
    .ds-elev-card {{
      padding: 20px;
      background: var(--color-surface, #ffffff);
      color: var(--color-text, #0f172a);
      border-radius: var(--radius-lg, 16px);
      border: var(--border-width-hairline, 1px) solid var(--border-color-subtle, rgba(15, 23, 42, 0.08));
    }}
    .ds-elev-card.is-card {{ box-shadow: var(--shadow-card); }}
    .ds-elev-card.is-float {{ box-shadow: var(--shadow-float); }}
    .ds-elev-card h3 {{
      margin: 0 0 6px;
      font-size: 15px;
      font-weight: 700;
    }}
    .ds-elev-card p {{
      margin: 0 0 10px;
      font-size: 12.5px;
      opacity: 0.78;
    }}
    .ds-elev-val {{
      display: inline-block;
      font-family: var(--ds-font-mono);
      font-size: 11px;
      padding: 4px 8px;
      border-radius: 6px;
      background: rgba(148, 163, 184, 0.16);
      word-break: break-all;
    }}
    .ds-table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 13px;
    }}
    .ds-table th, .ds-table td {{
      text-align: left;
      padding: 10px 12px;
      border-bottom: 1px solid var(--ds-border);
    }}
    .ds-table th {{
      font-size: 11.5px;
      font-weight: 700;
      color: var(--ds-ink-dim);
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }}
    .ds-status {{
      display: inline-flex;
      align-items: center;
      padding: 2px 9px;
      border-radius: 9999px;
      font-size: 11.5px;
      font-weight: 600;
      background: var(--ds-surface-muted);
      color: var(--ds-ink-muted);
    }}
    .ds-status.is-approved {{ background: var(--ds-ok-bg); color: var(--ds-ok); }}
    .ds-status.is-reviewed {{ background: #eff6ff; color: #1d4ed8; }}
    .ds-status.is-designed {{ background: #fefce8; color: #a16207; }}
    .ds-empty {{
      padding: 18px;
      border-radius: 12px;
      border: 1px dashed var(--ds-border-strong);
      color: var(--ds-ink-dim);
      font-size: 13px;
    }}
    .ds-toast {{
      position: fixed;
      right: 20px;
      bottom: 20px;
      background: #0f172a;
      color: #f8fafc;
      padding: 10px 16px;
      border-radius: 10px;
      font-size: 12.5px;
      font-weight: 500;
      box-shadow: 0 12px 30px rgba(15, 23, 42, 0.28);
      z-index: 999;
    }}
    @media (max-width: 720px) {{
      .ds-type-row {{ grid-template-columns: 1fr; }}
      .ds-hero, .ds-section {{ padding: 20px; }}
    }}
  </style>
</head>
<body>
  <main class="ds-shell">
    <nav class="ds-topbar" aria-label="Design System Navigation">
      <div class="ds-brand">
        <span class="ds-brand-dot"></span>
        <span>FlowDraft v5 · Live Design System</span>
      </div>
      <div class="ds-nav">
        <a href="#overview">概览</a>
        <a href="#colors">色彩</a>
        <a href="#typography">排版</a>
        <a href="#spacing-radius">间距与圆角</a>
        <a href="#elevation">表面与层次</a>
        <a href="#pages">页面覆盖</a>
      </div>
    </nav>
{overview_html}
{colors_html}
{typography_html}
{spacing_radius_html}
{elevation_html}
{pages_html}
  </main>
  <script>
    (function() {{
      function showToast(msg) {{
        const el = document.createElement('div');
        el.className = 'ds-toast';
        el.textContent = msg;
        document.body.appendChild(el);
        setTimeout(function() {{ el.remove(); }}, 2200);
      }}
      async function copyText(text, label) {{
        try {{
          if (navigator.clipboard && navigator.clipboard.writeText) {{
            await navigator.clipboard.writeText(text);
          }} else {{
            const ta = document.createElement('textarea');
            ta.value = text;
            ta.style.position = 'fixed';
            ta.style.opacity = '0';
            document.body.appendChild(ta);
            ta.select();
            document.execCommand('copy');
            ta.remove();
          }}
          showToast(label || ('已复制: ' + text));
        }} catch (err) {{
          showToast('复制失败，请手动选中复制');
        }}
      }}
      const copyCssBtn = document.getElementById('copy-css-btn');
      if (copyCssBtn) {{
        copyCssBtn.addEventListener('click', function() {{
          const styleEl = document.getElementById('design-tokens-css');
          const css = styleEl ? styleEl.textContent.trim() : '';
          copyText(css, '已复制全部 design-tokens.css 变量');
        }});
      }}
      document.querySelectorAll('[data-copy]').forEach(function(btn) {{
        btn.addEventListener('click', function() {{
          const val = btn.getAttribute('data-copy') || '';
          const lbl = btn.getAttribute('data-copy-label') || val;
          if (val) copyText(val, '已复制 ' + lbl);
        }});
      }});
    }})();
  </script>
</body>
</html>
"""

    def _render_overview(self) -> str:
        proj_name = html.escape(self.project.name, quote=True)
        platform = html.escape(self.project.platform or "unspecified", quote=True)
        style_name = html.escape(
            str(self.style_tokens.get("style_name") or (self.style.name if self.style else "未锚定风格 DNA")),
            quote=True,
        )
        summary_raw = str(self.style_tokens.get("aesthetic_summary") or self.project.brief or "").strip()
        summary = html.escape(summary_raw, quote=True) if summary_raw else "基于当前项目 Style DNA 编译生成的同源设计规范。"

        do_rules = [str(r).strip() for r in (self.style_tokens.get("do_rules") or []) if str(r).strip()]
        dont_rules = [str(r).strip() for r in (self.style_tokens.get("dont_rules") or []) if str(r).strip()]
        for constraint in self.project.constraints:
            c_text = str(constraint).strip()
            if c_text and c_text not in do_rules:
                do_rules.append(c_text)

        rules_block = ""
        if do_rules or dont_rules:
            do_items = (
                "".join(f"<li>{html.escape(item, quote=True)}</li>" for item in do_rules)
                if do_rules
                else "<li>保持与锚定 Style DNA 一致的视觉语言。</li>"
            )
            dont_items = (
                "".join(f"<li>{html.escape(item, quote=True)}</li>" for item in dont_rules)
                if dont_rules
                else "<li>避免引入未在 Token 表中声明的临时色值与圆角。</li>"
            )
            rules_block = f"""
      <div class="ds-rules-grid">
        <div class="ds-rule-card is-do">
          <p class="ds-rule-title">Do · 必须坚持</p>
          <ul class="ds-rule-list">{do_items}</ul>
        </div>
        <div class="ds-rule-card is-dont">
          <p class="ds-rule-title">Don't · 严禁破坏</p>
          <ul class="ds-rule-list">{dont_items}</ul>
        </div>
      </div>"""

        token_count = len(self.compiled_tokens.all_entries())
        return f"""    <section class="ds-hero" id="overview">
      <div class="ds-hero-head">
        <div>
          <div class="ds-badges">
            <span class="ds-badge">Platform: {platform}</span>
            <span class="ds-badge ds-badge-style">Style DNA: {style_name}</span>
            <span class="ds-badge">{token_count} CSS Tokens</span>
          </div>
          <h1>{proj_name}</h1>
          <p class="ds-summary">{summary}</p>
        </div>
        <div class="ds-actions">
          <button type="button" class="ds-btn ds-btn-primary" id="copy-css-btn">一键复制 CSS 变量</button>
          <a class="ds-btn" href="design-tokens.css" download="design-tokens.css">下载 design-tokens.css</a>
          <a class="ds-btn" href="prototype.html">打开可交互原型</a>
        </div>
      </div>{rules_block}
    </section>"""

    def _render_colors(self) -> str:
        direct = [e for e in self.compiled_tokens.colors if not e.value.startswith("var(")]
        aliases = [e for e in self.compiled_tokens.colors if e.value.startswith("var(")]

        if not direct and not aliases:
            body = '<div class="ds-empty">当前交付未锚定 Style DNA 色彩角色。</div>'
        else:
            cards: list[str] = []
            for entry in direct:
                var_name = html.escape(entry.name, quote=True)
                val = html.escape(entry.value, quote=True)
                usage = html.escape(entry.comment or "Color token", quote=True)
                label = html.escape(f"{entry.name}: {entry.value}", quote=True)
                cards.append(
                    f'<button type="button" class="ds-swatch" data-copy="{val}" data-copy-label="{label}">'
                    f'<span class="ds-swatch-chip" style="background: var({var_name});">'
                    f'<span class="ds-swatch-copy-hint">点击复制</span></span>'
                    f'<span class="ds-swatch-body">'
                    f'<span class="ds-code">{var_name}</span>'
                    f'<span class="ds-hex">{val}</span>'
                    f'<span class="ds-usage">{usage}</span>'
                    f"</span></button>"
                )
            alias_html = ""
            if aliases:
                pills = []
                for entry in aliases:
                    var_name = html.escape(entry.name, quote=True)
                    val = html.escape(entry.value, quote=True)
                    copy_expr = html.escape(f"var({entry.name})", quote=True)
                    pills.append(
                        f'<button type="button" class="ds-alias-pill" data-copy="{copy_expr}" data-copy-label="{var_name}">'
                        f'<span class="ds-alias-dot" style="background: var({var_name});"></span>'
                        f"<span>{var_name}</span><span style=\"color:var(--ds-ink-dim)\">= {val}</span></button>"
                    )
                alias_html = f'<div class="ds-alias-wrap">{"" .join(pills)}</div>'
            body = f'<div class="ds-swatch-grid">{"" .join(cards)}</div>{alias_html}'

        return f"""    <section class="ds-section" id="colors">
      <div class="ds-section-head">
        <h2>Color Palette &amp; Semantic Swatches</h2>
        <span class="ds-section-sub">点击任意色块或语义别名即可复制到剪贴板</span>
      </div>
      {body}
    </section>"""

    def _render_typography(self) -> str:
        note = self.compiled_tokens.notes.get("typography_rules")
        note_html = f'<p class="ds-note">{html.escape(note, quote=True)}</p>' if note else ""

        font_sans = html.escape(self._flat_tokens.get("--font-family-sans", ""), quote=True)
        font_mono = html.escape(self._flat_tokens.get("--font-family-mono", ""), quote=True)
        w_heading = html.escape(self._flat_tokens.get("--font-weight-heading", "600"), quote=True)
        w_body = html.escape(self._flat_tokens.get("--font-weight-body", "400"), quote=True)
        lh_heading = html.escape(self._flat_tokens.get("--line-height-heading", "1.25"), quote=True)
        lh_body = html.escape(self._flat_tokens.get("--line-height-body", "1.5"), quote=True)

        specimens = [
            (
                "Display",
                "--font-size-display",
                self._flat_tokens.get("--font-size-display", "32px"),
                f"weight {w_heading} / lh {lh_heading}",
                "font-family: var(--font-family-sans); font-size: var(--font-size-display); font-weight: var(--font-weight-heading); line-height: var(--line-height-heading);",
                "视觉层级与品牌标识 · Display 01",
            ),
            (
                "Title",
                "--font-size-title",
                self._flat_tokens.get("--font-size-title", "20px"),
                f"weight {w_heading} / lh {lh_heading}",
                "font-family: var(--font-family-sans); font-size: var(--font-size-title); font-weight: var(--font-weight-heading); line-height: var(--line-height-heading);",
                "模块主标题与关键信息分组 · Section Heading",
            ),
            (
                "Body",
                "--font-size-body",
                self._flat_tokens.get("--font-size-body", "14px"),
                f"weight {w_body} / lh {lh_body}",
                "font-family: var(--font-family-sans); font-size: var(--font-size-body); font-weight: var(--font-weight-body); line-height: var(--line-height-body);",
                "正文排版以清晰可读为核心，兼顾中英文混排节奏与行距呼吸感。The quick brown fox jumps over the lazy dog 1234567890.",
            ),
            (
                "Caption",
                "--font-size-caption",
                self._flat_tokens.get("--font-size-caption", "12px"),
                f"weight {w_body} / lh {lh_body}",
                "font-family: var(--font-family-sans); font-size: var(--font-size-caption); font-weight: var(--font-weight-body); line-height: var(--line-height-body); color: var(--color-muted, #64748b);",
                "辅助说明、时间戳、次级标签与元数据 · Metadata Caption 2026",
            ),
            (
                "Monospace",
                "--font-family-mono",
                self._flat_tokens.get("--font-size-body", "14px"),
                "tabular & code",
                "font-family: var(--font-family-mono); font-size: var(--font-size-body); line-height: var(--line-height-body);",
                "--color-primary: #2563EB; /* 0123456789 KPI 98.4% */",
            ),
        ]

        rows: list[str] = []
        for label, var_name, size_val, meta_extra, inline_style, sample in specimens:
            rows.append(
                f'<div class="ds-type-row">'
                f'<div class="ds-type-meta"><div class="ds-type-meta-card">'
                f'<div class="ds-type-label">{html.escape(label, quote=True)}</div>'
                f'<div class="ds-type-spec">{html.escape(var_name, quote=True)} · {html.escape(size_val, quote=True)}</div>'
                f'<div class="ds-type-spec">{html.escape(meta_extra, quote=True)}</div>'
                f"</div></div>"
                f'<p class="ds-type-sample" style="{inline_style}">{html.escape(sample, quote=True)}</p>'
                f"</div>"
            )

        return f"""    <section class="ds-section" id="typography">
      <div class="ds-section-head">
        <h2>Typography Scale Specimens</h2>
        <span class="ds-section-sub">Sans: {font_sans} · Mono: {font_mono}</span>
      </div>
      {note_html}
      <div class="ds-type-list">{"" .join(rows)}</div>
    </section>"""

    def _render_spacing_and_radius(self) -> str:
        note = self.compiled_tokens.notes.get("spacing_and_radius")
        note_html = f'<p class="ds-note">{html.escape(note, quote=True)}</p>' if note else ""

        space_rows: list[str] = []
        for entry in self.compiled_tokens.spacing:
            var_name = html.escape(entry.name, quote=True)
            val = html.escape(entry.value, quote=True)
            space_rows.append(
                f'<div class="ds-space-row">'
                f'<span class="ds-code">{var_name}</span>'
                f'<span class="ds-hex">{val}</span>'
                f'<div class="ds-space-track"><div class="ds-space-bar" style="width: var({var_name});"></div></div>'
                f"</div>"
            )

        radius_cards: list[str] = []
        for entry in self.compiled_tokens.radius:
            var_name = html.escape(entry.name, quote=True)
            val = html.escape(entry.value, quote=True)
            radius_cards.append(
                f'<div class="ds-radius-card">'
                f'<div class="ds-radius-box" style="border-radius: var({var_name});"></div>'
                f'<span class="ds-code">{var_name}</span>'
                f'<span class="ds-hex">{val}</span>'
                f"</div>"
            )

        return f"""    <section class="ds-section" id="spacing-radius">
      <div class="ds-section-head">
        <h2>Spacing &amp; Radius Scale</h2>
        <span class="ds-section-sub">实时绑定 --space-* 标尺条与 --radius-* 圆角标本</span>
      </div>
      {note_html}
      <div class="ds-two-col">
        <div>
          <h3 class="ds-sub-title">Spacing Scale</h3>
          <div class="ds-space-list">{"" .join(space_rows)}</div>
        </div>
        <div>
          <h3 class="ds-sub-title">Radius Scale</h3>
          <div class="ds-radius-grid">{"" .join(radius_cards)}</div>
        </div>
      </div>
    </section>"""

    def _render_elevation(self) -> str:
        note_parts = []
        if self.compiled_tokens.notes.get("surface_and_elevation"):
            note_parts.append(self.compiled_tokens.notes["surface_and_elevation"])
        if self.compiled_tokens.notes.get("icon_and_graphic_style"):
            note_parts.append(f"图标与图形：{self.compiled_tokens.notes['icon_and_graphic_style']}")
        note_html = f'<p class="ds-note">{html.escape(" · ".join(note_parts), quote=True)}</p>' if note_parts else ""

        shadow_card = html.escape(self._flat_tokens.get("--shadow-card", "none"), quote=True)
        shadow_float = html.escape(self._flat_tokens.get("--shadow-float", "none"), quote=True)
        border_w = html.escape(self._flat_tokens.get("--border-width-hairline", "1px"), quote=True)
        border_c = html.escape(self._flat_tokens.get("--border-color-subtle", "rgba(15, 23, 42, 0.08)"), quote=True)

        return f"""    <section class="ds-section" id="elevation">
      <div class="ds-section-head">
        <h2>Surface &amp; Elevation</h2>
        <span class="ds-section-sub">在真实画布底色上预览卡片层级、浮层投影与描边规范</span>
      </div>
      {note_html}
      <div class="ds-elev-stage">
        <div class="ds-elev-card is-card">
          <h3>Card Surface · --shadow-card</h3>
          <p>常规内容容器与数据卡片，结合 --border-width-hairline 与 --border-color-subtle。</p>
          <span class="ds-elev-val">{shadow_card}</span>
        </div>
        <div class="ds-elev-card is-float">
          <h3>Floating Surface · --shadow-float</h3>
          <p>弹窗、下拉菜单、悬浮操作条与高层级浮层容器。</p>
          <span class="ds-elev-val">{shadow_float}</span>
        </div>
        <div class="ds-elev-card">
          <h3>Hairline Border</h3>
          <p>细腻分隔与容器边界，确保低噪点层次感。</p>
          <span class="ds-elev-val">--border-width-hairline: {border_w}</span>
          <span class="ds-elev-val" style="margin-top:6px;">--border-color-subtle: {border_c}</span>
        </div>
      </div>
    </section>"""

    def _render_pages(self) -> str:
        if self.pages:
            rows = []
            for p in self.pages:
                name = html.escape(str(p.get("name") or ""), quote=True)
                module = html.escape(str(p.get("module") or "-"), quote=True)
                role = html.escape(str(p.get("role") or "screen"), quote=True)
                raw_status = str(p.get("status") or "designed")
                status_cls = f"is-{html.escape(raw_status, quote=True)}"
                status_label = html.escape(self._STATUS_LABELS.get(raw_status, raw_status), quote=True)
                rows.append(
                    f"<tr><td><strong>{name}</strong></td><td>{module}</td>"
                    f"<td>{role}</td><td><span class=\"ds-status {status_cls}\">{status_label}</span></td></tr>"
                )
            table_html = (
                '<table class="ds-table"><thead><tr><th>页面名称</th><th>模块</th><th>角色</th><th>状态</th></tr></thead>'
                f'<tbody>{"" .join(rows)}</tbody></table>'
            )
            count_label = f"{len(self.pages)} 个逻辑页面"
        elif self.screens:
            rows = []
            for s in self.screens:
                name = html.escape(s.name, quote=True)
                kind = html.escape(s.kind, quote=True)
                dims = f"{s.width}×{s.height}"
                rows.append(
                    f"<tr><td><strong>{name}</strong></td><td>{kind}</td><td>{dims}</td>"
                    f'<td><span class="ds-status is-designed">已交付画板</span></td></tr>'
                )
            table_html = (
                '<table class="ds-table"><thead><tr><th>画板名称</th><th>类型</th><th>尺寸</th><th>状态</th></tr></thead>'
                f'<tbody>{"" .join(rows)}</tbody></table>'
            )
            count_label = f"{len(self.screens)} 个交付画板"
        else:
            table_html = '<div class="ds-empty">暂无纳入本次交付的逻辑页面。</div>'
            count_label = "0 个页面"

        return f"""    <section class="ds-section" id="pages">
      <div class="ds-section-head">
        <h2>Pages Coverage</h2>
        <span class="ds-section-sub">{html.escape(count_label, quote=True)}</span>
      </div>
      {table_html}
    </section>"""


class HandoffExporter:
    """Exports a self-contained offline clickable HTML prototype, CSS Design Tokens, and JSON handoff spec."""

    def export(
        self,
        *,
        project: Project,
        style: StyleDNA | None,
        screens: list[Artboard],
        links: list[PrototypeLink],
        entry_artboard_id: str | None,
        export_dir: Path,
        pages: list[Page] | None = None,
        flows: list[UserFlow] | None = None,
        lint_report: dict[str, Any] | LintReport | None = None,
        blocks: list[DesignBlock] | None = None,
        reviews: list[DesignReview] | None = None,
    ) -> dict[str, Any]:
        export_dir.mkdir(parents=True, exist_ok=True)
        screen_ids = {b.id for b in screens}
        page_list = list(pages or [])
        page_by_id = {p.id: p for p in page_list}
        page_by_artboard_id = {p.primary_artboard_id: p for p in page_list if p.primary_artboard_id}
        screen_payloads = []
        for b in screens:
            bound_page = page_by_id.get(b.page_id) if b.page_id else page_by_artboard_id.get(b.id)
            bp = bound_page.blueprint if bound_page and isinstance(bound_page.blueprint, dict) else {}
            surface_type = str(bp.get("surface_type") or "screen").strip() or "screen"
            screen_payloads.append(
                {
                    "id": b.id,
                    "name": b.name,
                    "kind": b.kind,
                    "page_id": b.page_id,
                    "surface_type": surface_type,
                    "width": b.width,
                    "height": b.height,
                    "data_url": _b64_data_url(b.image_path),
                    "summary": (b.semantic or {}).get("summary", ""),
                }
            )
        link_payloads = [
            {
                "id": l.id,
                "source_artboard_id": l.source_artboard_id,
                "target_artboard_id": l.target_artboard_id,
                "target_screen_name": l.target_screen_name,
                "target_page_id": l.target_page_id,
                "transition_id": l.transition_id,
                "label": l.label,
                "trigger": l.trigger,
                "transition": l.transition,
                "x_pct": l.x_pct,
                "y_pct": l.y_pct,
                "w_pct": l.w_pct,
                "h_pct": l.h_pct,
            }
            for l in links
            if l.source_artboard_id in screen_ids
            and (l.target_artboard_id is None or l.target_artboard_id in screen_ids)
        ]
        page_payloads = [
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
                "status": p.status,
                "primary_artboard_id": p.primary_artboard_id if p.primary_artboard_id in screen_ids else None,
                "rendered": bool(p.primary_artboard_id and p.primary_artboard_id in screen_ids),
                "blueprint": p.blueprint,
            }
            for p in page_list
        ]
        flow_list = list(flows or [])
        user_flow_payloads = [
            {
                "id": fl.id,
                "name": fl.name,
                "goal": fl.goal,
                "persona": fl.persona,
                "priority": fl.priority,
                "entry_page_id": fl.entry_page_id,
                "involved_page_ids": list(fl.involved_page_ids),
                "transitions": [
                    {
                        "id": tr.id,
                        "source_page_id": tr.source_page_id,
                        "target_page_id": tr.target_page_id,
                        "action_label": tr.action_label,
                        "trigger": tr.trigger,
                        "source_state_key": tr.source_state_key,
                        "target_state_key": tr.target_state_key,
                        "condition": tr.condition,
                        "data_payload": list(tr.data_payload),
                        "transition_kind": tr.transition_kind,
                        "order_index": tr.order_index,
                    }
                    for tr in fl.transitions
                ],
            }
            for fl in flow_list
        ]
        proto_pages = [
            {
                "id": p.id,
                "name": p.name,
                "primary_artboard_id": p.primary_artboard_id,
                "surface_type": str((p.blueprint or {}).get("surface_type") or "screen").strip()
                if isinstance(p.blueprint, dict)
                else "screen",
            }
            for p in page_list
        ]

        proto_data = {
            "project_name": project.name,
            "platform": project.platform,
            "entry_artboard_id": entry_artboard_id or (screens[0].id if screens else None),
            "screens": screen_payloads,
            "links": link_payloads,
            "pages": proto_pages,
            "flows": user_flow_payloads,
        }
        html_doc = self._render_standalone_html(proto_data)
        html_path = export_dir / "prototype.html"
        html_path.write_text(html_doc, encoding="utf-8")

        compiled_tokens = DesignTokenCssCompiler(project, style).compile()
        css_text = compiled_tokens.to_css()
        css_path = export_dir / "design-tokens.css"
        css_path.write_text(css_text, encoding="utf-8")

        w3c_tokens = compiled_tokens.to_w3c_tokens_json()
        tokens_w3c_path = export_dir / "tokens.w3c.json"
        tokens_w3c_path.write_text(json.dumps(w3c_tokens, ensure_ascii=False, indent=2), encoding="utf-8")

        tw_css_text = compiled_tokens.to_tailwind_v4_css()
        theme_tailwind_path = export_dir / "theme.tailwind.css"
        theme_tailwind_path.write_text(tw_css_text, encoding="utf-8")

        ds_html = LiveDesignSystemRenderer(
            project=project,
            style=style,
            compiled_tokens=compiled_tokens,
            pages=page_payloads,
            screens=screens,
        ).render()
        ds_path = export_dir / "design-system.html"
        ds_path.write_text(ds_html, encoding="utf-8")

        spec = project.product_spec if isinstance(project.product_spec, dict) else {}
        domain_entities = [e for e in (spec.get("domain_entities") or []) if isinstance(e, dict)]
        navigation_shells = [s for s in (spec.get("navigation_shells") or []) if isinstance(s, dict)]
        glossary = [str(g).strip() for g in (spec.get("glossary") or []) if str(g).strip()]
        if isinstance(lint_report, LintReport):
            lint_payload = lint_report.to_dict()
        elif isinstance(lint_report, dict):
            lint_payload = lint_report
        else:
            lint_payload = DesignLinter().lint(project, list(pages or []), flow_list).to_dict()

        w3c_group_counts = {
            group: len([k for k in w3c_tokens.get(group, {}) if not k.startswith("$")])
            for group in ("color", "typography", "spacing", "borderRadius", "shadow", "border")
            if group in w3c_tokens
        }
        tokens_w3c_summary = {
            "file": "tokens.w3c.json",
            "format": "w3c-dtcg",
            "groups": w3c_group_counts,
            "total_tokens": sum(w3c_group_counts.values()),
        }

        handoff_doc = {
            "schema_version": "6.0",
            "project": {
                "id": project.id,
                "name": project.name,
                "brief": project.brief,
                "platform": project.platform,
                "constraints": list(project.constraints),
                "product_spec": project.product_spec,
            },
            "style": {
                "id": style.id,
                "name": style.name,
                "palette": list(style.palette),
                "rules": style.rules,
                "tokens": style.tokens,
            }
            if style
            else None,
            "css_tokens": compiled_tokens.to_dict(),
            "design_graph": {
                "domain_entities": domain_entities,
                "navigation_shells": navigation_shells,
                "glossary": glossary,
                "user_flows": user_flow_payloads,
                "design_blocks": [
                    {
                        "id": b.id,
                        "name": b.name,
                        "category": b.category,
                        "description": b.description,
                        "bound_entities": list(b.bound_entities),
                        "slots": list(b.slots),
                        "variants": list(b.variants),
                        "states": list(b.states),
                        "usage_rules": b.usage_rules,
                        "reference_artboard_id": b.reference_artboard_id,
                        "status": b.status,
                    }
                    for b in (blocks or [])
                ],
                "design_decisions": [
                    {
                        "id": r.id,
                        "author": r.author,
                        "kind": r.kind,
                        "severity": r.severity,
                        "status": r.status,
                        "summary": r.summary,
                        "rationale": r.rationale,
                        "page_id": r.page_id,
                        "artboard_id": r.artboard_id,
                        "block_id": r.block_id,
                        "resolved_by_artboard_id": r.resolved_by_artboard_id,
                    }
                    for r in (reviews or [])
                ],
                "components": list((style.tokens or {}).get("components") or []) if style else [],
                "interaction_patterns": list((style.tokens or {}).get("interaction_patterns") or []) if style else [],
                "lint": lint_payload,
                "tokens_w3c": tokens_w3c_summary,
            },
            "pages": page_payloads,
            "screens": [
                {
                    "id": b.id,
                    "name": b.name,
                    "kind": b.kind,
                    "page_id": b.page_id,
                    "width": b.width,
                    "height": b.height,
                    "semantic": b.semantic,
                }
                for b in screens
            ],
            "links": link_payloads,
        }
        handoff_path = export_dir / "handoff.json"
        handoff_path.write_text(json.dumps(handoff_doc, ensure_ascii=False, indent=2), encoding="utf-8")

        design_ir_ts_text = self._render_design_ir_dts(
            project=project,
            domain_entities=domain_entities,
            pages=page_list,
            flows=flow_list,
            blocks=list(blocks or []),
        )
        design_ir_ts_path = export_dir / "design-ir.d.ts"
        design_ir_ts_path.write_text(design_ir_ts_text, encoding="utf-8")

        return {
            "html_path": str(html_path),
            "css_path": str(css_path),
            "tokens_w3c_path": str(tokens_w3c_path),
            "theme_tailwind_path": str(theme_tailwind_path),
            "design_system_path": str(ds_path),
            "handoff_path": str(handoff_path),
            "design_ir_ts_path": str(design_ir_ts_path),
            "screen_count": len(screens),
            "link_count": len(link_payloads),
        }

    @staticmethod
    def _render_design_ir_dts(
        *,
        project: Project,
        domain_entities: list[dict[str, Any]],
        pages: list[Page],
        flows: list[UserFlow],
        blocks: list[DesignBlock],
    ) -> str:
        """Deterministically compile DomainEntity, Page, UserFlow & DesignBlock into strict TypeScript declarations."""
        type_map = {"string": "string", "number": "number", "boolean": "boolean", "date": "string", "enum": "string"}

        def _ident(raw: str, fallback: str) -> str:
            cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", str(raw or "")).strip("_")
            if not cleaned or cleaned[0].isdigit():
                return fallback
            return "".join(part[:1].upper() + part[1:] for part in cleaned.split("_") if part)

        def _q(val: str) -> str:
            return json.dumps(str(val), ensure_ascii=False)

        lines: list[str] = [
            f"// Generated by FlowDraft v7 Design-to-Code Compiler for {project.name} ({project.id})",
            "// Single source of truth derived from DomainEntity, Page, UserFlow & DesignBlock.",
            "",
        ]
        for idx, ent in enumerate(domain_entities):
            iface = _ident(str(ent.get("id") or ent.get("name") or ""), f"Entity{idx + 1}")
            if not iface.endswith("Entity"):
                iface = f"{iface}Entity"
            lines.append(f"/** {ent.get('name', iface)} — {ent.get('description', '')} */")
            lines.append(f"export interface {iface} {{")
            lines.append("  id: string;")
            seen_fields: set[str] = {"id"}
            for fidx, fld in enumerate(ent.get("fields") or []):
                if not isinstance(fld, dict) or not fld.get("name"):
                    continue
                fname = re.sub(r"[^A-Za-z0-9_]+", "_", str(fld.get("name"))).strip("_")
                if not fname or fname[0].isdigit():
                    fname = f"field_{fidx + 1}"
                if fname in seen_fields:
                    fname = f"{fname}_{fidx + 1}"
                seen_fields.add(fname)
                ts_t = type_map.get(str(fld.get("type") or "string").lower(), "string")
                comment = f" // {fld.get('name')}" + (f" ({fld['sample']})" if fld.get("sample") else "")
                lines.append(f"  {fname}: {ts_t};{comment}")
            lines.append("}")
            lines.append("")

        page_ids = " | ".join(_q(p.id) for p in pages) or "never"
        page_names = " | ".join(_q(p.name) for p in pages) or "never"
        flow_ids = " | ".join(_q(f.id) for f in flows) or "never"
        block_names = " | ".join(_q(b.name) for b in blocks) or "never"
        lines.extend(
            [
                f"export type PageId = {page_ids};",
                f"export type PageName = {page_names};",
                f"export type FlowId = {flow_ids};",
                f"export type DesignBlockName = {block_names};",
                "",
                "export interface PageRouteContract {",
                "  id: PageId;",
                "  name: PageName;",
                "  module: string;",
                "  surfaceType: 'screen' | 'modal' | 'bottom_sheet' | 'drawer' | 'immersive';",
                "  usedBlocks: DesignBlockName[];",
                "}",
            ]
        )
        return "\n".join(lines) + "\n"

    @staticmethod
    def _render_standalone_html(data: dict[str, Any]) -> str:
        title = html.escape(f"{data['project_name']} · 可交互产品原型")
        # Escape </script> safely inside embedded JSON
        payload_json = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
        return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{title}</title>
  <style>
    * {{ box-sizing: border-box; }}
    html, body {{ margin: 0; height: 100%; background: #0f172a; color: #f8fafc; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    .app {{ display: flex; flex-direction: column; height: 100vh; }}
    header {{ height: 54px; padding: 0 18px; display: flex; align-items: center; justify-content: space-between; gap: 12px; border-bottom: 1px solid rgba(255,255,255,0.1); }}
    .group {{ display: flex; align-items: center; gap: 10px; min-width: 0; }}
    button, select {{ background: rgba(255,255,255,0.08); color: #f8fafc; border: 1px solid rgba(255,255,255,0.15); border-radius: 8px; padding: 6px 12px; font-size: 12.5px; cursor: pointer; }}
    button:hover, select:hover {{ background: rgba(255,255,255,0.16); }}
    button:disabled {{ opacity: 0.35; cursor: not-allowed; }}
    .flow-select {{ max-width: 220px; padding: 5px 10px; background: rgba(30,41,59,0.9); }}
    .flow-select[hidden] {{ display: none; }}
    .flow-bar {{ display: flex; align-items: center; justify-content: center; gap: 6px; padding: 8px 16px; border-bottom: 1px solid rgba(255,255,255,0.08); background: rgba(15,23,42,0.75); overflow-x: auto; }}
    .flow-bar[hidden] {{ display: none; }}
    .flow-badge {{ font-size: 11px; font-weight: 600; padding: 2px 7px; border-radius: 999px; background: rgba(59,130,246,0.22); color: #93c5fd; border: 1px solid rgba(59,130,246,0.35); flex-shrink: 0; }}
    .flow-step {{ display: inline-flex; align-items: center; gap: 5px; padding: 4px 10px; border-radius: 999px; font-size: 12px; white-space: nowrap; flex-shrink: 0; }}
    .flow-step.active {{ border-color: #3b82f6; background: rgba(59,130,246,0.28); color: #ffffff; }}
    .flow-step.missing {{ opacity: 0.6; border-style: dashed; }}
    .flow-arrow {{ color: rgba(148,163,184,0.65); font-size: 12px; flex-shrink: 0; }}
    .stage {{ flex: 1; display: flex; align-items: center; justify-content: center; padding: 18px; overflow: auto; }}
    .device {{ position: relative; display: inline-block; padding: 10px; border-radius: 26px; background: #1e293b; border: 2px solid rgba(255,255,255,0.14); box-shadow: 0 28px 80px rgba(0,0,0,0.55); transition: opacity 0.15s, transform 0.15s; }}
    .device.is-fade {{ opacity: 0.35; transform: scale(0.97); }}
    .device > img {{ display: block; max-height: calc(100vh - 170px); max-width: 84vw; border-radius: 18px; }}
    .app.has-flow .device > img {{ max-height: calc(100vh - 216px); }}
    .hits {{ position: absolute; inset: 10px; border-radius: 18px; overflow: hidden; }}
    .hit {{ position: absolute; border-radius: 8px; cursor: pointer; border: 2px solid transparent; transition: all 0.14s; }}
    .hits.show .hit {{ border-color: rgba(59,130,246,0.85); background: rgba(59,130,246,0.18); }}
    .hits.show .hit.missing {{ border-style: dashed; border-color: rgba(245,158,11,0.9); background: rgba(245,158,11,0.15); }}
    .hit:hover {{ border-color: #60a5fa !important; background: rgba(59,130,246,0.3) !important; }}
    .overlay {{ position: absolute; inset: 10px; border-radius: 18px; background: rgba(2,6,23,0.72); backdrop-filter: blur(4px); display: flex; align-items: center; justify-content: center; padding: 14px; z-index: 20; }}
    .overlay[hidden] {{ display: none; }}
    .overlay.is-bottom-sheet {{ align-items: flex-end; padding: 14px 10px 10px; }}
    .overlay.is-drawer {{ justify-content: flex-start; padding: 10px; }}
    .overlay-card {{ position: relative; max-width: 92%; max-height: 88%; border-radius: 14px; overflow: hidden; background: #0f172a; border: 1px solid rgba(255,255,255,0.2); box-shadow: 0 20px 60px rgba(0,0,0,0.65); }}
    .overlay-card > img {{ display: block; max-width: 100%; max-height: calc(100vh - 240px); width: auto; height: auto; object-fit: contain; }}
    .overlay-hits {{ position: absolute; inset: 0; overflow: hidden; }}
    .overlay-close {{ position: absolute; top: 8px; right: 8px; z-index: 30; width: 26px; height: 26px; padding: 0; border-radius: 999px; display: flex; align-items: center; justify-content: center; background: rgba(15,23,42,0.82); border: 1px solid rgba(255,255,255,0.22); color: #f8fafc; font-size: 14px; line-height: 1; }}
    .overlay-close:hover {{ background: rgba(30,41,59,0.96); }}
    footer {{ height: 70px; padding: 8px 16px; display: flex; align-items: center; justify-content: center; gap: 8px; overflow-x: auto; border-top: 1px solid rgba(255,255,255,0.1); }}
    .thumb {{ display: flex; align-items: center; gap: 6px; padding: 4px 10px 4px 4px; }}
    .thumb img {{ width: 26px; height: 40px; object-fit: cover; border-radius: 4px; }}
    .thumb.active {{ border-color: #3b82f6; background: rgba(59,130,246,0.24); }}
    .toast {{ position: fixed; top: 68px; right: 18px; z-index: 40; background: #1e293b; border: 1px solid #3b82f6; padding: 8px 14px; border-radius: 8px; font-size: 12.5px; }}
  </style>
</head>
<body>
  <div class="app" id="app">
    <header>
      <div class="group">
        <button id="back" disabled>← 返回</button>
        <button id="home">↺ 入口页</button>
        <strong id="title"></strong>
      </div>
      <div class="group">
        <select id="flow-select" class="flow-select" aria-label="流程演练" hidden></select>
        <label class="group" style="font-size:12.5px;color:#cbd5e1;cursor:pointer;">
          <input type="checkbox" id="toggle" checked /> 显示热区
        </label>
      </div>
    </header>
    <div id="flow-bar" class="flow-bar" hidden></div>
    <div class="stage">
      <div class="device" id="device">
        <img id="screen" alt="screen" />
        <div class="hits show" id="hits"></div>
        <div class="overlay" id="overlay" hidden>
          <div class="overlay-card" id="overlay-card">
            <button class="overlay-close" id="overlay-close" aria-label="关闭弹层">×</button>
            <img id="overlay-screen" alt="overlay" />
            <div class="overlay-hits hits show" id="overlay-hits"></div>
          </div>
        </div>
      </div>
    </div>
    <footer id="strip"></footer>
  </div>
  <script>
    const DATA = {payload_json};
    const OVERLAY_SURFACES = new Set(['modal', 'bottom_sheet', 'drawer']);
    let curId = DATA.entry_artboard_id;
    let overlayId = null;
    let activeFlowId = '';
    const hist = [];
    const $ = (s) => document.querySelector(s);
    const esc = (s) => String(s || '').replace(/[&<>"']/g, (c) => ({{ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }}[c]));
    function notify(msg) {{ const d = document.createElement('div'); d.className = 'toast'; d.textContent = msg; document.body.append(d); setTimeout(() => d.remove(), 2600); }}
    function findScreen(id) {{ return DATA.screens.find(s => s.id === id) || null; }}
    function isOverlayTarget(link, targetSc) {{
      return (link && link.transition === 'modal') || Boolean(targetSc && OVERLAY_SURFACES.has(targetSc.surface_type));
    }}
    function closeOverlay() {{
      if (!overlayId) return;
      overlayId = null;
      renderOverlay();
      renderFlowBar();
      $('#back').disabled = hist.length === 0;
    }}
    function openOverlay(id) {{
      overlayId = id;
      renderOverlay();
      renderFlowBar();
      $('#back').disabled = false;
    }}
    function go(id, push = true) {{
      overlayId = null;
      const dev = $('#device'); dev.classList.add('is-fade');
      setTimeout(() => {{ if (push && curId && curId !== id) hist.push(curId); curId = id; render(); dev.classList.remove('is-fade'); }}, 120);
    }}
    function bindHits(container, screenId) {{
      const links = DATA.links.filter(l => l.source_artboard_id === screenId);
      container.classList.toggle('show', $('#toggle').checked);
      container.innerHTML = links.map(l => `<div class="hit${{l.target_artboard_id ? '' : ' missing'}}" style="left:${{l.x_pct}}%;top:${{l.y_pct}}%;width:${{l.w_pct}}%;height:${{l.h_pct}}%;" title="${{esc(l.label)}} → ${{esc(l.target_screen_name || '')}}" data-tid="${{esc(l.target_artboard_id || '')}}" data-name="${{esc(l.target_screen_name || '')}}" data-tr="${{esc(l.transition || '')}}"></div>`).join('');
      container.querySelectorAll('.hit').forEach(el => el.onclick = (ev) => {{
        ev.stopPropagation();
        const tid = el.dataset.tid;
        if (!tid) {{ notify('目标页面「' + (el.dataset.name || '未绑定') + '」尚未生成'); return; }}
        const targetSc = findScreen(tid);
        if (isOverlayTarget({{ transition: el.dataset.tr }}, targetSc)) openOverlay(tid);
        else go(tid, true);
      }});
    }}
    function renderOverlay() {{
      const wrap = $('#overlay');
      const sc = overlayId ? findScreen(overlayId) : null;
      if (!sc) {{ wrap.hidden = true; wrap.className = 'overlay'; return; }}
      wrap.className = 'overlay' + (sc.surface_type === 'bottom_sheet' ? ' is-bottom-sheet' : sc.surface_type === 'drawer' ? ' is-drawer' : '');
      $('#overlay-screen').src = sc.data_url;
      bindHits($('#overlay-hits'), sc.id);
      wrap.hidden = false;
    }}
    function getFlowSteps(flow) {{
      const pageIds = [];
      const pushPid = (pid) => {{ if (pid && !pageIds.includes(pid)) pageIds.push(pid); }};
      pushPid(flow.entry_page_id);
      const sorted = (flow.transitions || []).slice().sort((a, b) => (a.order_index || 0) - (b.order_index || 0));
      sorted.forEach(tr => {{ pushPid(tr.source_page_id); pushPid(tr.target_page_id); }});
      (flow.involved_page_ids || []).forEach(pushPid);
      return pageIds.map((pid, idx) => {{
        const pageMeta = (DATA.pages || []).find(p => p.id === pid) || null;
        const sc = DATA.screens.find(s => s.page_id === pid || (pageMeta && pageMeta.primary_artboard_id && s.id === pageMeta.primary_artboard_id)) || null;
        return {{ idx, pageId: pid, screenId: sc ? sc.id : null, name: (pageMeta && pageMeta.name) || (sc && sc.name) || pid }};
      }});
    }}
    function initFlows() {{
      const flows = DATA.flows || [];
      const sel = $('#flow-select');
      if (!flows.length) {{ sel.hidden = true; return; }}
      sel.hidden = false;
      sel.innerHTML = '<option value="">流程演练（自由浏览）</option>' + flows.map(f => `<option value="${{esc(f.id)}}">[${{esc(f.priority || 'P1')}}] ${{esc(f.name)}}</option>`).join('');
      sel.onchange = () => {{
        activeFlowId = sel.value;
        renderFlowBar();
        if (activeFlowId) {{
          const flow = flows.find(f => f.id === activeFlowId);
          if (flow) {{
            const steps = getFlowSteps(flow);
            const first = steps.find(s => s.screenId);
            if (first && first.screenId !== curId) go(first.screenId, true);
          }}
        }}
      }};
    }}
    function renderFlowBar() {{
      const bar = $('#flow-bar');
      const app = $('#app');
      const flows = DATA.flows || [];
      const flow = activeFlowId ? flows.find(f => f.id === activeFlowId) : null;
      if (!flow) {{ bar.hidden = true; app.classList.remove('has-flow'); return; }}
      const steps = getFlowSteps(flow);
      const activeId = overlayId || curId;
      bar.hidden = false;
      app.classList.add('has-flow');
      bar.innerHTML = `<span class="flow-badge" title="${{esc(flow.goal || flow.name)}}">${{esc(flow.priority || 'P1')}} · ${{esc(flow.name)}}</span>` + steps.map((st, i) => {{
        const isActive = Boolean(st.screenId && st.screenId === activeId);
        const arrow = i > 0 ? '<span class="flow-arrow">→</span>' : '';
        return `${{arrow}}<button class="flow-step${{isActive ? ' active' : ''}}${{st.screenId ? '' : ' missing'}}" data-sid="${{esc(st.screenId || '')}}" data-name="${{esc(st.name)}}">${{i + 1}}. ${{esc(st.name)}}</button>`;
      }}).join('');
      bar.querySelectorAll('.flow-step').forEach(btn => btn.onclick = () => {{
        if (btn.dataset.sid) go(btn.dataset.sid, true);
        else notify('步骤页面「' + (btn.dataset.name || '') + '」尚未生成');
      }});
    }}
    function render() {{
      const sc = findScreen(curId) || DATA.screens[0];
      if (!sc) return;
      curId = sc.id;
      $('#title').textContent = DATA.project_name + ' · ' + sc.name;
      $('#screen').src = sc.data_url;
      $('#back').disabled = hist.length === 0 && !overlayId;
      bindHits($('#hits'), sc.id);
      renderOverlay();
      renderFlowBar();
      $('#strip').innerHTML = DATA.screens.map(s => `<button class="thumb${{s.id === sc.id ? ' active' : ''}}" data-id="${{esc(s.id)}}"><img src="${{s.data_url}}" /><span>${{esc(s.name)}}</span></button>`).join('');
      document.querySelectorAll('.thumb').forEach(b => b.onclick = () => go(b.dataset.id, true));
    }}
    $('#back').onclick = () => {{ if (overlayId) {{ closeOverlay(); return; }} const p = hist.pop(); if (p) go(p, false); }};
    $('#home').onclick = () => {{ hist.length = 0; go(DATA.entry_artboard_id, false); }};
    $('#toggle').onchange = render;
    $('#overlay').onclick = closeOverlay;
    $('#overlay-card').onclick = (e) => e.stopPropagation();
    $('#overlay-close').onclick = closeOverlay;
    document.addEventListener('keydown', (e) => {{ if (e.key === 'Escape' && overlayId) closeOverlay(); }});
    initFlows();
    render();
  </script>
</body>
</html>"""
