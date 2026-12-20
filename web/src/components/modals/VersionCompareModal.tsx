import { CheckCircle2, Crosshair, GitCompareArrows, History, Palette, Sparkles } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { artboardImageUrl } from "@/domain/constants";
import type { Artboard, StyleDNA } from "@/domain/types";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";
import { cn } from "@/lib/cn";
import { studioApi } from "@/services/StudioApiClient";
import { useStudioStore } from "@/store/studioStore";

interface VersionCompareModalProps {
  open: boolean;
  pageId?: string | null;
  leftBoardId: string;
  rightBoardId?: string | null;
  onClose: () => void;
}

function formatTimestamp(raw: string): string {
  if (!raw) return "未知时间";
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return raw.slice(0, 16).replace("T", " ");
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function versionRoleMeta(board: Artboard, primaryId: string | null): { label: string; tone: "ok" | "warn" | "neutral" | "accent" } {
  if (primaryId && board.id === primaryId) return { label: "当前主版本", tone: "ok" };
  if (board.status === "candidate") return { label: "待采纳候选", tone: "warn" };
  if (board.status === "archived") return { label: "历史归档", tone: "neutral" };
  return { label: "备选版本", tone: "accent" };
}

function VersionPane({
  board,
  primaryId,
  stylesById,
  activeStyleId,
  headerSlot,
  onLocate,
}: {
  board: Artboard;
  primaryId: string | null;
  stylesById: Map<string, StyleDNA>;
  activeStyleId: string | null;
  headerSlot?: React.ReactNode;
  onLocate?: () => void;
}) {
  const role = versionRoleMeta(board, primaryId);
  const score = board.semantic?.critique?.score;
  const style = board.style_id ? stylesById.get(board.style_id) : null;
  const isActiveStyle = Boolean(activeStyleId && board.style_id === activeStyleId);

  return (
    <div className="flex flex-col rounded-2xl border border-[var(--border)] bg-[var(--bg-elevated)] overflow-hidden min-w-0">
      <div className="px-3.5 py-2.5 bg-[var(--bg-panel-solid)] border-b border-[var(--border)] space-y-2">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 min-w-0">
            <Badge tone={role.tone}>{role.label}</Badge>
            <span className="text-[13px] font-semibold text-[var(--text)] truncate" title={board.name}>
              {board.name}
            </span>
          </div>
          {onLocate && board.status !== "archived" && (
            <button
              type="button"
              onClick={onLocate}
              title="在画布中定位"
              className="h-6 px-1.5 inline-flex items-center gap-1 rounded-md text-[11px] text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text)] shrink-0 cursor-pointer"
            >
              <Crosshair className="w-3 h-3" />
              定位
            </button>
          )}
        </div>

        {headerSlot}

        <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-[var(--text-muted)]">
          {typeof score === "number" && (
            <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md bg-violet-50 text-violet-700 font-semibold">
              <Sparkles className="w-3 h-3" />
              VLM {score.toFixed(1)}
            </span>
          )}
          <span
            className={cn(
              "inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md border",
              isActiveStyle
                ? "border-emerald-200 bg-emerald-50/70 text-emerald-700"
                : "border-[var(--border)] bg-[var(--bg-elevated)] text-[var(--text-muted)]",
            )}
          >
            <Palette className="w-3 h-3" />
            {style ? style.name : "未绑定风格"}
          </span>
          <span className="inline-flex items-center gap-1 text-[var(--text-dim)] tabular-nums">
            <History className="w-3 h-3" />
            {formatTimestamp(board.created_at)}
          </span>
          <span className="ml-auto text-[10.5px] text-[var(--text-dim)] tabular-nums">
            {board.width}×{board.height}
          </span>
        </div>
      </div>

      <div className="flex-1 bg-[var(--bg-subtle)] p-3 flex items-start justify-center max-h-[54vh] overflow-y-auto">
        <img
          src={artboardImageUrl(board.id, board.created_at)}
          alt={board.name}
          className="block max-w-full w-auto h-auto rounded-xl border border-[var(--border)] bg-[var(--bg-panel-solid)] shadow-xs"
        />
      </div>
    </div>
  );
}

export function VersionCompareModal({ open, pageId, leftBoardId, rightBoardId, onClose }: VersionCompareModalProps) {
  const { projectId, snapshot, setBusy, loadSnapshot, focusArtboard } = useStudioStore();
  const [adopting, setAdopting] = useState(false);
  const [decisionNote, setDecisionNote] = useState("");

  const artboards = snapshot?.artboards ?? [];
  const pages = snapshot?.pages ?? [];
  const stylesById = useMemo(() => new Map((snapshot?.styles ?? []).map((s) => [s.id, s])), [snapshot?.styles]);
  const activeStyleId = snapshot?.project.active_style_id ?? null;

  const anchorBoard = artboards.find((b) => b.id === leftBoardId) ?? null;
  const resolvedPageId = pageId ?? anchorBoard?.page_id ?? null;
  const page = resolvedPageId ? pages.find((p) => p.id === resolvedPageId) ?? null : null;
  const primaryId = page?.primary_artboard_id ?? null;

  const versions = useMemo(() => {
    let list: Artboard[];
    if (page) {
      list = artboards.filter((b) => b.page_id === page.id && b.kind !== "state");
    } else if (anchorBoard) {
      const relatedIds = new Set<string>([anchorBoard.id]);
      if (anchorBoard.parent_id) relatedIds.add(anchorBoard.parent_id);
      list = artboards.filter(
        (b) =>
          b.kind !== "state" &&
          (relatedIds.has(b.id) ||
            b.parent_id === anchorBoard.id ||
            (anchorBoard.parent_id !== null && b.parent_id === anchorBoard.parent_id)),
      );
    } else {
      list = [];
    }
    const rank = (b: Artboard) => {
      if (primaryId && b.id === primaryId) return 0;
      if (b.status === "candidate") return 1;
      if (b.status === "pinned") return 2;
      return 3;
    };
    return [...list].sort((a, b) => {
      const diff = rank(a) - rank(b);
      if (diff !== 0) return diff;
      return b.created_at.localeCompare(a.created_at);
    });
  }, [artboards, page, anchorBoard, primaryId]);

  const leftBoard = useMemo(() => {
    if (primaryId) {
      const primary = versions.find((v) => v.id === primaryId);
      if (primary) return primary;
    }
    return versions.find((v) => v.id === leftBoardId) ?? versions[0] ?? null;
  }, [versions, primaryId, leftBoardId]);

  const rightOptions = useMemo(
    () => (leftBoard ? versions.filter((v) => v.id !== leftBoard.id) : []),
    [versions, leftBoard],
  );

  const [selectedRightId, setSelectedRightId] = useState<string | null>(rightBoardId ?? null);

  useEffect(() => {
    if (!rightOptions.length) {
      setSelectedRightId(null);
      return;
    }
    if (rightBoardId && rightOptions.some((v) => v.id === rightBoardId)) {
      setSelectedRightId(rightBoardId);
      return;
    }
    setSelectedRightId((prev) => (prev && rightOptions.some((v) => v.id === prev) ? prev : rightOptions[0].id));
  }, [rightBoardId, rightOptions]);

  const rightBoard = rightOptions.find((v) => v.id === selectedRightId) ?? rightOptions[0] ?? null;
  const pageReviews = useMemo(
    () =>
      (snapshot?.reviews ?? []).filter(
        (r) => r.status === "open" && (r.page_id === page?.id || r.artboard_id === leftBoard?.id || r.artboard_id === rightBoard?.id),
      ),
    [snapshot?.reviews, page?.id, leftBoard?.id, rightBoard?.id],
  );

  const handleAdoptRight = async () => {
    if (!rightBoard || adopting) return;
    setAdopting(true);
    try {
      setBusy(`正在将「${rightBoard.name}」设为页面主版本并重绑热区...`);
      const res = await studioApi.invoke<{ page: { name: string }; retargeted_links: number }>("page.adopt", {
        artboard: rightBoard.id,
        ...(page ? { page: page.id } : {}),
        approve: false,
      });
      if (projectId && decisionNote.trim()) {
        await studioApi.invoke("review.record", {
          project: projectId,
          artboard: rightBoard.id,
          ...(page ? { page: page.id } : {}),
          kind: "decision",
          author: "human",
          summary: `采纳「${rightBoard.name}」为「${res.page.name}」主版本：${decisionNote.trim()}`,
          rationale: leftBoard ? `对比原版本「${leftBoard.name}」后的取舍结论` : "",
        });
      }
      await loadSnapshot();
      toast.success(
        decisionNote.trim()
          ? `已采纳为主版本（重绑 ${res.retargeted_links} 条热区）并沉淀决策记忆`
          : `已采纳为「${res.page.name}」主版本，重绑 ${res.retargeted_links} 条热区`,
      );
      setDecisionNote("");
      onClose();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setAdopting(false);
      setBusy(null);
    }
  };

  const title = page ? `A/B 版本对比 · ${page.name}` : `A/B 版本对比${leftBoard ? ` · ${leftBoard.name}` : ""}`;

  return (
    <Modal
      open={open}
      onOpenChange={(v) => !v && onClose()}
      title={title}
      subtitle="并排对比当前主版本与候选/历史归档版本，一键采纳或回滚并自动重绑原型热区"
      size="xl"
    >
      {!leftBoard || !rightBoard ? (
        <div className="py-10 text-center text-sm text-[var(--text-muted)]">
          当前页面只有一个版本，暂无可对比的候选或历史归档版本。
        </div>
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <VersionPane
              board={leftBoard}
              primaryId={primaryId}
              stylesById={stylesById}
              activeStyleId={activeStyleId}
              onLocate={() => {
                onClose();
                focusArtboard(leftBoard.id);
              }}
            />
            <VersionPane
              board={rightBoard}
              primaryId={primaryId}
              stylesById={stylesById}
              activeStyleId={activeStyleId}
              onLocate={() => {
                onClose();
                focusArtboard(rightBoard.id);
              }}
              headerSlot={
                rightOptions.length > 1 ? (
                  <div className="flex items-center gap-2">
                    <label
                      htmlFor="version-compare-select"
                      className="text-[11px] font-medium text-[var(--text-dim)] shrink-0"
                    >
                      对比版本
                    </label>
                    <select
                      id="version-compare-select"
                      value={rightBoard.id}
                      onChange={(e) => setSelectedRightId(e.target.value)}
                      className="flex-1 min-w-0 h-7 px-2 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] text-[11.5px] text-[var(--text)] outline-none focus:border-[var(--accent)]"
                    >
                      {rightOptions.map((v) => {
                        const r = versionRoleMeta(v, primaryId);
                        const sc = v.semantic?.critique?.score;
                        return (
                          <option key={v.id} value={v.id}>
                            [{r.label}] {v.name}
                            {typeof sc === "number" ? ` · ${sc.toFixed(1)}分` : ""} · {formatTimestamp(v.created_at)}
                          </option>
                        );
                      })}
                    </select>
                  </div>
                ) : null
              }
            />
          </div>

          {pageReviews.length > 0 && (
            <div className="rounded-xl border border-amber-200/80 bg-amber-50/50 px-3 py-2 space-y-1">
              <div className="text-[11px] font-semibold text-amber-900">
                关联视觉反馈与决策 ({pageReviews.length})
              </div>
              <div className="flex flex-wrap gap-1.5">
                {pageReviews.slice(0, 4).map((r) => (
                  <span
                    key={r.id}
                    className="text-[11px] px-2 py-0.5 rounded-md bg-[var(--bg-panel-solid)] border border-amber-200/80 text-amber-950"
                  >
                    [{r.kind === "critique" ? "反馈" : "决策"}] {r.summary}
                  </span>
                ))}
              </div>
            </div>
          )}

          <div className="space-y-2.5 pt-2 border-t border-[var(--border)]">
            <input
              value={decisionNote}
              onChange={(e) => setDecisionNote(e.target.value)}
              placeholder="可选：记录本次对比取舍理由（采纳时自动沉淀为跨轮设计决策记忆，约束后续页面）"
              className="w-full h-8 px-3 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] text-xs text-[var(--text)] outline-none focus:border-[var(--accent)]"
            />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-xs text-[var(--text-muted)]">
                <GitCompareArrows className="w-3.5 h-3.5 text-indigo-600" />
                <span>
                  共 {versions.length} 个版本（含候选与归档）。采纳右侧版本会自动归档原主版本并重绑热区。
                </span>
              </div>
              <div className="flex items-center gap-2">
                <Button variant="secondary" size="sm" onClick={onClose}>
                  关闭
                </Button>
                <Button variant="primary" size="sm" disabled={adopting} onClick={() => void handleAdoptRight()}>
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  {rightBoard.status === "archived" ? "回滚并采纳为主版本" : "采纳此版本为主版本"}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}
    </Modal>
  );
}
