import { ArrowLeft, ExternalLink, GitBranch, Home, Layers, ScanSearch, ScrollText, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { artboardImageUrl } from "@/domain/constants";
import type { Artboard, Page, PrototypeExportResult, PrototypeLink, UserFlow } from "@/domain/types";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { studioApi } from "@/services/StudioApiClient";
import { useStudioStore } from "@/store/studioStore";

const OVERLAY_SURFACES = new Set(["modal", "bottom_sheet", "drawer"]);

function stateDisplayLabel(board: Artboard): string {
  const metaState = board.metadata?.state;
  if (typeof metaState === "string" && metaState.trim()) {
    return metaState.trim();
  }
  if (board.name.includes(" · ")) {
    return board.name.split(" · ").pop()?.trim() || board.name;
  }
  return board.name;
}

function resolveFlowSteps(flow: UserFlow, pages: Page[], primaryScreens: Artboard[]) {
  const pageIds: string[] = [];
  const pushPid = (pid: string | null | undefined) => {
    if (pid && !pageIds.includes(pid)) pageIds.push(pid);
  };
  pushPid(flow.entry_page_id);
  const sorted = [...(flow.transitions ?? [])].sort((a, b) => (a.order_index ?? 0) - (b.order_index ?? 0));
  for (const tr of sorted) {
    pushPid(tr.source_page_id);
    pushPid(tr.target_page_id);
  }
  return pageIds.map((pageId) => {
    const page = pages.find((p) => p.id === pageId) ?? null;
    const board =
      primaryScreens.find(
        (b) => (page?.primary_artboard_id && b.id === page.primary_artboard_id) || b.page_id === pageId,
      ) ?? null;
    return {
      pageId,
      name: page?.name ?? board?.name ?? pageId,
      artboardId: board?.id ?? null,
    };
  });
}

export function PrototypePlayer() {
  const [showHotspots, setShowHotspots] = useState(true);
  const [activeFlowId, setActiveFlowId] = useState<string>("");
  const [overlayId, setOverlayId] = useState<string | null>(null);
  const scrollViewportRef = useRef<HTMLDivElement>(null);
  const {
    projectId,
    snapshot,
    proto,
    closePrototypePlayer,
    navigatePrototype,
    prototypeBack,
    prototypeHome,
    openPrototypePlayer,
    setBusy,
    setModal,
    loadSnapshot,
  } = useStudioStore();

  const list = proto.screens;
  const current = list.find((b) => b.id === proto.currentId) ?? list[0] ?? null;
  const pages = snapshot?.pages ?? [];
  const flows = snapshot?.flows ?? [];

  const primaryScreens = useMemo(() => {
    const primaries = list.filter((b) => b.kind !== "state");
    return primaries.length > 0 ? primaries : list;
  }, [list]);

  const activePrimary = useMemo(() => {
    if (!current) return null;
    if (current.kind !== "state") return current;
    return (
      primaryScreens.find(
        (b) => b.id === current.parent_id || (Boolean(current.page_id) && b.page_id === current.page_id),
      ) ?? null
    );
  }, [current, primaryScreens]);

  const statesByPrimaryId = useMemo(() => {
    const map = new Map<string, Artboard[]>();
    for (const p of primaryScreens) {
      const matched = list.filter(
        (b) => b.kind === "state" && (b.parent_id === p.id || (Boolean(p.page_id) && b.page_id === p.page_id)),
      );
      if (matched.length > 0) map.set(p.id, matched);
    }
    return map;
  }, [list, primaryScreens]);

  const currentStates = activePrimary ? statesByPrimaryId.get(activePrimary.id) ?? [] : [];
  const activeFlow = useMemo(() => flows.find((f) => f.id === activeFlowId) ?? null, [flows, activeFlowId]);
  const activeFlowSteps = useMemo(
    () => (activeFlow ? resolveFlowSteps(activeFlow, pages, primaryScreens) : []),
    [activeFlow, pages, primaryScreens],
  );
  const overlayBoard = useMemo(
    () => (overlayId ? list.find((b) => b.id === overlayId) ?? null : null),
    [list, overlayId],
  );

  const getSurfaceType = (board: Artboard | null): string => {
    if (!board) return "screen";
    const boundPage = board.page_id
      ? pages.find((p) => p.id === board.page_id)
      : pages.find((p) => p.primary_artboard_id === board.id);
    return boundPage?.blueprint?.surface_type || "screen";
  };

  useEffect(() => {
    scrollViewportRef.current?.scrollTo({ top: 0 });
  }, [current?.id]);

  useEffect(() => {
    if (!proto.open) {
      setOverlayId(null);
      setActiveFlowId("");
    }
  }, [proto.open]);

  useEffect(() => {
    if (!proto.open || !overlayId) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        setOverlayId(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [proto.open, overlayId]);

  if (!proto.open || !current) return null;

  const links = proto.links.filter((l) => l.source_artboard_id === current.id);
  const overlayLinks = overlayBoard ? proto.links.filter((l) => l.source_artboard_id === overlayBoard.id) : [];
  const overlaySurface = getSurfaceType(overlayBoard);
  const currentPage = current.page_id ? pages.find((p) => p.id === current.page_id) ?? null : null;
  const aspectRatio = current.height / Math.max(1, current.width);
  const isScrollPage = aspectRatio > 1.85 || currentPage?.extent === "scroll";
  const isMobileFrame = (snapshot?.project.platform ?? "mobile") === "mobile" || current.width < current.height;
  const hasFlowBar = Boolean(activeFlow && activeFlowSteps.length > 0);
  const hasStateBar = Boolean(activePrimary && currentStates.length > 0);

  const handleHotspotClick = (l: PrototypeLink, sourceBoard: Artboard) => {
    if (l.target_artboard_id) {
      const targetBoard = list.find((b) => b.id === l.target_artboard_id) ?? null;
      if (l.transition === "modal" || OVERLAY_SURFACES.has(getSurfaceType(targetBoard))) {
        setOverlayId(l.target_artboard_id);
      } else {
        setOverlayId(null);
        navigatePrototype(l.target_artboard_id, true);
      }
    } else {
      const name = l.target_screen_name || "新页面";
      closePrototypePlayer();
      setModal({
        type: "prototype",
        initialScreens: [
          { name, brief: `由「${sourceBoard.name}」的「${l.label}」跳转进入的目标页面`, extent: "viewport" },
        ],
      });
      toast.info(`「${name}」尚未生成，已预填生成表单`);
    }
  };

  const handleBack = () => {
    if (overlayId) {
      setOverlayId(null);
      return;
    }
    prototypeBack();
  };

  const handleHome = () => {
    setOverlayId(null);
    prototypeHome();
  };

  const handleSelectFlow = (flowId: string) => {
    setActiveFlowId(flowId);
    setOverlayId(null);
    if (!flowId) return;
    const flow = flows.find((f) => f.id === flowId);
    if (!flow) return;
    const steps = resolveFlowSteps(flow, pages, primaryScreens);
    const firstReady = steps.find((st) => st.artboardId);
    if (firstReady?.artboardId && firstReady.artboardId !== current.id) {
      navigatePrototype(firstReady.artboardId, true);
    }
  };

  const handleAnalyzeCurrent = async () => {
    try {
      setBusy("VLM 正在解析当前页可点击热区...");
      await studioApi.invoke("ai.analyze_artboard", { artboard: current.id, sync_links: true });
      await loadSnapshot();
      await openPrototypePlayer(current.id);
      toast.success("当前页热区已解析并激活");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleExport = async () => {
    if (!projectId) return;
    try {
      setBusy("正在打包离线可点击原型 HTML、CSS Tokens 与交付 JSON...");
      const result = await studioApi.invoke<PrototypeExportResult>("prototype.export", {
        project: projectId,
        entry_artboard: proto.entryId,
      });
      closePrototypePlayer();
      setModal({ type: "export-deliverable", result });
      toast.success("离线原型与研发交付包已生成");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const renderHotspotLayer = (boardLinks: PrototypeLink[], sourceBoard: Artboard) => (
    <div className="absolute inset-0">
      {boardLinks.map((l) => (
        <button
          key={l.id}
          type="button"
          title={`${l.label} → ${l.target_screen_name || (l.target_artboard_id ? "跳转" : "待生成")}`}
          style={{
            left: `${l.x_pct}%`,
            top: `${l.y_pct}%`,
            width: `${l.w_pct}%`,
            height: `${l.h_pct}%`,
          }}
          onClick={(e) => {
            e.stopPropagation();
            handleHotspotClick(l, sourceBoard);
          }}
          className={cn(
            "absolute rounded transition cursor-pointer group",
            showHotspots
              ? l.target_artboard_id
                ? "border-2 border-blue-400/80 bg-blue-500/18 hover:bg-blue-500/30"
                : "border-2 border-dashed border-amber-400/90 bg-amber-500/18 hover:bg-amber-500/30"
              : "hover:bg-blue-500/15",
          )}
        >
          <span className="opacity-0 group-hover:opacity-100 pointer-events-none absolute -top-7 left-1/2 -translate-x-1/2 px-2 py-0.5 rounded bg-slate-900/95 text-[11px] text-white whitespace-nowrap shadow">
            {l.label} → {l.target_screen_name || "跳转"}
          </span>
        </button>
      ))}
    </div>
  );

  const hotspotLayer = renderHotspotLayer(links, current);

  const overlayLayer = overlayBoard ? (
    <div
      data-testid="prototype-overlay"
      onClick={() => setOverlayId(null)}
      className={cn(
        "absolute inset-0 z-20 bg-slate-950/72 backdrop-blur-[3px] flex p-3 transition",
        overlaySurface === "bottom_sheet"
          ? "items-end justify-center"
          : overlaySurface === "drawer"
            ? "items-center justify-start"
            : "items-center justify-center",
      )}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="relative max-w-[92%] max-h-[88%] rounded-xl overflow-hidden shadow-2xl border border-white/20 bg-slate-950"
      >
        <button
          type="button"
          aria-label="关闭弹层"
          data-testid="prototype-overlay-close"
          onClick={() => setOverlayId(null)}
          className="absolute top-2 right-2 z-30 w-6 h-6 rounded-full bg-slate-900/85 border border-white/20 text-slate-100 hover:bg-slate-800 flex items-center justify-center cursor-pointer"
        >
          <X className="w-3.5 h-3.5" />
        </button>
        <img
          src={artboardImageUrl(overlayBoard.id, overlayBoard.created_at)}
          alt={overlayBoard.name}
          className="block max-w-full max-h-[calc(100vh-260px)] w-auto h-auto object-contain"
        />
        {renderHotspotLayer(overlayLinks, overlayBoard)}
      </div>
    </div>
  ) : null;

  const stageMaxHeightClass =
    hasFlowBar && hasStateBar
      ? "max-h-[calc(100vh-286px)]"
      : hasFlowBar || hasStateBar
        ? "max-h-[calc(100vh-248px)]"
        : "max-h-[calc(100vh-190px)]";

  const scrollHeightClass =
    hasFlowBar && hasStateBar
      ? "h-[min(calc(100vh-286px),720px)]"
      : hasFlowBar || hasStateBar
        ? "h-[min(calc(100vh-248px),760px)]"
        : "h-[min(calc(100vh-196px),780px)]";

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="可交互原型演示"
      data-testid="prototype-player"
      className="fixed inset-0 z-50 flex flex-col bg-slate-950/92 backdrop-blur-md text-white"
    >
      {/* Player Topbar */}
      <div className="h-14 px-4 flex items-center justify-between border-b border-white/10 bg-slate-900/80">
        <div className="flex items-center gap-2 min-w-0">
          <Button
            variant="ghost"
            size="sm"
            className="text-slate-200 hover:bg-white/10 hover:text-white"
            disabled={proto.history.length === 0 && !overlayId}
            onClick={handleBack}
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            返回
          </Button>
          <Button
            variant="ghost"
            size="sm"
            className="text-slate-200 hover:bg-white/10 hover:text-white"
            onClick={handleHome}
          >
            <Home className="w-3.5 h-3.5" />
            入口页
          </Button>
          <span className="font-semibold text-sm pl-1 truncate">{current.name}</span>
          <Badge tone="accent">{links.length} 热区</Badge>
          {isScrollPage && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-white/10 text-[11px] text-slate-200 shrink-0">
              <ScrollText className="w-3 h-3 text-indigo-300" />
              长页滚动
            </span>
          )}
          {proto.unresolved.length > 0 && (
            <Badge tone="warn">{proto.unresolved.length} 个跳转目标待补</Badge>
          )}
        </div>

        <div className="flex items-center gap-2">
          {flows.length > 0 && (
            <label className="inline-flex items-center gap-1.5 text-xs text-slate-300">
              <GitBranch className="w-3.5 h-3.5 text-indigo-300 shrink-0" />
              <select
                aria-label="流程演练"
                data-testid="prototype-flow-select"
                value={activeFlowId}
                onChange={(e) => handleSelectFlow(e.target.value)}
                className="h-7 max-w-[180px] rounded-md border border-white/15 bg-slate-800/90 px-2 text-xs text-slate-100 outline-none hover:bg-slate-800 cursor-pointer"
              >
                <option value="">自由浏览</option>
                {flows.map((f) => (
                  <option key={f.id} value={f.id}>
                    [{f.priority || "P1"}] {f.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="flex items-center gap-1.5 text-xs text-slate-300 cursor-pointer mr-1">
            <input
              type="checkbox"
              checked={showHotspots}
              onChange={(e) => setShowHotspots(e.target.checked)}
              className="accent-indigo-500"
            />
            显示热区
          </label>
          <Button
            variant="ghost"
            size="sm"
            className="text-slate-200 hover:bg-white/10 hover:text-white"
            onClick={() => void handleAnalyzeCurrent()}
          >
            <ScanSearch className="w-3.5 h-3.5" />
            解析当前页热区
          </Button>
          <Button
            variant="ghost"
            size="sm"
            className="text-slate-200 hover:bg-white/10 hover:text-white"
            onClick={() => void handleExport()}
          >
            <ExternalLink className="w-3.5 h-3.5" />
            导出离线原型
          </Button>
          <Button variant="primary" size="sm" onClick={closePrototypePlayer}>
            <X className="w-3.5 h-3.5" />
            退出
          </Button>
        </div>
      </div>

      {/* Stage */}
      <div className="flex-1 flex flex-col items-center justify-center gap-2.5 p-5 overflow-hidden">
        {/* UserFlow step path bar */}
        {hasFlowBar && activeFlow && (
          <div
            data-testid="prototype-flow-bar"
            className="inline-flex items-center gap-1.5 max-w-full overflow-x-auto px-2.5 py-1.5 rounded-full border border-indigo-400/25 bg-slate-900/90 shadow-lg"
          >
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-indigo-500/20 text-[11px] font-medium text-indigo-200 shrink-0">
              {activeFlow.priority || "P1"}
            </span>
            {activeFlowSteps.map((st, idx) => {
              const activeId = overlayBoard?.id ?? activePrimary?.id ?? current.id;
              const isStepActive = Boolean(st.artboardId && st.artboardId === activeId);
              return (
                <div key={st.pageId} className="inline-flex items-center gap-1.5 shrink-0">
                  {idx > 0 && <span className="text-[11px] text-slate-500">→</span>}
                  <button
                    type="button"
                    onClick={() => {
                      if (st.artboardId) {
                        setOverlayId(null);
                        navigatePrototype(st.artboardId, true);
                      } else {
                        toast.info(`步骤页面「${st.name}」尚未生成`);
                      }
                    }}
                    className={cn(
                      "px-2.5 py-0.5 rounded-full text-xs transition shrink-0 cursor-pointer",
                      isStepActive
                        ? "bg-indigo-500 text-white shadow-xs"
                        : st.artboardId
                          ? "text-slate-300 hover:bg-white/10 hover:text-white"
                          : "text-slate-500 border border-dashed border-white/15 hover:text-slate-300",
                    )}
                  >
                    {st.name}
                  </button>
                </div>
              );
            })}
            <button
              type="button"
              aria-label="退出流程演练"
              onClick={() => setActiveFlowId("")}
              className="ml-0.5 p-0.5 rounded-full text-slate-400 hover:bg-white/10 hover:text-white cursor-pointer shrink-0"
            >
              <X className="w-3 h-3" />
            </button>
          </div>
        )}

        {/* In-page state switcher */}
        {hasStateBar && activePrimary && (
          <div
            data-testid="prototype-state-switcher"
            className="inline-flex items-center gap-1.5 max-w-full overflow-x-auto px-2.5 py-1.5 rounded-full border border-white/15 bg-slate-900/85 shadow-lg"
          >
            <span className="inline-flex items-center gap-1 text-[11px] text-slate-400 px-1 shrink-0">
              <Layers className="w-3 h-3 text-violet-300" />
              页面状态
            </span>
            <button
              type="button"
              onClick={() => {
                setOverlayId(null);
                navigatePrototype(activePrimary.id, false);
              }}
              className={cn(
                "px-2.5 py-1 rounded-full text-xs font-medium transition shrink-0 cursor-pointer",
                current.id === activePrimary.id
                  ? "bg-indigo-500 text-white shadow-xs"
                  : "text-slate-300 hover:bg-white/10 hover:text-white",
              )}
            >
              默认
            </button>
            {currentStates.map((st) => (
              <button
                key={st.id}
                type="button"
                onClick={() => {
                  setOverlayId(null);
                  navigatePrototype(st.id, false);
                }}
                className={cn(
                  "px-2.5 py-1 rounded-full text-xs font-medium transition shrink-0 cursor-pointer",
                  current.id === st.id
                    ? "bg-violet-500 text-white shadow-xs"
                    : "text-slate-300 hover:bg-white/10 hover:text-white",
                )}
              >
                {stateDisplayLabel(st)}
              </button>
            ))}
          </div>
        )}

        {isScrollPage ? (
          <div className="relative">
            <div
              ref={scrollViewportRef}
              data-testid="prototype-scroll-viewport"
              className={cn(
                "relative rounded-2xl overflow-y-auto overflow-x-hidden shadow-2xl border border-white/15 bg-black",
                scrollHeightClass,
                isMobileFrame ? "w-[min(390px,88vw)]" : "w-[min(1080px,90vw)]",
              )}
            >
              <div className="relative w-full">
                <img
                  src={artboardImageUrl(current.id, current.created_at)}
                  alt={current.name}
                  className="block w-full h-auto"
                />
                {hotspotLayer}
              </div>
            </div>
            {overlayLayer}
          </div>
        ) : (
          <div className="relative max-h-full max-w-full rounded-2xl overflow-hidden shadow-2xl border border-white/15 bg-black">
            <img
              src={artboardImageUrl(current.id, current.created_at)}
              alt={current.name}
              className={cn("block w-auto object-contain", stageMaxHeightClass)}
            />
            {hotspotLayer}
            {overlayLayer}
          </div>
        )}
      </div>

      {/* Filmstrip: Primary pages only */}
      <div className="h-20 px-4 flex items-center gap-2 overflow-x-auto border-t border-white/10 bg-slate-900/80">
        {primaryScreens.map((b) => {
          const stateCount = statesByPrimaryId.get(b.id)?.length ?? 0;
          const isActive = activePrimary ? b.id === activePrimary.id : b.id === current.id;
          return (
            <button
              key={b.id}
              type="button"
              onClick={() => {
                setOverlayId(null);
                navigatePrototype(b.id, true);
              }}
              className={cn(
                "h-14 px-2 rounded-lg border flex items-center gap-2 shrink-0 transition cursor-pointer",
                isActive
                  ? "border-indigo-400 bg-indigo-500/25 text-white"
                  : "border-white/10 bg-white/5 text-slate-300 hover:bg-white/10",
              )}
            >
              <img src={artboardImageUrl(b.id, b.created_at)} alt={b.name} className="h-10 w-8 object-cover rounded" />
              <div className="flex flex-col items-start min-w-0">
                <span className="text-xs max-w-[110px] truncate">{b.name}</span>
                {stateCount > 0 && (
                  <span className="text-[10px] text-violet-300/90">{stateCount} 个状态</span>
                )}
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}
