import {
  AlertTriangle,
  ArrowUpRight,
  Check,
  CircleAlert,
  CircleDashed,
  CircleX,
  Loader2,
  Sparkles,
  X,
} from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { OP_LABELS } from "@/domain/constants";
import type { FlowSliceReadiness, GateResult, GateStatus, NextAction, StageKey } from "@/domain/types";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";
import { cn } from "@/lib/cn";
import { studioApi } from "@/services/StudioApiClient";
import { useStudioStore } from "@/store/studioStore";

const STAGE_LABEL: Record<string, string> = {
  architecture: "架构定义",
  style: "风格锚定",
  prototype: "原型闭环",
  states: "状态完整度",
  delivery: "交付",
  complete: "全部完成",
};

const GENERATION_OPS = new Set([
  "ai.plan_product",
  "ai.plan_explore",
  "ai.plan_prototype",
  "studio.explore",
  "studio.prototype",
  "studio.iterate",
  "studio.system",
  "studio.assets",
  "studio.batch_transform",
  "ai.plan_states",
]);

const ASYNC_STUDIO_OPS = new Set([
  "studio.explore",
  "studio.prototype",
  "studio.iterate",
  "studio.system",
  "studio.assets",
  "studio.batch_transform",
]);

const OP_TARGET_STAGE: Partial<Record<string, StageKey>> = {
  "studio.explore": "explore",
  "studio.prototype": "prototype",
  "studio.system": "system",
  "studio.batch_transform": "prototype",
};

function gateEvidence(gate: GateResult): string[] {
  const e = gate.evidence ?? {};
  const chips: string[] = [];
  const num = (v: unknown) => (typeof v === "number" ? v : 0);
  if (gate.key === "G1") {
    chips.push(`${num(e.page_count)} 个页面`);
    chips.push(e.has_product_spec ? "ProductSpec 就绪" : "缺少 ProductSpec");
    if (num(e.flow_count) > 0) chips.push(`${num(e.flow_count)} 条流程`);
    if (num(e.lint_errors) > 0) chips.push(`${num(e.lint_errors)} 校验错误`);
  } else if (gate.key === "G2") {
    chips.push(e.has_tokens ? "DesignTokens 就绪" : "未提炼 Tokens");
    if (num(e.drift_pages) > 0) chips.push(`${num(e.drift_pages)} 页风格漂移`);
  } else if (gate.key === "G3") {
    chips.push(`${num(e.primary_screens)} 主页面`);
    chips.push(`${num(e.bound_links)} 已绑定热区`);
    const pendingCount = Array.isArray(e.pending_candidates) ? e.pending_candidates.length : num(e.pending_candidates);
    const undesignedCount = Array.isArray(e.undesigned_pages) ? e.undesigned_pages.length : num(e.undesigned_pages);
    if (undesignedCount > 0) chips.push(`${undesignedCount} 页待生成`);
    if (pendingCount > 0) chips.push(`${pendingCount} 待采纳`);
    if (Array.isArray(e.unresolved_screens) && e.unresolved_screens.length > 0) {
      chips.push(`${e.unresolved_screens.length} 缺失目标`);
    }
  } else if (gate.key === "G4") {
    chips.push(`${num(e.pages_with_full_states)}/${num(e.pages_with_primary)} 页状态齐全`);
  } else if (gate.key === "G5") {
    chips.push(e.prototype_export_id ? "原型已导出" : "尚未导出原型");
  }
  return chips;
}

const SLICE_DOT_CLASS: Record<GateStatus, string> = {
  passed: "bg-emerald-500",
  partial: "bg-amber-400",
  blocked: "bg-[var(--bg-subtle)]",
};

const SLICE_STATUS_TEXT: Record<GateStatus, string> = {
  passed: "已通过",
  partial: "部分完成",
  blocked: "未就绪",
};

function SliceDot({ label, title, status }: { label: string; title: string; status: GateStatus }) {
  return (
    <span
      className="inline-flex items-center gap-1 text-[10px] font-mono text-[var(--text-dim)]"
      title={`${label} ${title}：${SLICE_STATUS_TEXT[status]}`}
    >
      <span className={cn("w-2 h-2 rounded-full", SLICE_DOT_CLASS[status])} />
      {label}
    </span>
  );
}

