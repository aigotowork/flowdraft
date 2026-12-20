import { KIND_META, SHEET_KINDS } from "@/domain/constants";
import type { Artboard, PrototypeLink, StageKey } from "@/domain/types";

export interface CameraState {
  x: number;
  y: number;
  scale: number;
}

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface BezierEdge {
  id: string;
  kind: "lineage" | "link";
  d: string;
  highlight: boolean;
}

/**
 * Pure OOP geometry & viewport engine for the infinite design canvas.
 */
export class CanvasEngine {
  static readonly MIN_SCALE = 0.12;
  static readonly MAX_SCALE = 4.0;

  static artboardSize(board: Artboard): { width: number; height: number } {
    let width = KIND_META[board.kind]?.width ?? 390;
    if (
      board.kind !== "explore_sheet" &&
      board.kind !== "flow_sheet" &&
      board.kind !== "system_board" &&
      board.kind !== "asset_sheet" &&
      board.width > board.height * 1.15
    ) {
      width = 720;
    }
    const ratio = board.height / Math.max(1, board.width);
    const imgHeight = Math.min(1280, Math.max(200, Math.round(width * ratio)));
    return { width, height: imgHeight + 40 };
  }

  static artboardRect(board: Artboard): Rect {
    const { width, height } = this.artboardSize(board);
    return { x: board.x, y: board.y, width, height };
  }

  static filterVisible(artboards: Artboard[], stage: StageKey, showSheets: boolean): Artboard[] {
    // Archived drafts never clutter the canvas, and an empty stage stays empty (no cross-stage fallback).
    const live = artboards.filter((b) => b.status !== "archived");
    let list = stage === "all"
      ? live
      : live.filter((b) => (KIND_META[b.kind]?.stage ?? "explore") === stage);
    if (!showSheets && stage !== "assets") {
      list = list.filter((b) => !SHEET_KINDS.has(b.kind));
    }
    return list;
  }

  static fitBounds(
    boards: Artboard[],
    viewportWidth: number,
    viewportHeight: number,
    rightInset = 0,
  ): CameraState {
    if (!boards.length) {
      return { x: 48, y: 88, scale: 0.85 };
    }
    // When primary screens coexist with stacked state columns, frame the primary row first
    // so opening a project lands at a crisp readable zoom instead of zooming out to 18%.
    const primaryRow = boards.filter((b) => b.kind !== "state");
    const targetBoards = primaryRow.length > 0 ? primaryRow : boards;
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const b of targetBoards) {
      const r = this.artboardRect(b);
      if (r.x < minX) minX = r.x;
      if (r.y < minY) minY = r.y;
      if (r.x + r.width > maxX) maxX = r.x + r.width;
      if (r.y + r.height > maxY) maxY = r.y + r.height;
    }
    minX -= 28;
    minY -= 56;
    maxX += 44;
    maxY += 44;

    const vw = Math.max(360, viewportWidth - 80 - rightInset);
    const vh = Math.max(280, viewportHeight - 176);
    const contentW = Math.max(320, maxX - minX);
    const contentH = Math.max(300, maxY - minY);
    const scale = Math.max(0.18, Math.min(1.0, Math.min(vw / contentW, vh / contentH)));
    const x = Math.round(40 + (vw - contentW * scale) / 2 - minX * scale);
    const y = Math.round(82 + (vh - contentH * scale) / 2 - minY * scale);
    return { x, y, scale };
  }

  static focusBoard(
    board: Artboard,
    viewportWidth: number,
    viewportHeight: number,
    rightInset = 0,
  ): CameraState {
    const r = this.artboardRect(board);
    const scale = 0.92;
    const vw = Math.max(360, viewportWidth - rightInset);
    const x = Math.round(vw / 2 - (r.x + r.width / 2) * scale);
    const y = Math.round(viewportHeight / 2 - (r.y + r.height / 2) * scale);
    return { x, y, scale };
  }

  static zoomAt(cam: CameraState, factor: number, cursorX: number, cursorY: number): CameraState {
    const nextScale = Math.max(this.MIN_SCALE, Math.min(this.MAX_SCALE, cam.scale * factor));
    return {
      x: cursorX - (cursorX - cam.x) * (nextScale / cam.scale),
      y: cursorY - (cursorY - cam.y) * (nextScale / cam.scale),
      scale: nextScale,
    };
  }

  static screenToWorld(cam: CameraState, sx: number, sy: number): { x: number; y: number } {
    return {
      x: (sx - cam.x) / cam.scale,
      y: (sy - cam.y) / cam.scale,
    };
  }

  static intersects(a: Rect, b: Rect): boolean {
    return a.x < b.x + b.width && a.x + a.width > b.x && a.y < b.y + b.height && a.y + a.height > b.y;
  }

  static computeEdges(
    boards: Artboard[],
    links: PrototypeLink[],
    showProtoLinks: boolean,
    selectedSet: Set<string>,
  ): BezierEdge[] {
    const byId = new Map(boards.map((b) => [b.id, b]));
    const edges: BezierEdge[] = [];

    for (const b of boards) {
      if (!b.parent_id) continue;
      const p = byId.get(b.parent_id);
      if (!p) continue;
      const pw = KIND_META[p.kind]?.width ?? 230;
      const bw = KIND_META[b.kind]?.width ?? 230;
      const x1 = p.x + pw / 2;
      const y1 = p.y + 180;
      const x2 = b.x + bw / 2;
      const y2 = b.y;
      const midY = (y1 + y2) / 2;
      edges.push({
        id: `lin_${p.id}_${b.id}`,
        kind: "lineage",
        d: `M ${x1} ${y1} C ${x1} ${midY}, ${x2} ${midY}, ${x2} ${y2}`,
        highlight: selectedSet.has(b.id) || selectedSet.has(p.id),
      });
    }

    if (showProtoLinks) {
      for (const l of links) {
        if (!l.target_artboard_id) continue;
        const s = byId.get(l.source_artboard_id);
        const t = byId.get(l.target_artboard_id);
        if (!s || !t || s.id === t.id) continue;
        const sw = KIND_META[s.kind]?.width ?? 230;
        const sh = sw * (s.height / Math.max(1, s.width));
        const tw = KIND_META[t.kind]?.width ?? 230;
        const goRight = t.x + tw / 2 >= s.x + sw / 2;
        const x1 = goRight ? s.x + sw : s.x;
        const y1 = s.y + 34 + (l.y_pct + l.h_pct / 2) * (sh / 100);
        const x2 = goRight ? t.x : t.x + tw;
        const y2 = t.y + 80;
        const dx = Math.max(60, Math.abs(x2 - x1) * 0.45) * (goRight ? 1 : -1);
        edges.push({
          id: `lnk_${l.id}`,
          kind: "link",
          d: `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`,
          highlight: selectedSet.has(s.id) || selectedSet.has(t.id),
        });
      }
    }
    return edges;
  }
}
