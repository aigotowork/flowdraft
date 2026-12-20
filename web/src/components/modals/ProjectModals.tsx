import { Sparkles } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import type { Platform, ProductSpec } from "@/domain/types";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { AiAssistBanner, Field, Input, Select, Textarea } from "@/components/ui/Field";
import { Modal } from "@/components/ui/Modal";
import { studioApi } from "@/services/StudioApiClient";
import { useStudioStore } from "@/store/studioStore";

export function CreateProjectModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { setBusy, refreshProjects, creationDefaults } = useStudioStore();
  const [idea, setIdea] = useState("");
  const [name, setName] = useState("");
  const [brief, setBrief] = useState("");
  const [platform, setPlatform] = useState<Platform>(creationDefaults.platform);
  const [constraints, setConstraints] = useState("");
  const [plannedSpec, setPlannedSpec] = useState<ProductSpec | null>(null);
  const [planNote, setPlanNote] = useState("");

  const handleAiPlan = async () => {
    if (!idea.trim()) {
      toast.error("请先输入一句产品想法");
      return;
    }
    try {
      setBusy("AI 正在梳理产品架构、模块与核心旅程...");
      const res = await studioApi.invoke<{ spec: ProductSpec; model: string }>("ai.plan_product", {
        idea: idea.trim(),
        create_project: false,
      });
      const spec = res.spec;
      setPlannedSpec(spec);
      setName(spec.name || "");
      setBrief(spec.brief || idea.trim());
      if (spec.platform) setPlatform(spec.platform);
      setConstraints((spec.constraints || []).join(", "));
      const mods = (spec.modules || []).map((m) => `${m.name}(${(m.key_screens || []).join("/")})`).join(" · ");
      setPlanNote(`已由 ${res.model} 梳理：${spec.tagline || ""} ${mods ? `｜ ${mods}` : ""}`);
      toast.success("AI 产品架构已回填，确认后即可创建项目");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !brief.trim()) return;
    const list = constraints
      .split(/[,，]/)
      .map((s) => s.trim())
      .filter(Boolean);
    try {
      setBusy("正在创建项目...");
      const proj = await studioApi.invoke<{ id: string; name: string }>("project.create", {
        name: name.trim(),
        brief: brief.trim(),
        platform,
        constraints: list,
        product_spec: plannedSpec || undefined,
      });
      onClose();
      await refreshProjects(proj.id);
      toast.success(`项目「${proj.name}」已创建`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <Modal open={open} onOpenChange={(v) => !v && onClose()} title="创建产品项目 · AI 产品架构梳理" size="lg">
      <AiAssistBanner title="AI 产品架构师（一句话自动梳理定位、信息架构与设计约束）">
        <div className="flex gap-2">
          <Input
            value={idea}
            onChange={(e) => setIdea(e.target.value)}
            placeholder="例如：面向城市跑步者的极简 AI 体能训练与配速分析 APP"
          />
          <Button variant="ai" size="sm" onClick={() => void handleAiPlan()}>
            <Sparkles className="w-3.5 h-3.5" />
            AI 梳理架构
          </Button>
        </div>
        {planNote && <p className="text-xs text-violet-900/90 leading-relaxed">{planNote}</p>}
      </AiAssistBanner>

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3.5">
        <Field label="产品名称">
          <Input value={name} onChange={(e) => setName(e.target.value)} required placeholder="例如：动脉 PulseRun" />
        </Field>
        <Field label="产品定位与核心场景">
          <Textarea
            rows={3}
            value={brief}
            onChange={(e) => setBrief(e.target.value)}
            required
            placeholder="描述目标用户、核心功能与产品气质"
          />
        </Field>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <Field label="目标平台">
            <Select value={platform} onChange={(e) => setPlatform(e.target.value as Platform)}>
              <option value="mobile">移动端 (Mobile)</option>
              <option value="web">网页端 (Web)</option>
              <option value="desktop">桌面端 (Desktop)</option>
            </Select>
          </Field>
          <Field label="全局约束（逗号分隔，可选）">
            <Input
              value={constraints}
              onChange={(e) => setConstraints(e.target.value)}
              placeholder="核心指标一目了然, 避免杂乱广告"
            />
          </Field>
        </div>
        <div className="flex justify-end gap-2 pt-2 border-t border-[var(--border)]">
          <Button variant="ghost" onClick={onClose}>取消</Button>
          <Button type="submit" variant="primary">创建并进入画布</Button>
        </div>
      </form>
    </Modal>
  );
}

export function ProductSpecModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { snapshot, setBusy, loadSnapshot } = useStudioStore();
  const proj = snapshot?.project;
  if (!proj) return null;
  const spec = proj.product_spec;

  const handleRefreshSpec = async () => {
    try {
      setBusy("AI 产品架构师正在梳理并挂载 ProductSpec...");
      await studioApi.invoke("ai.plan_product", {
        idea: `${proj.name}：${proj.brief}`,
        platform: proj.platform,
        project: proj.id,
      });
      await loadSnapshot();
      toast.success("ProductSpec 已更新并挂载到当前项目");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <Modal open={open} onOpenChange={(v) => !v && onClose()} title={`产品架构定义 · ${proj.name}`} size="lg">
      {spec ? (
        <div className="space-y-4">
          <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-3.5 space-y-1">
            <div className="flex items-center justify-between">
              <strong className="text-sm">{spec.name || proj.name}</strong>
              <Badge tone="accent">{proj.platform}</Badge>
            </div>
            {spec.tagline && <p className="text-xs font-medium text-indigo-700">{spec.tagline}</p>}
            <p className="text-xs text-[var(--text-muted)] leading-relaxed">{spec.brief || proj.brief}</p>
          </div>

          {(spec.modules?.length ?? 0) > 0 && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              {spec.modules.map((m) => (
                <div key={m.name} className="rounded-xl border border-[var(--border)] p-3 space-y-1">
                  <div className="text-xs font-semibold text-[var(--text)]">模块 · {m.name}</div>
                  <p className="text-[11.5px] text-[var(--text-muted)]">{m.purpose}</p>
                  <p className="text-[11px] text-indigo-600">页面：{(m.key_screens || []).join(" / ")}</p>
                </div>
              ))}
            </div>
          )}

          {(spec.journeys?.length ?? 0) > 0 && (
            <div className="space-y-2">
              {spec.journeys.map((j) => (
                <div key={j.name} className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-3">
                  <div className="text-xs font-semibold">旅程 · {j.name}</div>
                  <p className="text-xs text-[var(--text-muted)] mt-1">
                    {j.goal} — {(j.steps || []).join(" → ")}
                  </p>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-[var(--border-strong)] p-4 text-xs text-[var(--text-muted)] space-y-1">
          <strong className="text-[var(--text)] text-sm">{proj.name}</strong>
          <p>{proj.brief}</p>
          <p>尚未附加 AI 结构化 ProductSpec，点击下方按钮立即生成。</p>
        </div>
      )}

      <div className="flex justify-end gap-2 pt-2 border-t border-[var(--border)]">
        <Button variant="ai" onClick={() => void handleRefreshSpec()}>
          <Sparkles className="w-3.5 h-3.5" />
          {spec ? "AI 重新梳理架构" : "AI 补全 ProductSpec"}
        </Button>
        <Button variant="primary" onClick={onClose}>关闭</Button>
      </div>
    </Modal>
  );
}

export function StyleTokensModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { projectId, snapshot, setBusy, loadSnapshot } = useStudioStore();
  const activeId = snapshot?.project.active_style_id;
  const dna = snapshot?.styles.find((s) => s.id === activeId);

  const handleExtractTokens = async () => {
    if (!projectId || !dna) return;
    try {
      setBusy("VLM 正在从风格锚点提炼结构化 DesignTokens...");
      await studioApi.invoke("ai.analyze_style", {
        project: projectId,
        artboard: dna.anchor_artboard_id,
        style_id: dna.id,
      });
      await loadSnapshot();
      toast.success("DesignTokens 已提炼并自动注入后续编译");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <Modal
      open={open}
      onOpenChange={(v) => !v && onClose()}
      title={dna ? `Style DNA · ${dna.name}` : "Style DNA"}
      size="lg"
    >
      {!dna ? (
        <div className="rounded-xl border border-dashed border-[var(--border-strong)] p-4 text-xs text-[var(--text-muted)]">
          请先选中一个满意的画板，在顶部操作栏的「更多」菜单中点击「锚定为风格 DNA」。
        </div>
      ) : dna.tokens ? (
        <div className="space-y-4">
          <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-3.5 space-y-1">
            <div className="flex items-center justify-between">
              <strong className="text-sm">{dna.tokens.style_name || dna.name}</strong>
              <Badge tone="ok">已结构化</Badge>
            </div>
            <p className="text-xs text-[var(--text-muted)]">{dna.tokens.aesthetic_summary}</p>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
            {(dna.tokens.color_roles || []).map((c) => (
              <div key={`${c.role}_${c.hex}`} className="flex items-center gap-2.5 rounded-xl border border-[var(--border)] p-2.5">
                <span className="w-7 h-7 rounded-lg border border-black/10 shrink-0" style={{ background: c.hex }} />
                <div className="min-w-0">
                  <div className="text-xs font-semibold truncate">{c.role} · {c.hex}</div>
                  <div className="text-[11px] text-[var(--text-dim)] truncate">{c.usage}</div>
                </div>
              </div>
            ))}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            {[
              ["排版字阶", dna.tokens.typography_rules],
              ["圆角与间距", dna.tokens.spacing_and_radius],
              ["表面与层次", dna.tokens.surface_and_elevation],
              ["图标与图形", dna.tokens.icon_and_graphic_style],
            ].map(([label, val]) => (
              <div key={label} className="rounded-xl border border-[var(--border)] p-3">
                <div className="text-xs font-semibold text-[var(--text)]">{label}</div>
                <p className="text-[11.5px] text-[var(--text-muted)] mt-1 leading-relaxed">{val}</p>
              </div>
            ))}
          </div>

          <Field label="编译注入规则 (Compiled Rules)">
            <pre className="rounded-xl bg-slate-900 text-slate-100 p-3 text-[11.5px] overflow-x-auto whitespace-pre-wrap">
              {dna.tokens.compiled_rules || dna.rules}
            </pre>
          </Field>
        </div>
      ) : (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-4 text-xs text-[var(--text-muted)] space-y-2">
          <strong className="text-sm text-[var(--text)]">{dna.name}</strong>
          <p>当前仅提取基础调色板（{(dna.palette || []).join(", ")}）。点击下方按钮由 VLM 提炼完整 DesignTokens。</p>
        </div>
      )}

      <div className="flex justify-end gap-2 pt-2 border-t border-[var(--border)]">
        {dna && (
          <Button variant="ai" onClick={() => void handleExtractTokens()}>
            <Sparkles className="w-3.5 h-3.5" />
            VLM 提炼 / 刷新 Design Tokens
          </Button>
        )}
        <Button variant="primary" onClick={onClose}>关闭</Button>
      </div>
    </Modal>
  );
}
