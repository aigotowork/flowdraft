"""Tests for VisionEngineFactory, offline-safe degradation, gradient/shadow slicing, and Doctor vision diagnostics."""

from __future__ import annotations

import os
import sys
import types
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from flowdraft.doctor import WorkspaceDoctor
from flowdraft.operations import Workbench
from flowdraft.providers import ImageProviderFactory
from flowdraft.repository import SqliteWorkspaceRepository
from flowdraft.vision import (
    EnhancedVisionEngine,
    LocalVisionEngine,
    VisionBackendStatus,
    VisionEngineFactory,
)


def _isolate_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    monkeypatch.setenv("FLOWDRAFT_HOME", str(home))
    monkeypatch.setenv("FLOWDRAFT_DB", str(tmp_path / "studio.sqlite3"))
    monkeypatch.setenv("FLOWDRAFT_OUTPUT", str(tmp_path / "files"))
    monkeypatch.delenv("U2NET_HOME", raising=False)
    monkeypatch.delenv("FLOWDRAFT_VISION", raising=False)
    monkeypatch.delenv("FLOWDRAFT_VISION_OFFLINE", raising=False)
    monkeypatch.delenv("FLOWDRAFT_REMBG_MODEL", raising=False)
    # Isolate Path.home() so developer's real ~/.u2net cannot leak into tests.
    monkeypatch.setenv("HOME", str(tmp_path / "fake_user_home"))
    return home


def _make_gradient_shadow_sheet(path: Path) -> list[tuple[int, int, int, int]]:
    """Create a synthetic 960x600 sheet with a diagonal gradient background and 3 soft-shadowed UI cards."""
    w, h = 960, 600
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = xx / float(w - 1)
    v = yy / float(h - 1)
    # Diagonal ambient gradient: RGB delta ~42 across the canvas
    r = 236.0 - 26.0 * u - 14.0 * v
    g = 240.0 - 20.0 * u - 16.0 * v
    b = 246.0 - 12.0 * u - 18.0 * v
    bg = np.stack([r, g, b], axis=2).astype(np.uint8)
    canvas = Image.fromarray(bg).convert("RGBA")

    cards = [
        (60, 70, 290, 440, "#1E293B"),
        (355, 55, 605, 535, "#2563EB"),
        (670, 95, 900, 420, "#0F766E"),
    ]
    # Soft drop shadow layer blurred with Gaussian radius=12
    shadow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow_layer)
    for x0, y0, x1, y1, _ in cards:
        sdraw.rectangle((x0 + 6, y0 + 10, x1 + 6, y1 + 10), fill=(15, 23, 42, 60))
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=12))
    canvas = Image.alpha_composite(canvas, shadow_layer)

    cdraw = ImageDraw.Draw(canvas)
    for x0, y0, x1, y1, color in cards:
        cdraw.rectangle((x0, y0, x1, y1), fill=color)
        # Interior white card block to verify interior fills stay intact
        cdraw.rectangle((x0 + 24, y0 + 40, x1 - 24, y0 + 140), fill="#F8FAFC")

    canvas.convert("RGB").save(path)
    return [(x0, y0, x1 - x0, y1 - y0) for x0, y0, x1, y1, _ in cards]


def _box_iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ax0, ay0, aw, ah = a
    bx0, by0, bw, bh = b
    ix0 = max(ax0, bx0)
    iy0 = max(ay0, by0)
    ix1 = min(ax0 + aw, bx0 + bw)
    iy1 = min(ay0 + ah, by0 + bh)
    inter = max(0, ix1 - ix0) * max(0, iy1 - iy0)
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def test_vision_factory_auto_degrades_safely_without_optional_deps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _isolate_env(tmp_path, monkeypatch)
    monkeypatch.setitem(sys.modules, "cv2", None)
    monkeypatch.setitem(sys.modules, "rembg", None)

    status = VisionEngineFactory.probe()
    assert isinstance(status, VisionBackendStatus)
    assert status.mode == "auto"
    assert status.active_backend == "pillow"
    assert status.detect_backend == "pillow"
    assert status.matting_backend == "pillow"
    assert status.opencv_available is False
    assert status.rembg_available is False
    assert status.local_model_cached is False
    assert status.degraded is True

    engine = VisionEngineFactory.create()
    assert type(engine) is LocalVisionEngine


