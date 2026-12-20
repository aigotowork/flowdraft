"""Deterministic Figma-grade Canvas Layout Engine for non-overlapping, stage-grouped artboards."""

from __future__ import annotations

from collections import defaultdict

from .contracts import ArtboardKind
from .domain import Artboard

# Display widths matching Web Studio React Flow logical dimensions (crisp 4K rendering)
DISPLAY_WIDTH: dict[str, float] = {
    ArtboardKind.IMPORTED.value: 390.0,
    ArtboardKind.EXPLORE_SHEET.value: 760.0,
    ArtboardKind.EXPLORATION.value: 390.0,
    ArtboardKind.FLOW_SHEET.value: 760.0,
    ArtboardKind.SCREEN.value: 390.0,
    ArtboardKind.STATE.value: 390.0,
    ArtboardKind.SYSTEM_BOARD.value: 760.0,
    ArtboardKind.ASSET_SHEET.value: 680.0,
    ArtboardKind.COMPONENT.value: 360.0,
}

STAGE_BY_KIND: dict[str, str] = {
    ArtboardKind.IMPORTED.value: "explore",
    ArtboardKind.EXPLORE_SHEET.value: "explore",
    ArtboardKind.EXPLORATION.value: "explore",
    ArtboardKind.FLOW_SHEET.value: "prototype",
    ArtboardKind.SCREEN.value: "prototype",
    ArtboardKind.STATE.value: "prototype",
    ArtboardKind.SYSTEM_BOARD.value: "system",
    ArtboardKind.ASSET_SHEET.value: "assets",
    ArtboardKind.COMPONENT.value: "assets",
}

HEADER_HEIGHT = 40.0


def _rendered_width(board: Artboard) -> float:
    if board.kind in {ArtboardKind.EXPLORE_SHEET.value, ArtboardKind.FLOW_SHEET.value, ArtboardKind.SYSTEM_BOARD.value}:
        return 760.0
    if board.kind == ArtboardKind.ASSET_SHEET.value:
        return 680.0
    if board.width > board.height * 1.15:
        return 720.0
    return DISPLAY_WIDTH.get(board.kind, 390.0)


def _rendered_height(board: Artboard) -> float:
    w = _rendered_width(board)
    ratio = board.height / max(1, board.width)
    return HEADER_HEIGHT + min(1280.0, max(200.0, w * ratio))


class CanvasLayoutEngine:
    """Computes clean, deterministic, non-overlapping coordinates grouped by stage & parent-child lineage."""

    BASE_X = 80.0
    BASE_Y = 90.0
    GAP_X = 48.0
    GAP_Y = 56.0
    SECTION_GAP = 140.0

    @classmethod
    def compute(cls, artboards: list[Artboard], *, stage: str = "all") -> dict[str, tuple[float, float]]:
        if not artboards:
            return {}
        coords: dict[str, tuple[float, float]] = {}
        cursor_y = cls.BASE_Y

        stages = ["explore", "prototype", "system", "assets"] if stage == "all" else [stage]
        for st in stages:
            group = [b for b in artboards if STAGE_BY_KIND.get(b.kind, "explore") == st]
            if not group:
                continue
            if st == "explore":
                cursor_y = cls._layout_explore(group, cursor_y, coords)
            elif st == "prototype":
                cursor_y = cls._layout_prototype(group, cursor_y, coords)
            elif st == "system":
                cursor_y = cls._layout_row_grid(group, cursor_y, coords, max_cols=3)
            elif st == "assets":
                cursor_y = cls._layout_assets(group, cursor_y, coords)
            cursor_y += cls.SECTION_GAP
        return coords

    @classmethod
    def _layout_row_grid(
        cls,
        boards: list[Artboard],
        start_y: float,
        coords: dict[str, tuple[float, float]],
        *,
        max_cols: int = 4,
    ) -> float:
        if not boards:
            return start_y
        y = start_y
        for row_start in range(0, len(boards), max_cols):
            row = boards[row_start : row_start + max_cols]
            x = cls.BASE_X
            row_max_h = 0.0
            for b in row:
                coords[b.id] = (round(x, 1), round(y, 1))
                w = _rendered_width(b)
                h = _rendered_height(b)
                x += w + cls.GAP_X
                row_max_h = max(row_max_h, h)
            y += row_max_h + cls.GAP_Y
        return y

    @classmethod
    def _layout_explore(
        cls,
        boards: list[Artboard],
        start_y: float,
        coords: dict[str, tuple[float, float]],
    ) -> float:
        # Primary row: extracted candidate directions & imported refs (pinned first)
        candidates = [b for b in boards if b.kind in {ArtboardKind.EXPLORATION.value, ArtboardKind.IMPORTED.value}]
        candidates.sort(key=lambda b: (0 if b.status == "pinned" else 1, b.created_at))
        sheets = [b for b in boards if b.kind == ArtboardKind.EXPLORE_SHEET.value]
        y = cls._layout_row_grid(candidates, start_y, coords, max_cols=5)
        if sheets:
            y = cls._layout_row_grid(sheets, y + 20.0, coords, max_cols=3)
        return y

    @classmethod
    def _layout_prototype(
        cls,
        boards: list[Artboard],
        start_y: float,
        coords: dict[str, tuple[float, float]],
    ) -> float:
        screens = [b for b in boards if b.kind == ArtboardKind.SCREEN.value]
        states = [b for b in boards if b.kind == ArtboardKind.STATE.value]
        sheets = [b for b in boards if b.kind == ArtboardKind.FLOW_SHEET.value]

        screen_ids = {b.id for b in screens}
        states_by_parent: dict[str, list[Artboard]] = defaultdict(list)
        orphan_states: list[Artboard] = []
        for st in states:
            if st.parent_id and st.parent_id in screen_ids:
                states_by_parent[st.parent_id].append(st)
            else:
                orphan_states.append(st)

        # Place each primary screen in a clean column, with its derived states stacked directly underneath
        x = cls.BASE_X
        max_col_bottom = start_y
        for idx, sc in enumerate(screens):
            if idx > 0 and idx % 6 == 0:
                x = cls.BASE_X
                start_y = max_col_bottom + cls.GAP_Y + 30.0
            coords[sc.id] = (round(x, 1), round(start_y, 1))
            sc_w = _rendered_width(sc)
            col_y = start_y + _rendered_height(sc) + cls.GAP_Y
            for st in states_by_parent.get(sc.id, []):
                st_w = _rendered_width(st)
                coords[st.id] = (round(x + (sc_w - st_w) / 2.0, 1), round(col_y, 1))
                col_y += _rendered_height(st) + 32.0
            max_col_bottom = max(max_col_bottom, col_y)
            x += sc_w + cls.GAP_X

        y = max_col_bottom
        if orphan_states:
            y = cls._layout_row_grid(orphan_states, y + 20.0, coords, max_cols=5)
        if sheets:
            y = cls._layout_row_grid(sheets, y + 30.0, coords, max_cols=3)
        return y

    @classmethod
    def _layout_assets(
        cls,
        boards: list[Artboard],
        start_y: float,
        coords: dict[str, tuple[float, float]],
    ) -> float:
        components = [b for b in boards if b.kind == ArtboardKind.COMPONENT.value]
        sheets = [b for b in boards if b.kind == ArtboardKind.ASSET_SHEET.value]
        y = cls._layout_row_grid(components, start_y, coords, max_cols=5)
        if sheets:
            y = cls._layout_row_grid(sheets, y + (20.0 if components else 0.0), coords, max_cols=3)
        return y
