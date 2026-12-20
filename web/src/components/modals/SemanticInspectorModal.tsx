import * as Tabs from "@radix-ui/react-tabs";
import { Play, ScanSearch, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { artboardImageUrl } from "@/domain/constants";
import type { PrototypeLink } from "@/domain/types";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Select } from "@/components/ui/Field";
import { Modal } from "@/components/ui/Modal";
import { cn } from "@/lib/cn";
import { studioApi } from "@/services/StudioApiClient";
import { useStudioStore } from "@/store/studioStore";

type SemanticTab = "hotspots" | "critique" | "missing" | "components";
type DragBox = { x0: number; y0: number; x1: number; y1: number };

const EMPTY_CLS = "rounded-xl border border-dashed border-[var(--border-strong)] p-4 text-xs text-[var(--text-muted)]";
const TAB_BODY_CLS = "flex-1 overflow-y-auto space-y-2 max-h-[370px]";
const CARD_CLS = "rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-3 space-y-1";
const SCREEN_KINDS = new Set(["screen", "state", "exploration", "imported"]);
const pctBox = (x: number, y: number, w: number, h: number) => ({ left: `${x}%`, top: `${y}%`, width: `${w}%`, height: `${h}%` });
const errMsg = (err: unknown) => (err instanceof Error ? err.message : String(err));