def test_vision_factory_pillow_mode_forces_baseline_even_when_deps_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    home = _isolate_env(tmp_path, monkeypatch)
    model_dir = home / "models" / "u2net"
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / "isnet-general-use.onnx").write_bytes(b"fake-onnx")
    monkeypatch.setitem(sys.modules, "cv2", types.ModuleType("cv2"))
    monkeypatch.setitem(sys.modules, "rembg", types.ModuleType("rembg"))
    monkeypatch.setenv("FLOWDRAFT_VISION", "pillow")

    status = VisionEngineFactory.probe()
    assert status.mode == "pillow"
    assert status.active_backend == "pillow"
    assert status.opencv_available is True
    assert status.rembg_available is True
    assert status.local_model_cached is True
    assert status.degraded is False

    engine = VisionEngineFactory.create()
    assert type(engine) is LocalVisionEngine


def test_vision_factory_enhanced_mode_raises_clear_error_when_deps_or_weights_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _isolate_env(tmp_path, monkeypatch)
    monkeypatch.setitem(sys.modules, "cv2", None)
    monkeypatch.setitem(sys.modules, "rembg", None)
    monkeypatch.setenv("FLOWDRAFT_VISION", "enhanced")

    with pytest.raises(RuntimeError) as exc_info:
        VisionEngineFactory.create()
    msg = str(exc_info.value)
    assert "flowdraft[vision]" in msg
    assert "FLOWDRAFT_VISION=enhanced" in msg

    # Even if packages are installed, missing local .onnx weight MUST fail fast (no implicit download).
    monkeypatch.setitem(sys.modules, "cv2", types.ModuleType("cv2"))
    monkeypatch.setitem(sys.modules, "rembg", types.ModuleType("rembg"))
    with pytest.raises(RuntimeError) as exc_info_weight:
        VisionEngineFactory.create()
    assert ".onnx" in str(exc_info_weight.value)


def test_vision_factory_never_downloads_rembg_weights_and_reuses_cached_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    home = _isolate_env(tmp_path, monkeypatch)
    monkeypatch.setitem(sys.modules, "cv2", None)

    calls: list[tuple[str, str | None]] = []
    fake_rembg = types.ModuleType("rembg")

    def fake_new_session(model_name: str):
        calls.append(("new_session", os.environ.get("U2NET_HOME")))
        return {"model": model_name}

    def fake_remove(img: Image.Image, *, session=None, alpha_matting=False, post_process_mask=False):
        calls.append(("remove", session["model"] if session else None))
        out = img.convert("RGBA")
        arr = np.asarray(out).copy()
        arr[0, 0, 3] = 0
        return Image.fromarray(arr)

    fake_rembg.new_session = fake_new_session  # type: ignore[attr-defined]
    fake_rembg.remove = fake_remove  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "rembg", fake_rembg)

    # 1. Without cached .onnx, auto mode degrades matting to Pillow and never invokes rembg.
    status_no_cache = VisionEngineFactory.probe("auto")
    assert status_no_cache.rembg_available is True
    assert status_no_cache.local_model_cached is False
    assert status_no_cache.matting_backend == "pillow"
    assert type(VisionEngineFactory.create("auto")) is LocalVisionEngine
    assert calls == []

    # 2. With cached .onnx + FLOWDRAFT_VISION_OFFLINE=1, auto activates rembg offline and caches session.
    monkeypatch.setenv("FLOWDRAFT_VISION_OFFLINE", "1")
    model_dir = home / "models" / "u2net"
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / "isnet-general-use.onnx").write_bytes(b"cached-onnx")

    status_cached = VisionEngineFactory.probe("auto")
    assert status_cached.offline is True
    assert status_cached.local_model_cached is True
    assert status_cached.active_backend == "enhanced(rembg)"
    assert status_cached.matting_backend == "rembg"
    assert status_cached.detect_backend == "pillow"

    engine = VisionEngineFactory.create("auto")
    assert isinstance(engine, EnhancedVisionEngine)
    assert engine.use_opencv is False
    assert engine.use_rembg is True

    src = tmp_path / "sample.png"
    Image.new("RGB", (64, 64), "#3B82F6").save(src)
    out1 = tmp_path / "out1.png"
    out2 = tmp_path / "out2.png"
    engine.remove_background(src, out1)
    engine.remove_background(src, out2)

    # Session created exactly once with U2NET_HOME pointing to local cache dir, reused on second call.
    session_calls = [c for c in calls if c[0] == "new_session"]
    remove_calls = [c for c in calls if c[0] == "remove"]
    assert len(session_calls) == 1
    assert session_calls[0][1] == str(model_dir.resolve())
    assert len(remove_calls) == 2
    assert os.environ.get("U2NET_HOME") is None


