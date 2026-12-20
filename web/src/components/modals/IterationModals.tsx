import { Sparkles, X } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";
import { artboardImageUrl } from "@/domain/constants";
import type { Artboard, FeedbackPin } from "@/domain/types";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { AiAssistBanner, Field, Input, Select, Textarea } from "@/components/ui/Field";
import { Modal } from "@/components/ui/Modal";
import { studioApi } from "@/services/StudioApiClient";
import { useStudioStore } from "@/store/studioStore";

const QUICK_STATES = [
  ["empty", "空状态"],
  ["error", "错误状态"],
  ["loading", "加载骨架态"],
  ["dark", "深色模式"],
] as const;

interface AsyncJobEnvelope {
  async?: boolean;
  job?: { id?: string };
}

export function ReviewPinModal({
  open,
  board,
  seedPins,
  onClose,
}: {
  open: boolean;
  board: Artboard;
  seedPins?: FeedbackPin[] | null;
  onClose: () => void;
}) {
  const imgRef = useRef<HTMLImageElement>(null);
  const { setBusy, loadSnapshot, fitCanvas, trackJobStream } = useStudioStore();
  const [idea, setIdea] = useState("");
  const [change, setChange] = useState("");
  const [states, setStates] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [pins, setPins] = useState<FeedbackPin[]>(
    seedPins?.length
      ? seedPins.map((p) => ({ ...p }))
      : (board.metadata?.feedback_pins ?? []).filter((p) => !p.resolved).map((p) => ({ ...p })),
  );

  const handleAiPlan = async () => {
    if (!idea.trim()) {
      toast.error("请先输入修改想法");
      return;
    }
    try {
      setBusy("VLM 正在分析画面并生成精准空间批注...");
      const res = await studioApi.invoke<{
        plan: { change?: string; pins?: FeedbackPin[]; states?: string[] };
      }>("ai.plan_iterate", { artboard: board.id, idea: idea.trim(), execute_generation: false });
      if (res.plan.change) setChange(res.plan.change);
      if (res.plan.pins?.length) {
        setPins((prev) => [
          ...prev,
          ...res.plan.pins!.map((p) => ({ x_pct: p.x_pct, y_pct: p.y_pct, comment: p.comment })),
        ]);
      }
      if (res.plan.states?.length) {
        setStates((prev) => Array.from(new Set([...prev, ...res.plan.states!])));
      }
      toast.success(`AI 已定位 ${res.plan.pins?.length ?? 0} 处批注点`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleStageClick = (e: React.MouseEvent<HTMLDivElement>) => {
    const img = imgRef.current;
    if (!img) return;
    const rect = img.getBoundingClientRect();
    const x_pct = Math.max(0, Math.min(100, ((e.clientX - rect.left) / rect.width) * 100));
    const y_pct = Math.max(0, Math.min(100, ((e.clientY - rect.top) / rect.height) * 100));
    setPins((prev) => [
      ...prev,
      { x_pct: Math.round(x_pct * 10) / 10, y_pct: Math.round(y_pct * 10) / 10, comment: "" },
    ]);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;
    const validPins = pins
      .filter((p) => p.comment.trim())
      .map((p) => ({ x_pct: p.x_pct, y_pct: p.y_pct, comment: p.comment.trim() }));
    if (!change.trim() && !states.length && !validPins.length) {
      toast.error("请添加至少一条批注、整体修改意见或勾选状态");
      return;
    }
    setSubmitting(true);
    try {
      for (const p of validPins) {
        await studioApi.invoke("studio.feedback", { artboard: board.id, ...p });
      }
      const res = await studioApi.invoke<AsyncJobEnvelope>("studio.iterate", {
        artboard: board.id,
        change: change.trim() || undefined,
        pins: validPins,
        states,
        image_size: "4K",
        async_mode: true,
      });
      onClose();
      if (res.async && res.job?.id) {
        trackJobStream(res.job.id, `迭代「${board.name}」`, {
          onComplete: () => {
            fitCanvas();
          },
        });
        toast.info("已提交后台生成，可在右下角查看进度与取消");
        return;
      }
      await loadSnapshot();
      fitCanvas();
      toast.success("下一版本画板已生成");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal open={open} onOpenChange={(v) => !v && onClose()} title={`定位批注与迭代 · ${board.name}`} size="xl">
      <AiAssistBanner title="AI 视觉批注助手（输入自然语言修改想法，自动打点定位）">
        <div className="flex gap-2">
          <Input
            value={idea}
            onChange={(e) => setIdea(e.target.value)}
            placeholder="例如：顶部数据太拥挤，把开跑按钮放到底部并补一个空状态"
          />
          <Button variant="ai" size="sm" onClick={() => void handleAiPlan()}>
            <Sparkles className="w-3.5 h-3.5" />
            AI 自动打点
          </Button>
        </div>
      </AiAssistBanner>

      <div className="grid grid-cols-1 md:grid-cols-[1.05fr_1fr] gap-4">
        <div className="space-y-2">
          <p className="text-xs text-[var(--text-muted)]">点击画面任意位置放置批注点：</p>
          <div className="rounded-xl bg-[var(--bg-subtle)] border border-[var(--border)] p-3 flex justify-center">
            <div className="relative inline-block cursor-crosshair" onClick={handleStageClick}>
              <img
                ref={imgRef}
                src={artboardImageUrl(board.id)}
                alt={board.name}
                className="block max-h-[440px] w-auto rounded-lg"
              />
              {pins.map((p, idx) => (
                <span
                  key={idx}
                  style={{ left: `${p.x_pct}%`, top: `${p.y_pct}%` }}
                  className="absolute -translate-x-1/2 -translate-y-1/2 w-5 h-5 rounded-full bg-rose-600 text-white text-[11px] font-bold inline-flex items-center justify-center shadow pointer-events-none"
                >
                  {idx + 1}
                </span>
              ))}
            </div>
          </div>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="flex flex-col gap-3">
          <Field label={`画面定位批注 (${pins.length})`}> 
            <div className="space-y-1.5 max-h-[190px] overflow-y-auto">
              {pins.length === 0 ? (
                <div className="rounded-lg bg-[var(--bg-elevated)] p-2.5 text-xs text-[var(--text-dim)]">
                  尚未添加批注点，点击左侧画面即可标记。
                </div>
              ) : (
                pins.map((p, idx) => (
                  <div key={idx} className="flex items-center gap-1.5">
                    <span className="w-5 h-5 rounded-full bg-rose-600 text-white text-[11px] font-bold inline-flex items-center justify-center shrink-0">
                      {idx + 1}
                    </span>
                    <Input
                      value={p.comment}
                      placeholder="输入针对此处的修改意见..."
                      onChange={(e) =>
                        setPins((prev) => prev.map((it, i) => (i === idx ? { ...it, comment: e.target.value } : it)))
                      }
                    />
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => setPins((prev) => prev.filter((_, i) => i !== idx))}
                    >
                      <X className="w-3.5 h-3.5" />
                    </Button>
                  </div>
                ))
              )}
            </div>
          </Field>

          <Field label="整体修改补充（可选）">
            <Textarea
              rows={2}
              value={change}
              onChange={(e) => setChange(e.target.value)}
              placeholder="例如：整体提升数据卡片对比度，主按钮更醒目"
            />
          </Field>

          <Field label="同时衍生页面状态（可选）">
            <div className="flex flex-wrap gap-3">
              {QUICK_STATES.map(([key, label]) => (
                <label key={key} className="flex items-center gap-1.5 text-xs cursor-pointer">
                  <input
                    type="checkbox"
                    checked={states.includes(key)}
                    onChange={() =>
                      setStates((prev) => (prev.includes(key) ? prev.filter((x) => x !== key) : [...prev, key]))
                    }
                    className="accent-indigo-600"
                  />
                  {label}
                </label>
              ))}
            </div>
          </Field>

          <div className="flex justify-end gap-2 pt-2 mt-auto border-t border-[var(--border)]">
            <Button variant="ghost" onClick={onClose} disabled={submitting}>取消</Button>
            <Button type="submit" variant="primary" disabled={submitting}>
              {submitting ? "正在提交..." : "按批注生成下一版"}
            </Button>
          </div>
        </form>
      </div>
    </Modal>
  );
}

interface PlannedStateItem {
  state_key: string;
  title: string;
  trigger_condition: string;
  ui_changes: string;
  prompt_directive: string;
}

export function StateExpansionModal({
  open,
  board,
  onClose,
}: {
  open: boolean;
  board: Artboard;
  onClose: () => void;
}) {
  const { projectId, setBusy, loadSnapshot, fitCanvas, setStage, trackJobStream, creationDefaults } = useStudioStore();
  const [idea, setIdea] = useState("");
  const [rationale, setRationale] = useState("");
  const [planned, setPlanned] = useState<PlannedStateItem[]>([]);
  const [checked, setChecked] = useState<Set<number>>(new Set());
  const [submitting, setSubmitting] = useState(false);

  const handlePlan = async () => {
    try {
      setBusy(`AI 正在为「${board.name}」量身规划产品交互状态...`);
      const res = await studioApi.invoke<{ plan: { rationale?: string; states?: PlannedStateItem[] } }>(
        "ai.plan_states",
        { artboard: board.id, idea: idea.trim(), execute_generation: false },
      );
      const list = res.plan?.states ?? [];
      setPlanned(list);
      setChecked(new Set(list.map((_, i) => i)));
      setRationale(res.plan?.rationale || "");
      toast.success(`已规划 ${list.length} 个定制交互状态`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleGenerate = async () => {
    if (submitting) return;
    const selected = planned.filter((_, i) => checked.has(i));
    if (!selected.length) {
      toast.error("请至少勾选一个状态");
      return;
    }
    setSubmitting(true);
    try {
      const res = await studioApi.invoke<AsyncJobEnvelope>("studio.iterate", {
        artboard: board.id,
        state_specs: selected.map((s) => ({
          state_key: s.state_key,
          title: s.title,
          prompt_directive: s.prompt_directive,
        })),
        image_size: creationDefaults.image_size,
        async_mode: creationDefaults.async_mode,
      });
      onClose();
      if (res.async && res.job?.id) {
        trackJobStream(res.job.id, `扩展 ${selected.length} 个状态 · ${board.name}`, {
          onComplete: async () => {
            if (projectId) {
              await studioApi.invoke("studio.layout", { project: projectId, stage: "prototype" }).catch(() => {});
              await loadSnapshot();
            }
            setStage("prototype");
            fitCanvas();
          },
        });
        toast.info("已提交后台生成，可在右下角查看进度与取消");
        return;
      }
      if (projectId) {
        await studioApi.invoke("studio.layout", { project: projectId, stage: "prototype" });
      }
      await loadSnapshot();
      setStage("prototype");
      fitCanvas();
      toast.success(`已生成 ${selected.length} 个状态画板并整齐排列`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal open={open} onOpenChange={(v) => !v && onClose()} title={`AI 状态扩展工坊 · ${board.name}`} size="lg">
      <AiAssistBanner title="AI 交互设计师（基于产品定义、StyleDNA 与本页截图，量身规划交互状态）">
        <div className="flex gap-2">
          <Input
            value={idea}
            onChange={(e) => setIdea(e.target.value)}
            placeholder="可选要求，例如：补齐首次无数据空态、弱网加载骨架态、夜间深色模式"
          />
          <Button variant="ai" size="sm" onClick={() => void handlePlan()}>
            <Sparkles className="w-3.5 h-3.5" />
            AI 规划状态
          </Button>
        </div>
        {rationale && <p className="text-xs text-violet-900/90">{rationale}</p>}
      </AiAssistBanner>

      <div className="space-y-2 max-h-[320px] overflow-y-auto">
        {planned.length === 0 ? (
          <div className="rounded-xl border border-dashed border-[var(--border-strong)] p-4 text-xs text-[var(--text-muted)]">
            点击上方「AI 规划状态」，系统将读取本页画面与产品架构，输出定制化的状态转换方案。
          </div>
        ) : (
          planned.map((s, idx) => (
            <label
              key={s.state_key}
              className="flex items-start gap-2.5 rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-3 cursor-pointer"
            >
              <input
                type="checkbox"
                checked={checked.has(idx)}
                onChange={() =>
                  setChecked((prev) => {
                    const next = new Set(prev);
                    if (next.has(idx)) next.delete(idx);
                    else next.add(idx);
                    return next;
                  })
                }
                className="mt-1 accent-indigo-600"
              />
              <div className="space-y-0.5 flex-1">
                <div className="flex items-center justify-between">
                  <strong className="text-xs text-[var(--text)]">{s.title}</strong>
                  <Badge tone="violet">{s.state_key}</Badge>
                </div>
                <p className="text-[11.5px] text-[var(--text-muted)]">触发：{s.trigger_condition}</p>
                <p className="text-[11.5px] text-[var(--text-muted)]">表现：{s.ui_changes}</p>
              </div>
            </label>
          ))
        )}
      </div>

      <div className="flex justify-end gap-2 pt-2 border-t border-[var(--border)]">
        <Button variant="ghost" onClick={onClose} disabled={submitting}>取消</Button>
        <Button variant="primary" disabled={checked.size === 0 || submitting} onClick={() => void handleGenerate()}>
          {submitting ? "正在提交..." : `批量生成所选状态 (${checked.size})`}
        </Button>
      </div>
    </Modal>
  );
}

export function BatchTransformModal({
  open,
  artboardIds,
  onClose,
}: {
  open: boolean;
  artboardIds: string[];
  onClose: () => void;
}) {
  const { projectId, snapshot, loadSnapshot, fitCanvas, setStage, trackJobStream } = useStudioStore();
  const picked = artboardIds.slice(0, 4);
  const names = picked.map((id) => snapshot?.artboards.find((b) => b.id === id)?.name || id);
  const [stateKey, setStateKey] = useState("dark");
  const [mode, setMode] = useState<"sheet" | "individual">("sheet");
  const [change, setChange] = useState("");
  const [adopt, setAdopt] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!projectId || submitting) return;
    if (!stateKey && !change.trim()) {
      toast.error("请选择目标状态或输入全局修改指令");
      return;
    }
    setSubmitting(true);
    try {
      const res = await studioApi.invoke<AsyncJobEnvelope>("studio.batch_transform", {
        project: projectId,
        artboards: picked,
        state: stateKey || null,
        change: change.trim() || null,
        mode,
        adopt,
        auto_extract: true,
        async_mode: true,
      });
      onClose();
      if (res.async && res.job?.id) {
        trackJobStream(res.job.id, `跨页批量变换 (${picked.length} 页)`, {
          onComplete: async () => {
            await studioApi.invoke("studio.layout", { project: projectId, stage: "prototype" }).catch(() => {});
            await loadSnapshot();
            setStage("prototype");
            fitCanvas();
          },
        });
        toast.info("已提交后台生成，可在右下角查看进度与取消");
        return;
      }
      await studioApi.invoke("studio.layout", { project: projectId, stage: "prototype" });
      await loadSnapshot();
      setStage("prototype");
      fitCanvas();
      toast.success(`已完成 ${picked.length} 页批量统一变换并自动排版`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal open={open} onOpenChange={(v) => !v && onClose()} title={`跨页批量统一变换 (${picked.length} 页)`} size="lg">
      <div className="flex flex-wrap items-center gap-1.5 px-3 py-2 rounded-xl bg-violet-50/80 border border-violet-200/80 text-xs text-violet-900">
        <strong>目标画板：</strong>
        {names.map((n, i) => (
          <Badge key={i} tone="violet">{n}</Badge>
        ))}
      </div>
      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3.5">
        <div className="grid grid-cols-2 gap-3">
          <Field label="统一衍生状态（可选）">
            <Select value={stateKey} onChange={(e) => setStateKey(e.target.value)}>
              <option value="">不切换状态（仅应用全局修改）</option>
              <option value="dark">夜间深色模式 (dark)</option>
              <option value="empty">首次使用空状态 (empty)</option>
              <option value="loading">加载骨架态 (loading)</option>
              <option value="error">异常恢复态 (error)</option>
            </Select>
          </Field>
          <Field label="批处理策略">
            <Select value={mode} onChange={(e) => setMode(e.target.value as "sheet" | "individual")}>
              <option value="sheet">1 张 4K 合图批处理 + 自动切割（跨页最一致）</option>
              <option value="individual">逐页独立变换</option>
            </Select>
          </Field>
        </div>
        <Field label="全局统一修改指令（可选，可与状态叠加）">
          <Textarea
            rows={2}
            value={change}
            onChange={(e) => setChange(e.target.value)}
            placeholder="例如：将底部导航统一改为 3 个 Tab（今日/计划/数据），顶部增加通知铃铛"
          />
        </Field>
        <label className="flex items-center gap-2 text-xs text-[var(--text-muted)] cursor-pointer">
          <input type="checkbox" checked={adopt} onChange={(e) => setAdopt(e.target.checked)} className="accent-indigo-600" />
          非状态场景下，自动采纳新画板为各页面主版本并重绑跳转
        </label>
        <div className="flex justify-end gap-2 pt-2 border-t border-[var(--border)]">
          <Button variant="ghost" onClick={onClose} disabled={submitting}>取消</Button>
          <Button type="submit" variant="primary" disabled={submitting}>
            {submitting ? "正在提交..." : "开始跨页批量变换"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
