"""T4.2 Frontend end-to-end & visual regression (Playwright + local Chromium).

Run with `.venv/bin/pytest tests/test_ui_e2e.py -v` (or the whole suite).
- Spins up an isolated in-process mock studio server (own FLOWDRAFT_HOME; never touches real data).
- Skips cleanly when `playwright` or a Chromium executable is not available.
  Override the browser with `FLOWDRAFT_CHROMIUM=/path/to/chrome`.
- Visual baselines live in `tests/e2e/golden/`; regenerate with `FLOWDRAFT_E2E_UPDATE_GOLDEN=1`.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import httpx
import pytest
from PIL import Image, ImageChops

from flowdraft.web import RunningServer

playwright_sync = pytest.importorskip("playwright.sync_api", reason="需要 playwright 才能运行前端 e2e")
expect = playwright_sync.expect

GOLDEN_DIR = Path(__file__).parent / "e2e" / "golden"
IDEA = "面向独立咖啡店的会员与订单管理小程序"
RESPONSIVE_WIDTHS = (390, 768, 1024, 1280, 1440, 1920)


def _chromium_executable() -> str | None:
    env = os.environ.get("FLOWDRAFT_CHROMIUM")
    if env and Path(env).is_file():
        return env
    roots = [Path.home() / "Library/Caches/ms-playwright", Path.home() / ".cache" / "ms-playwright"]
    patterns = {
        "chromium": (
            "chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
            "chrome-mac/Chromium.app/Contents/MacOS/Chromium",
            "chrome-linux/chrome",
            "chrome-linux64/chrome",
            "chrome-win/chrome.exe",
        ),
        "chromium_headless_shell": (
            "chrome-headless-shell-mac-arm64/chrome-headless-shell",
            "chrome-headless-shell-mac-x64/chrome-headless-shell",
            "chrome-headless-shell-linux64/chrome-headless-shell",
        ),
    }
    for root in roots:
        if not root.is_dir():
            continue
        for prefix in ("chromium-", "chromium_headless_shell-"):
            for directory in sorted(root.glob(f"{prefix}*"), reverse=True):
                for pattern in patterns[prefix.rstrip("-")]:
                    candidate = directory / pattern
                    if candidate.is_file():
                        return str(candidate)
    return None


@pytest.fixture(scope="module")
def live_server(tmp_path_factory: pytest.TempPathFactory):
    mp = pytest.MonkeyPatch()
    home = tmp_path_factory.mktemp("e2e")
    mp.setenv("FLOWDRAFT_HOME", str(home / "home"))
    mp.setenv("FLOWDRAFT_DB", str(home / "studio.sqlite3"))
    mp.setenv("FLOWDRAFT_OUTPUT", str(home / "files"))
    mp.setenv("FLOWDRAFT_PROVIDER", "mock")
    mp.setenv("FLOWDRAFT_INTELLIGENCE", "mock")
    try:
        with RunningServer() as srv:
            yield srv.base_url
    finally:
        mp.undo()


@pytest.fixture(scope="module")
def browser():
    executable = _chromium_executable()
    if not executable:
        pytest.skip("未找到 Chromium 可执行文件；可用 FLOWDRAFT_CHROMIUM 指向本机 Chrome/Chromium")
    with playwright_sync.sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=executable)
        yield browser
        browser.close()


class PageSession:
    """One isolated browser context that records console/page errors."""

    def __init__(self, browser, base: str, width: int = 1440, height: int = 900):
        self.base = base
        self.context = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
        self.page = self.context.new_page()
        self.errors: list[str] = []
        self.page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))

    def open(self) -> "PageSession":
        self.page.goto(self.base, wait_until="domcontentloaded")
        self.page.wait_for_selector('[data-testid="flowdraft-studio"]')
        return self

    def close(self) -> None:
        self.context.close()


def _api(base: str, op: str, payload: dict) -> object:
    response = httpx.post(f"{base}/api/{op}", json=payload, timeout=60)
    response.raise_for_status()
    return response.json()


def _seed_project(base: str, idea: str, *, complete: bool = True) -> str:
    """Create a project over HTTP and (optionally) drive next_recommended_steps to completion."""
    planned = _api(base, "ai.plan_product", {"idea": idea, "create_project": True})
    pid = planned["project"]["id"]
    if not complete:
        return pid
    for _ in range(40):
        summary = _api(base, "project.summary", {"project": pid})
        steps = summary["next_recommended_steps"]
        if not steps:
            break
        _api(base, steps[0]["operation"], steps[0]["payload"])
    return pid


def _wait_until(predicate, timeout: float = 90.0, interval: float = 0.15, message: str = "condition not met"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    pytest.fail(message)


def _overlapping_toolbar_pairs(page) -> list[tuple[str, str]]:
    return page.evaluate(
        """() => {
          const bar = document.querySelector('[data-testid="studio-toolbar"]');
          if (!bar) return [];
          const boxes = [...bar.children]
            .map((el) => ({ el, r: el.getBoundingClientRect() }))
            .filter(({ el, r }) => {
              const style = getComputedStyle(el);
              return style.display !== 'none' && style.visibility !== 'hidden' && r.width > 0 && r.height > 0;
            });
          const hits = [];
          for (let i = 0; i < boxes.length; i += 1) {
            for (let j = i + 1; j < boxes.length; j += 1) {
              const a = boxes[i].r, b = boxes[j].r;
              const overlapX = Math.min(a.right, b.right) - Math.max(a.left, b.left);
              const overlapY = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
              if (overlapX > 1 && overlapY > 1) {
                hits.push([boxes[i].el.textContent.trim().slice(0, 20), boxes[j].el.textContent.trim().slice(0, 20)]);
              }
            }
          }
          return hits;
        }"""
    )


def _assert_golden(page, name: str, *, max_diff_ratio: float = 0.02) -> None:
    actual_path = GOLDEN_DIR / f"{name}.png"
    actual = page.screenshot()
    if os.environ.get("FLOWDRAFT_E2E_UPDATE_GOLDEN") == "1" or not actual_path.is_file():
        actual_path.parent.mkdir(parents=True, exist_ok=True)
        actual_path.write_bytes(actual)
        return
    import io

    baseline = Image.open(actual_path).convert("RGB")
    current = Image.open(io.BytesIO(actual)).convert("RGB")
    assert baseline.size == current.size, f"{name}: 截图尺寸变化 {baseline.size} -> {current.size}"
    diff = ImageChops.difference(baseline, current).convert("L").point(lambda v: 255 if v > 24 else 0)
    changed = sum(1 for v in diff.getdata() if v)
    ratio = changed / (current.size[0] * current.size[1])
    assert ratio <= max_diff_ratio, f"{name}: 视觉回归差异 {ratio:.2%} 超过阈值 {max_diff_ratio:.0%}"


# ---------------------------------------------------------------------------
# E2E 1: brand-new user creates a project through the UI and runs the first gate step
# ---------------------------------------------------------------------------


def test_e2e_new_user_creates_project_and_runs_first_step(live_server: str, browser):
    session = PageSession(browser, live_server, 1440, 900)
    page = session.page
    try:
        session.open()
        page.get_by_role("button", name="AI 一句话立项").click()
        dialog = page.get_by_role("dialog", name="创建产品项目 · AI 产品架构梳理")
        expect(dialog).to_be_visible()
        dialog.get_by_placeholder("例如：面向城市跑步者的极简 AI 体能训练与配速分析 APP").fill(IDEA)
        dialog.get_by_role("button", name="AI 梳理架构").click()
        name_input = dialog.get_by_placeholder("例如：动脉 PulseRun")
        expect(name_input).to_have_value("会员与订单管理", timeout=20000)
        dialog.get_by_role("button", name="创建并进入画布").click()
        expect(dialog).to_be_hidden(timeout=10000)

        # Empty state is guided by next_recommended_steps[0]; running it produces the first exploration boards.
        canvas = page.get_by_test_id("studio-canvas")
        expect(canvas.get_by_role("heading", name="会员与订单管理 · 画布已就绪")).to_be_visible(timeout=15000)
        cta = canvas.get_by_role("button", name="发散视觉方向")
        expect(cta).to_be_visible()
        expect(page.get_by_test_id("readiness-pill")).to_be_visible()
        cta.click()
        expect(page.locator("[data-artboard-card]").first).to_be_visible(timeout=60000)
        expect(canvas.get_by_role("heading", name="会员与订单管理 · 画布已就绪")).to_be_hidden(timeout=20000)

        # Site map drawer lists the hydrated pages.
        page.get_by_role("button", name="站点地图").click()
        drawer = page.get_by_test_id("sitemap-drawer")
        expect(drawer).to_be_visible()
        expect(drawer.locator('[data-testid^="sitemap-page-"]').first).to_be_visible()
        expect(page.get_by_test_id("readiness-pill")).to_be_visible()
        assert session.errors == [], f"console errors: {session.errors}"
    finally:
        session.close()


# ---------------------------------------------------------------------------
# E2E 2: readiness modal -> complete project -> prototype player -> deliverables
# ---------------------------------------------------------------------------


def test_e2e_readiness_modal_player_and_delivery_for_complete_project(live_server: str, browser):
    pid = _seed_project(live_server, "面向城市跑步者的极简 AI 体能训练与配速分析 APP")
    summary = _api(live_server, "project.summary", {"project": pid})
    assert summary["readiness"]["completion"] == 100
    deliverable = next(d for d in summary["deliverables"] if d["kind"] == "prototype")
    assert httpx.get(f"{live_server}{deliverable['url']}").status_code == 200

    session = PageSession(browser, live_server, 1440, 900)
    page = session.page
    try:
        session.open()
        pill = page.get_by_test_id("readiness-pill")
        expect(pill).to_be_visible(timeout=15000)
        expect(pill).to_contain_text("100")
        pill.click()
        modal = page.get_by_role("dialog", name="就绪度与下一步")
        expect(modal).to_be_visible()
        expect(modal.get_by_text("全部门禁已通过，项目处于可交付状态。")).to_be_visible()
        for key in ("G1", "G2", "G3", "G4", "G5"):
            expect(modal.get_by_text(key, exact=True)).to_be_visible()
        expect(modal.get_by_role("link", name="打开最新原型交付")).to_be_visible()
        modal.get_by_role("button", name="关闭").click()

        # Prototype player opens with screens + hotspots, state switcher, and navigates.
        page.get_by_role("button", name="原型演示").first.click()
        player = page.get_by_test_id("prototype-player")
        expect(player).to_be_visible(timeout=15000)
        expect(player.get_by_text("热区", exact=False).first).to_be_visible()
        filmstrip = player.locator("div.h-20 button")
        assert filmstrip.count() >= 4

        # Verify in-page state switcher: select a screen with states if current has none.
        switcher = player.get_by_test_id("prototype-state-switcher")
        if not switcher.is_visible():
            filmstrip.filter(has_text="个状态").first.click()
        expect(switcher).to_be_visible(timeout=5000)
        default_btn = switcher.get_by_role("button", name="默认", exact=True)
        expect(default_btn).to_be_visible()
        state_buttons = switcher.locator("button")
        assert state_buttons.count() >= 2
        primary_title = player.locator("span.font-semibold").first.inner_text()
        state_buttons.nth(1).click()
        expect(player.locator("span.font-semibold").first).not_to_have_text(primary_title)
        default_btn.click()
        expect(player.locator("span.font-semibold").first).to_have_text(primary_title)

        first_title = player.locator("span.font-semibold").first.inner_text()
        next_idx = 0 if filmstrip.nth(1).locator("span.truncate").inner_text() == first_title else 1
        filmstrip.nth(next_idx).click()
        expect(player.locator("span.font-semibold").first).not_to_have_text(first_title)
        player.get_by_role("button", name="退出").click()
        expect(player).to_be_hidden()

        # Delivery menu links the exported prototype.
        page.get_by_test_id("delivery-menu").click()
        expect(page.get_by_role("link", name="打开原型").or_(page.get_by_text("proto_")).first).to_be_visible(timeout=5000)
        page.keyboard.press("Escape")
        assert session.errors == [], f"console errors: {session.errors}"
    finally:
        session.close()


# ---------------------------------------------------------------------------
# E2E 3: responsive matrix + golden screenshots
# ---------------------------------------------------------------------------


def test_e2e_responsive_matrix_and_visual_golden(live_server: str, browser):
    _seed_project(live_server, "面向城市跑步者的极简 AI 体能训练与配速分析 APP")
    for width in RESPONSIVE_WIDTHS:
        session = PageSession(browser, live_server, width, 900)
        page = session.page
        try:
            session.open()
            page.wait_for_selector("[data-artboard-card]", timeout=20000)
            page.wait_for_timeout(400)
            overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
            assert overflow <= 1, f"{width}px 出现横向溢出 {overflow}px"
            overlaps = _overlapping_toolbar_pairs(page)
            assert overlaps == [], f"{width}px 顶栏控件重叠: {overlaps}"
            dock_box = page.get_by_test_id("creation-dock").bounding_box()
            assert dock_box is not None
            assert dock_box["x"] >= -1 and dock_box["x"] + dock_box["width"] <= width + 1, f"{width}px 创建工具条超出视口"
            _assert_golden(page, f"canvas-{width}")
            assert session.errors == [], f"{width}px console errors: {session.errors}"
        finally:
            session.close()
