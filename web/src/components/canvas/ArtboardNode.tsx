import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import { memo, useState } from "react";
import { KIND_META, artboardImageUrl } from "@/domain/constants";
import type { Artboard, DesignReview, PrototypeLink } from "@/domain/types";
import { cn } from "@/lib/cn";
import { CanvasEngine } from "@/services/CanvasEngine";

export interface ArtboardNodeData extends Record<string, unknown> {
  board: Artboard;
  isSelected: boolean;
  selectionOrder: number;
  isAnchored: boolean;
  dimmed: boolean;
  pinMode: boolean;
  showProtoLinks: boolean;
  boardLinks: PrototypeLink[];
  openReviews: DesignReview[];
  staleDetails: string[];
  onSelect: (id: string, multi: boolean) => void;
  onOpenSemantic: (id: string) => void;
  onAddReviewPin: (boardId: string, xPct: number, yPct: number, summary: string) => Promise<void>;
  onIterateCritiques: (boardId: string) => void;
}

export type ArtboardFlowNode = Node<ArtboardNodeData, "artboard">;

export const ArtboardNode = memo(function ArtboardNode({ data }: NodeProps<ArtboardFlowNode>) {
  const {
    board,
    isSelected,
    selectionOrder,
    isAnchored,
    dimmed,
    pinMode,
    showProtoLinks,
    boardLinks,
    openReviews,
    staleDetails,
    onSelect,
    onOpenSemantic,
    onAddReviewPin,
    onIterateCritiques,
  } = data;

  const [draftPin, setDraftPin] = useState<{ x: number; y: number } | null>(null);
  const [draftText, setDraftText] = useState("");
  const [savingPin, setSavingPin] = useState(false);

  const meta = KIND_META[board.kind] ?? { label: board.kind, color: "#64748b", stage: "explore", width: 390 };
  const { width } = CanvasEngine.artboardSize(board);
  const openPins = (board.metadata?.feedback_pins ?? []).filter((p) => !p.resolved);
  const reviewPins = openReviews.filter((r) => typeof r.x_pct === "number" && typeof r.y_pct === "number");
  const totalCritiques = openPins.length + openReviews.length;
  const score = board.semantic?.critique?.score;

  return (
    <article
      data-artboard-card={board.id}
      style={{ width }}
      onMouseDown={(e) => {
        onSelect(board.id, e.shiftKey);
      }}
      onDoubleClick={(e) => {
        e.stopPropagation();
        onOpenSemantic(board.id);
      }}
      className={cn(
        "relative rounded-2xl bg-[var(--bg-panel-solid)] border transition-all cursor-default overflow-hidden select-none",
        dimmed && "opacity-30 saturate-50",
        isSelected
          ? "border-[var(--accent)] ring-2 ring-indigo-500/30 shadow-[0_18px_42px_rgba(79,70,229,0.2)]"
          : isAnchored
            ? "border-emerald-400/85 shadow-[var(--shadow-card)]"
            : "border-[var(--border)] shadow-[var(--shadow-card)] hover:border-[var(--border-strong)]",
      )}
    >
      <Handle type="target" position={Position.Left} className="!opacity-0 !w-2 !h-2" />
      <Handle type="target" position={Position.Top} id="top" className="!opacity-0 !w-2 !h-2" />
      <Handle type="source" position={Position.Right} className="!opacity-0 !w-2 !h-2" />
      <Handle type="source" position={Position.Bottom} id="bottom" className="!opacity-0 !w-2 !h-2" />

      {/* Card Header (Drag Handle) */}
      <div
        data-drag-handle
        className="artboard-drag-handle flex items-center justify-between gap-2 px-3 h-10 bg-[var(--bg-elevated)] border-b border-[var(--border)] cursor-grab active:cursor-grabbing"
      >
        <div className="flex items-center gap-1.5 min-w-0">
          {selectionOrder > 0 ? (
            <span className="w-4.5 h-4.5 rounded-full bg-[var(--accent)] text-white text-[10px] font-bold inline-flex items-center justify-center shrink-0">
              {selectionOrder}
            </span>
          ) : (
            <span
              className="w-2.5 h-2.5 rounded-full shrink-0"
              style={{ background: meta.color }}
              title={meta.label}
            />
          )}
          <span className="text-[12.5px] font-semibold text-[var(--text)] truncate" title={board.name}>
            {board.name}
          </span>
          {isAnchored && (
            <span className="text-emerald-600 text-xs shrink-0" title="已锚定为风格 DNA">
              ★
            </span>
          )}
          {typeof score === "number" && (
            <span
              className="px-1.5 py-0.5 rounded bg-violet-100 text-violet-700 text-[10.5px] font-semibold shrink-0"
              title="VLM 视觉评分"
            >
              {score.toFixed(1)}
            </span>
          )}
          {boardLinks.length > 0 && (
            <span
              className="px-1.5 py-0.5 rounded bg-blue-50 text-blue-700 text-[10.5px] font-semibold shrink-0"
              title={`${boardLinks.length} 个可点击交互热区`}
            >
              ▶{boardLinks.length}
            </span>
          )}
          {totalCritiques > 0 && (
            <button
              type="button"
              onMouseDown={(e) => e.stopPropagation()}
              onClick={(e) => {
                e.stopPropagation();
                onIterateCritiques(board.id);
              }}
              className="px-1.5 py-0.5 rounded bg-rose-100 hover:bg-rose-200 text-rose-700 text-[10.5px] font-semibold shrink-0 cursor-pointer transition-colors"
              title={`${totalCritiques} 条待处理视觉反馈 — 点击直接按批注迭代新版`}
            >
              !{totalCritiques} 迭代
            </button>
          )}
          {staleDetails.length > 0 && (
            <span
              className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-[10.5px] font-semibold shrink-0"
              title={`上游已变更需重编：${staleDetails.join("；")}`}
            >
              过期
            </span>
          )}
        </div>
        <span className="text-[10.5px] text-[var(--text-dim)] tabular-nums shrink-0">
          {board.width}×{board.height}
        </span>
      </div>

      {/* Full-Resolution Crisp 4K Artboard Image */}
      <div
        className={cn("relative bg-[var(--bg-subtle)]", pinMode && "cursor-crosshair")}
        onClick={(e) => {
          if (!pinMode) return;
          e.stopPropagation();
          const rect = e.currentTarget.getBoundingClientRect();
          const x = Math.round(((e.clientX - rect.left) / Math.max(1, rect.width)) * 1000) / 10;
          const y = Math.round(((e.clientY - rect.top) / Math.max(1, rect.height)) * 1000) / 10;
          setDraftPin({ x: Math.max(0, Math.min(100, x)), y: Math.max(0, Math.min(100, y)) });
          setDraftText("");
        }}
      >
        <img
          src={artboardImageUrl(board.id, board.created_at)}
          alt={board.name}
          decoding="async"
          draggable={false}
          className="block w-full h-auto"
        />
        {draftPin && (
          <div
            onMouseDown={(e) => e.stopPropagation()}
            onClick={(e) => e.stopPropagation()}
            style={{ left: `${Math.min(72, Math.max(4, draftPin.x))}%`, top: `${Math.min(82, Math.max(4, draftPin.y))}%` }}
            className="nodrag nopan absolute z-30 w-56 rounded-xl bg-[var(--bg-panel)] border border-indigo-300 shadow-lg p-2.5 space-y-2"
          >
            <div className="flex items-center justify-between text-[11px] font-semibold text-indigo-700">
              <span>画布空间批注 ({draftPin.x}%, {draftPin.y}%)</span>
              <button type="button" className="text-slate-400 hover:text-slate-700" onClick={() => setDraftPin(null)}>✕</button>
            </div>
            <input
              autoFocus
              value={draftText}
              onChange={(e) => setDraftText(e.target.value)}
              onKeyDown={async (e) => {
                if (e.key === "Enter" && draftText.trim() && !savingPin) {
                  setSavingPin(true);
                  try {
                    await onAddReviewPin(board.id, draftPin.x, draftPin.y, draftText.trim());
                    setDraftPin(null);
                    setDraftText("");
                  } finally {
                    setSavingPin(false);
                  }
                } else if (e.key === "Escape") {
                  setDraftPin(null);
                }
              }}
              placeholder="输入修改意见后按回车…"
              className="w-full px-2 py-1 text-xs rounded-lg border border-slate-200 focus:border-indigo-500 outline-none"
            />
            <div className="flex justify-end gap-1.5">
              <button
                type="button"
                disabled={!draftText.trim() || savingPin}
                onClick={async () => {
                  if (!draftText.trim() || savingPin) return;
                  setSavingPin(true);
                  try {
                    await onAddReviewPin(board.id, draftPin.x, draftPin.y, draftText.trim());
                    setDraftPin(null);
                    setDraftText("");
                  } finally {
                    setSavingPin(false);
                  }
                }}
                className="px-2.5 py-1 rounded-lg bg-indigo-600 text-white text-[11px] font-semibold disabled:opacity-40 cursor-pointer"
              >
                {savingPin ? "保存中…" : "落点记录"}
              </button>
            </div>
          </div>
        )}
        {showProtoLinks &&
          boardLinks.map((l) => (
            <span
              key={l.id}
              title={`${l.label} → ${l.target_screen_name || "待生成"}`}
              style={{
                left: `${l.x_pct}%`,
                top: `${l.y_pct}%`,
                width: `${l.w_pct}%`,
                height: `${l.h_pct}%`,
              }}
              className={cn(
                "absolute rounded-[4px] border pointer-events-none",
                l.target_artboard_id
                  ? "border-blue-500/75 bg-blue-500/12"
                  : "border-amber-500/80 bg-amber-500/15 border-dashed",
              )}
            />
          ))}
        {openPins.map((p, idx) => (
          <span
            key={`pin_${idx}`}
            title={p.comment}
            style={{ left: `${p.x_pct}%`, top: `${p.y_pct}%` }}
            className="absolute -translate-x-1/2 -translate-y-1/2 w-5 h-5 rounded-full bg-rose-600 text-white text-[10px] font-bold inline-flex items-center justify-center shadow-sm pointer-events-none"
          >
            {idx + 1}
          </span>
        ))}
        {reviewPins.map((r, idx) => (
          <span
            key={`rev_${r.id}`}
            title={`[${r.author}] ${r.summary}`}
            style={{ left: `${r.x_pct}%`, top: `${r.y_pct}%` }}
            className="absolute -translate-x-1/2 -translate-y-1/2 w-5 h-5 rounded-full bg-amber-600 text-white text-[10px] font-bold inline-flex items-center justify-center shadow-sm pointer-events-none"
          >
            R{idx + 1}
          </span>
        ))}
      </div>
    </article>
  );
});
