import {
  Background,
  BackgroundVariant,
  Controls,
  MarkerType,
  MiniMap,
  Panel,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
  type OnNodesChange,
  type Viewport,
} from "@xyflow/react";
import { Compass, GitBranch, MessageSquarePlus, RefreshCw, Sparkles } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { KIND_META, OP_LABELS, OPERATION_STAGE, STAGE_TITLES } from "@/domain/constants";
import type { DesignReview, PrototypeLink, StageKey } from "@/domain/types";
import { Button } from "@/components/ui/Button";
import { CanvasEngine } from "@/services/CanvasEngine";
import { studioApi } from "@/services/StudioApiClient";
import { useStudioStore } from "@/store/studioStore";
import { ArtboardNode, type ArtboardFlowNode, type ArtboardNodeData } from "./ArtboardNode";

const NODE_TYPES = { artboard: ArtboardNode };

function InfiniteCanvasInner() {
  const { setViewport } = useReactFlow();
  const [activeFlowId, setActiveFlowId] = useState<string>("");
  const [pinMode, setPinMode] = useState(false);
  const syncingFromFlowRef = useRef(false);

  const {
    projectId,
    projects,
    catalog,
    snapshot,
    summary,
    stage,
    showSheets,
    showProtoLinks,
    uiPrefs,
    selectedIds,
    camera,
    setCamera,
    setSelectedIds,
    toggleSelectId,
    moveArtboardLocal,
    setModal,
    setBusy,
    setStage,
    guidedStart,
    fitCanvas,
    loadSnapshot,
    trackJobStream,
  } = useStudioStore();

  const visibleBoards = useMemo(
    () => CanvasEngine.filterVisible(snapshot?.artboards ?? [], stage, showSheets),
    [snapshot?.artboards, stage, showSheets],
  );

  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);
  const activeStyle = snapshot?.styles.find((s) => s.id === snapshot.project.active_style_id);
  const flows = snapshot?.flows ?? [];
  const pages = snapshot?.pages ?? [];

  // Reset flow lens when switching project
  useEffect(() => {
    setActiveFlowId("");
  }, [projectId]);

  // Push store camera updates (fitCanvas / focusArtboard / TopBar zoom buttons) into React Flow viewport
  useEffect(() => {
    if (syncingFromFlowRef.current) {
      syncingFromFlowRef.current = false;
      return;
    }
    void setViewport({ x: camera.x, y: camera.y, zoom: camera.scale }, { duration: 120 });
  }, [camera.x, camera.y, camera.scale, setViewport]);

  const linksByBoard = useMemo(() => {
    const map = new Map<string, PrototypeLink[]>();
    for (const l of snapshot?.links ?? []) {
      const arr = map.get(l.source_artboard_id) ?? [];
      arr.push(l);
      map.set(l.source_artboard_id, arr);
    }
    return map;
  }, [snapshot?.links]);

  const reviewsByBoard = useMemo(() => {
    const map = new Map<string, DesignReview[]>();
    for (const r of snapshot?.reviews ?? []) {
      if (r.status !== "open" || r.kind !== "critique" || !r.artboard_id) continue;
      const arr = map.get(r.artboard_id) ?? [];
      arr.push(r);
      map.set(r.artboard_id, arr);
    }
    return map;
  }, [snapshot?.reviews]);

  const activeFlow = useMemo(() => flows.find((f) => f.id === activeFlowId) ?? null, [flows, activeFlowId]);

  const flowBoardIds = useMemo(() => {
    if (!activeFlow) return null;
    const pageById = new Map(pages.map((p) => [p.id, p]));
    const ids = new Set<string>();
    const addPage = (pid: string | null) => {
      if (!pid) return;
      const p = pageById.get(pid);
      if (p?.primary_artboard_id) ids.add(p.primary_artboard_id);
    };
    addPage(activeFlow.entry_page_id);
    for (const tr of activeFlow.transitions) {
      addPage(tr.source_page_id);
      addPage(tr.target_page_id);
    }
    return ids;
  }, [activeFlow, pages]);

  const staleByBoard = useMemo(() => {
    const map = new Map<string, string[]>();
    for (const item of summary?.staleness?.items ?? []) {
      map.set(item.artboard_id, item.details);
    }
    return map;
  }, [summary?.staleness?.items]);

  const staleCount = summary?.staleness?.stale_count ?? 0;

  const handleRecompileStale = useCallback(async () => {
    if (!projectId || staleCount <= 0) return;
    try {
      setBusy(`正在增量重编 ${staleCount} 张受上游变更影响的过期画板…`);
      const res = (await studioApi.invoke("design.recompile_stale", { project: projectId })) as {
        recompiled_count?: number;
      };
      await loadSnapshot();
      toast.success(`已完成 ${res.recompiled_count ?? staleCount} 张过期画板的增量重编`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }, [projectId, staleCount, setBusy, loadSnapshot]);

  const handleAddReviewPin = useCallback(
    async (boardId: string, xPct: number, yPct: number, summaryText: string) => {
      if (!projectId) return;
      await studioApi.invoke("review.record", {
        project: projectId,
        artboard: boardId,
        summary: summaryText,
        kind: "critique",
        author: "human",
        x_pct: xPct,
        y_pct: yPct,
      });
      await loadSnapshot();
      toast.success("已落点记录空间评审意见");
    },
    [projectId, loadSnapshot],
  );

  const handleIterateCritiques = useCallback(
    async (boardId: string) => {
      const board = snapshot?.artboards.find((b) => b.id === boardId);
      if (!board) return;
      const openRevs = reviewsByBoard.get(boardId) ?? [];
      const openPins = (board.metadata?.feedback_pins ?? []).filter((p) => !p.resolved);
      const pins = [
        ...openPins.map((p) => ({ x_pct: p.x_pct, y_pct: p.y_pct, comment: p.comment })),
        ...openRevs
          .filter((r) => typeof r.x_pct === "number" && typeof r.y_pct === "number")
          .map((r) => ({ x_pct: r.x_pct as number, y_pct: r.y_pct as number, comment: r.summary })),
      ];
      const changeLines = openRevs.map((r, i) => `${i + 1}. ${r.summary}`);
      const change = changeLines.length
        ? `根据已记录视觉评审意见迭代优化：\n${changeLines.join("\n")}`
        : "根据画板定位批注优化对应区域细节与层次";
      try {
        const res = (await studioApi.invoke("studio.iterate", {
          artboard: boardId,
          change,
          pins,
          async_mode: true,
        })) as { job?: { id: string } };
        if (res.job?.id) {
          trackJobStream(res.job.id, `按批注迭代 · ${board.name}`);
          toast.success(`已提交「${board.name}」按批注后台迭代`);
        } else {
          await loadSnapshot();
        }
      } catch (err) {
        toast.error(err instanceof Error ? err.message : String(err));
      }
    },
    [snapshot?.artboards, reviewsByBoard, trackJobStream, loadSnapshot],
  );

  const handleOpenSemantic = useCallback(
    (boardId: string) => {
      setModal({ type: "semantic", boardId, autoAnalyzeIfMissing: true });
    },
    [setModal],
  );

  const nodes = useMemo<ArtboardFlowNode[]>(() => {
    return visibleBoards.map((board) => {
      const selIdx = selectedIds.indexOf(board.id);
      return {
        id: board.id,
        type: "artboard",
        position: { x: board.x, y: board.y },
        dragHandle: ".artboard-drag-handle",
        selected: selIdx !== -1,
        data: {
          board,
          isSelected: selIdx !== -1,
          selectionOrder: selectedIds.length > 1 && selIdx !== -1 ? selIdx + 1 : 0,
          isAnchored: activeStyle?.anchor_artboard_id === board.id,
          dimmed: Boolean(flowBoardIds && !flowBoardIds.has(board.id)),
          pinMode,
          showProtoLinks,
          boardLinks: linksByBoard.get(board.id) ?? [],
          openReviews: reviewsByBoard.get(board.id) ?? [],
          staleDetails: staleByBoard.get(board.id) ?? [],
          onSelect: toggleSelectId,
          onOpenSemantic: handleOpenSemantic,
          onAddReviewPin: handleAddReviewPin,
          onIterateCritiques: handleIterateCritiques,
        },
      };
    });
  }, [
    visibleBoards,
    selectedIds,
    activeStyle?.anchor_artboard_id,
    flowBoardIds,
    pinMode,
    showProtoLinks,
    linksByBoard,
    reviewsByBoard,
    staleByBoard,
    toggleSelectId,
    handleOpenSemantic,
    handleAddReviewPin,
    handleIterateCritiques,
  ]);

  const edges = useMemo<Edge[]>(() => {
    const visibleIds = new Set(visibleBoards.map((b) => b.id));
    const result: Edge[] = [];

    // If Flow Lens is active, render directed UserFlow edges with labels prominently
    if (activeFlow) {
      const pageById = new Map(pages.map((p) => [p.id, p]));
      activeFlow.transitions.forEach((tr, idx) => {
        const srcId = pageById.get(tr.source_page_id)?.primary_artboard_id;
        const tgtId = tr.target_page_id ? pageById.get(tr.target_page_id)?.primary_artboard_id : null;
        if (!srcId || !tgtId || srcId === tgtId || !visibleIds.has(srcId) || !visibleIds.has(tgtId)) return;
        const label = tr.condition ? `${tr.action_label} [${tr.condition}]` : tr.action_label;
        result.push({
          id: `flow_${tr.id}_${idx}`,
          source: srcId,
          target: tgtId,
          label,
          animated: true,
          style: { stroke: "#4f46e5", strokeWidth: 2.6 },
          labelStyle: { fontSize: 11, fontWeight: 600, fill: "#312e81" },
          labelBgStyle: { fill: "#eef2ff", fillOpacity: 0.94 },
          labelBgPadding: [6, 3],
          labelBgBorderRadius: 6,
          markerEnd: { type: MarkerType.ArrowClosed, color: "#4f46e5" },
        });
      });
      return result;
    }

    // Lineage edges (parent -> derived state/variant)
    for (const b of visibleBoards) {
      if (b.parent_id && visibleIds.has(b.parent_id)) {
        const hi = selectedSet.has(b.id) || selectedSet.has(b.parent_id);
        result.push({
          id: `lin_${b.parent_id}_${b.id}`,
          source: b.parent_id,
          sourceHandle: "bottom",
          target: b.id,
          targetHandle: "top",
          style: {
            stroke: "#94a3b8",
            strokeWidth: hi ? 2.2 : 1.4,
            strokeDasharray: "5 4",
            opacity: hi ? 0.9 : 0.45,
          },
        });
      }
    }

    // Prototype link edges
    if (showProtoLinks) {
      const seen = new Set<string>();
      for (const l of snapshot?.links ?? []) {
        if (!l.target_artboard_id || l.source_artboard_id === l.target_artboard_id) continue;
        if (!visibleIds.has(l.source_artboard_id) || !visibleIds.has(l.target_artboard_id)) continue;
        const key = `${l.source_artboard_id}->${l.target_artboard_id}`;
        if (seen.has(key)) continue;
        seen.add(key);
        const hi = selectedSet.has(l.source_artboard_id) || selectedSet.has(l.target_artboard_id);
        result.push({
          id: `lnk_${l.id}`,
          source: l.source_artboard_id,
          target: l.target_artboard_id,
          style: {
            stroke: "#2563eb",
            strokeWidth: hi ? 2.4 : 1.6,
            opacity: hi ? 0.92 : 0.42,
          },
          markerEnd: { type: MarkerType.ArrowClosed, color: "#2563eb" },
        });
      }
    }
    return result;
  }, [visibleBoards, activeFlow, pages, selectedSet, showProtoLinks, snapshot?.links]);

  const handleNodesChange: OnNodesChange<ArtboardFlowNode> = useCallback(
    (changes) => {
      for (const ch of changes.getByType("position")) {
        if (ch.position) {
          const nx = Math.round(ch.position.x);
          const ny = Math.round(ch.position.y);
          moveArtboardLocal(ch.id, nx, ny);
          if (ch.dragging === false) {
            void studioApi.invoke("artboard.update", { artboard: ch.id, x: nx, y: ny }).catch(() => {});
          }
        }
      }
    },
    [moveArtboardLocal],
  );

  const handleMoveEnd = useCallback(
    (_evt: unknown, vp: Viewport) => {
      syncingFromFlowRef.current = true;
      setCamera({ x: vp.x, y: vp.y, scale: vp.zoom });
    },
    [setCamera],
  );

  const firstStep = summary?.next_recommended_steps?.[0] ?? null;
  const hasAnyBoards = (snapshot?.artboards.length ?? 0) > 0;
  const showEmpty = !projectId || !hasAnyBoards;
  const awaitingSnapshot = Boolean(projectId) && !snapshot;
  const awaitingSummary = Boolean(projectId) && !summary;
  const projectName = snapshot?.project.name ?? projects.find((p) => p.id === projectId)?.name ?? "";
  const isOfflineDemo = Boolean(catalog) && catalog?.provider !== "api" && catalog?.intelligence === "mock";
  const showStageEmpty = Boolean(projectId) && hasAnyBoards && visibleBoards.length === 0;

  const STAGE_EMPTY: Record<Exclude<StageKey, "all">, { hint: string; cta: string; act: () => void }> = {
    explore: {
      hint: "还没有视觉方向候选。先发散 3 个正交方向，挑选并锚定为 StyleDNA。",
      cta: "开始方向探索",
      act: () => setModal({ type: "explore" }),
    },
    prototype: {
      hint: "还没有页面原型。按站点地图把核心页面生成到 4K 流程表并自动切割。",
      cta: "生成页面原型",
      act: () => setModal({ type: "prototype" }),
    },
    system: {
      hint: "还没有设计系统规范板。聚合已锚定的页面，提炼组件、色板与排版规范。",
      cta: "生成设计系统",
      act: () => setModal({ type: "system", referenceArtboardIds: selectedIds.slice(0, 4) }),
    },
    assets: {
      hint: "还没有独立素材或教学图。从当前风格生成透明素材与说明图。",
      cta: "生成素材 / 教学图",
      act: () => setModal({ type: "assets" }),
    },
  };
  const stageEmpty = stage === "all" ? null : STAGE_EMPTY[stage];

  const handleRunFirstStep = async () => {
    if (!firstStep || awaitingSnapshot || awaitingSummary) return;
    const label = OP_LABELS[firstStep.operation] ?? firstStep.operation;
    try {
      setBusy(`${label}…`);
      await studioApi.invoke(firstStep.operation, firstStep.payload);
      await loadSnapshot();
      const nextStage = OPERATION_STAGE[firstStep.operation];
      if (nextStage) setStage(nextStage);
      fitCanvas();
      toast.success(`${label} 已完成`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleGuidedStart = async () => {
    try {
      setBusy("正在沿质量门禁自动推进：架构 → 风格 → 原型 → 状态 → 交付…");
      const res = await guidedStart(
        "面向城市跑步与力量训练者的极简专业运动与体能教练 APP，核心功能是今日运动圆环、一键开跑与多周力量课程",
      );
      toast.success(`已沿门禁完成 ${res.steps} 步，可在「就绪度」中查看剩余缺口`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <main aria-label="无限画布" data-testid="studio-canvas" className="relative w-full h-full overflow-hidden bg-[var(--bg-canvas)]">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={NODE_TYPES}
        onNodesChange={handleNodesChange}
        onMoveEnd={handleMoveEnd}
        onPaneClick={() => setSelectedIds([])}
        minZoom={CanvasEngine.MIN_SCALE}
        maxZoom={CanvasEngine.MAX_SCALE}
        defaultViewport={{ x: camera.x, y: camera.y, zoom: camera.scale }}
        panOnScroll
        selectionOnDrag
        selectionKeyCode="Shift"
        proOptions={{ hideAttribution: true }}
      >
        {uiPrefs.canvas_grid === "dots" && (
          <Background variant={BackgroundVariant.Dots} gap={22} size={1.2} color="var(--bg-dot)" />
        )}
        <Controls position="bottom-left" showInteractive={false} className="!mb-16 !ml-3 max-sm:!hidden" />
        {uiPrefs.show_minimap && (
          <MiniMap
            position="bottom-right"
            pannable
            zoomable
            nodeColor={(n) => {
              const kind = (n.data as ArtboardNodeData | undefined)?.board?.kind;
              return (kind && KIND_META[kind]?.color) || "#94a3b8";
            }}
            className="!mb-16 !mr-3 max-md:!hidden !bg-[var(--bg-panel)]"
          />
        )}

        {!showEmpty && (
          <Panel position="top-left" className="!mt-[70px] !ml-3 flex items-center gap-2">
            {flows.length > 0 && (
              <div className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl bg-[var(--bg-panel)] backdrop-blur-md border border-[var(--border)] shadow-xs">
                <GitBranch className="w-3.5 h-3.5 text-indigo-600 shrink-0" />
                <select
                  aria-label="流程透镜"
                  data-testid="canvas-flow-lens"
                  value={activeFlowId}
                  onChange={(e) => setActiveFlowId(e.target.value)}
                  className="bg-transparent text-xs font-medium text-[var(--text)] outline-none cursor-pointer max-w-[200px]"
                >
                  <option value="">画布全景（全部画板）</option>
                  {flows.map((f) => (
                    <option key={f.id} value={f.id}>
                      [{f.priority}] {f.name} ({f.transitions.length}步)
                    </option>
                  ))}
                </select>
              </div>
            )}
            <button
              type="button"
              data-testid="canvas-pin-mode"
              onClick={() => setPinMode((v) => !v)}
              className={
                pinMode
                  ? "inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl bg-indigo-600 text-white text-xs font-semibold shadow-xs cursor-pointer"
                  : "inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl bg-[var(--bg-panel)] hover:bg-[var(--bg-hover)] border border-[var(--border)] text-[var(--text)] text-xs font-medium shadow-xs cursor-pointer"
              }
              title="开启后直接点击画板图片任意位置记录空间评审意见"
            >
              <MessageSquarePlus className="w-3.5 h-3.5" />
              {pinMode ? "批注中（点击画板落点）" : "画布批注"}
            </button>
            {staleCount > 0 && (
              <button
                type="button"
                data-testid="canvas-recompile-stale"
                onClick={() => void handleRecompileStale()}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl bg-amber-50/95 hover:bg-amber-100 border border-amber-300 text-amber-900 text-xs font-semibold shadow-xs transition-colors cursor-pointer"
                title="检测到上游 StyleDNA、蓝图、业务块或设计决策变更，点击仅增量重编受影响画板"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                {staleCount} 张过期 · 增量重编
              </button>
            )}
          </Panel>
        )}
      </ReactFlow>

      {/* Stage Empty State */}
      {showStageEmpty && (
        <div className="absolute inset-0 z-20 flex items-center justify-center pointer-events-none">
          <div
            data-testid="stage-empty"
            className="pointer-events-auto max-w-[400px] w-[88vw] rounded-2xl bg-[var(--bg-panel)] backdrop-blur-xl border border-[var(--border)] shadow-[var(--shadow-float)] p-6 text-center space-y-3"
          >
            <h2 className="text-[15px] font-bold text-[var(--text)]">
              {stage === "all" ? "当前视图暂无画板" : STAGE_TITLES[stage]}
            </h2>
            <p className="text-xs text-[var(--text-muted)] leading-relaxed">
              {stageEmpty?.hint ?? "切换到其它阶段或点击下方工具栏生成新画板。"}
            </p>
            <div className="flex items-center justify-center gap-2 pt-1">
              {stageEmpty && (
                <Button variant="primary" size="sm" onClick={stageEmpty.act}>
                  {stageEmpty.cta}
                </Button>
              )}
              <Button variant="secondary" size="sm" onClick={() => setStage("all")}>
                查看全景
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Empty Canvas Welcome */}
      {showEmpty && (
        <div className="absolute inset-0 z-20 flex items-center justify-center pointer-events-none">
          <div
            data-testid="empty-canvas"
            className="pointer-events-auto max-w-[440px] w-[90vw] rounded-2xl bg-[var(--bg-panel)] backdrop-blur-xl border border-[var(--border)] shadow-[var(--shadow-float)] p-7 text-center space-y-4"
          >
            <div className="w-12 h-12 rounded-2xl bg-gradient-to-br from-indigo-600 to-violet-600 text-white inline-flex items-center justify-center shadow-sm">
              <Compass className="w-6 h-6" />
            </div>
            <div className="space-y-1.5">
              <h1 className="text-lg font-bold text-[var(--text)]">
                {projectId
                  ? `${projectName ? `${projectName} · ` : ""}${awaitingSnapshot ? "正在载入画布…" : "画布已就绪"}`
                  : "FlowDraft Studio"}
              </h1>
              <p className="text-[13px] text-[var(--text-muted)] leading-relaxed">
                {projectId
                  ? awaitingSnapshot
                    ? "正在读取项目画布与门禁状态…"
                    : awaitingSummary
                      ? "门禁摘要暂不可用，请点击「就绪度与下一步」重试。"
                      : firstStep
                        ? firstStep.reason
                        : "所有门禁已通过。点击下方生成可点击原型交付包，或按 ⌘K 召唤 Design Copilot 继续迭代。"
                  : "一句话梳理产品架构与站点地图，4K 大画布发散方向、锚定 StyleDNA、生成可点击原型与透明素材。"}
              </p>
            </div>
            <div className="flex items-center justify-center gap-2.5 pt-1">
              {projectId ? (
                <>
                  <Button
                    variant="primary"
                    disabled={!firstStep || awaitingSnapshot || awaitingSummary}
                    onClick={() => void handleRunFirstStep()}
                  >
                    <Sparkles className="w-4 h-4" />
                    {firstStep
                      ? (OP_LABELS[firstStep.operation] ?? firstStep.operation)
                      : awaitingSnapshot || awaitingSummary
                        ? "载入中…"
                        : "查看就绪度"}
                  </Button>
                  <Button variant="secondary" onClick={() => setModal({ type: "readiness" })}>
                    就绪度与下一步
                  </Button>
                </>
              ) : (
                <>
                  <Button variant="primary" onClick={() => setModal({ type: "create-project" })}>
                    <Sparkles className="w-4 h-4" />
                    AI 一句话立项
                  </Button>
                  {isOfflineDemo && (
                    <Button variant="secondary" onClick={() => void handleGuidedStart()}>
                      按门禁一键跑通示例
                    </Button>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </main>
  );
}

export function InfiniteCanvas() {
  return (
    <ReactFlowProvider>
      <InfiniteCanvasInner />
    </ReactFlowProvider>
  );
}