function FlowSliceRow({ slice }: { slice: FlowSliceReadiness }) {
  const priorityTone = slice.priority === "P0" ? "accent" : slice.priority === "P1" ? "warn" : "neutral";
  return (
    <div className="px-3.5 py-2 bg-[var(--bg-panel-solid)] flex flex-col gap-1.5">
      <div className="flex items-center gap-2 min-w-0">
        <Badge tone={priorityTone} className="px-1.5 py-0 text-[10px] font-mono shrink-0">
          {slice.priority}
        </Badge>
        <span className="text-[12.5px] font-medium text-[var(--text)] truncate" title={slice.flow_name}>
          {slice.flow_name}
        </span>
        <span className="text-[11px] font-mono text-[var(--text-dim)] tabular-nums shrink-0">
          {slice.completion}%
        </span>
        <div className="flex items-center gap-2 ml-auto shrink-0">
          <SliceDot label="S1" title="蓝图" status={slice.s1_blueprint} />
          <SliceDot label="S2" title="视觉" status={slice.s2_visual} />
          <SliceDot label="S3" title="状态" status={slice.s3_states} />
          <SliceDot label="S4" title="交付" status={slice.s4_delivery} />
        </div>
      </div>
      {slice.missing_pages.length > 0 && (
        <div className="flex flex-wrap items-center gap-1 pl-0.5">
          <span className="text-[10.5px] text-[var(--text-dim)]">缺页</span>
          {slice.missing_pages.map((name) => (
            <span
              key={name}
              className="text-[10px] px-1.5 py-0.2 rounded bg-amber-50 border border-amber-200/80 text-amber-800"
            >
              {name}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function GateIcon({ status }: { status: GateResult["status"] }) {
  if (status === "passed") {
    return (
      <span className="h-6 w-6 rounded-full bg-emerald-500 text-white inline-flex items-center justify-center shrink-0">
        <Check className="h-3.5 w-3.5" strokeWidth={3} />
      </span>
    );
  }
  if (status === "partial") {
    return (
      <span className="h-6 w-6 rounded-full bg-amber-100 text-amber-700 inline-flex items-center justify-center shrink-0">
        <CircleDashed className="h-4 w-4" />
      </span>
    );
  }
  return (
    <span className="h-6 w-6 rounded-full bg-[var(--bg-subtle)] text-slate-500 inline-flex items-center justify-center shrink-0">
      <CircleX className="h-4 w-4" />
    </span>
  );
}

export function ReadinessModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const {
    projectId,
    summary,
    snapshot,
    setBusy,
    loadSnapshot,
    fitCanvas,
    setStage,
    setVaultOpen,
    focusArtboard,
    setModal,
    trackJobStream,
  } = useStudioStore();
  const [running, setRunning] = useState<string | null>(null);
  const [confirmAccept, setConfirmAccept] = useState(false);

  const readiness = summary?.readiness ?? null;
  const steps: NextAction[] = summary?.next_recommended_steps ?? [];
  const deliverables = summary?.deliverables ?? [];
  const qualityWarnings = summary?.quality_warnings ?? [];
  const activeJobs = summary?.active_jobs ?? [];
  const latestProto = [...deliverables].reverse().find((d) => d.kind === "prototype");
  const g2Evidence = readiness?.gates.find((g) => g.key === "G2")?.evidence ?? {};
  const driftedPages: string[] = Array.isArray(g2Evidence.drifted)
    ? (g2Evidence.drifted as Array<{ page_id?: string }>).map((d) => d.page_id ?? "").filter(Boolean)
    : [];

  const cancelJob = async (jobId: string) => {
    if (running) return;
    setRunning(`job.cancel:${jobId}`);
    setBusy("正在取消任务…");
    try {
      await studioApi.invoke("job.cancel", { job: jobId });
      await loadSnapshot();
      toast.success("任务已取消");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(null);
      setBusy(null);
    }
  };

  const acceptDriftAsStyle = async () => {
    if (running || !projectId || driftedPages.length === 0) return;
    if (!confirmAccept) {
      setConfirmAccept(true);
      return;
    }
    setConfirmAccept(false);
    setRunning("studio.accept_style");
    setBusy("接受为同风格…");
    try {
      const result = await studioApi.invoke("studio.accept_style", { project: projectId, pages: driftedPages });
      await loadSnapshot();
      toast.success(`已确认 ${String(result.count ?? driftedPages.length)} 个页面符合当前风格`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(null);
      setBusy(null);
    }
  };

  const runAction = async (action: NextAction) => {
    if (running) return;
    const label = OP_LABELS[action.operation] ?? action.operation;
    const supportsAsync = ASYNC_STUDIO_OPS.has(action.operation);
    setRunning(action.operation);
    if (!supportsAsync) setBusy(`${label}…`);
    try {
      const payload = supportsAsync ? { ...action.payload, async_mode: true } : action.payload;
      const result = await studioApi.invoke<Record<string, unknown>>(action.operation, payload);
      const asyncJobId =
        result?.async === true && typeof (result.job as { id?: unknown } | undefined)?.id === "string"
          ? (result.job as { id: string }).id
          : null;
      if (asyncJobId) {
        const targetStage = OP_TARGET_STAGE[action.operation];
        onClose();
        trackJobStream(asyncJobId, label, {
          onComplete: () => {
            if (targetStage) setStage(targetStage);
            if (action.operation === "studio.assets") setVaultOpen(true);
            fitCanvas();
          },
        });
        toast.info(`${label}已提交后台执行，可在右下角查看进度与取消`);
        return;
      }
      await loadSnapshot();
      if (GENERATION_OPS.has(action.operation)) fitCanvas();
      if (action.operation === "prototype.export" && result?.export_id) {
        toast.success("原型交付包已导出，可在交付记录中打开", {
          action: { label: "查看", onClick: () => setModal({ type: "export-deliverable", result: result as never }) },
        });
      } else {
        toast.success(`${label} 已完成`);
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(null);
      if (!supportsAsync) setBusy(null);
    }
  };

  return (
    <Modal
      open={open}
      onOpenChange={(v) => !v && onClose()}
      title="就绪度与下一步"
      subtitle="五道质量门禁（架构 → 风格 → 原型闭环 → 状态 → 交付），每个建议动作都可直接执行"
      size="lg"
    >
      {!projectId || !readiness ? (
        <div className="py-10 text-center text-sm text-[var(--text-muted)]">请先创建或选择一个项目</div>
      ) : (
        <>
          {/* Hero progress strip */}
          <div className="relative overflow-hidden rounded-2xl border border-[var(--border)] bg-gradient-to-br from-indigo-50/80 via-white to-emerald-50/70 px-5 py-4">
            <div className="flex items-center gap-5">
              <div className="flex items-end gap-1.5 shrink-0">
                <span className="text-[38px] leading-none font-bold tracking-tight text-[var(--text)] tabular-nums">
                  {readiness.completion}
                </span>
                <span className="text-sm font-semibold text-[var(--text-dim)] pb-1">%</span>
              </div>
              <div className="flex-1 min-w-0 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[13px] font-semibold text-[var(--text)] truncate">
                    当前阶段 · {STAGE_LABEL[readiness.current_stage] ?? readiness.current_stage}
                  </span>
                  <div className="flex items-center gap-1.5 text-[11px] text-[var(--text-dim)] shrink-0">
                    <span>{snapshot?.pages.length ?? 0} 页面</span>
                    <span className="opacity-40">·</span>
                    <span>{summary?.prototype.screen_count ?? 0} 主页面</span>
                    <span className="opacity-40">·</span>
                    <span>{deliverables.length} 交付物</span>
                  </div>
                </div>
                <div className="h-2 rounded-full bg-[var(--bg-elevated)] border border-[var(--border)] overflow-hidden">
                  <div
                    className={cn(
                      "h-full rounded-full transition-all duration-500",
                      readiness.completion >= 100
                        ? "bg-gradient-to-r from-emerald-500 to-teal-500"
                        : "bg-gradient-to-r from-indigo-500 via-violet-500 to-emerald-500",
                    )}
                    style={{ width: `${Math.max(4, readiness.completion)}%` }}
                  />
                </div>
              </div>
            </div>
          </div>

          {/* Five gates */}
          <div className="rounded-2xl border border-[var(--border)] divide-y divide-[var(--border)] overflow-hidden">
            {readiness.gates.map((gate) => (
              <div key={gate.key} className="flex items-start gap-3 px-4 py-3 bg-[var(--bg-panel-solid)]">
                <GateIcon status={gate.status} />
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-[10.5px] font-mono font-semibold text-[var(--text-dim)]">{gate.key}</span>
                    <span className="text-[13px] font-semibold text-[var(--text)]">{gate.title}</span>
                    <div className="flex flex-wrap items-center gap-1 ml-auto">
                      {gateEvidence(gate).map((chip) => (
                        <span
                          key={chip}
                          className="text-[10.5px] px-1.5 py-0.5 rounded-md bg-[var(--bg-elevated)] border border-[var(--border)] text-[var(--text-muted)] whitespace-nowrap"
                        >
                          {chip}
                        </span>
                      ))}
                    </div>
                  </div>
                  <p
                    className="mt-0.5 text-[12px] text-[var(--text-muted)] leading-relaxed line-clamp-2"
                    title={gate.summary}
                  >
                    {gate.summary}
                  </p>
                  {gate.key === "G2" && driftedPages.length > 0 && (
                    <button
                      type="button"
                      disabled={running !== null}
                      onClick={() => void acceptDriftAsStyle()}
                      onBlur={() => setConfirmAccept(false)}
                      className={cn(
                        "mt-1 inline-flex items-center gap-1 text-[11px] font-medium rounded-md px-1.5 py-0.5 -ml-1.5 transition disabled:opacity-50",
                        confirmAccept
                          ? "text-amber-800 bg-amber-50 ring-1 ring-amber-200"
                          : "text-[var(--text-dim)] hover:text-[var(--text)] hover:bg-[var(--bg-elevated)]",
                      )}
                      title="仅当这些页面视觉已是期望效果时使用：把当前主版本确认为符合 active StyleDNA，免于重绘"
                    >
                      {confirmAccept
                        ? `再点一次确认：接受这 ${driftedPages.length} 页为同风格`
                        : `视觉已是期望效果？接受这 ${driftedPages.length} 页为同风格`}
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>

          {/* Flow slice readiness (S1-S4) */}
          {readiness.flow_slices && readiness.flow_slices.length > 0 && (
            <div
              data-testid="readiness-flow-slices"
              className="rounded-2xl border border-[var(--border)] overflow-hidden"
            >
              <div className="flex items-center justify-between px-3.5 py-2 bg-[var(--bg-elevated)] border-b border-[var(--border)]">
                <span className="text-[12px] font-semibold text-[var(--text)]">
                  流程切片就绪度（S1–S4）
                </span>
                <span className="text-[10.5px] text-[var(--text-dim)]">
                  {readiness.flow_slices.length} 条流程
                </span>
              </div>
              <div className="divide-y divide-[var(--border)]">
                {readiness.flow_slices.map((slice) => (
                  <FlowSliceRow key={slice.flow_id} slice={slice} />
                ))}
              </div>
            </div>
          )}

          {/* Active jobs */}
          {activeJobs.length > 0 && (
            <div
              data-testid="readiness-active-jobs"
              className="rounded-xl border border-indigo-200/80 bg-indigo-50/50 px-3.5 py-2.5 space-y-1.5"
            >
              <div className="flex items-center gap-1.5 text-[12px] font-semibold text-indigo-900">
                <Loader2 className="w-3.5 h-3.5 animate-spin text-indigo-600" />
                进行中任务 ({activeJobs.length})
              </div>
              <div className="space-y-1">
                {activeJobs.map((job) => {
                  const opLabel = OP_LABELS[job.operation] ?? job.operation;
                  const isCancelling = running === `job.cancel:${job.id}`;
                  return (
                    <div
                      key={job.id}
                      className="flex items-center justify-between gap-2 rounded-lg bg-[var(--bg-elevated)] border border-indigo-100 px-2.5 py-1.5"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="text-[12px] font-medium text-[var(--text)] truncate">{opLabel}</span>
                        <Badge tone="accent" className="font-mono text-[10px]">
                          {job.status}
                        </Badge>
                      </div>
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={running !== null}
                        onClick={() => void cancelJob(job.id)}
                        className="h-6 px-2 text-[11px] text-slate-600 hover:text-red-700 hover:bg-red-50 shrink-0"
                      >
                        {isCancelling ? <Loader2 className="w-3 h-3 animate-spin" /> : <X className="w-3 h-3" />}
                        取消
                      </Button>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Quality warnings */}
          {qualityWarnings.length > 0 && (
            <div
              data-testid="readiness-quality-warnings"
              className="rounded-xl border border-amber-200/90 bg-amber-50/60 px-3.5 py-2.5 space-y-1.5"
            >
              <div className="flex items-center gap-1.5 text-[12px] font-semibold text-amber-900">
                <AlertTriangle className="w-3.5 h-3.5 text-amber-600" />
                质量告警 ({qualityWarnings.length})
              </div>
              <div className="flex flex-wrap gap-1.5">
                {qualityWarnings.map((w) => (
                  <button
                    key={`${w.page_id}_${w.artboard_id}`}
                    type="button"
                    onClick={() => {
                      focusArtboard(w.artboard_id);
                      onClose();
                    }}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-amber-200/90 bg-[var(--bg-panel)] px-2.5 py-1 text-[11.5px] text-amber-950 hover:bg-amber-100/70 transition cursor-pointer"
                    title={`点击定位画板「${w.page_name}」`}
                  >
                    <span className="font-medium">{w.page_name}</span>
                    <span className="text-[10.5px] font-mono text-amber-700">
                      {w.score != null ? `${w.score}分` : "未评分"}
                    </span>
                    {w.high_issues_count > 0 && (
                      <span className="text-[10px] px-1 py-0.2 rounded bg-red-100 text-red-700 font-semibold">
                        {w.high_issues_count} 高危
                      </span>
                    )}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Next actions */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="text-[13px] font-semibold text-[var(--text)] flex items-center gap-1.5">
                <Sparkles className="w-3.5 h-3.5 text-indigo-600" />
                下一步
              </h3>
              {latestProto?.url && (
                <a
                  href={latestProto.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-[12px] font-medium text-indigo-700 hover:text-indigo-800"
                >
                  打开最新原型交付 <ArrowUpRight className="w-3.5 h-3.5" />
                </a>
              )}
            </div>
            {deliverables.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5">
                {[...deliverables].reverse().slice(0, 4).map((d) => (
                  <a
                    key={d.id}
                    href={d.url ?? "#"}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full border border-[var(--border)] bg-[var(--bg-elevated)] text-[var(--text-muted)] hover:text-[var(--text)] hover:border-[var(--border-strong)]"
                  >
                    {d.kind === "prototype" ? "原型包" : "素材包"} · {d.export_id}
                  </a>
                ))}
              </div>
            )}
            {steps.length === 0 ? (
              <div className="flex items-center gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50/70 px-4 py-3 text-[13px] text-emerald-800">
                <Check className="w-4 h-4" strokeWidth={2.6} />
                全部门禁已通过，项目处于可交付状态。
              </div>
            ) : (
              <div className="space-y-1.5">
                {steps.map((step, idx) => {
                  const label = OP_LABELS[step.operation] ?? step.operation;
                  const isRunning = running === step.operation;
                  return (
                    <div
                      key={`${step.operation}_${idx}`}
                      data-testid={`next-action-${step.operation}`}
                      className={cn(
                        "flex items-center gap-3 rounded-xl border px-3.5 py-2.5 transition",
                        idx === 0
                          ? "border-indigo-200 bg-indigo-50/50"
                          : "border-[var(--border)] bg-[var(--bg-panel-solid)] hover:bg-[var(--bg-elevated)]",
                      )}
                    >
                      <Badge tone={idx === 0 ? "accent" : "neutral"} className="shrink-0 font-mono">
                        {step.gate || "→"}
                      </Badge>
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-[13px] font-semibold text-[var(--text)]">{label}</span>
                          {step.mode === "decide" && <Badge tone="warn">需看图择优</Badge>}
                          {step.mode === "review" && <Badge tone="accent">需人工复核</Badge>}
                          <span className="text-[11px] text-[var(--text-dim)] font-mono hidden sm:inline">{step.operation}</span>
                        </div>
                        <p className="text-[12px] text-[var(--text-muted)] leading-snug line-clamp-2">{step.reason}</p>
                      </div>
                      <Button
                        variant={idx === 0 ? "primary" : "secondary"}
                        size="sm"
                        disabled={running !== null}
                        onClick={() => void runAction(step)}
                        className="shrink-0"
                      >
                        {isRunning ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <CircleAlert className="w-3.5 h-3.5 opacity-70 hidden" />
                        )}
                        {isRunning ? "执行中…" : "执行"}
                      </Button>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </>
      )}
    </Modal>
  );
}