def test_vision_factory_invalid_mode_raises_value_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _isolate_env(tmp_path, monkeypatch)
    monkeypatch.setenv("FLOWDRAFT_VISION", "quantum")
    with pytest.raises(ValueError, match="FLOWDRAFT_VISION"):
        VisionEngineFactory.probe()


def test_local_vision_detect_regions_on_gradient_and_soft_shadow_sheet(tmp_path: Path):
    sheet_path = tmp_path / "gradient_shadow_sheet.png"
    truth = _make_gradient_shadow_sheet(sheet_path)
    labels = ["首页", "长列表", "详情"]
    engine = LocalVisionEngine()

    for layout in ("free", "artboard_row"):
        boxes = engine.detect_regions(sheet_path, labels=labels, layout=layout)
        assert len(boxes) == 3, f"layout={layout} detected {len(boxes)} boxes"
        assert [b.name for b in boxes] == labels
        for box, gt in zip(boxes, truth):
            iou = _box_iou((box.x, box.y, box.width, box.height), gt)
            assert iou >= 0.85, f"layout={layout} box={box} gt={gt} iou={iou:.3f}"


def test_local_vision_remove_background_on_mild_gradient(tmp_path: Path):
    w, h = 160, 160
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = 242.0 - 20.0 * (xx / (w - 1))
    g = 244.0 - 16.0 * (yy / (h - 1))
    b = 248.0 - 10.0 * (xx / (w - 1))
    img = Image.fromarray(np.stack([r, g, b], axis=2).astype(np.uint8))
    draw = ImageDraw.Draw(img)
    draw.ellipse((35, 35, 125, 125), fill="#2563EB")
    draw.ellipse((65, 65, 95, 95), fill="#FFFFFF")

    src = tmp_path / "grad_icon.png"
    out = tmp_path / "grad_icon_alpha.png"
    img.save(src)

    LocalVisionEngine().remove_background(src, out)
    rgba = np.asarray(Image.open(out).convert("RGBA"))
    assert rgba[2, 2, 3] == 0
    assert rgba[h - 3, w - 3, 3] == 0
    assert rgba[80, 80, 3] == 255
    assert rgba[50, 80, 3] == 255


def test_doctor_reports_readonly_vision_diagnostics_without_affecting_health(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _isolate_env(tmp_path, monkeypatch)
    monkeypatch.setenv("FLOWDRAFT_PROVIDER", "mock")
    monkeypatch.setenv("FLOWDRAFT_INTELLIGENCE", "mock")
    monkeypatch.setitem(sys.modules, "cv2", None)
    monkeypatch.setitem(sys.modules, "rembg", None)

    repo = SqliteWorkspaceRepository()
    try:
        wb = Workbench(repo, ImageProviderFactory())
        report = WorkspaceDoctor(wb.studio).check().to_dict()
        assert report["healthy"] is True
        vision = report["vision"]
        assert vision["mode"] == "auto"
        assert vision["active_backend"] == "pillow"
        assert vision["opencv_available"] is False
        assert vision["rembg_available"] is False
        assert vision["local_model_cached"] is False
    finally:
        repo.close()
