import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import * as Dialog from "@radix-ui/react-dialog";
import {
  Compass,
  Eye,
  GitBranch,
  Layers,
  LayoutGrid,
  Map as MapIcon,
  Minus,
  Play,
  Plus,
  Settings,
  SlidersHorizontal,
  Sparkles,
  Upload,
  Menu,
  CircleCheck,
  Download,
  ExternalLink,
} from "lucide-react";
import { useRef } from "react";
import { toast } from "sonner";
import { STAGE_TABS } from "@/domain/constants";
import type { PrototypeExportResult, StageKey } from "@/domain/types";
import { Button } from "@/components/ui/Button";
import { Badge } from "@/components/ui/Badge";
import { cn } from "@/lib/cn";
import { studioApi } from "@/services/StudioApiClient";
import { useStudioStore } from "@/store/studioStore";

const COMPACT_STAGE_LABELS: Record<StageKey, string> = {
  explore: "探索",
  prototype: "原型",
  system: "系统",
  assets: "素材",
  all: "全景",
};

/**
 * Responsive tiers (single row, no overflowing flex children):
 *  - < lg         : brand icon · project picker · compact stage select · (sm+) readiness + play · tool sheet
 *  - lg–xl        : adds sitemap + full desktop tool group
 *  - xl+          : adds StyleDNA pill (project picker widens)
 *  - min-[1400px] : segmented stage tabs replace <select> with compact labels (探索 / 原型 / 系统 / 素材 / 全景)
 *  - min-[1840px] : full stage labels + button text labels + engine badge
 */
