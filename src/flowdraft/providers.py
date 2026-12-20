"""ImageProvider adapters: high-fidelity Mock renderer + Kaiyun Async API (URL & multipart local upload)."""

from __future__ import annotations

import base64
import hashlib
import io
import os
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from PIL import Image, ImageDraw, ImageFont

from .config import get_toml_provider_api_key, resolve_effective_config
from .domain import ProviderArtifact, ProviderSubmission, TaskStatus
from .ports import ImageProvider, ProviderError


class MockImageProvider(ImageProvider):
    """Deterministic procedural renderer that produces realistic multi-artboard sheets & isolated asset grids."""

    name = "mock"

    def submit(self, task: dict[str, Any], idempotency_key: str) -> ProviderSubmission:
        content = self._render(task)
        return ProviderSubmission(TaskStatus.COMPLETED, artifacts=(ProviderArtifact(content=content),))

    def poll(self, provider_task_id: str) -> ProviderSubmission:
        raise ProviderError("Mock tasks complete synchronously")

    @staticmethod
    def _font(size: int) -> ImageFont.ImageFont:
        for path in (
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ):
            if Path(path).is_file():
                try:
                    return ImageFont.truetype(path, size)
                except OSError:
                    continue
        return ImageFont.load_default()

    @staticmethod
    def _dims(ratio: str) -> tuple[int, int]:
        l, r = (int(v) for v in ratio.split(":"))
        scale = 1080 / max(l, r)
        return max(360, round(l * scale)), max(360, round(r * scale))

    @classmethod
    def _render(cls, task: dict[str, Any]) -> bytes:
        kind = task.get("kind", "screen")
        prompt = task.get("prompt", "")
        canvas_bg = task.get("canvas_bg") or "#F4F6F9"
        w, h = cls._dims(task.get("aspect_ratio", "9:16"))
        digest = hashlib.sha256(prompt.encode()).digest()
        palettes = [
            ((250, 248, 244), (24, 24, 27), (217, 119, 6)),
            ((246, 248, 252), (15, 23, 42), (37, 99, 235)),
            ((245, 249, 246), (20, 42, 34), (16, 185, 129)),
            ((248, 246, 252), (30, 20, 48), (124, 58, 237)),
            ((24, 24, 28), (244, 244, 248), (244, 63, 94)),
            ((252, 247, 245), (41, 28, 24), (234, 88, 12)),
        ]
        surface, ink, accent = palettes[digest[0] % len(palettes)]

        if kind == "flow_sheet":
            img = cls._render_flow_sheet(w, h, canvas_bg, surface, ink, accent, task)
        elif kind == "explore_sheet":
            img = cls._render_explore_sheet(w, h, canvas_bg, palettes, task)
        elif kind == "asset_sheet":
            img = cls._render_asset_sheet(w, h, canvas_bg, accent, ink, task)
        elif kind == "system_board":
            img = cls._render_system_board(w, h, canvas_bg, surface, ink, accent, task)
        else:
            img = cls._render_screen(w, h, surface, ink, accent, task)

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    @classmethod
    def _render_explore_sheet(cls, w: int, h: int, bg: str, palettes, task: dict[str, Any]) -> Image.Image:
        img = Image.new("RGB", (w, h), bg)
        draw = ImageDraw.Draw(img)
        labels = task.get("expected_labels") or ["方向 1", "方向 2", "方向 3"]
        n = len(labels)
        pad, gap = 36, 36
        bw = max(90, (w - 2 * pad - gap * (n - 1)) // n)
        bh = h - 2 * pad
        title_f = cls._font(16)
        for i, name in enumerate(labels):
            surface, ink, accent = palettes[i % len(palettes)]
            bx, by = pad + i * (bw + gap), pad
            draw.rectangle((bx, by, bx + bw, by + bh), fill=surface, outline=ink, width=2)
            draw.rectangle((bx + 14, by + 18, bx + bw - 14, by + 84), fill=accent)
            draw.text((bx + 22, by + 36), str(name)[:14], font=title_f, fill="#FFFFFF")
            for j in range(3):
                cy = by + 104 + j * 86
                if cy + 68 > by + bh - 16:
                    break
                draw.rounded_rectangle((bx + 14, cy, bx + bw - 14, cy + 68), radius=10, fill="#FFFFFF" if surface[0] > 100 else (40, 42, 52), outline=accent, width=1)
        return img

    @classmethod
    def _render_flow_sheet(cls, w: int, h: int, bg: str, surface, ink, accent, task: dict[str, Any]) -> Image.Image:
        img = Image.new("RGB", (w, h), bg)
        draw = ImageDraw.Draw(img)
        screens = task.get("metadata", {}).get("screens") or [{"name": "Screen 1", "extent": "viewport"}]
        n = len(screens)
        pad = 36
        gap = 36
        board_w = max(80, (w - 2 * pad - gap * (n - 1)) // n)
        title_f = cls._font(16)
        small_f = cls._font(12)
        for i, sc in enumerate(screens):
            bx = pad + i * (board_w + gap)
            by = pad
            is_scroll = sc.get("extent") == "scroll"
            bh = h - 2 * pad if is_scroll else min(h - 2 * pad, int(board_w * 1.85))
            draw.rectangle((bx, by, bx + board_w, by + bh), fill=surface, outline=ink, width=2)
            draw.rectangle((bx + 12, by + 16, bx + board_w - 12, by + 48), fill=accent)
            draw.text((bx + 20, by + 24), str(sc.get("name", f"Page {i + 1}"))[:12], font=title_f, fill="#FFFFFF")
            cy = by + 64
            card_idx = 0
            while cy + 56 < by + bh - 16:
                draw.rounded_rectangle(
                    (bx + 14, cy, bx + board_w - 14, cy + 48),
                    radius=8,
                    fill="#FFFFFF" if surface[0] > 100 else (40, 40, 48),
                    outline=accent if card_idx == 0 else (210, 214, 222),
                    width=2 if card_idx == 0 else 1,
                )
                draw.text((bx + 24, cy + 16), f"Module {card_idx + 1}", font=small_f, fill=ink)
                cy += 60
                card_idx += 1
        return img

    @classmethod
    def _render_asset_sheet(cls, w: int, h: int, bg: str, accent, ink, task: dict[str, Any]) -> Image.Image:
        img = Image.new("RGB", (w, h), bg)
        draw = ImageDraw.Draw(img)
        items = task.get("expected_labels") or ["Item 1", "Item 2", "Item 3", "Item 4"]
        n = len(items)
        cols = 2 if n <= 4 else (3 if n <= 9 else 4)
        rows = (n + cols - 1) // cols
        cell_w = w // cols
        cell_h = h // rows
        for idx, _ in enumerate(items):
            c, r = idx % cols, idx // cols
            cx = c * cell_w + cell_w // 2
            cy = r * cell_h + cell_h // 2
            rad = int(min(cell_w, cell_h) * 0.28)
            variant = idx % 4
            hue = ((accent[0] + idx * 37) % 200 + 30, (accent[1] + idx * 53) % 180 + 40, (accent[2] + idx * 29) % 200 + 30)
            if variant == 0:
                draw.rounded_rectangle((cx - rad, cy - rad, cx + rad, cy + rad), radius=rad // 3, fill=hue)
                draw.ellipse((cx - rad // 2, cy - rad // 2, cx + rad // 2, cy + rad // 2), fill="#FFFFFF")
            elif variant == 1:
                draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=hue)
                draw.rectangle((cx - rad // 3, cy - rad // 3, cx + rad // 3, cy + rad // 3), fill="#FFFFFF")
            elif variant == 2:
                pts = [(cx, cy - rad), (cx + rad, cy + rad // 2), (cx - rad, cy + rad // 2)]
                draw.polygon(pts, fill=hue)
                draw.ellipse((cx - rad // 4, cy - rad // 6, cx + rad // 4, cy + rad // 3), fill="#FFFFFF")
            else:
                pts = [(cx, cy - rad), (cx + rad, cy), (cx, cy + rad), (cx - rad, cy)]
                draw.polygon(pts, fill=hue)
                draw.line((cx - rad // 2, cy, cx + rad // 2, cy), fill="#FFFFFF", width=6)
        return img

    @classmethod
    def _render_system_board(cls, w: int, h: int, bg: str, surface, ink, accent, task: dict[str, Any]) -> Image.Image:
        img = Image.new("RGB", (w, h), bg)
        draw = ImageDraw.Draw(img)
        title_f = cls._font(24)
        body_f = cls._font(14)
        draw.text((36, 28), "DESIGN SYSTEM", font=title_f, fill=ink)
        swatches = [accent, ink, (100, 116, 139), (226, 232, 240), surface]
        for i, color in enumerate(swatches):
            sx = 36 + i * 110
            draw.rounded_rectangle((sx, 80, sx + 88, 152), radius=12, fill=color, outline=(200, 204, 212))
        draw.rounded_rectangle((36, 188, 220, 236), radius=12, fill=accent)
        draw.text((74, 204), "Primary CTA", font=body_f, fill="#FFFFFF")
        draw.rounded_rectangle((244, 188, 428, 236), radius=12, fill="#FFFFFF", outline=ink, width=2)
        draw.text((284, 204), "Secondary", font=body_f, fill=ink)
        draw.rounded_rectangle((36, 268, w - 36, h - 48), radius=16, fill="#FFFFFF", outline=(218, 222, 230), width=2)
        draw.text((64, 296), "Component & Typography Scale", font=title_f, fill=ink)
        return img

    @classmethod
    def _render_screen(cls, w: int, h: int, surface, ink, accent, task: dict[str, Any]) -> Image.Image:
        img = Image.new("RGB", (w, h), surface)
        draw = ImageDraw.Draw(img)
        title_f = cls._font(max(18, w // 22))
        body_f = cls._font(max(13, w // 34))
        pad = max(20, w // 18)
        draw.rounded_rectangle((pad, pad, w - pad, pad + h // 5), radius=20, fill=accent)
        draw.text((pad + 20, pad + 24), task.get("label", "Screen")[:28], font=title_f, fill="#FFFFFF")
        y = pad + h // 5 + 24
        card_fill = (255, 255, 255) if surface[0] > 100 else (38, 38, 46)
        for i in range(4):
            ch = max(72, h // 9)
            if y + ch > h - pad:
                break
            draw.rounded_rectangle((pad, y, w - pad, y + ch), radius=16, fill=card_fill, outline=(214, 218, 226))
            draw.ellipse((pad + 18, y + 18, pad + 54, y + 54), fill=accent)
            draw.text((pad + 70, y + 24), f"Section {i + 1}", font=body_f, fill=ink)
            y += ch + 16
        return img


class KaiyunImageProvider(ImageProvider):
    """OpenAI-compatible async image endpoint supporting both public URLs and multipart local file uploads."""

    name = "api"

    def __init__(self):
        effective, _, _ = resolve_effective_config()
        token = os.environ.get("FLOWDRAFT_IMAGE_API_KEY") or (os.environ.get("OPENAI_API_KEY") if os.environ.get("OPENAI_BASE_URL") else None)
        candidates = []
        if effective.provider.api_key_file:
            candidates.append(Path(effective.provider.api_key_file).expanduser())
        if not token:
            for path in candidates:
                if path.is_file():
                    token = path.read_text(encoding="utf-8").strip()
                    if token:
                        break
        if not token:
            token = get_toml_provider_api_key()
        if not token:
            raise ProviderError(
                "API 模式未找到凭据，请设置 FLOWDRAFT_IMAGE_API_KEY、FLOWDRAFT_API_KEY_FILE 或在 ~/.flowdraft/config.toml 配置 provider.api_key"
            )
        self.token = token
        self.base_url = effective.provider.base_url.rstrip("/")
        self.model = effective.provider.model

    def submit(self, task: dict[str, Any], idempotency_key: str) -> ProviderSubmission:
        ref_urls = [u for u in task.get("reference_urls", []) if u]
        ref_paths = [Path(p) for p in task.get("reference_paths", []) if p and Path(p).is_file()]
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Idempotency-Key": idempotency_key,
        }
        try:
            if ref_paths and not ref_urls:
                data = {
                    "model": self.model,
                    "prompt": task["prompt"],
                    "n": "1",
                    "image_size": task["image_size"],
                    "aspect_ratio": task["aspect_ratio"],
                }
                files = []
                opened = []
                try:
                    for p in ref_paths[:4]:
                        fh = p.open("rb")
                        opened.append(fh)
                        files.append(("image", (p.name, fh, "image/png")))
                    response = httpx.post(
                        f"{self.base_url}/images/async/generations",
                        headers=headers,
                        data=data,
                        files=files,
                        timeout=httpx.Timeout(600, connect=15),
                    )
                finally:
                    for fh in opened:
                        fh.close()
            else:
                payload: dict[str, Any] = {
                    "model": self.model,
                    "prompt": task["prompt"],
                    "n": 1,
                    "image_size": task["image_size"],
                    "aspect_ratio": task["aspect_ratio"],
                }
                if ref_urls:
                    payload["image"] = ref_urls[:4]
                response = httpx.post(
                    f"{self.base_url}/images/async/generations",
                    headers=headers,
                    json=payload,
                    timeout=httpx.Timeout(600, connect=15),
                )
            response.raise_for_status()
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise ProviderError(f"提交超时或网络中断，结果未知: {exc}", outcome_unknown=True) from exc
        except httpx.HTTPStatusError as exc:
            unknown = exc.response.status_code >= 500
            raise ProviderError(
                f"Provider HTTP {exc.response.status_code}: {exc.response.text[:400]}",
                outcome_unknown=unknown,
            ) from exc
        try:
            return self._parse(response.json())
        except (ValueError, TypeError) as exc:
            raise ProviderError(f"Provider 返回不可解析的响应: {exc}", outcome_unknown=True) from exc

    def poll(self, provider_task_id: str) -> ProviderSubmission:
        try:
            response = httpx.get(
                f"{self.base_url}/images/async/{quote(provider_task_id, safe='')}",
                headers={"Authorization": f"Bearer {self.token}"},
                timeout=30,
            )
            response.raise_for_status()
            return self._parse(response.json())
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise ProviderError(f"查询任务 {provider_task_id} 失败: {exc}", outcome_unknown=True) from exc

    def _parse(self, body: dict[str, Any]) -> ProviderSubmission:
        if not isinstance(body, dict):
            raise ProviderError("Expected JSON object", outcome_unknown=True)
        nested = body.get("data") if isinstance(body.get("data"), dict) else {}
        status = str(body.get("status") or nested.get("status") or nested.get("state") or "").upper()
        if str(body.get("code", "")).lower() in {"failed", "failure", "error"}:
            status = "FAILED"
        task_id = (
            body.get("task_id")
            or body.get("record_id")
            or nested.get("task_id")
            or nested.get("record_id")
        )
        data = body.get("data") if isinstance(body.get("data"), list) else []
        if not data and nested.get("result_url"):
            data = [{"url": nested["result_url"]}]
        if status in {"FAILURE", "FAILED", "ERROR", "CANCELLED", "CANCELED"}:
            return ProviderSubmission(
                TaskStatus.FAILED,
                str(task_id) if task_id else None,
                error=str(body.get("error") or nested.get("error") or body),
            )
        artifacts = tuple(
            self._artifact(item)
            for item in data
            if isinstance(item, dict) and (item.get("url") or item.get("b64_json"))
        )
        if artifacts and status in {"", "SUCCESS", "COMPLETED", "SUCCEEDED"}:
            return ProviderSubmission(TaskStatus.COMPLETED, str(task_id) if task_id else None, artifacts)
        if task_id:
            return ProviderSubmission(TaskStatus.PENDING, str(task_id))
        return ProviderSubmission(TaskStatus.UNKNOWN, error="No image or task_id returned", outcome_unknown=True)

    @staticmethod
    def _artifact(item: dict[str, Any]) -> ProviderArtifact:
        if item.get("b64_json"):
            content = base64.b64decode(item["b64_json"], validate=True)
            return ProviderArtifact(content=content, media_type="image/png")
        url = item["url"]
        try:
            response = httpx.get(url, timeout=120, follow_redirects=True)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderError(f"下载产物失败: {exc}", outcome_unknown=True) from exc
        return ProviderArtifact(
            content=response.content,
            url=url,
            media_type=response.headers.get("content-type", "image/png").split(";")[0],
        )


class ImageProviderFactory:
    def create(self, name: str | None = None) -> ImageProvider:
        effective, _, _ = resolve_effective_config()
        selected = name or os.environ.get("FLOWDRAFT_PROVIDER") or effective.provider.name
        if selected == "mock":
            return MockImageProvider()
        if selected == "api":
            return KaiyunImageProvider()
        raise ProviderError("FLOWDRAFT_PROVIDER 必须为 mock 或 api")