export function SemanticInspectorModal({
  open,
  boardId,
  autoAnalyzeIfMissing = true,
  onClose,
}: {
  open: boolean;
  boardId: string;
  autoAnalyzeIfMissing?: boolean;
  onClose: () => void;
}) {
  const imgRef = useRef<HTMLImageElement>(null);
  const autoTriggeredRef = useRef(false);
  const [tab, setTab] = useState<SemanticTab>("hotspots");
  const [dragBox, setDragBox] = useState<DragBox | null>(null);
  const { projectId, snapshot, setBusy, loadSnapshot, setModal, openPrototypePlayer } = useStudioStore();
  const board = snapshot?.artboards.find((b) => b.id === boardId);

  const runAnalyze = async (targetId: string, busyMsg: string, onSuccess: (count: number) => string) => {
    try {
      setBusy(busyMsg);
      const res = await studioApi.invoke<{ links?: unknown[] }>("ai.analyze_artboard", { artboard: targetId, sync_links: true });
      await loadSnapshot();
      toast.success(onSuccess(res.links?.length ?? 0));
    } catch (err) {
      toast.error(errMsg(err));
    } finally {
      setBusy(null);
    }
  };

  useEffect(() => {
    if (!open || !board || board.semantic || !autoAnalyzeIfMissing || autoTriggeredRef.current) return;
    autoTriggeredRef.current = true;
    void runAnalyze(
      board.id,
      `VLM 正在解析「${board.name}」的组件、热区与评审...`,
      (n) => `已识别 ${n} 个可点击热区并同步原型图`,
    );
  }, [open, board, autoAnalyzeIfMissing, setBusy, loadSnapshot]);

  if (!board || !snapshot) return null;
  const sem = board.semantic ?? {};
  const links = snapshot.links.filter((l) => l.source_artboard_id === board.id);
  const allScreens = snapshot.artboards.filter((b) => b.id !== board.id && SCREEN_KINDS.has(b.kind));
  const issues = sem.critique?.issues ?? [];
  const missing = sem.missing_screens ?? [];
  const missingTriggers = sem.missing_triggers ?? [];
  const contractViolations = sem.contract_violations ?? [];
  const components = sem.components ?? [];

  const pointPct = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!imgRef.current) return null;
    const rect = imgRef.current.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(100, ((e.clientX - rect.left) / rect.width) * 100)),
      y: Math.max(0, Math.min(100, ((e.clientY - rect.top) / rect.height) * 100)),
    };
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (tab !== "hotspots") return;
    const pt = pointPct(e);
    if (pt) setDragBox({ x0: pt.x, y0: pt.y, x1: pt.x, y1: pt.y });
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!dragBox) return;
    const pt = pointPct(e);
    if (pt) setDragBox((prev) => (prev ? { ...prev, x1: pt.x, y1: pt.y } : null));
  };

  const upsertLink = async (payload: Record<string, unknown>, successMsg: string) => {
    try {
      await studioApi.invoke("prototype.link_upsert", payload as never);
      await loadSnapshot();
      toast.success(successMsg);
    } catch (err) {
      toast.error(errMsg(err));
    }
  };

  const handlePointerUp = async () => {
    if (!dragBox || !projectId) return;
    const box = dragBox;
    setDragBox(null);
    const w = Math.abs(box.x1 - box.x0);
    const h = Math.abs(box.y1 - box.y0);
    if (w < 2.5 || h < 2.5) return;
    const defaultTarget = allScreens[0] || null;
    await upsertLink(
      {
        project: projectId,
        source_artboard: board.id,
        target_artboard: defaultTarget?.id ?? null,
        target_screen_name: defaultTarget?.name ?? "新目标页",
        label: "自定义热区",
        x_pct: Math.round(Math.min(box.x0, box.x1) * 10) / 10,
        y_pct: Math.round(Math.min(box.y0, box.y1) * 10) / 10,
        w_pct: Math.round(w * 10) / 10,
        h_pct: Math.round(h * 10) / 10,
      },
      "已框选新增可点击热区",
    );
  };

  const handleLinkTargetChange = async (l: PrototypeLink, targetId: string) => {
    if (!projectId) return;
    const tid = targetId || null;
    await upsertLink(
      {
        project: projectId,
        source_artboard: board.id,
        target_artboard: tid,
        target_screen_name: tid ? allScreens.find((s) => s.id === tid)?.name || l.target_screen_name : l.target_screen_name,
        hotspot_id: l.hotspot_id,
        label: l.label,
        trigger: l.trigger,
        transition: l.transition,
        x_pct: l.x_pct,
        y_pct: l.y_pct,
        w_pct: l.w_pct,
        h_pct: l.h_pct,
      },
      "热区跳转目标已更新",
    );
  };

  const handleDeleteLink = async (linkId: string) => {
    try {
      await studioApi.invoke("prototype.link_delete", { link: linkId });
      await loadSnapshot();
      toast.success("热区已删除");
    } catch (err) {
      toast.error(errMsg(err));
    }
  };

  const tabItems: Array<[SemanticTab, string]> = [
    ["hotspots", `热区 (${links.length})`],
    ["critique", `评审 (${sem.critique?.score ? sem.critique.score.toFixed(1) : "-"})`],
    ["missing", `缺失页 (${missing.length})`],
    ["components", `组件 (${components.length})`],
  ];

  return (
    <Modal
      open={open}
      onOpenChange={(v) => !v && onClose()}
      title={`AI 视觉语义解析 · ${board.name}`}
      subtitle={sem.summary || "在「热区跳转」下可直接拖拽框选新增热区"}
      size="xl"
    >
      <div className="grid grid-cols-1 md:grid-cols-[1fr_1.1fr] gap-4">
        <div className="rounded-xl bg-[var(--bg-subtle)] border border-[var(--border)] p-3 flex items-start justify-center">
          <div className="relative inline-block cursor-crosshair select-none" onPointerDown={handlePointerDown} onPointerMove={handlePointerMove} onPointerUp={() => void handlePointerUp()}>
            <img ref={imgRef} src={artboardImageUrl(board.id)} alt={board.name} draggable={false} className="block max-h-[470px] w-auto rounded-lg" />
            {tab === "hotspots" && links.map((l) => (
              <div
                key={l.id}
                style={pctBox(l.x_pct, l.y_pct, l.w_pct, l.h_pct)}
                className={cn("absolute rounded border-2 pointer-events-none", l.target_artboard_id ? "border-blue-500 bg-blue-500/15" : "border-amber-500 border-dashed bg-amber-500/15")}
              />
            ))}
            {dragBox && (
              <div
                style={pctBox(Math.min(dragBox.x0, dragBox.x1), Math.min(dragBox.y0, dragBox.y1), Math.abs(dragBox.x1 - dragBox.x0), Math.abs(dragBox.y1 - dragBox.y0))}
                className="absolute border-2 border-indigo-600 bg-indigo-500/20 rounded pointer-events-none"
              />
            )}
            {tab === "critique" && issues.map((iss, idx) => (
              <span key={idx} style={{ left: `${iss.x_pct}%`, top: `${iss.y_pct}%` }} className="absolute -translate-x-1/2 -translate-y-1/2 w-5 h-5 rounded-full bg-rose-600 text-white text-[11px] font-bold inline-flex items-center justify-center shadow pointer-events-none">
                {idx + 1}
              </span>
            ))}
            {tab === "components" && components.map((c, idx) => (
              <div key={idx} title={c.name} style={pctBox(c.x_pct, c.y_pct, c.w_pct, c.h_pct)} className="absolute border border-emerald-500/80 bg-emerald-500/10 rounded-xs pointer-events-none" />
            ))}
          </div>
        </div>

        <Tabs.Root value={tab} onValueChange={(v) => setTab(v as SemanticTab)} className="flex flex-col min-h-[420px]">
          <Tabs.List className="flex gap-1 p-1 rounded-xl bg-[var(--bg-elevated)] border border-[var(--border)] mb-3">
            {tabItems.map(([val, label]) => (
              <Tabs.Trigger key={val} value={val} className="flex-1 py-1.5 rounded-lg text-xs font-medium text-[var(--text-muted)] data-[state=active]:bg-[var(--bg-panel-solid)] data-[state=active]:text-[var(--text)] data-[state=active]:shadow-xs cursor-pointer">
                {label}
              </Tabs.Trigger>
            ))}
          </Tabs.List>

          <Tabs.Content value="hotspots" className={TAB_BODY_CLS}>
            {links.length === 0 ? (
              <div className={EMPTY_CLS}>暂无热区，点击「重新 VLM 解析」自动识别或在左侧图片上拖拽框选。</div>
            ) : links.map((l) => (
              <div key={l.id} className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-2.5 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <strong className="text-xs">{l.label}</strong>
                  <Badge tone={l.target_artboard_id ? "ok" : "warn"}>{l.target_artboard_id ? "已绑定" : "待生成目标页"}</Badge>
                </div>
                <div className="flex items-center gap-2">
                  <Select className="h-8 py-1 text-xs" value={l.target_artboard_id ?? ""} onChange={(e) => void handleLinkTargetChange(l, e.target.value)}>
                    <option value="">-- 未绑定 ({l.target_screen_name || "无"}) --</option>
                    {allScreens.map((s) => <option key={s.id} value={s.id}>→ {s.name}</option>)}
                  </Select>
                  <Button variant="ghost" size="icon" onClick={() => void handleDeleteLink(l.id)}>
                    <Trash2 className="w-3.5 h-3.5 text-slate-500" />
                  </Button>
                </div>
              </div>
            ))}
          </Tabs.Content>

          <Tabs.Content value="critique" className={TAB_BODY_CLS}>
            {sem.critique ? (
              <>
                <div className={CARD_CLS}>
                  <div className="flex items-center justify-between">
                    <strong className="text-xs">综合视觉与可用性评分</strong>
                    <Badge tone="ok">{sem.critique.score.toFixed(1)} / 10</Badge>
                  </div>
                  <p className="text-xs text-[var(--text-muted)]">亮点：{(sem.critique.strengths || []).join("；") || "-"}</p>
                </div>
                {issues.map((iss, idx) => (
                  <div key={idx} className="rounded-xl border border-[var(--border)] p-3 space-y-1">
                    <div className="flex items-center justify-between">
                      <strong className="text-xs">#{idx + 1} {iss.area}</strong>
                      <Badge tone={iss.severity === "high" ? "danger" : "warn"}>{iss.severity}</Badge>
                    </div>
                    <p className="text-xs text-[var(--text-muted)]">{iss.problem}</p>
                    <p className="text-xs text-indigo-700">建议：{iss.suggestion}</p>
                  </div>
                ))}
                {(missingTriggers.length > 0 || contractViolations.length > 0) && (
                  <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3 space-y-1.5">
                    <strong className="text-xs text-amber-900">v6 契约核验缺口</strong>
                    {missingTriggers.length > 0 && (
                      <p className="text-xs text-amber-800">漏画交互入口：{missingTriggers.join("、")}</p>
                    )}
                    {contractViolations.length > 0 && (
                      <ul className="list-disc pl-4 text-xs text-amber-800 space-y-0.5">
                        {contractViolations.map((v, i) => <li key={i}>{v}</li>)}
                      </ul>
                    )}
                  </div>
                )}
                {(issues.length > 0 || missingTriggers.length > 0 || contractViolations.length > 0) && (
                  <div className="flex flex-wrap gap-2">
                    <Button
                      variant="primary"
                      size="sm"
                      onClick={() =>
                        setModal({
                          type: "review-pin",
                          board,
                          seedPins: [
                            ...issues.map((i) => ({ x_pct: i.x_pct, y_pct: i.y_pct, comment: i.suggestion })),
                            ...missingTriggers.map((t) => ({ x_pct: 50, y_pct: 85, comment: `补齐契约要求的交互入口：${t}` })),
                            ...contractViolations.map((v) => ({ x_pct: 50, y_pct: 12, comment: `修正契约偏差：${v}` })),
                          ],
                        })
                      }
                    >
                      转为定位批注去迭代
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={async () => {
                        if (!projectId) return;
                        const topSummary =
                          issues[0]?.problem ||
                          contractViolations[0] ||
                          (missingTriggers.length ? `漏画交互入口：${missingTriggers.join("、")}` : "");
                        if (!topSummary) return;
                        try {
                          await studioApi.invoke("review.record", {
                            project: projectId,
                            artboard: board.id,
                            author: "vlm",
                            kind: "critique",
                            severity: issues[0]?.severity === "high" ? "high" : "medium",
                            summary: topSummary,
                            rationale: issues[0]?.suggestion || "",
                          });
                          await loadSnapshot();
                          toast.success("已沉淀至视觉反馈记忆");
                        } catch (err) {
                          toast.error(errMsg(err));
                        }
                      }}
                    >
                      沉淀为反馈记忆
                    </Button>
                  </div>
                )}
              </>
            ) : <div className={EMPTY_CLS}>暂无评审数据，请点击下方重新解析。</div>}
          </Tabs.Content>

          <Tabs.Content value="missing" className={TAB_BODY_CLS}>
            {missing.length === 0 ? (
              <div className={EMPTY_CLS}>当前画板所有热区均已闭环或无缺失页建议。</div>
            ) : (
              <>
                {missing.map((m) => (
                  <div key={m.name} className={CARD_CLS}>
                    <div className="flex items-center justify-between">
                      <strong className="text-xs">{m.name}</strong>
                      <Badge>{m.extent || "viewport"}</Badge>
                    </div>
                    <p className="text-xs text-[var(--text-muted)]">{m.brief}</p>
                    {m.triggered_by && <p className="text-[11px] text-[var(--text-dim)]">触发：{m.triggered_by}</p>}
                  </div>
                ))}
                <Button variant="primary" size="sm" onClick={() => setModal({ type: "prototype", initialScreens: missing.map((m) => ({ name: m.name, brief: m.brief, extent: m.extent || "viewport" })), referenceArtboardIds: [board.id] })}>
                  一键补全这 {missing.length} 个缺失页面
                </Button>
              </>
            )}
          </Tabs.Content>

          <Tabs.Content value="components" className={TAB_BODY_CLS}>
            {components.length === 0 ? (
              <div className={EMPTY_CLS}>暂无组件结构数据。</div>
            ) : components.map((c, idx) => (
              <div key={idx} className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-2.5">
                <div className="flex items-center justify-between gap-2">
                  <strong className="text-xs truncate">{c.name}</strong>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <Badge>{c.kind}</Badge>
                    <button
                      type="button"
                      onClick={async () => {
                        if (!projectId) return;
                        try {
                          await studioApi.invoke("block.upsert", {
                            project: projectId,
                            name: c.name,
                            category: "business_block",
                            description: c.label ? `源自「${board.name}」：${c.label}` : `源自「${board.name}」`,
                            reference_artboard: board.id,
                            crop_bbox: { x_pct: c.x_pct, y_pct: c.y_pct, w_pct: c.w_pct, h_pct: c.h_pct },
                            status: "canonical",
                          });
                          await loadSnapshot();
                          toast.success(`已裁切并锚定「${c.name}」为跨页业务块局部高清真源`);
                        } catch (err) {
                          toast.error(errMsg(err));
                        }
                      }}
                      className="text-[10.5px] text-indigo-700 hover:underline cursor-pointer"
                    >
                      锚定为业务块
                    </button>
                  </div>
                </div>
                <p className="text-[11px] text-[var(--text-dim)] mt-0.5">
                  文案：{c.label || "-"} · ({c.x_pct.toFixed(0)}%, {c.y_pct.toFixed(0)}%, {c.w_pct.toFixed(0)}%×{c.h_pct.toFixed(0)}%)
                </p>
              </div>
            ))}
          </Tabs.Content>

          <div className="flex justify-end gap-2 pt-3 mt-auto border-t border-[var(--border)]">
            <Button variant="ai" size="sm" onClick={() => void runAnalyze(board.id, `VLM 正在重新解析「${board.name}」...`, () => "视觉语义与热区已刷新")}>
              <ScanSearch className="w-3.5 h-3.5" />重新 VLM 解析
            </Button>
            <Button variant="proto" size="sm" onClick={() => { onClose(); void openPrototypePlayer(board.id); }}>
              <Play className="w-3.5 h-3.5" />原型演示
            </Button>
            <Button variant="ghost" size="sm" onClick={onClose}>关闭</Button>
          </div>
        </Tabs.Root>
      </div>
    </Modal>
  );
}
