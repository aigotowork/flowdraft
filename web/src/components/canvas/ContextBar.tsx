import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import {
  Archive,
  CheckCircle2,
  Component,
  GitCompareArrows,
  GitFork,
  Info,
  Layers,
  LayoutTemplate,
  MessageSquarePlus,
  MoreHorizontal,
  Play,
  ScanSearch,
  Scissors,
  ShieldCheck,
  Sparkles,
  Wand2,
  X,
  Zap,
} from "lucide-react";
import { toast } from "sonner";
import type { FlowAuditReport } from "@/domain/types";
import { Button } from "@/components/ui/Button";
import { studioApi } from "@/services/StudioApiClient";
import { useStudioStore } from "@/store/studioStore";

export function ContextBar() {
  const {
    projectId,
    snapshot,
    selectedIds,
    setSelectedIds,
    setModal,
    setBusy,
    setVaultOpen,
    loadSnapshot,
    openPrototypePlayer,
  } = useStudioStore();

  if (!snapshot || selectedIds.length === 0) return null;

  // Multi-select cross-page bar
  if (selectedIds.length >= 2) {
    const handleAudit = async () => {
      if (!projectId) return;
      try {
        setBusy(`VLM 正在跨页审计 ${selectedIds.length} 张画板的一致性与流程连贯性...`);
        const res = await studioApi.invoke<{ report: FlowAuditReport }>("ai.audit_flow", {
          project: projectId,
          artboards: selectedIds.slice(0, 6),
        });
        setModal({ type: "audit-report", report: res.report });
      } catch (err) {
        toast.error(err instanceof Error ? err.message : String(err));
      } finally {
        setBusy(null);
      }
    };

    const handleBatchAction = async (action: "analyze" | "archive") => {
      if (!projectId) return;
      try {
        setBusy(action === "analyze" ? `正在批量 VLM 解析 ${selectedIds.length} 页热区...` : `正在批量归档 ${selectedIds.length} 张画板...`);
        const res = await studioApi.invoke<{ count: number }>("artboard.batch", {
          project: projectId,
          artboards: selectedIds.slice(0, 12),
          action,
        });
        setSelectedIds([]);
        await loadSnapshot();
        toast.success(`已完成 ${res.count} 张画板的批量${action === "analyze" ? "解析" : "归档"}`);
      } catch (err) {
        toast.error(err instanceof Error ? err.message : String(err));
      } finally {
        setBusy(null);
      }
    };

    return (
      <div className="fixed top-[74px] left-1/2 -translate-x-1/2 z-35 flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-[var(--bg-panel)] backdrop-blur-xl border border-indigo-200 shadow-[var(--shadow-float)]">
        <span className="text-xs font-semibold text-indigo-700 px-1.5 whitespace-nowrap">
          已多选 {selectedIds.length} 页
        </span>
        <div className="w-px h-4 bg-[var(--border-strong)] mx-0.5" />
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setModal({ type: "prototype", referenceArtboardIds: selectedIds.slice(0, 4) })}
        >
          <LayoutTemplate className="w-3.5 h-3.5 text-blue-600" />
          参考画新页
        </Button>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setModal({ type: "batch-transform", artboardIds: selectedIds.slice(0, 4) })}
        >
          <Zap className="w-3.5 h-3.5 text-violet-600" />
          批量统一变换
        </Button>
        <Button variant="ghost" size="sm" onClick={() => void handleAudit()}>
          <ShieldCheck className="w-3.5 h-3.5 text-violet-600" />
          跨页审计
        </Button>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setModal({ type: "system", referenceArtboardIds: selectedIds.slice(0, 4) })}
        >
          <Component className="w-3.5 h-3.5 text-emerald-600" />
          聚合系统
        </Button>

        <DropdownMenu.Root>
          <DropdownMenu.Trigger asChild>
            <Button variant="ghost" size="icon" title="更多批量操作">
              <MoreHorizontal className="w-4 h-4" />
            </Button>
          </DropdownMenu.Trigger>
          <DropdownMenu.Portal>
            <DropdownMenu.Content
              align="end"
              sideOffset={6}
              className="z-50 min-w-[160px] rounded-xl border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] p-1.5 shadow-[var(--shadow-float)] text-xs"
            >
              <DropdownMenu.Item
                onSelect={() => void handleBatchAction("analyze")}
                className="flex items-center gap-2 px-2.5 py-2 rounded-lg hover:bg-[var(--bg-hover)] cursor-pointer outline-none"
              >
                <ScanSearch className="w-3.5 h-3.5 text-indigo-600" />
                批量解析热区
              </DropdownMenu.Item>
              <DropdownMenu.Item
                onSelect={() => void handleBatchAction("archive")}
                className="flex items-center gap-2 px-2.5 py-2 rounded-lg hover:bg-red-50 text-red-700 cursor-pointer outline-none"
              >
                <Archive className="w-3.5 h-3.5" />
                批量归档
              </DropdownMenu.Item>
            </DropdownMenu.Content>
          </DropdownMenu.Portal>
        </DropdownMenu.Root>

        <Button variant="ghost" size="icon" title="取消多选" onClick={() => setSelectedIds([])}>
          <X className="w-3.5 h-3.5" />
        </Button>
      </div>
    );
  }

  // Single-select artboard bar
  const board = snapshot.artboards.find((b) => b.id === selectedIds[0]);
  if (!board) return null;

  const boardPage = board.page_id ? snapshot.pages.find((p) => p.id === board.page_id) ?? null : null;
  const comparableVersions = snapshot.artboards.filter((b) => {
    if (b.id === board.id || b.kind === "state") return false;
    if (board.page_id && b.page_id === board.page_id) return true;
    if (board.parent_id && (b.id === board.parent_id || b.parent_id === board.parent_id)) return true;
    if (b.parent_id === board.id) return true;
    return false;
  });

  const handleOpenCompare = () => {
    const primaryId = boardPage?.primary_artboard_id ?? null;
    if (primaryId && primaryId !== board.id) {
      setModal({ type: "version-compare", pageId: board.page_id, leftBoardId: primaryId, rightBoardId: board.id });
      return;
    }
    const preferredRight =
      comparableVersions.find((v) => v.status === "candidate") ??
      comparableVersions.find((v) => v.id === board.parent_id) ??
      comparableVersions[0];
    setModal({
      type: "version-compare",
      pageId: board.page_id,
      leftBoardId: board.id,
      rightBoardId: preferredRight?.id ?? null,
    });
  };

  const handleAdopt = async () => {
    try {
      setBusy(`正在将「${board.name}」设为页面主版本并重绑原型跳转...`);
      const res = await studioApi.invoke<{ page: { name: string }; retargeted_links: number }>("page.adopt", {
        artboard: board.id,
        approve: false,
      });
      await loadSnapshot();
      toast.success(`已采纳为「${res.page.name}」主版本，重绑 ${res.retargeted_links} 条热区`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleAnchor = async () => {
    if (!projectId) return;
    try {
      setBusy("正在锚定风格 DNA 并用 VLM 提炼 DesignTokens...");
      await studioApi.invoke("studio.anchor", {
        project: projectId,
        artboard: board.id,
        name: `${board.name} 风格`,
        analyze: true,
      });
      await loadSnapshot();
      toast.success("已锚定 Style DNA 并提取结构化 DesignTokens");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleMatting = async () => {
    try {
      setBusy("正在执行本地去背...");
      await studioApi.invoke("studio.matting", { artboard: board.id });
      await loadSnapshot();
      setVaultOpen(true);
      toast.success("已生成透明 PNG 并加入素材库");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="fixed top-[74px] left-1/2 -translate-x-1/2 z-35 flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-[var(--bg-panel)] backdrop-blur-xl border border-[var(--border-strong)] shadow-[var(--shadow-float)]">
      <span className="text-xs font-semibold text-[var(--text)] px-1.5 max-w-[140px] truncate" title={board.name}>
        {board.name}
      </span>
      <div className="w-px h-4 bg-[var(--border-strong)] mx-0.5" />

      <Button
        variant="ghost"
        size="sm"
        onClick={() => setModal({ type: "semantic", boardId: board.id, autoAnalyzeIfMissing: true })}
      >
        <ScanSearch className="w-3.5 h-3.5 text-violet-600" />
        视觉解析
      </Button>
      <Button variant="ghost" size="sm" onClick={() => setModal({ type: "states", board })}>
        <Layers className="w-3.5 h-3.5 text-violet-600" />
        扩展状态
      </Button>
      <Button variant="ghost" size="sm" onClick={() => setModal({ type: "review-pin", board })}>
        <MessageSquarePlus className="w-3.5 h-3.5 text-rose-600" />
        批注迭代
      </Button>
      <Button variant="ghost" size="sm" onClick={() => void openPrototypePlayer(board.id)}>
        <Play className="w-3.5 h-3.5 text-blue-600" />
        预览
      </Button>
      <Button variant="ghost" size="sm" onClick={() => void handleAdopt()}>
        <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
        主版本
      </Button>
      {comparableVersions.length > 0 && (
        <Button variant="ghost" size="sm" onClick={handleOpenCompare}>
          <GitCompareArrows className="w-3.5 h-3.5 text-indigo-600" />
          A/B 对比
        </Button>
      )}

      <DropdownMenu.Root>
        <DropdownMenu.Trigger asChild>
          <Button variant="ghost" size="icon" title="更多画板操作">
            <MoreHorizontal className="w-4 h-4" />
          </Button>
        </DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content
            align="end"
            sideOffset={6}
            className="z-50 min-w-[175px] rounded-xl border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] p-1.5 shadow-[var(--shadow-float)] text-xs"
          >
            <DropdownMenu.Item
              onSelect={() => void handleAnchor()}
              className="flex items-center gap-2 px-2.5 py-2 rounded-lg hover:bg-[var(--bg-hover)] cursor-pointer outline-none"
            >
              <Sparkles className="w-3.5 h-3.5 text-indigo-600" />
              锚定为风格 DNA
            </DropdownMenu.Item>
            <DropdownMenu.Item
              onSelect={() => setModal({ type: "explore", parentBoard: board })}
              className="flex items-center gap-2 px-2.5 py-2 rounded-lg hover:bg-[var(--bg-hover)] cursor-pointer outline-none"
            >
              <GitFork className="w-3.5 h-3.5 text-indigo-600" />
              沿此画板裂变探索
            </DropdownMenu.Item>
            <DropdownMenu.Item
              onSelect={() => setModal({ type: "system", referenceArtboardIds: [board.id] })}
              className="flex items-center gap-2 px-2.5 py-2 rounded-lg hover:bg-[var(--bg-hover)] cursor-pointer outline-none"
            >
              <Component className="w-3.5 h-3.5 text-emerald-600" />
              提炼设计系统板
            </DropdownMenu.Item>
            <DropdownMenu.Separator className="my-1 h-px bg-[var(--border)]" />
            <DropdownMenu.Item
              onSelect={() => setModal({ type: "extract", board })}
              className="flex items-center gap-2 px-2.5 py-2 rounded-lg hover:bg-[var(--bg-hover)] cursor-pointer outline-none"
            >
              <Scissors className="w-3.5 h-3.5 text-amber-600" />
              智能视觉切割
            </DropdownMenu.Item>
            <DropdownMenu.Item
              onSelect={() => void handleMatting()}
              className="flex items-center gap-2 px-2.5 py-2 rounded-lg hover:bg-[var(--bg-hover)] cursor-pointer outline-none"
            >
              <Wand2 className="w-3.5 h-3.5 text-amber-600" />
              本地透明去背
            </DropdownMenu.Item>
            <DropdownMenu.Separator className="my-1 h-px bg-[var(--border)]" />
            <DropdownMenu.Item
              onSelect={() => setModal({ type: "inspect", board })}
              className="flex items-center gap-2 px-2.5 py-2 rounded-lg hover:bg-[var(--bg-hover)] cursor-pointer outline-none"
            >
              <Info className="w-3.5 h-3.5 text-slate-500" />
              Prompt 与语义元数据
            </DropdownMenu.Item>
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
    </div>
  );
}
