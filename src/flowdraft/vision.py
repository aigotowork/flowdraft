"""Deterministic local visual extraction, variable-size region detection, matting, and export engine.

Implements ADR-011:
- ``LocalVisionEngine`` (alias ``PillowVisionEngine``): zero-extra-dependency Pillow + NumPy engine
  with bilinear border background interpolation (Coons patch) and gradient-gated shadow suppression.
- ``EnhancedVisionEngine``: optional OpenCV (CIE Lab + Sobel + morphology + contours) region detection
  and cached-weight ``rembg`` semantic matting, with strict zero-implicit-download offline safety.
- ``VisionEngineFactory`` & ``VisionBackendStatus``: explicit capability probing and mode selection
  via ``FLOWDRAFT_VISION=auto|pillow|enhanced`` and ``FLOWDRAFT_VISION_OFFLINE=1``.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import sys
import zipfile
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image as PILImage

from .domain import BoundingBox
from .paths import WorkspacePaths

DEFAULT_REMBG_MODEL = "isnet-general-use"
VALID_VISION_MODES = ("auto", "pillow", "enhanced")


@dataclass(frozen=True)
class VisionBackendStatus:
    """Read-only diagnostic snapshot of local vision capabilities and active backend routing."""

    mode: str
    active_backend: str
    detect_backend: str
    matting_backend: str
    opencv_available: bool
    rembg_available: bool
    local_model_cached: bool
    offline: bool
    model_name: str
    model_cache_dir: str
    degraded: bool
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "active_backend": self.active_backend,
            "detect_backend": self.detect_backend,
            "matting_backend": self.matting_backend,
            "opencv_available": self.opencv_available,
            "rembg_available": self.rembg_available,
            "local_model_cached": self.local_model_cached,
            "offline": self.offline,
            "model_name": self.model_name,
            "model_cache_dir": self.model_cache_dir,
            "degraded": self.degraded,
            "reason": self.reason,
        }


class LocalVisionEngine:
    """Pillow + NumPy engine for palette extraction, variable-size artboard/asset detection, and alpha matting."""

    @staticmethod
    def _estimate_border_bg(rgb: np.ndarray) -> np.ndarray:
        """Robust median RGB of outer 4-pixel border."""
        h, w, _ = rgb.shape
        b = max(1, min(4, h // 40, w // 40))
        border = np.concatenate(
            [
                rgb[:b, :, :].reshape(-1, 3),
                rgb[-b:, :, :].reshape(-1, 3),
                rgb[:, :b, :].reshape(-1, 3),
                rgb[:, -b:, :].reshape(-1, 3),
            ],
            axis=0,
        )
        return np.median(border, axis=0).astype(np.float32)

    @staticmethod
    def _estimate_bg_field(arr: np.ndarray) -> np.ndarray:
        """Coons-patch bilinear border interpolation for solid, linear-gradient, and vignette backgrounds.

        Exact on solid and linear/diagonal gradients, and tracks mild ambient vignettes without
        requiring external dependencies. Expects shape (H, W, C) float32.
        """
        h, w, _ = arr.shape
        b = max(1, min(4, h // 40, w // 40))
        top = np.median(arr[:b, :, :], axis=0)  # (W, C)
        bottom = np.median(arr[-b:, :, :], axis=0)  # (W, C)
        left = np.median(arr[:, :b, :], axis=1)  # (H, C)
        right = np.median(arr[:, -b:, :], axis=1)  # (H, C)

        tl = np.median(arr[:b, :b, :].reshape(-1, arr.shape[2]), axis=0)
        tr = np.median(arr[:b, -b:, :].reshape(-1, arr.shape[2]), axis=0)
        bl = np.median(arr[-b:, :b, :].reshape(-1, arr.shape[2]), axis=0)
        br = np.median(arr[-b:, -b:, :].reshape(-1, arr.shape[2]), axis=0)

        u = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :, None]
        v = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]

        horiz = (1.0 - u) * left[:, None, :] + u * right[:, None, :]
        vert = (1.0 - v) * top[None, :, :] + v * bottom[None, :, :]
        bilinear = (
            (1.0 - u) * (1.0 - v) * tl[None, None, :]
            + u * (1.0 - v) * tr[None, None, :]
            + (1.0 - u) * v * bl[None, None, :]
            + u * v * br[None, None, :]
        )
        return (horiz + vert - bilinear).astype(np.float32)

    @staticmethod
    def _luma_gradient_magnitude(rgb: np.ndarray) -> np.ndarray:
        """Lightweight central-difference luminance gradient magnitude for shadow/edge separation."""
        luma = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
        gx = np.zeros_like(luma, dtype=np.float32)
        gy = np.zeros_like(luma, dtype=np.float32)
        if luma.shape[1] >= 3:
            gx[:, 1:-1] = 0.5 * (luma[:, 2:] - luma[:, :-2])
            gx[:, 0] = luma[:, 1] - luma[:, 0]
            gx[:, -1] = luma[:, -1] - luma[:, -2]
        if luma.shape[0] >= 3:
            gy[1:-1, :] = 0.5 * (luma[2:, :] - luma[:-2, :])
            gy[0, :] = luma[1, :] - luma[0, :]
            gy[-1, :] = luma[-1, :] - luma[-2, :]
        return np.sqrt(gx * gx + gy * gy)

    @staticmethod
    def _border_noise_floor(diff: np.ndarray) -> float:
        """95th-percentile residual on the outer border strip to adapt thresholds to mild textures."""
        h, w = diff.shape
        b = max(1, min(4, h // 40, w // 40))
        border = np.concatenate(
            [
                diff[:b, :].ravel(),
                diff[-b:, :].ravel(),
                diff[:, :b].ravel(),
                diff[:, -b:].ravel(),
            ]
        )
        return float(np.percentile(border, 95))

    def extract_palette(self, image_path: Path, count: int = 6) -> list[str]:
        with PILImage.open(image_path) as img:
            small = img.convert("RGB").resize((160, 160), PILImage.Resampling.BILINEAR)
            quantized = small.quantize(colors=max(count * 2, 12), method=PILImage.Quantize.MEDIANCUT)
            palette = quantized.getpalette() or []
            counts = sorted(quantized.getcolors() or [], reverse=True)
        colors: list[str] = []
        seen: list[tuple[int, int, int]] = []
        for _, idx in counts:
            r, g, b = palette[idx * 3 : idx * 3 + 3]
            if any(abs(r - sr) + abs(g - sg) + abs(b - sb) < 36 for sr, sg, sb in seen):
                continue
            seen.append((r, g, b))
            colors.append(f"#{r:02X}{g:02X}{b:02X}")
            if len(colors) >= count:
                break
        return colors

    def detect_regions(
        self,
        image_path: Path,
        *,
        tolerance: int = 24,
        min_area_ratio: float = 0.003,
        merge_gap: int = 8,
        labels: list[str] | None = None,
        layout: str = "free",
    ) -> list[BoundingBox]:
        """Detect arbitrary variable-size artboards (artboard_row) or isolated assets (free) on solid/gradient backgrounds."""
        if layout == "artboard_row":
            boxes = self._detect_artboard_row(image_path, tolerance=min(tolerance, 14), labels=labels)
            if boxes:
                return boxes
        with PILImage.open(image_path) as img:
            rgb_full = np.asarray(img.convert("RGB"), dtype=np.float32)
        orig_h, orig_w, _ = rgb_full.shape
        bg_full = self._estimate_bg_field(rgb_full)

        # Work on a bounded grid (max 512px longest edge) for fast connected-component labeling
        scale = min(1.0, 512.0 / max(orig_h, orig_w))
        grid_w = max(16, int(round(orig_w * scale)))
        grid_h = max(16, int(round(orig_h * scale)))
        with PILImage.open(image_path) as img:
            small = np.asarray(
                img.convert("RGB").resize((grid_w, grid_h), PILImage.Resampling.BILINEAR),
                dtype=np.float32,
            )

        bg_small = self._estimate_bg_field(small)
        diff = np.sqrt(np.sum((small - bg_small) ** 2, axis=2))
        grad = self._luma_gradient_magnitude(small)
        eff_tol = max(float(tolerance), self._border_noise_floor(diff) + 6.0)

        # Exterior background = pixels reachable from border that either match local background
        # or belong to a smooth, low-gradient soft drop-shadow skirt.
        shadow_skirt = (diff <= eff_tol * 1.65) & (grad < 4.5)
        ext_bg = self._border_flood_fill((diff <= eff_tol) | shadow_skirt)
        mask = ~ext_bg

        # Dilate slightly to bridge tiny detached strokes (e.g. icon dots/accents)
        radius = max(1, int(round(merge_gap * scale * 0.5)))
        if radius > 0:
            mask = self._dilate(mask, radius)

        boxes_grid = self._connected_components(mask)
        min_area_grid = grid_w * grid_h * min_area_ratio
        raw_boxes: list[tuple[int, int, int, int]] = []
        for x0, y0, x1, y1 in boxes_grid:
            if (x1 - x0) * (y1 - y0) < min_area_grid:
                continue
            # Map back to full-res and tighten against full-res local background + shadow gate
            fx0 = max(0, int(np.floor(x0 / scale)) - 4)
            fy0 = max(0, int(np.floor(y0 / scale)) - 4)
            fx1 = min(orig_w, int(np.ceil(x1 / scale)) + 4)
            fy1 = min(orig_h, int(np.ceil(y1 / scale)) + 4)
            sub = rgb_full[fy0:fy1, fx0:fx1]
            sub_bg = bg_full[fy0:fy1, fx0:fx1]
            sub_diff = np.sqrt(np.sum((sub - sub_bg) ** 2, axis=2))
            sub_grad = self._luma_gradient_magnitude(sub)
            sub_mask = (sub_diff > eff_tol) & ((sub_diff > eff_tol * 1.65) | (sub_grad >= 4.5))
            ys, xs = np.where(sub_mask)
            if xs.size == 0 or ys.size == 0:
                sub_mask = sub_diff > eff_tol
                ys, xs = np.where(sub_mask)
            if xs.size == 0 or ys.size == 0:
                continue
            tx0 = fx0 + int(xs.min())
            ty0 = fy0 + int(ys.min())
            tx1 = fx0 + int(xs.max()) + 1
            ty1 = fy0 + int(ys.max()) + 1
            if (tx1 - tx0) * (ty1 - ty0) >= orig_w * orig_h * min_area_ratio:
                raw_boxes.append((tx0, ty0, tx1, ty1))

        # Remove any nested boxes contained inside a larger detected region
        raw_boxes = self._suppress_nested(raw_boxes)

        # When expected labels are known and detached sub-parts (e.g. motion arrows, icon dots)
        # split an item into extra boxes, agglomeratively merge closest pairs up to expected count.
        if labels and len(raw_boxes) > len(labels):
            raw_boxes = self._merge_detached_subparts(raw_boxes, target_count=len(labels), max_gap=max(orig_w, orig_h) * 0.08)

        # Sort in natural reading order: group into rows by vertical overlap, then left-to-right
        sorted_boxes = self._sort_reading_order(raw_boxes)
        result: list[BoundingBox] = []
        for idx, (x0, y0, x1, y1) in enumerate(sorted_boxes):
            name = labels[idx] if labels and idx < len(labels) else f"元素 {idx + 1}"
            result.append(BoundingBox(name=name, x=x0, y=y0, width=x1 - x0, height=y1 - y0))
        return result

    @staticmethod
    def _box_gap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
        dx = max(0, max(a[0] - b[2], b[0] - a[2]))
        dy = max(0, max(a[1] - b[3], b[1] - a[3]))
        return float((dx * dx + dy * dy) ** 0.5)

    @classmethod
    def _merge_detached_subparts(
        cls,
        boxes: list[tuple[int, int, int, int]],
        *,
        target_count: int,
        max_gap: float,
    ) -> list[tuple[int, int, int, int]]:
        items = list(boxes)
        while len(items) > target_count:
            best_pair: tuple[int, int] | None = None
            best_dist = float("inf")
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    d = cls._box_gap(items[i], items[j])
                    if d < best_dist:
                        best_dist = d
                        best_pair = (i, j)
            if best_pair is None or best_dist > max_gap:
                break
            i, j = best_pair
            a, b = items[i], items[j]
            merged = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
            items.pop(j)
            items[i] = merged
        return items

    def _detect_artboard_row(
        self,
        image_path: Path,
        *,
        tolerance: int = 18,
        labels: list[str] | None = None,
    ) -> list[BoundingBox]:
        """Bilinear-background + smoothness-aware projection artboard slicer immune to ambient gradients and soft shadows."""
        with PILImage.open(image_path) as img:
            rgb = np.asarray(img.convert("RGB"), dtype=np.float32)
        h, w, _ = rgb.shape
        bg_field = self._estimate_bg_field(rgb)
        diff = np.sqrt(np.sum((rgb - bg_field) ** 2, axis=2))
        grad = self._luma_gradient_magnitude(rgb)
        eff_tol = max(float(max(tolerance, 14)), self._border_noise_floor(diff) + 5.0)

        # Suppress diffuse soft-shadow halos when finding vertical gutters between artboards
        fg = (diff > eff_tol) & ((diff > eff_tol * 1.65) | (grad >= 4.0))
        col_ratio = fg.mean(axis=0)
        col_std = (rgb - bg_field).std(axis=0).mean(axis=1)
        col_med_diff = np.median(diff, axis=0)
        col_grad = grad.mean(axis=0)
        is_gutter = (
            (col_ratio <= 0.03)
            | ((col_std < 11.0) & (col_med_diff < 24.0) & (col_grad < 2.5))
        )
        active_cols = ~is_gutter

        spans: list[tuple[int, int]] = []
        in_span = False
        start = 0
        for x in range(w):
            if active_cols[x] and not in_span:
                start = x
                in_span = True
            elif not active_cols[x] and in_span:
                if x - start >= max(24, int(w * 0.06)):
                    spans.append((start, x))
                in_span = False
        if in_span and w - start >= max(24, int(w * 0.06)):
            spans.append((start, w))

        if not spans:
            return []

        boxes: list[BoundingBox] = []
        for idx, (x0, x1) in enumerate(spans):
            strip_diff = diff[:, x0:x1]
            strip_grad = grad[:, x0:x1]
            strip_tol = max(12.0, eff_tol - 2.0)
            strip_fg = (strip_diff > strip_tol) & ((strip_diff > strip_tol * 1.65) | (strip_grad >= 4.0))
            row_ratio = strip_fg.mean(axis=1)
            active_rows = np.where(row_ratio > 0.05)[0]
            if active_rows.size == 0:
                continue
            y0 = int(active_rows[0])
            y1 = int(active_rows[-1]) + 1
            if (y1 - y0) < max(40, int(h * 0.12)):
                continue
            sub_col_ratio = strip_fg[y0:y1, :].mean(axis=0)
            sub_active_cols = np.where(sub_col_ratio > 0.05)[0]
            if sub_active_cols.size > 0:
                rx0 = x0 + int(sub_active_cols[0])
                rx1 = x0 + int(sub_active_cols[-1]) + 1
            else:
                rx0, rx1 = x0, x1
            name = labels[idx] if labels and idx < len(labels) else f"画板 {idx + 1}"
            boxes.append(BoundingBox(name=name, x=rx0, y=y0, width=rx1 - rx0, height=y1 - y0))
        return boxes

    @staticmethod
    def _border_flood_fill(candidate: np.ndarray) -> np.ndarray:
        h, w = candidate.shape
        visited = np.zeros((h, w), dtype=bool)
        q: deque[tuple[int, int]] = deque()
        for x in range(w):
            for y in (0, h - 1):
                if candidate[y, x] and not visited[y, x]:
                    visited[y, x] = True
                    q.append((y, x))
        for y in range(h):
            for x in (0, w - 1):
                if candidate[y, x] and not visited[y, x]:
                    visited[y, x] = True
                    q.append((y, x))
        while q:
            cy, cx = q.popleft()
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < h and 0 <= nx < w and candidate[ny, nx] and not visited[ny, nx]:
                    visited[ny, nx] = True
                    q.append((ny, nx))
        return visited

    @staticmethod
    def _suppress_nested(boxes: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
        kept: list[tuple[int, int, int, int]] = []
        for i, a in enumerate(boxes):
            nested = False
            for j, b in enumerate(boxes):
                if i == j:
                    continue
                if b[0] <= a[0] and b[1] <= a[1] and b[2] >= a[2] and b[3] >= a[3]:
                    if (b[2] - b[0]) * (b[3] - b[1]) > (a[2] - a[0]) * (a[3] - a[1]):
                        nested = True
                        break
            if not nested:
                kept.append(a)
        return kept

    @staticmethod
    def _dilate(mask: np.ndarray, radius: int) -> np.ndarray:
        out = mask.copy()
        # Separable horizontal + vertical dilation
        for shift in range(1, radius + 1):
            out[:, shift:] |= mask[:, :-shift]
            out[:, :-shift] |= mask[:, shift:]
        horiz = out.copy()
        for shift in range(1, radius + 1):
            out[shift:, :] |= horiz[:-shift, :]
            out[:-shift, :] |= horiz[shift:, :]
        return out

    @staticmethod
    def _connected_components(mask: np.ndarray) -> list[tuple[int, int, int, int]]:
        h, w = mask.shape
        visited = np.zeros((h, w), dtype=bool)
        boxes: list[tuple[int, int, int, int]] = []
        ys, xs = np.where(mask)
        for sy, sx in zip(ys.tolist(), xs.tolist()):
            if visited[sy, sx]:
                continue
            visited[sy, sx] = True
            q = deque([(sy, sx)])
            min_x = max_x = sx
            min_y = max_y = sy
            while q:
                cy, cx = q.popleft()
                if cx < min_x:
                    min_x = cx
                if cx > max_x:
                    max_x = cx
                if cy < min_y:
                    min_y = cy
                if cy > max_y:
                    max_y = cy
                for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not visited[ny, nx]:
                        visited[ny, nx] = True
                        q.append((ny, nx))
            boxes.append((min_x, min_y, max_x + 1, max_y + 1))
        return boxes

    @staticmethod
    def _sort_reading_order(boxes: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
        if not boxes:
            return []
        ordered = sorted(boxes, key=lambda b: (b[1], b[0]))
        rows: list[list[tuple[int, int, int, int]]] = []
        for box in ordered:
            placed = False
            cy = (box[1] + box[3]) * 0.5
            for row in rows:
                r_top = min(b[1] for b in row)
                r_bot = max(b[3] for b in row)
                if r_top <= cy <= r_bot:
                    row.append(box)
                    placed = True
                    break
            if not placed:
                rows.append([box])
        result: list[tuple[int, int, int, int]] = []
        for row in rows:
            result.extend(sorted(row, key=lambda b: b[0]))
        return result

    def remove_background(
        self,
        image_path: Path,
        output_path: Path,
        *,
        tolerance: int = 26,
        feather: int = 14,
    ) -> Path:
        """Border-seeded flood-fill background removal with local background interpolation and edge decontamination."""
        with PILImage.open(image_path) as img:
            rgba = np.asarray(img.convert("RGBA"), dtype=np.float32)
        rgb = rgba[:, :, :3]
        bg_field = self._estimate_bg_field(rgb)
        dist = np.sqrt(np.sum((rgb - bg_field) ** 2, axis=2))

        # 1. Border-seeded flood fill for connected background pixels (preserves interior whites/fills)
        soft_limit = float(tolerance + feather)
        candidate_bg = dist <= soft_limit
        visited = self._border_flood_fill(candidate_bg)

        alpha = rgba[:, :, 3].copy()
        # Hard background -> alpha 0
        hard_bg = visited & (dist <= float(tolerance))
        alpha[hard_bg] = 0.0

        # Soft transition band -> linear alpha + color decontamination against local bg
        if feather > 0:
            edge = visited & (dist > float(tolerance)) & (dist <= soft_limit)
            if np.any(edge):
                t = np.clip((dist[edge] - float(tolerance)) / float(feather), 0.0, 1.0)
                alpha[edge] = np.minimum(alpha[edge], t * 255.0)
                safe_t = np.maximum(t, 0.15)[:, None]
                decontaminated = (rgb[edge] - (1.0 - safe_t) * bg_field[edge]) / safe_t
                rgb[edge] = np.clip(decontaminated, 0.0, 255.0)

        out = np.dstack([np.clip(rgb, 0, 255), np.clip(alpha, 0, 255)]).astype(np.uint8)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        PILImage.fromarray(out).save(output_path, format="PNG")
        return output_path

    def crop_region(
        self,
        image_path: Path,
        box: BoundingBox,
        output_path: Path,
        *,
        pad: int = 2,
    ) -> tuple[int, int]:
        with PILImage.open(image_path) as img:
            w, h = img.size
            x0 = max(0, box.x - pad)
            y0 = max(0, box.y - pad)
            x1 = min(w, box.x + box.width + pad)
            y1 = min(h, box.y + box.height + pad)
            cropped = img.crop((x0, y0, x1, y1))
            output_path.parent.mkdir(parents=True, exist_ok=True)
            cropped.save(output_path, format="PNG")
            return cropped.size

    def export_bundle(
        self,
        items: list[dict[str, Any]],
        export_dir: Path,
    ) -> dict[str, Any]:
        export_dir.mkdir(parents=True, exist_ok=True)
        zip_path = export_dir / "assets-bundle.zip"
        manifest_path = export_dir / "manifest.json"
        entries: list[dict[str, Any]] = []
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for idx, item in enumerate(items):
                src = Path(item["path"])
                safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in item["name"]).strip("_") or f"asset_{idx + 1}"
                arcname = f"{idx + 1:02d}_{safe_name}.png"
                zf.write(src, arcname=arcname)
                entries.append(
                    {
                        "id": item["id"],
                        "name": item["name"],
                        "file": arcname,
                        "category": item["category"],
                        "transparent": item["transparent"],
                    }
                )
            manifest = {"count": len(entries), "items": entries}
            manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2)
            manifest_path.write_text(manifest_text, encoding="utf-8")
            zf.writestr("manifest.json", manifest_text)
        return {
            "format": "bundle",
            "zip_path": str(zip_path),
            "manifest_path": str(manifest_path),
            "count": len(entries),
            "items": entries,
        }

    def export_sprite(
        self,
        items: list[dict[str, Any]],
        export_dir: Path,
        *,
        cell_size: int = 256,
        columns: int = 4,
    ) -> dict[str, Any]:
        export_dir.mkdir(parents=True, exist_ok=True)
        padding = 8
        cols = min(columns, max(1, len(items)))
        rows = (len(items) + cols - 1) // cols
        stride = cell_size + padding
        sheet_w = cols * cell_size + (cols - 1) * padding
        sheet_h = rows * cell_size + (rows - 1) * padding
        sheet = PILImage.new("RGBA", (sheet_w, sheet_h), (0, 0, 0, 0))
        frames: list[dict[str, Any]] = []
        for idx, item in enumerate(items):
            with PILImage.open(item["path"]) as img:
                rgba = img.convert("RGBA")
                scale = min(cell_size / rgba.width, cell_size / rgba.height)
                size = (max(1, round(rgba.width * scale)), max(1, round(rgba.height * scale)))
                resized = rgba.resize(size, PILImage.Resampling.LANCZOS)
            col, row = idx % cols, idx // cols
            x = col * stride + (cell_size - size[0]) // 2
            y = row * stride + (cell_size - size[1]) // 2
            sheet.alpha_composite(resized, (x, y))
            frames.append(
                {
                    "id": item["id"],
                    "name": item["name"],
                    "x": x,
                    "y": y,
                    "width": size[0],
                    "height": size[1],
                    "cell_x": col * stride,
                    "cell_y": row * stride,
                    "cell": cell_size,
                }
            )
        sprite_path = export_dir / "sprite-atlas.png"
        manifest_path = export_dir / "sprite-atlas.json"
        sheet.save(sprite_path, format="PNG")
        manifest = {"size": [sheet_w, sheet_h], "cell_size": cell_size, "frames": frames}
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return {
            "format": "sprite",
            "sprite_path": str(sprite_path),
            "manifest_path": str(manifest_path),
            "size": [sheet_w, sheet_h],
            "frames": frames,
        }


# ADR-011 alias while keeping LocalVisionEngine as the canonical zero-dependency baseline class.
PillowVisionEngine = LocalVisionEngine


class EnhancedVisionEngine(LocalVisionEngine):
    """Optional OpenCV (CIE Lab + Sobel + morphology + contours) & cached-weight rembg engine.

    Each capability activates independently only when its local dependency (and local ONNX weight
    for ``rembg``) is ready; otherwise it transparently delegates to ``LocalVisionEngine``.
    Never triggers implicit network downloads during a request.
    """

    def __init__(
        self,
        *,
        use_opencv: bool = False,
        use_rembg: bool = False,
        rembg_model: str = DEFAULT_REMBG_MODEL,
        model_cache_dir: Path | None = None,
    ) -> None:
        self.use_opencv = use_opencv
        self.use_rembg = use_rembg
        self.rembg_model = rembg_model
        self.model_cache_dir = model_cache_dir
        self._rembg_session: Any = None

    def detect_regions(
        self,
        image_path: Path,
        *,
        tolerance: int = 24,
        min_area_ratio: float = 0.003,
        merge_gap: int = 8,
        labels: list[str] | None = None,
        layout: str = "free",
    ) -> list[BoundingBox]:
        if not self.use_opencv:
            return super().detect_regions(
                image_path,
                tolerance=tolerance,
                min_area_ratio=min_area_ratio,
                merge_gap=merge_gap,
                labels=labels,
                layout=layout,
            )
        try:
            cv2 = importlib.import_module("cv2")
        except ImportError:
            return super().detect_regions(
                image_path,
                tolerance=tolerance,
                min_area_ratio=min_area_ratio,
                merge_gap=merge_gap,
                labels=labels,
                layout=layout,
            )

        with PILImage.open(image_path) as img:
            rgb_u8 = np.asarray(img.convert("RGB"), dtype=np.uint8)
        orig_h, orig_w, _ = rgb_u8.shape

        lab = cv2.cvtColor(rgb_u8, cv2.COLOR_RGB2LAB).astype(np.float32)
        bg_lab = self._estimate_bg_field(lab)
        lab_diff = np.sqrt(np.sum((lab - bg_lab) ** 2, axis=2))

        luma = lab[:, :, 0]
        gx = cv2.Sobel(luma, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(luma, cv2.CV_32F, 0, 1, ksize=3)
        grad_mag = cv2.magnitude(gx, gy)

        noise = self._border_noise_floor(lab_diff)
        if layout == "artboard_row":
            lab_tol = max(float(min(tolerance, 18)) * 0.65, noise + 4.5)
            eff_min_area = max(min_area_ratio, 0.01)
            default_prefix = "画板"
        else:
            lab_tol = max(float(tolerance) * 0.65, noise + 5.0)
            eff_min_area = min_area_ratio
            default_prefix = "元素"

        # Combine perceptual Lab distance with Sobel gradient gate so diffuse drop shadows
        # between adjacent cards/icons do not bridge separate regions.
        fg_bool = (lab_diff > lab_tol) & ((lab_diff > lab_tol * 1.45) | (grad_mag >= 12.0))
        fg_u8 = (fg_bool.astype(np.uint8)) * 255

        k_size = max(3, int(merge_gap) | 1)
        if layout == "artboard_row":
            k_size = max(3, min(k_size, 7) | 1)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (k_size, k_size))
        closed = cv2.morphologyEx(fg_u8, cv2.MORPH_CLOSE, kernel)

        contours_res = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        contours = contours_res[0] if len(contours_res) == 2 else contours_res[1]

        min_area = orig_w * orig_h * eff_min_area
        raw_boxes: list[tuple[int, int, int, int]] = []
        for cnt in contours:
            x, y, w, h = cv2.boundingRect(cnt)
            if w * h < min_area:
                continue
            sub_diff = lab_diff[y : y + h, x : x + w]
            sub_grad = grad_mag[y : y + h, x : x + w]
            sub_mask = (sub_diff > lab_tol) & ((sub_diff > lab_tol * 1.45) | (sub_grad >= 12.0))
            ys, xs = np.where(sub_mask)
            if xs.size == 0 or ys.size == 0:
                continue
            tx0 = x + int(xs.min())
            ty0 = y + int(ys.min())
            tx1 = x + int(xs.max()) + 1
            ty1 = y + int(ys.max()) + 1
            if (tx1 - tx0) * (ty1 - ty0) >= min_area:
                raw_boxes.append((tx0, ty0, tx1, ty1))

        if not raw_boxes:
            return super().detect_regions(
                image_path,
                tolerance=tolerance,
                min_area_ratio=min_area_ratio,
                merge_gap=merge_gap,
                labels=labels,
                layout=layout,
            )

        raw_boxes = self._suppress_nested(raw_boxes)
        if labels and len(raw_boxes) > len(labels):
            raw_boxes = self._merge_detached_subparts(
                raw_boxes,
                target_count=len(labels),
                max_gap=max(orig_w, orig_h) * 0.08,
            )
        sorted_boxes = self._sort_reading_order(raw_boxes)
        return [
            BoundingBox(
                name=labels[idx] if labels and idx < len(labels) else f"{default_prefix} {idx + 1}",
                x=x0,
                y=y0,
                width=x1 - x0,
                height=y1 - y0,
            )
            for idx, (x0, y0, x1, y1) in enumerate(sorted_boxes)
        ]

    def _get_rembg_session(self) -> Any:
        if self._rembg_session is not None:
            return self._rembg_session
        rembg = importlib.import_module("rembg")
        prev_home = os.environ.get("U2NET_HOME")
        try:
            if self.model_cache_dir is not None:
                os.environ["U2NET_HOME"] = str(self.model_cache_dir)
            self._rembg_session = rembg.new_session(self.rembg_model)
        finally:
            if self.model_cache_dir is not None:
                if prev_home is None:
                    os.environ.pop("U2NET_HOME", None)
                else:
                    os.environ["U2NET_HOME"] = prev_home
        return self._rembg_session

    def remove_background(
        self,
        image_path: Path,
        output_path: Path,
        *,
        tolerance: int = 26,
        feather: int = 14,
    ) -> Path:
        if not self.use_rembg or self.model_cache_dir is None:
            return super().remove_background(
                image_path,
                output_path,
                tolerance=tolerance,
                feather=feather,
            )
        expected_weight = self.model_cache_dir / f"{self.rembg_model}.onnx"
        if not expected_weight.is_file():
            return super().remove_background(
                image_path,
                output_path,
                tolerance=tolerance,
                feather=feather,
            )
        try:
            rembg = importlib.import_module("rembg")
            session = self._get_rembg_session()
            with PILImage.open(image_path) as img:
                result = rembg.remove(
                    img.convert("RGBA"),
                    session=session,
                    alpha_matting=True,
                    post_process_mask=True,
                )
            output_path.parent.mkdir(parents=True, exist_ok=True)
            result.convert("RGBA").save(output_path, format="PNG")
            return output_path
        except ImportError:
            return super().remove_background(
                image_path,
                output_path,
                tolerance=tolerance,
                feather=feather,
            )


class VisionEngineFactory:
    """Probes optional vision backends and constructs the appropriate VisionEnginePort implementation.

    Environment variables:
    - ``FLOWDRAFT_VISION``: ``auto`` (default) | ``pillow`` | ``enhanced``
    - ``FLOWDRAFT_VISION_OFFLINE``: ``1`` / ``true`` / ``yes`` (explicit offline indicator)
    - ``FLOWDRAFT_REMBG_MODEL``: preferred ONNX model stem (default ``isnet-general-use``)
    """

    @staticmethod
    def _has_module(name: str) -> bool:
        if name in sys.modules:
            return sys.modules[name] is not None
        try:
            return importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            return False

    @staticmethod
    def _is_offline() -> bool:
        from .config import resolve_effective_config

        effective, _, _ = resolve_effective_config()
        return effective.vision.offline

    @staticmethod
    def _candidate_model_dirs() -> list[Path]:
        dirs: list[Path] = []
        u2net_home = os.environ.get("U2NET_HOME", "").strip()
        if u2net_home:
            dirs.append(Path(u2net_home).expanduser().resolve())
        workspace_models = (WorkspacePaths.resolve().home / "models" / "u2net").resolve()
        if workspace_models not in dirs:
            dirs.append(workspace_models)
        default_u2net = (Path.home() / ".u2net").expanduser().resolve()
        if default_u2net not in dirs:
            dirs.append(default_u2net)
        return dirs

    @classmethod
    def _find_cached_model(cls, preferred_model: str) -> tuple[bool, str, Path]:
        """Locate a pre-cached local ``.onnx`` weight without ever triggering a network download."""
        candidates = cls._candidate_model_dirs()
        default_dir = candidates[0] if candidates else (WorkspacePaths.resolve().home / "models" / "u2net")

        for directory in candidates:
            exact = directory / f"{preferred_model}.onnx"
            if exact.is_file():
                return True, preferred_model, directory

        for directory in candidates:
            if not directory.is_dir():
                continue
            onnx_files = sorted(p for p in directory.glob("*.onnx") if p.is_file())
            if onnx_files:
                return True, onnx_files[0].stem, directory

        return False, preferred_model, default_dir

    @classmethod
    def probe(cls, mode: str | None = None) -> VisionBackendStatus:
        from .config import resolve_effective_config

        effective, _, _ = resolve_effective_config()
        raw_mode = mode if mode is not None else (os.environ.get("FLOWDRAFT_VISION") or effective.vision.mode)
        resolved_mode = raw_mode.strip().lower() or "auto"
        if resolved_mode not in VALID_VISION_MODES:
            raise ValueError(
                f"无效的 FLOWDRAFT_VISION 模式: {resolved_mode!r}（可选: {', '.join(VALID_VISION_MODES)}）"
            )

        offline = effective.vision.offline
        preferred_model = effective.vision.rembg_model.strip() or DEFAULT_REMBG_MODEL
        opencv_available = cls._has_module("cv2")
        rembg_available = cls._has_module("rembg")
        local_model_cached, resolved_model, cache_dir = cls._find_cached_model(preferred_model)

        if resolved_mode == "pillow":
            return VisionBackendStatus(
                mode="pillow",
                active_backend="pillow",
                detect_backend="pillow",
                matting_backend="pillow",
                opencv_available=opencv_available,
                rembg_available=rembg_available,
                local_model_cached=local_model_cached,
                offline=offline,
                model_name=resolved_model,
                model_cache_dir=str(cache_dir),
                degraded=False,
                reason=None,
            )

        # Strict offline safety: rembg activates only when both package AND local .onnx weight exist.
        can_use_opencv = opencv_available
        can_use_rembg = rembg_available and local_model_cached

        reasons: list[str] = []
        if not opencv_available:
            reasons.append("opencv-python-headless 未安装")
        if not rembg_available:
            reasons.append("rembg 未安装")
        elif not local_model_cached:
            reasons.append(f"本地 ONNX 权重 {preferred_model}.onnx 未缓存于 {cache_dir}（严禁请求期隐式联网下载）")

        if resolved_mode == "enhanced":
            ready = can_use_opencv and can_use_rembg
            return VisionBackendStatus(
                mode="enhanced",
                active_backend="enhanced(opencv+rembg)" if ready else "unavailable",
                detect_backend="opencv" if can_use_opencv else "missing",
                matting_backend="rembg" if can_use_rembg else "missing",
                opencv_available=opencv_available,
                rembg_available=rembg_available,
                local_model_cached=local_model_cached,
                offline=offline,
                model_name=resolved_model,
                model_cache_dir=str(cache_dir),
                degraded=not ready,
                reason="; ".join(reasons) if reasons else None,
            )

        # mode == "auto": granular per-capability activation with transparent Pillow fallback
        if can_use_opencv and can_use_rembg:
            active_backend = "enhanced(opencv+rembg)"
        elif can_use_opencv:
            active_backend = "enhanced(opencv)"
        elif can_use_rembg:
            active_backend = "enhanced(rembg)"
        else:
            active_backend = "pillow"

        return VisionBackendStatus(
            mode="auto",
            active_backend=active_backend,
            detect_backend="opencv" if can_use_opencv else "pillow",
            matting_backend="rembg" if can_use_rembg else "pillow",
            opencv_available=opencv_available,
            rembg_available=rembg_available,
            local_model_cached=local_model_cached,
            offline=offline,
            model_name=resolved_model,
            model_cache_dir=str(cache_dir),
            degraded=bool(reasons),
            reason="; ".join(reasons) if reasons else None,
        )

    @classmethod
    def create(cls, mode: str | None = None) -> LocalVisionEngine:
        status = cls.probe(mode)
        if status.mode == "pillow":
            return LocalVisionEngine()

        if status.mode == "enhanced":
            if status.degraded:
                missing_detail = status.reason or "增强视觉依赖未就绪"
                raise RuntimeError(
                    f"FLOWDRAFT_VISION=enhanced 启动失败：{missing_detail}。"
                    f"请先安装可选依赖：`uv pip install -e '.[vision]'`（或 `pip install 'flowdraft[vision]'`），"
                    f"并预置本地 ONNX 权重 `{status.model_name}.onnx` 到 `{status.model_cache_dir}` 或 `~/.u2net`；"
                    "或改用 `FLOWDRAFT_VISION=auto` / `FLOWDRAFT_VISION=pillow`。"
                )
            return EnhancedVisionEngine(
                use_opencv=True,
                use_rembg=True,
                rembg_model=status.model_name,
                model_cache_dir=Path(status.model_cache_dir),
            )

        use_opencv = status.detect_backend == "opencv"
        use_rembg = status.matting_backend == "rembg"
        if use_opencv or use_rembg:
            return EnhancedVisionEngine(
                use_opencv=use_opencv,
                use_rembg=use_rembg,
                rembg_model=status.model_name,
                model_cache_dir=Path(status.model_cache_dir) if use_rembg else None,
            )
        return LocalVisionEngine()