export function TopBar() {
  const fileRef = useRef<HTMLInputElement>(null);
  const {
    catalog,
    projects,
    projectId,
    snapshot,
    summary,
    stage,
    camera,
    showSheets,
    showProtoLinks,
    sitemapOpen,
    vaultOpen,
    selectProject,
    setStage,
    setModal,
    setSitemapOpen,
    setVaultOpen,
    setBusy,
    loadSnapshot,
    fitCanvas,
    setCamera,
    toggleSheets,
    toggleProtoLinks,
    openPrototypePlayer,
    selectedIds,
  } = useStudioStore();

  const activeStyle = snapshot?.styles.find((s) => s.id === snapshot.project.active_style_id);
  const readiness = summary?.readiness ?? null;
  const stageLabel: Record<string, string> = {
    architecture: "架构",
    style: "风格",
    prototype: "原型",
    states: "状态",
    delivery: "交付",
    complete: "完成",
  };
  const pageCount = snapshot?.pages.length || snapshot?.project.product_spec?.site_map?.length || 0;
  const assetCount = snapshot?.assets.length || 0;
  const deliverables = summary?.deliverables ?? [];
  const kindLabel: Record<string, string> = { prototype: "原型交付包", assets: "素材包", sprite: "精灵图" };

  const handleExportPrototype = async () => {
    if (!projectId) return;
    try {
      setBusy("正在导出离线可点击原型交付包...");
      const res = await studioApi.invoke<PrototypeExportResult>("prototype.export", { project: projectId });
      await loadSnapshot();
      setModal({ type: "export-deliverable", result: res });
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleAutoLayout = async () => {
    if (!projectId) return;
    try {
      setBusy("正在按设计阶段与父子状态自动整理画布...");
      const res = await studioApi.invoke<{ updated_count: number }>("studio.layout", {
        project: projectId,
        stage: "all",
      });
      await loadSnapshot();
      fitCanvas();
      toast.success(`已整理 ${res.updated_count} 个画板坐标`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleUpload = async (file: File) => {
    if (!projectId) {
      toast.error("请先创建或选择项目");
      return;
    }
    try {
      setBusy("正在导入参考图...");
      await studioApi.uploadReference(projectId, file);
      await loadSnapshot();
      toast.success(`已导入参考图「${file.name}」`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const readinessTone = (c: number) =>
    c >= 100 ? "bg-emerald-500 text-white" : c >= 40 ? "bg-indigo-600 text-white" : "bg-slate-700 text-white";

  // Consolidated workspace sheet shown below lg: every secondary tool stays reachable on narrow windows.
  const toolSheet = (
    <Dialog.Root>
      <Dialog.Trigger asChild>
        <Button variant="ghost" size="icon" className="lg:hidden shrink-0" aria-label="更多工作区工具" title="工作区工具">
          <Menu className="w-4 h-4" />
        </Button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-slate-900/35" />
        <Dialog.Content
          aria-label="工作区工具"
          className="fixed inset-x-2 bottom-2 z-50 flex max-h-[82dvh] flex-col rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] shadow-[var(--shadow-float)] outline-none sm:inset-x-auto sm:right-3.5 sm:top-[72px] sm:bottom-auto sm:w-[340px] sm:max-h-[calc(100dvh-96px)]"
        >
          <div className="flex shrink-0 items-center justify-between border-b border-[var(--border)] px-4 py-3">
            <Dialog.Title className="text-sm font-semibold text-[var(--text)]">工作区工具</Dialog.Title>
            <Dialog.Close asChild>
              <Button variant="ghost" size="icon" aria-label="关闭">
                <Plus className="rotate-45" />
              </Button>
            </Dialog.Close>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-2 py-2">
            <div className="px-2 pb-1 pt-1 text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-dim)]">导航</div>
            <Dialog.Close asChild>
              <button type="button" onClick={() => { setVaultOpen(false); setSitemapOpen(!sitemapOpen); }} className="flex w-full items-center gap-3 rounded-lg px-2 py-2.5 text-left text-[13px] text-[var(--text)] hover:bg-[var(--bg-hover)] cursor-pointer">
                <MapIcon className="h-4 w-4 text-[var(--text-muted)]" />产品架构与站点地图 <Badge>{pageCount}</Badge>
              </button>
            </Dialog.Close>
            <Dialog.Close asChild>
              <button type="button" onClick={() => { setSitemapOpen(false); setVaultOpen(false); setModal({ type: "readiness" }); }} className="flex w-full items-center gap-3 rounded-lg px-2 py-2.5 text-left text-[13px] text-[var(--text)] hover:bg-[var(--bg-hover)] cursor-pointer">
                <CircleCheck className="h-4 w-4 text-[var(--text-muted)]" />就绪度与下一步 <Badge tone={readiness?.completion === 100 ? "ok" : "accent"}>{readiness ? `${readiness.completion}%` : "—"}</Badge>
              </button>
            </Dialog.Close>
            <Dialog.Close asChild>
              <button type="button" onClick={() => { setSitemapOpen(false); setVaultOpen(false); void openPrototypePlayer(selectedIds[0] ?? null); }} className="flex w-full items-center gap-3 rounded-lg px-2 py-2.5 text-left text-[13px] text-[var(--text)] hover:bg-[var(--bg-hover)] cursor-pointer">
                <Play className="h-4 w-4 text-[var(--text-muted)]" />原型演示
              </button>
            </Dialog.Close>
            <Dialog.Close asChild>
              <button type="button" onClick={() => { setSitemapOpen(false); setVaultOpen(false); setModal({ type: "style-tokens" }); }} className="flex w-full items-center gap-3 rounded-lg px-2 py-2.5 text-left text-[13px] text-[var(--text)] hover:bg-[var(--bg-hover)] cursor-pointer">
                <SlidersHorizontal className="h-4 w-4 text-[var(--text-muted)]" /><span className="min-w-0 flex-1 truncate">风格与 Design Tokens{activeStyle ? ` · ${activeStyle.name}` : ""}</span>
              </button>
            </Dialog.Close>
            <Dialog.Close asChild>
              <button type="button" onClick={() => { setSitemapOpen(false); setVaultOpen(!vaultOpen); }} className="flex w-full items-center gap-3 rounded-lg px-2 py-2.5 text-left text-[13px] text-[var(--text)] hover:bg-[var(--bg-hover)] cursor-pointer">
                <Layers className="h-4 w-4 text-[var(--text-muted)]" />素材库与交付导出 <Badge>{assetCount}</Badge>
              </button>
            </Dialog.Close>

            <div className="mx-2 my-1.5 h-px bg-[var(--border)]" />
            <div className="px-2 pb-1 pt-1 text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-dim)]">操作</div>
            <Dialog.Close asChild>
              <button type="button" disabled={!projectId} onClick={() => void handleExportPrototype()} className="flex w-full items-center gap-3 rounded-lg px-2 py-2.5 text-left text-[13px] text-[var(--text)] hover:bg-[var(--bg-hover)] cursor-pointer disabled:opacity-50">
                <Download className="h-4 w-4 text-indigo-600" />导出原型交付包 <Badge tone={deliverables.length > 0 ? "ok" : "neutral"}>{deliverables.length}</Badge>
              </button>
            </Dialog.Close>
            <Dialog.Close asChild>
              <button type="button" disabled={!projectId} onClick={() => void handleAutoLayout()} className="flex w-full items-center gap-3 rounded-lg px-2 py-2.5 text-left text-[13px] text-[var(--text)] hover:bg-[var(--bg-hover)] cursor-pointer disabled:opacity-50">
                <LayoutGrid className="h-4 w-4 text-[var(--text-muted)]" />整理画布
              </button>
            </Dialog.Close>
            <Dialog.Close asChild>
              <button type="button" disabled={!projectId} onClick={() => fileRef.current?.click()} className="flex w-full items-center gap-3 rounded-lg px-2 py-2.5 text-left text-[13px] text-[var(--text)] hover:bg-[var(--bg-hover)] cursor-pointer disabled:opacity-50">
                <Upload className="h-4 w-4 text-[var(--text-muted)]" />上传本地参考图
              </button>
            </Dialog.Close>

            <div className="mx-2 my-1.5 h-px bg-[var(--border)]" />
            <div className="px-2 pb-1 pt-1 text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-dim)]">视图与缩放</div>
            <Dialog.Close asChild>
              <button type="button" onClick={toggleProtoLinks} className="flex w-full items-center justify-between gap-3 rounded-lg px-2 py-2.5 text-left text-[13px] text-[var(--text)] hover:bg-[var(--bg-hover)] cursor-pointer">
                <span className="flex items-center gap-3"><GitBranch className="h-4 w-4 text-blue-600" />原型跳转连线</span>
                <Badge tone={showProtoLinks ? "ok" : "neutral"}>{showProtoLinks ? "开" : "关"}</Badge>
              </button>
            </Dialog.Close>
            <Dialog.Close asChild>
              <button type="button" onClick={toggleSheets} className="flex w-full items-center justify-between gap-3 rounded-lg px-2 py-2.5 text-left text-[13px] text-[var(--text)] hover:bg-[var(--bg-hover)] cursor-pointer">
                <span className="flex items-center gap-3"><Eye className="h-4 w-4 text-indigo-600" />4K 合图原稿</span>
                <Badge tone={showSheets ? "ok" : "neutral"}>{showSheets ? "开" : "关"}</Badge>
              </button>
            </Dialog.Close>
            <div className="flex items-center gap-1 px-2 py-2">
              <Button variant="secondary" size="icon" aria-label="缩小" title="缩小" onClick={() => setCamera({ ...camera, scale: Math.max(0.12, camera.scale / 1.15) })}>
                <Minus className="w-3.5 h-3.5" />
              </Button>
              <Button variant="secondary" size="sm" className="flex-1 justify-center tabular-nums" title="适应画布" onClick={fitCanvas}>
                {Math.round(camera.scale * 100)}% · 适应画布
              </Button>
              <Button variant="secondary" size="icon" aria-label="放大" title="放大" onClick={() => setCamera({ ...camera, scale: Math.min(4.0, camera.scale * 1.15) })}>
                <Plus className="w-3.5 h-3.5" />
              </Button>
            </div>
            <Dialog.Close asChild>
              <button type="button" onClick={() => { setSitemapOpen(false); setVaultOpen(false); setModal({ type: "settings" }); }} className="flex w-full items-center gap-3 rounded-lg px-2 py-2.5 text-left text-[13px] text-[var(--text)] hover:bg-[var(--bg-hover)] cursor-pointer">
                <Settings className="h-4 w-4 text-[var(--text-muted)]" />工作区设置与主题
              </button>
            </Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );

  return (
    <header aria-label="工作区工具栏" data-testid="studio-toolbar" className="fixed top-3 left-3.5 right-3.5 h-[52px] z-40 flex items-center justify-between gap-2 px-3 bg-[var(--bg-panel)] backdrop-blur-xl border border-[var(--border)] rounded-[14px] shadow-[var(--shadow-float)]">
      {/* Left: Brand, Project Picker, SiteMap, StyleDNA */}
      <div className="flex min-w-0 flex-1 items-center gap-2">
        <div className="flex shrink-0 items-center gap-2 font-bold text-[14px] tracking-tight text-[var(--text)] pr-1">
          <div className="h-7 w-7 rounded-lg bg-indigo-600 text-white inline-flex items-center justify-center shadow-xs">
            <Compass className="w-4 h-4" />
          </div>
          <span className="hidden xl:inline">FlowDraft</span>
        </div>

        <div className="hidden lg:block w-px h-4 bg-[var(--border-strong)] shrink-0" />

        <div className="flex min-w-0 max-w-[210px] flex-1 items-center gap-1 lg:max-w-none lg:flex-none">
          <select
            aria-label="切换项目"
            value={projectId ?? ""}
            onChange={(e) => void selectProject(e.target.value || null)}
            title={projects.find((p) => p.id === projectId)?.name ?? "切换项目"}
            className="h-8 min-w-0 w-full flex-1 truncate rounded-lg border border-[var(--border)] bg-[var(--bg-elevated)] px-2.5 text-[12.5px] font-semibold text-[var(--text)] outline-none focus:border-[var(--accent)] cursor-pointer lg:w-[126px] lg:flex-none xl:w-[146px] min-[1840px]:w-[168px]"
          >
            {projects.length === 0 ? (
              <option value="">暂无项目</option>
            ) : (
              projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.platform})
                </option>
              ))
            )}
          </select>
          <Button
            variant="ghost"
            size="icon"
            className="shrink-0"
            title="新建产品项目（AI 一句话梳理架构）"
            aria-label="新建产品项目"
            onClick={() => setModal({ type: "create-project" })}
          >
            <Plus className="w-4 h-4" />
          </Button>
        </div>

        <Button
          variant="ghost"
          size="sm"
          className="hidden md:inline-flex shrink-0"
          active={sitemapOpen}
          title="站点地图与产品架构 (SiteMap & ProductSpec)"
          aria-label="站点地图"
          onClick={() => setSitemapOpen(!sitemapOpen)}
        >
          <MapIcon className="w-3.5 h-3.5" />
          <span className={"hidden min-[1840px]:inline"}>站点地图</span>
          <Badge tone={pageCount > 0 ? "accent" : "neutral"}>{pageCount}</Badge>
        </Button>

        <button
          type="button"
          onClick={() => setModal({ type: "style-tokens" })}
          title="查看或 VLM 提炼结构化 Design Tokens"
          className={cn(
            "hidden xl:inline-flex shrink-0 items-center gap-1.5 h-8 px-2.5 max-w-[148px] rounded-full border text-xs font-medium transition cursor-pointer",
            activeStyle
              ? "bg-emerald-50/90 border-emerald-200/90 text-emerald-800 hover:bg-emerald-100/70"
              : "bg-[var(--bg-elevated)] border-[var(--border)] text-[var(--text-muted)] hover:bg-[var(--bg-hover)]",
          )}
        >
          <span
            className={cn(
              "w-2 h-2 rounded-full shrink-0",
              activeStyle ? "bg-emerald-500" : "bg-slate-400",
            )}
          />
          <span className="max-w-[84px] truncate">
            {activeStyle ? (activeStyle.tokens ? `${activeStyle.name} · Tokens` : activeStyle.name) : "未锚定风格"}
          </span>
          {activeStyle && activeStyle.palette.length > 0 && (
            <span className="flex items-center -space-x-1 ml-0.5 shrink-0">
              {activeStyle.palette.slice(0, 4).map((hex) => (
                <span
                  key={hex}
                  className="w-3 h-3 rounded-full border border-white shadow-2xs"
                  style={{ background: hex }}
                />
              ))}
            </span>
          )}
        </button>
      </div>

      {/* Center: Stage Tabs (compact labels at 1400px+, full labels at 1840px+) */}
      <nav
        aria-label="画布分区"
        className="hidden min-[1400px]:flex items-center gap-0.5 p-1 rounded-xl bg-[var(--bg-elevated)] border border-[var(--border)] shrink-0"
      >
        {STAGE_TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            title={t.label}
            onClick={() => setStage(t.key)}
            className={cn(
              "px-2.5 py-1 rounded-lg text-xs font-medium transition cursor-pointer whitespace-nowrap",
              stage === t.key
                ? "bg-[var(--bg-panel-solid)] text-[var(--text)] shadow-xs font-semibold"
                : "text-[var(--text-muted)] hover:text-[var(--text)]",
            )}
          >
            <span className="min-[1840px]:hidden">{COMPACT_STAGE_LABELS[t.key]}</span>
            <span className="hidden min-[1840px]:inline">{t.label}</span>
          </button>
        ))}
      </nav>

      {/* Compact stage switcher below 1400px so canvas stages stay reachable without crowding the bar */}
      <select
        aria-label="切换画布分区"
        title="切换画布分区"
        value={stage}
        onChange={(e) => setStage(e.target.value as StageKey)}
        className="min-[1400px]:hidden h-8 w-[118px] shrink-0 truncate rounded-lg border border-[var(--border)] bg-[var(--bg-elevated)] px-2 text-[12px] font-semibold text-[var(--text)] outline-none focus:border-[var(--accent)] cursor-pointer"
      >
        {STAGE_TABS.map((t) => (
          <option key={t.key} value={t.key}>
            {t.label}
          </option>
        ))}
      </select>

      {/* Right (desktop, lg+): Readiness, Delivery, Primary Play, Auto-layout, View Menu, Vault, Zoom, Engine */}
      <div className="hidden items-center gap-1 shrink-0 lg:flex">
        {readiness && (
          <button
            type="button"
            data-testid="readiness-pill"
            onClick={() => setModal({ type: "readiness" })}
            title="项目就绪度：五道质量门禁与可执行的下一步"
            className="group inline-flex items-center gap-2 h-8 pl-1.5 pr-2.5 rounded-full border border-[var(--border)] bg-[var(--bg-elevated)] hover:bg-[var(--bg-panel-solid)] hover:border-[var(--border-strong)] transition cursor-pointer"
          >
            <span
              className={cn(
                "relative inline-flex items-center justify-center h-5 min-w-5 px-1 rounded-full text-[9px] font-bold tabular-nums",
                readinessTone(readiness.completion),
              )}
            >
              {readiness.completion}
            </span>
            <span className="text-[11.5px] font-semibold text-[var(--text)] hidden md:inline">
              {stageLabel[readiness.current_stage] ?? "就绪度"}
            </span>
            <span className="hidden lg:block h-1 w-10 rounded-full bg-[var(--bg-subtle)] overflow-hidden">
              <span
                className="block h-full rounded-full bg-gradient-to-r from-indigo-500 to-emerald-500 transition-all"
                style={{ width: `${readiness.completion}%` }}
              />
            </span>
          </button>
        )}
        {projectId && (
          <DropdownMenu.Root>
            <DropdownMenu.Trigger asChild>
              <Button
                variant="ghost"
                size="sm"
                title="交付中心：原型 / 素材导出记录"
                aria-label="交付中心"
                className="max-sm:px-2"
                data-testid="delivery-menu"
              >
                <Download className="w-3.5 h-3.5" />
                <span className={"hidden min-[1840px]:inline"}>交付</span>
                <Badge tone={deliverables.length > 0 ? "ok" : "neutral"}>{deliverables.length}</Badge>
              </Button>
            </DropdownMenu.Trigger>
            <DropdownMenu.Portal>
              <DropdownMenu.Content
                align="end"
                sideOffset={8}
                className="z-50 w-[272px] rounded-xl border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] p-1.5 shadow-[var(--shadow-float)] text-xs"
              >
                <div className="px-2.5 pt-1 pb-1.5 text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-dim)]">
                  最近交付
                </div>
                {deliverables.length === 0 ? (
                  <div className="px-2.5 py-2 text-[11.5px] text-[var(--text-muted)]">
                    暂无交付记录。完成门禁后一键导出原型或素材包。
                  </div>
                ) : (
                  [...deliverables].reverse().slice(0, 5).map((d) => (
                    <DropdownMenu.Item key={d.id} asChild>
                      <a
                        href={d.url ?? "#"}
                        target="_blank"
                        rel="noreferrer"
                        className="flex items-center gap-2 px-2.5 py-2 rounded-lg hover:bg-[var(--bg-hover)] cursor-pointer outline-none"
                      >
                        <span className="w-6 h-6 rounded-md bg-indigo-50 text-indigo-600 inline-flex items-center justify-center shrink-0">
                          <Download className="w-3 h-3" />
                        </span>
                        <span className="flex-1 min-w-0">
                          <span className="block text-[12px] font-medium text-[var(--text)] truncate">
                            {kindLabel[d.kind] ?? d.kind}
                          </span>
                          <span className="block text-[10.5px] text-[var(--text-dim)]">
                            {d.export_id} · {new Date(d.created_at).toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })}
                          </span>
                        </span>
                        <ExternalLink className="w-3 h-3 text-[var(--text-dim)] shrink-0" />
                      </a>
                    </DropdownMenu.Item>
                  ))
                )}
                <DropdownMenu.Separator className="my-1 h-px bg-[var(--border)]" />
                <DropdownMenu.Item
                  onSelect={() => void handleExportPrototype()}
                  className="flex items-center gap-2 px-2.5 py-2 rounded-lg hover:bg-[var(--bg-hover)] cursor-pointer outline-none text-[var(--text)]"
                >
                  <Download className="w-3.5 h-3.5 text-indigo-600" />
                  导出原型交付包
                </DropdownMenu.Item>
                <DropdownMenu.Item
                  onSelect={() => setModal({ type: "readiness" })}
                  className="flex items-center gap-2 px-2.5 py-2 rounded-lg hover:bg-[var(--bg-hover)] cursor-pointer outline-none text-[var(--text)]"
                >
                  <CircleCheck className="w-3.5 h-3.5 text-emerald-600" />
                  查看就绪度与下一步
                </DropdownMenu.Item>
              </DropdownMenu.Content>
            </DropdownMenu.Portal>
          </DropdownMenu.Root>
        )}

        <Button
          variant="proto"
          size="sm"
          title="启动可点击交互原型演示器"
          aria-label="原型演示"
          className="max-sm:px-2"
          onClick={() => void openPrototypePlayer(selectedIds[0] ?? null)}
        >
          <Play className="w-3.5 h-3.5 fill-current" />
          <span className="hidden md:inline">原型演示</span>
        </Button>

        <Button
          variant="ghost"
          size="sm"
          title="按阶段与父子状态自动整理画布"
          aria-label="整理画布"
          className="max-sm:px-2"
          onClick={() => void handleAutoLayout()}
        >
          <LayoutGrid className="w-3.5 h-3.5" />
          <span className={"hidden min-[1840px]:inline"}>整理画布</span>
        </Button>

        {/* Consolidated View & Import Menu */}
        <DropdownMenu.Root>
          <DropdownMenu.Trigger asChild>
            <Button variant="ghost" size="sm" title="画布显示与导入选项" aria-label="视图选项">
              <SlidersHorizontal className="w-3.5 h-3.5" />
              <span className={"hidden min-[1840px]:inline"}>视图</span>
            </Button>
          </DropdownMenu.Trigger>
          <DropdownMenu.Portal>
            <DropdownMenu.Content
              align="end"
              sideOffset={8}
              className="z-50 min-w-[190px] rounded-xl border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] p-1.5 shadow-[var(--shadow-float)] text-xs"
            >
              <DropdownMenu.Item
                onSelect={toggleProtoLinks}
                className="flex items-center justify-between px-2.5 py-2 rounded-lg hover:bg-[var(--bg-hover)] cursor-pointer outline-none"
              >
                <span className="flex items-center gap-2 text-[var(--text)]">
                  <GitBranch className="w-3.5 h-3.5 text-blue-600" />
                  原型跳转连线
                </span>
                <Badge tone={showProtoLinks ? "ok" : "neutral"}>{showProtoLinks ? "开" : "关"}</Badge>
              </DropdownMenu.Item>
              <DropdownMenu.Item
                onSelect={toggleSheets}
                className="flex items-center justify-between px-2.5 py-2 rounded-lg hover:bg-[var(--bg-hover)] cursor-pointer outline-none"
              >
                <span className="flex items-center gap-2 text-[var(--text)]">
                  <Eye className="w-3.5 h-3.5 text-indigo-600" />
                  4K 合图原稿
                </span>
                <Badge tone={showSheets ? "ok" : "neutral"}>{showSheets ? "开" : "关"}</Badge>
              </DropdownMenu.Item>
              <DropdownMenu.Separator className="my-1 h-px bg-[var(--border)]" />
              <DropdownMenu.Item
                onSelect={() => fileRef.current?.click()}
                className="flex items-center gap-2 px-2.5 py-2 rounded-lg hover:bg-[var(--bg-hover)] cursor-pointer outline-none text-[var(--text)]"
              >
                <Upload className="w-3.5 h-3.5 text-slate-600" />
                上传本地参考图...
              </DropdownMenu.Item>
            </DropdownMenu.Content>
          </DropdownMenu.Portal>
        </DropdownMenu.Root>

        <Button
          variant="ghost"
          size="sm"
          active={vaultOpen}
          aria-label="素材库"
          className="max-sm:px-2"
          onClick={() => setVaultOpen(!vaultOpen)}
        >
          <Layers className="w-3.5 h-3.5" />
          <span className={"hidden min-[1840px]:inline"}>素材库</span>
          <Badge tone={assetCount > 0 ? "warn" : "neutral"}>{assetCount}</Badge>
        </Button>

        {/* Zoom Cluster */}
        <div className="hidden sm:flex items-center rounded-lg border border-[var(--border)] bg-[var(--bg-elevated)] p-0.5">
          <button
            type="button"
            title="缩小"
            onClick={() => setCamera({ ...camera, scale: Math.max(0.12, camera.scale / 1.15) })}
            className="h-7 w-7 inline-flex items-center justify-center rounded-md text-[var(--text-muted)] hover:bg-[var(--bg-panel-solid)] hover:text-[var(--text)] cursor-pointer"
          >
            <Minus className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            title="适应画布"
            onClick={fitCanvas}
            className="px-2 h-7 text-[11.5px] font-semibold text-[var(--text-muted)] hover:text-[var(--text)] cursor-pointer tabular-nums"
          >
            {Math.round(camera.scale * 100)}%
          </button>
          <button
            type="button"
            title="放大"
            onClick={() => setCamera({ ...camera, scale: Math.min(4.0, camera.scale * 1.15) })}
            className="h-7 w-7 inline-flex items-center justify-center rounded-md text-[var(--text-muted)] hover:bg-[var(--bg-panel-solid)] hover:text-[var(--text)] cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
          </button>
        </div>

        {catalog && (
          <span
            title={`生图引擎: ${catalog.provider} (${catalog.model}) | 智能引擎: ${catalog.intelligence_model}`}
            className={cn(
              "hidden min-[1840px]:inline-flex items-center gap-1 px-2 py-1 rounded-full text-[11px] font-semibold border",
              catalog.provider === "api"
                ? "bg-indigo-50 text-indigo-700 border-indigo-200/80 dark:bg-indigo-950/60 dark:text-indigo-300 dark:border-indigo-500/30"
                : "bg-[var(--bg-subtle)] text-[var(--text-muted)] border-[var(--border)]",
            )}
          >
            <Sparkles className="w-3 h-3" />
            {catalog.provider === "api" ? "4K API" : "Mock"}
          </span>
        )}

        <Button
          variant="ghost"
          size="icon"
          aria-label="工作区设置"
          data-testid="open-settings-btn"
          title="工作区设置与主题 (⌘,)"
          onClick={() => setModal({ type: "settings" })}
        >
          <Settings className="w-4 h-4" />
        </Button>
      </div>

      {/* Right (compact, < lg): readiness ring + primary play + workspace sheet */}
      <div className="flex items-center gap-1 shrink-0 lg:hidden">
        {readiness && (
          <button
            type="button"
            data-testid="readiness-pill-compact"
            onClick={() => setModal({ type: "readiness" })}
            title={`项目就绪度 ${readiness.completion}%：五道质量门禁与可执行的下一步`}
            aria-label={`项目就绪度 ${readiness.completion}%`}
            className="hidden sm:inline-flex h-8 w-8 items-center justify-center rounded-full border border-[var(--border)] bg-[var(--bg-elevated)] cursor-pointer"
          >
            <span className={cn("inline-flex h-6 min-w-6 px-1 items-center justify-center rounded-full text-[10px] font-bold tabular-nums", readinessTone(readiness.completion))}>
              {readiness.completion}
            </span>
          </button>
        )}
        {projectId && (
          <Button
            variant="proto"
            size="icon"
            aria-label="原型演示"
            title="启动可点击交互原型演示器"
            className="hidden sm:inline-flex"
            onClick={() => void openPrototypePlayer(selectedIds[0] ?? null)}
          >
            <Play className="w-3.5 h-3.5 fill-current" />
          </Button>
        )}
        {toolSheet}
      </div>

      <input
        ref={fileRef}
        type="file"
        accept="image/*"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (file) void handleUpload(file);
        }}
      />
    </header>
  );
}
