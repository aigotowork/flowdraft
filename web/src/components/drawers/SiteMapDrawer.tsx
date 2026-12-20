import {
  AlertTriangle,
  ArrowRight,
  Boxes,
  Check,
  CheckCircle2,
  Crosshair,
  FileText,
  GitCompareArrows,
  Loader2,
  MessageSquarePlus,
  Plus,
  ScanSearch,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { normalizeStateKey } from "@/domain/constants";
import type { Artboard, DesignBlock, DesignReview, LintReport, Page, ScreenExtent, UserFlow } from "@/domain/types";

type DrawerTab = "pages" | "flows" | "blocks" | "concepts";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { studioApi } from "@/services/StudioApiClient";
import { useStudioStore } from "@/store/studioStore";

interface PageView {
  page: Page;
  primary: Artboard | null;
  candidates: Artboard[];
  otherVersions: Artboard[];
  states: Artboard[];
  coveredRequired: number;
}

function stateKey(board: Artboard): string {
  const meta = board.metadata as { state?: unknown } | undefined;
  const raw = meta?.state ?? board.name.split(" · ").pop() ?? "";
  return normalizeStateKey(raw);
}

function buildPageViews(pages: Page[], artboards: Artboard[]): PageView[] {
  const byId = new Map(artboards.map((b) => [b.id, b]));
  return pages.map((page) => {
    const primary = page.primary_artboard_id ? byId.get(page.primary_artboard_id) ?? null : null;
    const candidates = artboards.filter(
      (b) =>
        b.page_id === page.id &&
        b.kind === "screen" &&
        b.status === "candidate" &&
        (!primary || b.parent_id === primary.id),
    );
    const otherVersions = artboards.filter(
      (b) => b.page_id === page.id && b.kind !== "state" && (!primary || b.id !== primary.id),
    );
    const states = artboards.filter(
      (b) =>
        b.kind === "state" &&
        b.status !== "archived" &&
        ((primary && b.parent_id === primary.id) || b.page_id === page.id),
    );
    const have = new Set(states.map(stateKey));
    const coveredRequired = page.required_states.filter((s) => have.has(normalizeStateKey(s))).length;
    return { page, primary, candidates, otherVersions, states, coveredRequired };
  });
}

export function SiteMapDrawer() {
  const {
    projectId,
    snapshot,
    summary,
    selectedIds,
    sitemapOpen,
    setSitemapOpen,
    setModal,
    setBusy,
    loadSnapshot,
    focusArtboard,
  } = useStudioStore();
  const [acting, setActing] = useState<string | null>(null);
  const [tab, setTab] = useState<DrawerTab>("pages");
  const [lintReport, setLintReport] = useState<LintReport | null>(null);
  const [linting, setLinting] = useState(false);
  const [showBlockForm, setShowBlockForm] = useState(false);
  const [blockName, setBlockName] = useState("");
  const [blockEntities, setBlockEntities] = useState("");
  const [blockSlots, setBlockSlots] = useState("");
  const [blockRules, setBlockRules] = useState("");
  const [bindSelectedBoard, setBindSelectedBoard] = useState(true);
  const [reviewSummary, setReviewSummary] = useState("");
  const [reviewKind, setReviewKind] = useState<"decision" | "directive" | "critique" | "preference">("decision");

  const pages = snapshot?.pages ?? [];
  const artboards = snapshot?.artboards ?? [];
  const flows: UserFlow[] = snapshot?.flows ?? [];
  const blocks: DesignBlock[] = snapshot?.blocks ?? [];
  const reviews: DesignReview[] = snapshot?.reviews ?? [];
  const openReviews = reviews.filter((r) => r.status === "open");
  const selectedBoard = selectedIds.length === 1 ? artboards.find((b) => b.id === selectedIds[0]) ?? null : null;
  const spec = snapshot?.project.product_spec ?? null;
  const domainEntities = spec?.domain_entities ?? [];
  const navShells = spec?.navigation_shells ?? [];
  const glossary = spec?.glossary ?? [];
  const conceptCount = domainEntities.length + navShells.length + glossary.length + openReviews.length;
  const pageById = new Map(pages.map((p) => [p.id, p]));
  const views = buildPageViews(pages, artboards);
  const designedCount = views.filter((v) => v.primary).length;
  const pendingCount = views.reduce((n, v) => n + v.candidates.length, 0);
  const stateCovered = views.filter(
    (v) => v.primary && v.page.required_states.length > 0 && v.coveredRequired >= v.page.required_states.length,
  ).length;
  const statePages = views.filter((v) => v.primary && v.page.required_states.length > 0).length;
  const grouped = new Map<string, PageView[]>();
  for (const v of views) {
    const mod = v.page.module || "核心模块";
    const arr = grouped.get(mod) ?? [];
    arr.push(v);
    grouped.set(mod, arr);
  }

  const run = async (key: string, label: string, fn: () => Promise<void>) => {
    if (acting) return;
    setActing(key);
    setBusy(label);
    try {
      await fn();
      await loadSnapshot();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setActing(null);
      setBusy(null);
    }
  };

  const handlePlanSiteMap = () => {
    if (!projectId) return;
    void run("plan", "AI 信息架构师正在梳理完整站点地图...", async () => {
      const res = await studioApi.invoke<{ sitemap?: { nodes?: unknown[] } }>("ai.plan_sitemap", {
        project: projectId,
        sync_to_project: true,
      });
      toast.success(`站点地图已更新，共 ${res.sitemap?.nodes?.length ?? 0} 个页面节点`);
    });
  };

  const unresolvedTargets = summary?.prototype.unresolved_screens ?? [];
  const handleResolveTargets = () => {
    if (!projectId || unresolvedTargets.length === 0) return;
    void run("resolve_targets", "正在为缺失的跳转目标补建页面...", async () => {
      const res = await studioApi.invoke<{ created_pages: Array<{ name: string }> }>("prototype.link_resolve", {
        project: projectId,
        mode: "create_pages",
        targets: unresolvedTargets.slice(0, 8),
      });
      toast.success(`已补建 ${res.created_pages.length} 个目标页面，可在站点地图中生成原型`);
    });
  };

  const handleAdopt = (view: PageView, candidate: Artboard) => {
    void run(`adopt_${candidate.id}`, `正在采纳「${candidate.name}」为「${view.page.name}」主版本...`, async () => {
      await studioApi.invoke("page.adopt", { artboard: candidate.id, page: view.page.id });
      toast.success(`已采纳为「${view.page.name}」主版本，关联热区已自动重绑`);
    });
  };

  const handleReview = (board: Artboard) => {
    if (board.semantic) {
      setModal({ type: "semantic", boardId: board.id });
      return;
    }
    void run(`analyze_${board.id}`, `VLM 正在解析「${board.name}」的热区与设计质量...`, async () => {
      await studioApi.invoke("ai.analyze_artboard", { artboard: board.id, sync_links: true });
      toast.success(`「${board.name}」已完成视觉解析并同步热区`);
    });
  };

  const handleLint = async () => {
    if (!projectId || linting) return;
    setLinting(true);
    try {
      const report = await studioApi.invoke<LintReport>("design.lint", { project: projectId });
      setLintReport(report);
      if (report.passed && report.warning_count === 0) {
        toast.success("静态校验通过，未发现结构问题");
      } else if (report.passed) {
        toast.info(`静态校验通过，${report.warning_count} 条警告`);
      } else {
        toast.warning(`发现 ${report.error_count} 个错误、${report.warning_count} 条警告`);
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setLinting(false);
    }
  };

  const focusPage = (pageId: string | null | undefined) => {
    if (!pageId) return;
    const page = pageById.get(pageId);
    if (page?.primary_artboard_id) {
      focusArtboard(page.primary_artboard_id);
    } else if (page) {
      toast.info(`页面「${page.name}」尚未生成主画板`);
    }
  };

  const handleCreateBlock = (e: React.FormEvent) => {
    e.preventDefault();
    if (!projectId || !blockName.trim()) return;
    const splitList = (raw: string) =>
      raw
        .split(/[,，、]\s*/)
        .map((s) => s.trim())
        .filter(Boolean);
    void run("create_block", `正在沉淀业务块「${blockName.trim()}」...`, async () => {
      await studioApi.invoke("block.upsert", {
        project: projectId,
        name: blockName.trim(),
        category: "business_block",
        bound_entities: splitList(blockEntities),
        slots: splitList(blockSlots),
        usage_rules: blockRules.trim(),
        ...(bindSelectedBoard && selectedBoard ? { reference_artboard: selectedBoard.id } : {}),
        status: "canonical",
      });
      setBlockName("");
      setBlockEntities("");
      setBlockSlots("");
      setBlockRules("");
      setShowBlockForm(false);
      toast.success("业务块已定稿，后续编译将自动挂载视觉真源");
    });
  };

  const handleDeleteBlock = (blk: DesignBlock) => {
    void run(`del_blk_${blk.id}`, `正在删除业务块「${blk.name}」...`, async () => {
      await studioApi.invoke("block.delete", { block: blk.id });
      toast.success(`已删除业务块「${blk.name}」`);
    });
  };

  const handleRecordReview = (e: React.FormEvent) => {
    e.preventDefault();
    if (!projectId || !reviewSummary.trim()) return;
    void run("record_review", "正在写入设计决策记忆...", async () => {
      await studioApi.invoke("review.record", {
        project: projectId,
        summary: reviewSummary.trim(),
        kind: reviewKind,
        author: "human",
        ...(selectedBoard ? { artboard: selectedBoard.id } : {}),
      });
      setReviewSummary("");
      toast.success("已写入设计记忆，将自动约束后续探索与迭代");
    });
  };

  const handleResolveReview = (rev: DesignReview) => {
    void run(`res_rev_${rev.id}`, "正在关闭该条反馈...", async () => {
      await studioApi.invoke("review.resolve", {
        review: rev.id,
        status: rev.kind === "critique" ? "resolved" : "superseded",
      });
      toast.success("已更新状态");
    });
  };

  return (
    <aside
      aria-hidden={!sitemapOpen}
      aria-label="产品架构与站点地图"
      data-testid="sitemap-drawer"
      className={cn(
        "fixed top-[74px] left-3.5 bottom-4 w-[356px] max-w-[90vw] z-45 flex flex-col max-sm:top-[68px] max-sm:inset-x-2 max-sm:bottom-2 max-sm:w-auto max-sm:max-w-none max-sm:translate-x-0",
        "bg-[var(--bg-panel-solid)] border border-[var(--border-strong)] rounded-2xl shadow-[var(--shadow-float)]",
        "transition-transform duration-200 ease-out",
        sitemapOpen ? "translate-x-0" : "-translate-x-[390px] pointer-events-none",
        !sitemapOpen && "max-sm:invisible",
      )}
    >
      <div className="flex items-center justify-between px-4 py-3 border-b border-[var(--border)]">
        <div className="min-w-0">
          <h2 className="text-[14px] font-semibold text-[var(--text)]">产品架构 & 站点地图</h2>
          <p className="text-[11px] text-[var(--text-dim)] mt-0.5">
            {views.length ? `已设计 ${designedCount} / ${views.length} 页` : "点击下方按钮由 AI 梳理站点地图"}
            {pendingCount > 0 && <span className="text-amber-700"> · {pendingCount} 个待采纳版本</span>}
          </p>
        </div>
        <Button variant="ghost" size="icon" onClick={() => setSitemapOpen(false)}>
          <X className="w-4 h-4" />
        </Button>
      </div>

      {/* Compact segmented switcher: 页面 | 流程 | 业务块 | 决策 */}
      <div className="px-3.5 pt-2.5 pb-2 border-b border-[var(--border)] bg-[var(--bg-panel-solid)]">
        <div
          role="tablist"
          aria-label="逻辑图谱视图"
          className="grid grid-cols-4 gap-1 rounded-xl bg-[var(--bg-elevated)] p-0.5 border border-[var(--border)]"
        >
          {(
            [
              { key: "pages" as const, label: "页面", count: views.length },
              { key: "flows" as const, label: "流程", count: flows.length },
              { key: "blocks" as const, label: "业务块", count: blocks.length },
              { key: "concepts" as const, label: "决策", count: conceptCount },
            ]
          ).map((item) => {
            const active = tab === item.key;
            return (
              <button
                key={item.key}
                type="button"
                role="tab"
                aria-selected={active}
                data-testid={`sitemap-tab-${item.key}`}
                onClick={() => setTab(item.key)}
                className={cn(
                  "h-7 rounded-lg text-[11.5px] font-medium transition inline-flex items-center justify-center gap-1 cursor-pointer",
                  active
                    ? "bg-[var(--bg-panel-solid)] text-[var(--text)] shadow-xs border border-[var(--border)]"
                    : "text-[var(--text-dim)] hover:text-[var(--text)]",
                )}
              >
                <span>{item.label}</span>
                {item.count > 0 && (
                  <span className="text-[10px] font-mono opacity-70 tabular-nums">{item.count}</span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      {tab === "pages" && (
        <>
          {views.length > 0 && (
            <div className="grid grid-cols-2 gap-2 px-3.5 pt-3">
              <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] px-3 py-2">
                <div className="text-[10.5px] text-[var(--text-dim)]">页面主版本</div>
                <div className="mt-1 h-1.5 rounded-full bg-[var(--bg-subtle)] overflow-hidden">
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-indigo-500 to-violet-500"
                    style={{ width: `${views.length ? Math.round((designedCount / views.length) * 100) : 0}%` }}
                  />
                </div>
              </div>
              <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] px-3 py-2">
                <div className="text-[10.5px] text-[var(--text-dim)]">状态覆盖</div>
                <div className="mt-1 h-1.5 rounded-full bg-[var(--bg-subtle)] overflow-hidden">
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-emerald-500 to-teal-500"
                    style={{ width: `${statePages ? Math.round((stateCovered / statePages) * 100) : 0}%` }}
                  />
                </div>
              </div>
            </div>
          )}

          {unresolvedTargets.length > 0 && (
            <div className="mx-3.5 mt-3 flex items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50/80 px-3 py-2">
              <span className="text-[11.5px] text-amber-900 leading-snug">
                {unresolvedTargets.length} 个热区指向站点地图中不存在的页面
              </span>
              <Button
                variant="secondary"
                size="sm"
                className="h-7 px-2 shrink-0"
                disabled={acting !== null}
                onClick={handleResolveTargets}
              >
                补齐为页面
              </Button>
            </div>
          )}

          <div className="flex items-center gap-2 px-3.5 py-2.5 border-b border-[var(--border)] bg-[var(--bg-elevated)]">
            <Button variant="ai" size="sm" onClick={handlePlanSiteMap} disabled={acting !== null}>
              <Sparkles className="w-3.5 h-3.5" />
              AI 梳理站点地图
            </Button>
            <Button variant="secondary" size="sm" onClick={() => setModal({ type: "product-spec" })}>
              <FileText className="w-3.5 h-3.5" />
              产品定义
            </Button>
          </div>

          <div className="flex-1 overflow-y-auto p-3.5 space-y-4 select-text">
        {views.length === 0 ? (
          <div className="rounded-xl border border-dashed border-[var(--border-strong)] p-4 text-xs text-[var(--text-muted)] leading-relaxed">
            尚未梳理站点地图。点击「AI 梳理站点地图」自动结合产品定位与已有页面生成完整 SiteMap。
          </div>
        ) : (
          Array.from(grouped.entries()).map(([mod, items]) => (
            <div key={mod} className="space-y-2">
              <div className="text-[11px] font-bold uppercase tracking-wider text-[var(--text-dim)] px-1">
                {mod} ({items.length})
              </div>
              {items.map((v) => {
                const { page: p, primary, candidates, otherVersions, states, coveredRequired } = v;
                const tone =
                  p.status === "approved"
                    ? "ok"
                    : p.status === "reviewed"
                      ? "accent"
                      : primary
                        ? "violet"
                        : "neutral";
                const statusText =
                  p.status === "approved"
                    ? "已定稿"
                    : p.status === "reviewed"
                      ? "已评审"
                      : primary
                        ? "已设计"
                        : "待设计";
                const score = primary?.semantic?.critique?.score;
                const requiredCount = p.required_states.length;
                const statesComplete = requiredCount > 0 && coveredRequired >= requiredCount;
                return (
                  <div
                    key={p.id}
                    data-testid={`sitemap-page-${p.id}`}
                    className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-3 space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <strong className="text-[13px] text-[var(--text)] truncate">{p.name}</strong>
                      <div className="flex items-center gap-1 shrink-0">
                        {typeof score === "number" && (
                          <span className="px-1 rounded bg-violet-100 text-violet-700 text-[10px] font-semibold">
                            {score.toFixed(1)}
                          </span>
                        )}
                        <Badge tone={tone}>{statusText}</Badge>
                      </div>
                    </div>
                    <p className="text-[11.5px] text-[var(--text-muted)] line-clamp-2">{p.brief}</p>
                    <div className="flex items-center gap-2 text-[11px] text-[var(--text-dim)]">
                      <span>{p.extent === "scroll" ? "长滑屏" : "标准屏"}</span>
                      {primary && (
                        <>
                          <span className="opacity-40">·</span>
                          <span className={cn(statesComplete && "text-emerald-700 font-medium")}>
                            状态 {requiredCount ? `${coveredRequired}/${requiredCount}` : states.length}
                          </span>
                        </>
                      )}
                      {candidates.length > 0 && (
                        <>
                          <span className="opacity-40">·</span>
                          <span className="text-amber-700 font-medium">{candidates.length} 个待采纳</span>
                        </>
                      )}
                    </div>
                    {candidates.slice(0, 2).map((c) => (
                      <div
                        key={c.id}
                        className="flex items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50/70 px-2 py-1.5"
                      >
                        <span className="text-[11px] text-amber-900 truncate" title={c.name}>
                          待采纳：{c.name}
                        </span>
                        <Button
                          variant="primary"
                          size="sm"
                          className="h-6 px-2 text-[11px]"
                          disabled={acting !== null}
                          onClick={() => handleAdopt(v, c)}
                        >
                          <Check className="w-3 h-3" />
                          采纳
                        </Button>
                      </div>
                    ))}
                    <div className="flex items-center justify-between gap-1 pt-1">
                      {primary ? (
                        <div className="flex items-center gap-0.5">
                          <Button
                            variant="ghost"
                            size="sm"
                            className="h-7 px-2"
                            title="定位到画布主版本"
                            onClick={() => focusArtboard(primary.id)}
                          >
                            <Crosshair className="w-3 h-3" />
                            定位
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            className="h-7 px-2"
                            title={primary.semantic ? "查看视觉评审与热区" : "VLM 解析热区与评审"}
                            disabled={acting !== null}
                            onClick={() => handleReview(primary)}
                          >
                            <ScanSearch className="w-3 h-3" />
                            {primary.semantic ? "评审" : "解析"}
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            className="h-7 px-2"
                            title="衍生交互状态（空态 / 加载 / 错误等）"
                            onClick={() => setModal({ type: "states", board: primary })}
                          >
                            <Plus className="w-3 h-3" />
                            状态
                          </Button>
                          {otherVersions.length > 0 && (
                            <Button
                              variant="ghost"
                              size="sm"
                              className="h-7 px-2 text-indigo-700"
                              title={`并排对比主版本与其他 ${otherVersions.length} 个候选/归档版本`}
                              onClick={() =>
                                setModal({
                                  type: "version-compare",
                                  pageId: p.id,
                                  leftBoardId: primary.id,
                                  rightBoardId: (candidates[0] ?? otherVersions[0])?.id ?? null,
                                })
                              }
                            >
                              <GitCompareArrows className="w-3 h-3" />
                              对比版本
                            </Button>
                          )}
                        </div>
                      ) : (
                        <Button
                          variant="primary"
                          size="sm"
                          className="h-7 px-2.5"
                          onClick={() => {
                            setSitemapOpen(false);
                            setModal({
                              type: "prototype",
                              initialScreens: [{ name: p.name, brief: p.brief, extent: p.extent as ScreenExtent }],
                            });
                          }}
                        >
                          <Plus className="w-3 h-3" />
                          生成
                        </Button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          ))
        )}
      </div>
        </>
      )}

      {tab === "flows" && (() => {
        const activeLint = lintReport && (!lintReport.project || lintReport.project === projectId) ? lintReport : null;
        return (
          <>
            <div className="flex items-center justify-between gap-2 px-3.5 py-2 border-b border-[var(--border)] bg-[var(--bg-elevated)]">
              <Button
                variant="secondary"
                size="sm"
                className="h-7 px-2.5"
                disabled={!projectId || linting}
                onClick={() => void handleLint()}
                data-testid="sitemap-lint-btn"
              >
                {linting ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <ShieldCheck className="w-3.5 h-3.5 text-indigo-600" />
                )}
                静态校验
              </Button>
              {activeLint && (
                <div className="flex items-center gap-1.5 text-[11px]" data-testid="sitemap-lint-summary">
                  {activeLint.error_count === 0 && activeLint.warning_count === 0 ? (
                    <span className="inline-flex items-center gap-1 text-emerald-700 font-medium">
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      通过
                    </span>
                  ) : (
                    <>
                      {activeLint.error_count > 0 && (
                        <Badge tone="danger" className="px-1.5 py-0 text-[10px]">
                          {activeLint.error_count} 错误
                        </Badge>
                      )}
                      {activeLint.warning_count > 0 && (
                        <Badge tone="warn" className="px-1.5 py-0 text-[10px]">
                          {activeLint.warning_count} 警告
                        </Badge>
                      )}
                    </>
                  )}
                </div>
              )}
            </div>

            <div className="flex-1 overflow-y-auto p-3.5 space-y-3 select-text">
              {activeLint && activeLint.issues.length > 0 && (
                <div
                  data-testid="sitemap-lint-issues"
                  className="rounded-xl border border-[var(--border)] divide-y divide-[var(--border)] overflow-hidden bg-[var(--bg-panel-solid)]"
                >
                  {activeLint.issues.map((issue, idx) => {
                    const isError = issue.severity === "error";
                    const canFocus = Boolean(pageById.get(issue.target_id)?.primary_artboard_id);
                    return (
                      <div key={`${issue.code}_${issue.target_id}_${idx}`} className="px-2.5 py-2 space-y-0.5">
                        <div className="flex items-center gap-1.5 text-[11px]">
                          <AlertTriangle
                            className={cn(
                              "w-3 h-3 shrink-0",
                              isError ? "text-red-600" : "text-amber-600",
                            )}
                          />
                          <span className="font-mono text-[10px] text-[var(--text-dim)]">{issue.code}</span>
                          {canFocus ? (
                            <button
                              type="button"
                              onClick={() => focusPage(issue.target_id)}
                              className="font-medium text-indigo-700 hover:underline truncate cursor-pointer"
                            >
                              {issue.target_name}
                            </button>
                          ) : (
                            <span className="font-medium text-[var(--text)] truncate">{issue.target_name}</span>
                          )}
                        </div>
                        <p className="text-[11px] text-[var(--text-muted)] leading-snug">{issue.message}</p>
                        {issue.suggestion && (
                          <p className="text-[10.5px] text-[var(--text-dim)] leading-snug">{issue.suggestion}</p>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}

              {flows.length === 0 ? (
                <div className="rounded-xl border border-dashed border-[var(--border-strong)] p-4 text-xs text-[var(--text-muted)] leading-relaxed">
                  暂无用户流程。可通过产品规划或流程编排生成有向交互流程。
                </div>
              ) : (
                flows.map((flow) => {
                  const priorityTone =
                    flow.priority === "P0" ? "accent" : flow.priority === "P1" ? "warn" : "neutral";
                  return (
                    <div
                      key={flow.id}
                      data-testid={`sitemap-flow-${flow.id}`}
                      className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-2.5 space-y-2"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <Badge tone={priorityTone} className="px-1.5 py-0 text-[10px] font-mono shrink-0">
                            {flow.priority}
                          </Badge>
                          <strong className="text-[12.5px] text-[var(--text)] truncate" title={flow.name}>
                            {flow.name}
                          </strong>
                        </div>
                        <span className="text-[10.5px] text-[var(--text-dim)] shrink-0 font-mono">
                          {flow.transitions.length} 步
                        </span>
                      </div>
                      {flow.goal && (
                        <p className="text-[11px] text-[var(--text-muted)] leading-snug line-clamp-2">{flow.goal}</p>
                      )}
                      {flow.transitions.length > 0 && (
                        <div className="space-y-1 pt-0.5">
                          {flow.transitions.map((tr) => {
                            const src = pageById.get(tr.source_page_id);
                            const dst = tr.target_page_id ? pageById.get(tr.target_page_id) : null;
                            const edgeLabel = tr.condition
                              ? `${tr.action_label} / ${tr.condition}`
                              : tr.action_label;
                            return (
                              <div
                                key={tr.id}
                                className="rounded-lg border border-[var(--border)] bg-[var(--bg-panel-solid)] px-2 py-1.5 space-y-1"
                              >
                                <div className="flex flex-wrap items-center gap-1 text-[11px] leading-snug">
                                  <button
                                    type="button"
                                    onClick={() => focusPage(tr.source_page_id)}
                                    className={cn(
                                      "font-medium rounded px-1 py-0.2 transition cursor-pointer",
                                      src?.primary_artboard_id
                                        ? "text-indigo-700 bg-indigo-50/70 hover:bg-indigo-100"
                                        : "text-[var(--text)] bg-[var(--bg-subtle)] hover:bg-[var(--bg-hover)]",
                                    )}
                                    title={src?.primary_artboard_id ? "聚焦源页主画板" : "源页尚未生成主画板"}
                                  >
                                    {src?.name ?? tr.source_page_id}
                                  </button>
                                  <span className="inline-flex items-center gap-0.5 text-[10.5px] text-[var(--text-dim)]">
                                    <span className="text-slate-300">--[</span>
                                    <span className="text-[var(--text-muted)] max-w-[140px] truncate" title={edgeLabel}>
                                      {edgeLabel || tr.trigger}
                                    </span>
                                    <span className="text-slate-300">]</span>
                                    <ArrowRight className="w-3 h-3 text-slate-400 shrink-0" />
                                  </span>
                                  {tr.target_page_id ? (
                                    <button
                                      type="button"
                                      onClick={() => focusPage(tr.target_page_id)}
                                      className={cn(
                                        "font-medium rounded px-1 py-0.2 transition cursor-pointer",
                                        dst?.primary_artboard_id
                                          ? "text-indigo-700 bg-indigo-50/70 hover:bg-indigo-100"
                                          : "text-[var(--text)] bg-[var(--bg-subtle)] hover:bg-[var(--bg-hover)]",
                                      )}
                                      title={dst?.primary_artboard_id ? "聚焦目标页主画板" : "目标页尚未生成主画板"}
                                    >
                                      {dst?.name ?? tr.target_page_id}
                                    </button>
                                  ) : (
                                    <span className="text-[10.5px] text-[var(--text-dim)] italic">终点</span>
                                  )}
                                </div>
                                {tr.data_payload.length > 0 && (
                                  <div className="flex flex-wrap items-center gap-1">
                                    {tr.data_payload.map((key) => (
                                      <span
                                        key={key}
                                        className="text-[10px] font-mono px-1.5 py-0.2 rounded bg-[var(--bg-subtle)] text-slate-600"
                                      >
                                        {key}
                                      </span>
                                    ))}
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </>
        );
      })()}

      {tab === "blocks" && (
        <>
          <div className="flex items-center justify-between gap-2 px-3.5 py-2.5 border-b border-[var(--border)] bg-[var(--bg-elevated)]">
            <span className="text-[11px] text-[var(--text-muted)]">
              跨页复用组件与业务块真源
            </span>
            <Button
              variant="secondary"
              size="sm"
              className="h-7 px-2.5"
              onClick={() => setShowBlockForm((v) => !v)}
            >
              <Plus className="w-3.5 h-3.5" />
              {showBlockForm ? "收起" : "沉淀业务块"}
            </Button>
          </div>
          <div className="flex-1 overflow-y-auto p-3.5 space-y-3 select-text">
            {showBlockForm && (
              <form
                onSubmit={handleCreateBlock}
                className="rounded-xl border border-indigo-200 bg-indigo-50/40 p-2.5 space-y-2"
              >
                <input
                  value={blockName}
                  onChange={(e) => setBlockName(e.target.value)}
                  placeholder="业务块名称（如：冲煮配方卡片）"
                  className="w-full h-8 px-2.5 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] text-xs outline-none focus:border-[var(--accent)]"
                  required
                />
                <input
                  value={blockEntities}
                  onChange={(e) => setBlockEntities(e.target.value)}
                  placeholder="绑定领域对象（逗号分隔，如：冲煮配方, 咖啡豆）"
                  className="w-full h-8 px-2.5 rounded-lg border border-[var(--border)] bg-[var(--bg-panel-solid)] text-xs outline-none focus:border-[var(--accent)]"
                />
                <input
                  value={blockSlots}
                  onChange={(e) => setBlockSlots(e.target.value)}
                  placeholder="信息槽位（如：title, ratio_badge, brew_cta）"
                  className="w-full h-8 px-2.5 rounded-lg border border-[var(--border)] bg-[var(--bg-panel-solid)] text-xs outline-none focus:border-[var(--accent)]"
                />
                <input
                  value={blockRules}
                  onChange={(e) => setBlockRules(e.target.value)}
                  placeholder="跨页复用规范（可选）"
                  className="w-full h-8 px-2.5 rounded-lg border border-[var(--border)] bg-[var(--bg-panel-solid)] text-xs outline-none focus:border-[var(--accent)]"
                />
                {selectedBoard && (
                  <label className="flex items-center gap-1.5 text-[11px] text-[var(--text-muted)] cursor-pointer">
                    <input
                      type="checkbox"
                      checked={bindSelectedBoard}
                      onChange={(e) => setBindSelectedBoard(e.target.checked)}
                    />
                    <span>绑定当前画板「{selectedBoard.name}」为视觉真源</span>
                  </label>
                )}
                <div className="flex justify-end gap-1.5">
                  <Button type="submit" variant="primary" size="sm" className="h-7 px-3" disabled={acting !== null}>
                    保存并定稿
                  </Button>
                </div>
              </form>
            )}

            {blocks.length === 0 ? (
              <div className="rounded-xl border border-dashed border-[var(--border-strong)] p-4 text-xs text-[var(--text-muted)] leading-relaxed">
                暂无业务块。点击「沉淀业务块」或在画板评审的「组件」标签中一键锚定视觉真源，后续新页将自动按 COMPONENT_PATTERN 复用。
              </div>
            ) : (
              blocks.map((blk) => (
                <div
                  key={blk.id}
                  data-testid={`sitemap-block-${blk.id}`}
                  className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-2.5 space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 min-w-0">
                      <Boxes className="w-3.5 h-3.5 text-indigo-600 shrink-0" />
                      <strong className="text-[12.5px] text-[var(--text)] truncate">{blk.name}</strong>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      <Badge tone={blk.status === "canonical" ? "ok" : "neutral"}>
                        {blk.status === "canonical" ? "真源" : blk.status}
                      </Badge>
                      <button
                        type="button"
                        onClick={() => handleDeleteBlock(blk)}
                        title="删除业务块"
                        className="p-1 rounded text-[var(--text-dim)] hover:text-red-600 cursor-pointer"
                      >
                        <Trash2 className="w-3 h-3" />
                      </button>
                    </div>
                  </div>
                  {blk.usage_rules && (
                    <p className="text-[11px] text-[var(--text-muted)] leading-snug">{blk.usage_rules}</p>
                  )}
                  {blk.bound_entities.length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {blk.bound_entities.map((ent) => (
                        <span
                          key={ent}
                          className="text-[10px] px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 border border-indigo-200/70"
                        >
                          {ent}
                        </span>
                      ))}
                    </div>
                  )}
                  {blk.slots.length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {blk.slots.map((s) => (
                        <span
                          key={s}
                          className="text-[10px] font-mono px-1.5 py-0.2 rounded bg-[var(--bg-panel-solid)] border border-[var(--border)] text-[var(--text-dim)]"
                        >
                          {s}
                        </span>
                      ))}
                    </div>
                  )}
                  {blk.reference_artboard_id && (
                    <button
                      type="button"
                      onClick={() => focusArtboard(blk.reference_artboard_id!)}
                      className="inline-flex items-center gap-1 text-[11px] text-indigo-700 hover:underline cursor-pointer pt-0.5"
                    >
                      <Crosshair className="w-3 h-3" />
                      定位视觉真源画板
                    </button>
                  )}
                </div>
              ))
            )}
          </div>
        </>
      )}

      {tab === "concepts" && (
        <div className="flex-1 overflow-y-auto p-3.5 space-y-4 select-text">
          <div className="space-y-2">
            <div className="text-[11px] font-bold uppercase tracking-wider text-[var(--text-dim)] px-1">
              设计决策与反馈记忆 ({openReviews.length})
            </div>
            <form
              onSubmit={handleRecordReview}
              className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-2.5 space-y-2"
            >
              <div className="flex items-center gap-1.5">
                <select
                  value={reviewKind}
                  onChange={(e) => setReviewKind(e.target.value as typeof reviewKind)}
                  className="h-7 px-2 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] text-[11px] outline-none"
                >
                  <option value="decision">决策</option>
                  <option value="directive">全局规则</option>
                  <option value="critique">视觉反馈</option>
                  <option value="preference">审美偏好</option>
                </select>
                <input
                  value={reviewSummary}
                  onChange={(e) => setReviewSummary(e.target.value)}
                  placeholder="记录已拍板取舍或视觉反馈..."
                  className="flex-1 min-w-0 h-7 px-2 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-panel-solid)] text-[11.5px] outline-none focus:border-[var(--accent)]"
                />
                <Button type="submit" variant="primary" size="sm" className="h-7 px-2 shrink-0" disabled={acting !== null}>
                  <MessageSquarePlus className="w-3 h-3" />
                </Button>
              </div>
            </form>
            {openReviews.length > 0 && (
              <div className="space-y-1.5">
                {openReviews.slice(0, 12).map((rev) => (
                  <div
                    key={rev.id}
                    data-testid={`sitemap-review-${rev.id}`}
                    className="rounded-xl border border-[var(--border)] bg-[var(--bg-panel-solid)] p-2.5 space-y-1"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <Badge tone={rev.kind === "critique" ? "warn" : "accent"}>
                        {rev.kind === "decision"
                          ? "决策"
                          : rev.kind === "directive"
                            ? "硬规则"
                            : rev.kind === "preference"
                              ? "偏好"
                              : "反馈"}
                      </Badge>
                      <button
                        type="button"
                        onClick={() => handleResolveReview(rev)}
                        className="text-[10.5px] text-[var(--text-dim)] hover:text-emerald-700 cursor-pointer"
                      >
                        {rev.kind === "critique" ? "标记已解决" : "归档"}
                      </button>
                    </div>
                    <p className="text-[11.5px] text-[var(--text)] leading-snug">{rev.summary}</p>
                    {rev.rationale && (
                      <p className="text-[10.5px] text-[var(--text-muted)] leading-snug">{rev.rationale}</p>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          {conceptCount === 0 ? (
            <div className="rounded-xl border border-dashed border-[var(--border-strong)] p-4 text-xs text-[var(--text-muted)] leading-relaxed">
              尚未定义领域对象、导航壳或术语表。可在产品规划阶段自动提炼。
            </div>
          ) : (
            <>
              {domainEntities.length > 0 && (
                <div className="space-y-2">
                  <div className="text-[11px] font-bold uppercase tracking-wider text-[var(--text-dim)] px-1">
                    领域对象 ({domainEntities.length})
                  </div>
                  {domainEntities.map((ent) => (
                    <div
                      key={ent.id || ent.name}
                      className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-2.5 space-y-1.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <strong className="text-[12.5px] text-[var(--text)] truncate">{ent.name}</strong>
                        {ent.id && (
                          <span className="text-[10px] font-mono text-[var(--text-dim)] shrink-0">{ent.id}</span>
                        )}
                      </div>
                      {ent.description && (
                        <p className="text-[11px] text-[var(--text-muted)] leading-snug">{ent.description}</p>
                      )}
                      {ent.fields.length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {ent.fields.map((f) => (
                            <span
                              key={f.name}
                              className="inline-flex items-center gap-1 text-[10.5px] px-1.5 py-0.5 rounded-md bg-[var(--bg-panel-solid)] border border-[var(--border)] text-[var(--text)]"
                              title={[f.type, f.unit].filter(Boolean).join(" · ") || undefined}
                            >
                              <span>{f.name}</span>
                              {f.sample && <span className="text-[var(--text-dim)] font-mono">{f.sample}</span>}
                            </span>
                          ))}
                        </div>
                      )}
                      {ent.glossary_banned && ent.glossary_banned.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1 pt-0.5">
                          <span className="text-[10px] text-red-700 font-medium">禁词</span>
                          {ent.glossary_banned.map((term) => (
                            <span
                              key={term}
                              className="text-[10px] px-1.5 py-0.2 rounded bg-red-50 border border-red-200/80 text-red-700 line-through"
                            >
                              {term}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {navShells.length > 0 && (
                <div className="space-y-2">
                  <div className="text-[11px] font-bold uppercase tracking-wider text-[var(--text-dim)] px-1">
                    导航壳 ({navShells.length})
                  </div>
                  {navShells.map((shell) => (
                    <div
                      key={shell.id || shell.name}
                      className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-2.5 space-y-1.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <strong className="text-[12.5px] text-[var(--text)] truncate">{shell.name}</strong>
                        <Badge tone="neutral" className="px-1.5 py-0 text-[10px] font-mono shrink-0">
                          {shell.pattern}
                        </Badge>
                      </div>
                      {shell.items.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1">
                          {shell.items.map((item, idx) => {
                            const matchedPage = item.target_screen
                              ? pages.find((p) => p.name === item.target_screen)
                              : undefined;
                            return (
                              <span
                                key={`${item.label}_${idx}`}
                                className="inline-flex items-center gap-1 text-[10.5px] px-1.5 py-0.5 rounded-md bg-[var(--bg-panel-solid)] border border-[var(--border)] text-[var(--text)]"
                              >
                                <span className="text-[9.5px] font-mono text-[var(--text-dim)]">{idx + 1}</span>
                                {matchedPage?.primary_artboard_id ? (
                                  <button
                                    type="button"
                                    onClick={() => focusPage(matchedPage.id)}
                                    className="text-indigo-700 hover:underline cursor-pointer"
                                    title={`聚焦「${matchedPage.name}」`}
                                  >
                                    {item.label}
                                  </button>
                                ) : (
                                  <span>{item.label}</span>
                                )}
                                {item.target_screen && item.target_screen !== item.label && (
                                  <span className="text-[10px] text-[var(--text-dim)]">→ {item.target_screen}</span>
                                )}
                              </span>
                            );
                          })}
                        </div>
                      )}
                      {shell.chrome_rules && (
                        <p className="text-[11px] text-[var(--text-muted)] leading-snug">{shell.chrome_rules}</p>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {glossary.length > 0 && (
                <div className="space-y-1.5">
                  <div className="text-[11px] font-bold uppercase tracking-wider text-[var(--text-dim)] px-1">
                    术语表 ({glossary.length})
                  </div>
                  <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] divide-y divide-[var(--border)]">
                    {glossary.map((entry, idx) => (
                      <div key={`${entry}_${idx}`} className="px-2.5 py-1.5 text-[11px] text-[var(--text-muted)]">
                        {entry}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </aside>
  );
}
