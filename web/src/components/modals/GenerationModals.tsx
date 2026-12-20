import { Check, Plus, Sparkles, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { artboardImageUrl } from "@/domain/constants";
import type { Artboard, ScreenExtent } from "@/domain/types";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { AiAssistBanner, Field, Input, Select, Textarea } from "@/components/ui/Field";
import { Modal } from "@/components/ui/Modal";
import { cn } from "@/lib/cn";
import { studioApi } from "@/services/StudioApiClient";
import { useStudioStore } from "@/store/studioStore";

const MOODBOARD_KINDS = new Set(["exploration", "screen", "imported"]);

interface AsyncJobEnvelope {
  async?: boolean;
  job?: { id?: string };
}

export function ExploreModal({
  open,
  parentBoard,
  onClose,
}: {
  open: boolean;
  parentBoard?: Artboard | null;
  onClose: () => void;
}) {
  const { projectId, snapshot, setBusy, loadSnapshot, fitCanvas, setStage, trackJobStream, creationDefaults } = useStudioStore();
  const [idea, setIdea] = useState("");
  const [prompt, setPrompt] = useState("");
  const [count, setCount] = useState(creationDefaults.explore_count);
  const [mode, setMode] = useState<"sheet" | "individual">(creationDefaults.explore_mode);
  const [referenceIds, setReferenceIds] = useState<string[]>([]);
  const [directions, setDirections] = useState<Array<{ name: string; concept: string; palette_hint: string; prompt_hint: string }>>([]);
  const [submitting, setSubmitting] = useState(false);

  const moodboardCandidates = (snapshot?.artboards ?? []).filter(
    (b) => b.status !== "archived" && MOODBOARD_KINDS.has(b.kind) && b.id !== parentBoard?.id,
  );

  const toggleReference = (id: string) => {
    setReferenceIds((prev) => {
      if (prev.includes(id)) return prev.filter((x) => x !== id);
      if (prev.length >= 4) {
        toast.info("最多选择 4 张风格融合参考图");
        return prev;
      }
      return [...prev, id];
    });
  };

  const handleAiPlan = async () => {
    if (!projectId) return;
    try {
      setBusy("AI 创意总监正在定制视觉探索方向...");
      const res = await studioApi.invoke<{
        plan: {
          focus_prompt?: string;
          directions?: Array<{ name: string; concept: string; palette_hint: string; prompt_hint: string }>;
        };
      }>("ai.plan_explore", {
        project: projectId,
        idea: idea.trim(),
        count,
        parent_artboard: parentBoard?.id || null,
        execute_generation: false,
      });
      setPrompt(res.plan.focus_prompt || idea.trim());
      setDirections(res.plan.directions || []);
      toast.success(`已定制 ${res.plan.directions?.length ?? 0} 条专属视觉方向`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!projectId || submitting) return;
    const payload: Record<string, unknown> = {
      project: projectId,
      count,
      mode,
      image_size: creationDefaults.image_size,
      auto_extract: creationDefaults.auto_extract,
      async_mode: creationDefaults.async_mode,
    };
    if (prompt.trim()) payload.prompt = prompt.trim();
    if (parentBoard) payload.parent_artboard = parentBoard.id;
    if (referenceIds.length > 0) payload.reference_artboards = referenceIds;
    if (directions.length === count) {
      payload.hints = directions.map((d) => `${d.name}: ${d.prompt_hint}`);
    }
    setSubmitting(true);
    try {
      const res = await studioApi.invoke<
        AsyncJobEnvelope & { extracted_artboards?: Artboard[]; artboards?: Artboard[] }
      >("studio.explore", payload);
      onClose();
      if (res.async && res.job?.id) {
        const label = parentBoard ? `沿「${parentBoard.name}」裂变探索` : "4K 视觉方向探索";
        trackJobStream(res.job.id, label, {
          onComplete: () => {
            setStage("explore");
            fitCanvas();
          },
        });
        toast.info("已提交后台生成，可在右下角查看进度与取消");
        return;
      }
      await loadSnapshot();
      setStage("explore");
      fitCanvas();
      const n = res.extracted_artboards?.length || res.artboards?.length || 0;
      toast.success(`已产出 ${n} 个方向画板`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      onOpenChange={(v) => !v && onClose()}
      title={parentBoard ? `沿「${parentBoard.name}」裂变探索` : "4K 产品视觉方向探索"}
      size="lg"
    >
      <AiAssistBanner title="AI 创意总监（按产品领域定制高审美正交方向）">
        <div className="flex gap-2">
          <Input
            value={idea}
            onChange={(e) => setIdea(e.target.value)}
            placeholder="可选想法，例如：偏向专业运动数据感，或对比暗色与暖纸极简"
          />
          <Button variant="ai" size="sm" onClick={() => void handleAiPlan()}>
            <Sparkles className="w-3.5 h-3.5" />
            AI 规划方向
          </Button>
        </div>
        {directions.length > 0 && (
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 pt-1">
            {directions.map((d) => (
              <div key={d.name} className="rounded-lg bg-[var(--bg-panel)] border border-violet-200/70 p-2.5 space-y-0.5">
                <div className="text-xs font-semibold text-[var(--text)]">{d.name}</div>
                <div className="text-[11px] text-[var(--text-muted)]">{d.concept}</div>
                <div className="text-[11px] text-indigo-600">{d.palette_hint}</div>
              </div>
            ))}
          </div>
        )}
      </AiAssistBanner>

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3.5">
        <Field label="探索切入点（可选）">
          <Textarea
            rows={2}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="例如：聚焦今日训练概览与一键开跑"
          />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="发散方向数量">
            <Select value={count} onChange={(e) => setCount(Number(e.target.value))}>
              <option value={2}>2 个方向</option>
              <option value={3}>3 个正交方向（推荐）</option>
              <option value={4}>4 个方向</option>
            </Select>
          </Field>
          <Field label="生成策略">
            <Select value={mode} onChange={(e) => setMode(e.target.value as "sheet" | "individual")}>
              <option value="sheet">1 张 4K 合图 + 自动切割（省成本）</option>
              <option value="individual">逐张独立精绘</option>
            </Select>
          </Field>
        </div>
        {moodboardCandidates.length > 0 && (
          <Field label={`多图风格融合参考（Moodboard，最多 4 张${referenceIds.length > 0 ? ` · 已选 ${referenceIds.length}/4` : ""}）`}>
            <div
              data-testid="explore-moodboard-picker"
              className="grid grid-cols-4 sm:grid-cols-6 gap-2 max-h-36 overflow-y-auto p-1 rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)]/60"
            >
              {moodboardCandidates.map((b) => {
                const selected = referenceIds.includes(b.id);
                return (
                  <button
                    key={b.id}
                    type="button"
                    onClick={() => toggleReference(b.id)}
                    title={b.name}
                    className={cn(
                      "relative group rounded-lg overflow-hidden border text-left transition cursor-pointer bg-[var(--bg-panel-solid)]",
                      selected
                        ? "border-indigo-500 ring-2 ring-indigo-500/30"
                        : "border-[var(--border)] hover:border-indigo-300",
                    )}
                  >
                    <div className="aspect-[3/4] w-full bg-[var(--bg-subtle)] overflow-hidden">
                      <img
                        src={artboardImageUrl(b.id, b.created_at)}
                        alt={b.name}
                        className="w-full h-full object-cover"
                      />
                    </div>
                    <div className="px-1.5 py-1 text-[10px] font-medium text-[var(--text)] truncate">{b.name}</div>
                    {selected && (
                      <span className="absolute top-1 right-1 h-4 w-4 rounded-full bg-indigo-600 text-white inline-flex items-center justify-center shadow-xs">
                        <Check className="w-2.5 h-2.5" strokeWidth={3} />
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </Field>
        )}
        <div className="flex justify-end gap-2 pt-2 border-t border-[var(--border)]">
          <Button variant="ghost" onClick={onClose} disabled={submitting}>取消</Button>
          <Button type="submit" variant="primary" disabled={submitting}>
            {submitting ? "正在提交..." : "编译并生成探索方向"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

export function PrototypeModal({
  open,
  initialScreens,
  referenceArtboardIds = [],
  onClose,
}: {
  open: boolean;
  initialScreens?: Array<{ name: string; brief: string; extent: ScreenExtent }> | null;
  referenceArtboardIds?: string[];
  onClose: () => void;
}) {
  const { projectId, snapshot, setBusy, loadSnapshot, fitCanvas, setStage, trackJobStream, creationDefaults } = useStudioStore();
  const refIds = referenceArtboardIds.slice(0, 4);
  const refBoards = refIds
    .map((id) => snapshot?.artboards.find((b) => b.id === id))
    .filter((b): b is Artboard => Boolean(b));

  const [idea, setIdea] = useState("");
  const [planCount, setPlanCount] = useState(3);
  const [planNote, setPlanNote] = useState("");
  const [screens, setScreens] = useState<Array<{ name: string; brief: string; extent: ScreenExtent }>>(
    initialScreens?.length
      ? initialScreens
      : [
          { name: "今日概览", brief: "运动圆环、今日目标与一键开跑主入口", extent: "viewport" },
          { name: "训练计划", brief: "可向下滑动的多周课程列表、部位筛选与动作卡片", extent: "scroll" },
          { name: "运动记录", brief: "配速曲线、心率区间与历史里程统计", extent: "viewport" },
        ],
  );
  const [mode, setMode] = useState<"auto" | "single">("auto");
  const [canvasBg, setCanvasBg] = useState("#CBD5E1");
  const [autoExtract, setAutoExtract] = useState(creationDefaults.auto_extract);
  const [submitting, setSubmitting] = useState(false);

  const handleAiPlan = async () => {
    if (!projectId) return;
    try {
      setBusy("AI 产品设计师正在规划页面流与信息架构...");
      const res = await studioApi.invoke<{
        plan: {
          flow_name: string;
          rationale: string;
          screens: Array<{ name: string; brief: string; extent: ScreenExtent }>;
        };
      }>("ai.plan_prototype", {
        project: projectId,
        idea: idea.trim(),
        count: planCount,
        reference_artboards: refIds,
        execute_generation: false,
      });
      setScreens(res.plan.screens || []);
      setPlanNote(`${res.plan.flow_name}：${res.plan.rationale}`);
      toast.success(`已规划 ${res.plan.screens?.length ?? 0} 个原型页面`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!projectId || submitting) return;
    const valid = screens.filter((s) => s.name.trim() && s.brief.trim());
    if (!valid.length) return;
    setSubmitting(true);
    try {
      const res = await studioApi.invoke<AsyncJobEnvelope & { extracted_artboards?: Artboard[] }>("studio.prototype", {
        project: projectId,
        screens: valid,
        mode,
        canvas_bg: canvasBg,
        reference_artboards: refIds,
        image_size: creationDefaults.image_size,
        auto_extract: autoExtract,
        async_mode: creationDefaults.async_mode,
      });
      onClose();
      if (res.async && res.job?.id) {
        trackJobStream(res.job.id, `4K 原型生成 (${valid.length} 页)`, {
          onComplete: () => {
            setStage("prototype");
            fitCanvas();
          },
        });
        toast.info("已提交后台生成，可在右下角查看进度与取消");
        return;
      }
      await loadSnapshot();
      setStage("prototype");
      fitCanvas();
      toast.success(`4K 原型已生成，自动切割出 ${res.extracted_artboards?.length ?? 0} 个独立页面`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal open={open} onOpenChange={(v) => !v && onClose()} title="4K 多画板产品原型" size="lg">
      {refBoards.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 px-3 py-2 rounded-xl bg-blue-50/80 border border-blue-200/80 text-xs text-blue-900">
          <strong>跨页结构参考 ({refBoards.length})：</strong>
          {refBoards.map((b) => (
            <Badge key={b.id} tone="accent">{b.name}</Badge>
          ))}
          <span className="text-blue-700/80">自动继承导航栏、卡片组件与数据字段</span>
        </div>
      )}

      <AiAssistBanner title="AI 产品设计师（结合产品架构与缺失页自动规划页面清单）">
        <div className="flex gap-2">
          <Input
            value={idea}
            onChange={(e) => setIdea(e.target.value)}
            placeholder="例如：补全核心开跑训练闭环，或留空自动识别缺失页面"
          />
          <Select className="w-24" value={planCount} onChange={(e) => setPlanCount(Number(e.target.value))}>
            <option value={2}>2 页</option>
            <option value={3}>3 页</option>
            <option value={4}>4 页</option>
          </Select>
          <Button variant="ai" size="sm" onClick={() => void handleAiPlan()}>
            <Sparkles className="w-3.5 h-3.5" />
            AI 规划
          </Button>
        </div>
        {planNote && <p className="text-xs text-violet-900/90">{planNote}</p>}
      </AiAssistBanner>

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3.5">
        <Field label="页面画板列表（单张 4K 建议 3–4 页）">
          <div className="space-y-2">
            {screens.map((row, idx) => (
              <div key={idx} className="grid grid-cols-[120px_1fr_108px_32px] gap-2 items-center">
                <Input
                  value={row.name}
                  placeholder="页面名"
                  required
                  onChange={(e) =>
                    setScreens((prev) => prev.map((r, i) => (i === idx ? { ...r, name: e.target.value } : r)))
                  }
                />
                <Input
                  value={row.brief}
                  placeholder="页面核心模块与内容"
                  required
                  onChange={(e) =>
                    setScreens((prev) => prev.map((r, i) => (i === idx ? { ...r, brief: e.target.value } : r)))
                  }
                />
                <Select
                  value={row.extent}
                  onChange={(e) =>
                    setScreens((prev) =>
                      prev.map((r, i) => (i === idx ? { ...r, extent: e.target.value as ScreenExtent } : r)),
                    )
                  }
                >
                  <option value="viewport">标准一屏</option>
                  <option value="scroll">长滑动画板</option>
                </Select>
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => setScreens((prev) => prev.filter((_, i) => i !== idx))}
                >
                  <X className="w-3.5 h-3.5" />
                </Button>
              </div>
            ))}
          </div>
          <Button
            variant="ghost"
            size="sm"
            className="self-start mt-1"
            onClick={() =>
              setScreens((prev) => [...prev, { name: "新页面", brief: "页面任务描述", extent: "viewport" }])
            }
          >
            <Plus className="w-3.5 h-3.5" />
            添加页面画板
          </Button>
        </Field>

        <div className="grid grid-cols-2 gap-3">
          <Field label="生成模式">
            <Select value={mode} onChange={(e) => setMode(e.target.value as "auto" | "single")}>
              <option value="auto">1 张 4K 多画板流程表（推荐）</option>
              <option value="single">逐页单独生成</option>
            </Select>
          </Field>
          <Field label="画布隔离底色 (Hex)">
            <Input value={canvasBg} onChange={(e) => setCanvasBg(e.target.value)} pattern="^#[0-9A-Fa-f]{6}$" />
          </Field>
        </div>

        <label className="flex items-center gap-2 text-xs text-[var(--text-muted)] cursor-pointer">
          <input
            type="checkbox"
            checked={autoExtract}
            onChange={(e) => setAutoExtract(e.target.checked)}
            className="accent-indigo-600"
          />
          生成后自动视觉检测变尺寸画板，并切割为独立页面
        </label>

        <div className="flex justify-end gap-2 pt-2 border-t border-[var(--border)]">
          <Button variant="ghost" onClick={onClose} disabled={submitting}>取消</Button>
          <Button type="submit" variant="primary" disabled={submitting}>
            {submitting ? "正在提交..." : "编译并生成 4K 原型"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

const SYSTEM_SECTIONS = [
  ["colors", "语义色板"],
  ["typography", "排版字阶"],
  ["buttons", "按钮状态"],
  ["cards", "卡片容器"],
  ["inputs", "表单输入"],
  ["icons", "图标体系"],
] as const;

export function SystemBoardModal({
  open,
  referenceArtboardIds = [],
  onClose,
}: {
  open: boolean;
  referenceArtboardIds?: string[];
  onClose: () => void;
}) {
  const { projectId, snapshot, loadSnapshot, fitCanvas, setStage, trackJobStream } = useStudioStore();
  const [sections, setSections] = useState<string[]>(SYSTEM_SECTIONS.map((s) => s[0]));
  const [extract, setExtract] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const refIds = referenceArtboardIds.slice(0, 4);
  const refBoards = refIds
    .map((id) => snapshot?.artboards.find((b) => b.id === id))
    .filter((b): b is Artboard => Boolean(b));

  const toggleSection = (key: string) => {
    setSections((prev) => (prev.includes(key) ? prev.filter((x) => x !== key) : [...prev, key]));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!projectId || submitting) return;
    if (!sections.length) {
      toast.error("请至少勾选一个模块");
      return;
    }
    setSubmitting(true);
    try {
      const res = await studioApi.invoke<AsyncJobEnvelope>("studio.system", {
        project: projectId,
        artboard: refIds.length === 1 ? refIds[0] : null,
        reference_artboards: refIds,
        sections,
        auto_extract_components: extract,
        image_size: "4K",
        async_mode: true,
      });
      onClose();
      if (res.async && res.job?.id) {
        trackJobStream(res.job.id, "4K 设计系统规范板", {
          onComplete: () => {
            setStage("system");
            fitCanvas();
          },
        });
        toast.info("已提交后台生成，可在右下角查看进度与取消");
        return;
      }
      await loadSnapshot();
      setStage("system");
      fitCanvas();
      toast.success("设计系统规范板已生成");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal open={open} onOpenChange={(v) => !v && onClose()} title="提炼设计系统规范板 (4K)">
      {refBoards.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 px-3 py-2 rounded-xl bg-emerald-50/80 border border-emerald-200/80 text-xs text-emerald-900">
          <strong>聚合参考画板 ({refBoards.length})：</strong>
          {refBoards.map((b) => (
            <Badge key={b.id} tone="ok">{b.name}</Badge>
          ))}
        </div>
      )}
      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
        <Field label="包含的规范模块">
          <div className="grid grid-cols-3 gap-2.5">
            {SYSTEM_SECTIONS.map(([key, label]) => (
              <label key={key} className="flex items-center gap-2 text-xs text-[var(--text)] cursor-pointer">
                <input
                  type="checkbox"
                  checked={sections.includes(key)}
                  onChange={() => toggleSection(key)}
                  className="accent-indigo-600"
                />
                {label}
              </label>
            ))}
          </div>
        </Field>
        <label className="flex items-center gap-2 text-xs text-[var(--text-muted)] cursor-pointer">
          <input
            type="checkbox"
            checked={extract}
            onChange={(e) => setExtract(e.target.checked)}
            className="accent-indigo-600"
          />
          生成后自动切分独立组件入素材库
        </label>
        <div className="flex justify-end gap-2 pt-2 border-t border-[var(--border)]">
          <Button variant="ghost" onClick={onClose} disabled={submitting}>取消</Button>
          <Button type="submit" variant="primary" disabled={submitting}>
            {submitting ? "正在提交..." : "生成 4K 设计系统板"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

export function AssetSheetModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { projectId, setBusy, loadSnapshot, setVaultOpen, trackJobStream } = useStudioStore();
  const [idea, setIdea] = useState("");
  const [category, setCategory] = useState("icon");
  const [styleNote, setStyleNote] = useState("");
  const [itemsText, setItemsText] = useState("快速记录, 成就奖杯, 心率监测, 训练计划");
  const [removeBg, setRemoveBg] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  const handleAiPlan = async () => {
    if (!projectId) return;
    try {
      setBusy("AI 素材总监正在规划配套素材清单...");
      const res = await studioApi.invoke<{ plan: { category?: string; style_note?: string; items?: string[] } }>(
        "ai.plan_assets",
        { project: projectId, idea: idea.trim(), category, count: 6, execute_generation: false },
      );
      if (res.plan.category) setCategory(res.plan.category);
      if (res.plan.style_note) setStyleNote(res.plan.style_note);
      if (res.plan.items?.length) setItemsText(res.plan.items.join(", "));
      toast.success(`已规划 ${res.plan.items?.length ?? 0} 个同风格素材`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!projectId || submitting) return;
    const items = itemsText
      .split(/[,，\n]/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (!items.length) return;
    setSubmitting(true);
    try {
      const res = await studioApi.invoke<AsyncJobEnvelope & { extracted_assets?: unknown[] }>("studio.assets", {
        project: projectId,
        category,
        items,
        style_note: styleNote.trim(),
        canvas_bg: "#FFFFFF",
        image_size: "4K",
        auto_extract: true,
        remove_bg: removeBg,
        async_mode: true,
      });
      onClose();
      if (res.async && res.job?.id) {
        trackJobStream(res.job.id, `4K 素材工厂 (${items.length} 项)`, {
          onComplete: () => {
            setVaultOpen(true);
          },
        });
        toast.info("已提交后台生成，可在右下角查看进度与取消");
        return;
      }
      await loadSnapshot();
      setVaultOpen(true);
      toast.success(`已自动提取 ${res.extracted_assets?.length ?? 0} 个透明素材并入库`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal open={open} onOpenChange={(v) => !v && onClose()} title="4K 批量素材 / 教学图工厂" size="lg">
      <AiAssistBanner title="AI 素材总监（结合项目风格与页面场景，自动推荐素材清单）">
        <div className="flex gap-2">
          <Input
            value={idea}
            onChange={(e) => setIdea(e.target.value)}
            placeholder="例如：为运动课程页生成一套动作示范图或成就徽章"
          />
          <Button variant="ai" size="sm" onClick={() => void handleAiPlan()}>
            <Sparkles className="w-3.5 h-3.5" />
            AI 规划素材
          </Button>
        </div>
      </AiAssistBanner>

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3.5">
        <div className="grid grid-cols-2 gap-3">
          <Field label="素材类别">
            <Select value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="icon">应用图标 (icon)</option>
              <option value="tutorial">教学示范图 (tutorial)</option>
              <option value="illustration">空态/引导插画 (illustration)</option>
              <option value="widget">卡片小组件 (widget)</option>
              <option value="sticker">徽章/贴纸 (sticker)</option>
            </Select>
          </Field>
          <Field label="风格补充（可选）">
            <Input value={styleNote} onChange={(e) => setStyleNote(e.target.value)} placeholder="例如：柔和手绘、3D 磨砂玻璃" />
          </Field>
        </div>
        <Field label="素材清单（逗号或换行分隔，最多 16 项）">
          <Textarea rows={3} value={itemsText} onChange={(e) => setItemsText(e.target.value)} required />
        </Field>
        <label className="flex items-center gap-2 text-xs text-[var(--text-muted)] cursor-pointer">
          <input
            type="checkbox"
            checked={removeBg}
            onChange={(e) => setRemoveBg(e.target.checked)}
            className="accent-indigo-600"
          />
          自动切割并执行本地去背（输出透明 PNG）
        </label>
        <div className="flex justify-end gap-2 pt-2 border-t border-[var(--border)]">
          <Button variant="ghost" onClick={onClose} disabled={submitting}>取消</Button>
          <Button type="submit" variant="primary" disabled={submitting}>
            {submitting ? "正在提交..." : "生成 4K 素材并去背入库"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
