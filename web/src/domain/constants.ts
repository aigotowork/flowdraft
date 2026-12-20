import type { OperationName } from "./operations.generated";
import type { StageKey } from "./types";

export interface KindMeta {
  label: string;
  color: string;
  stage: Exclude<StageKey, "all">;
  width: number;
}

export const KIND_META: Record<string, KindMeta> = {
  imported: { label: "参考图", color: "#64748b", stage: "explore", width: 390 },
  explore_sheet: { label: "4K 探索板", color: "#4f46e5", stage: "explore", width: 760 },
  exploration: { label: "方向候选", color: "#6366f1", stage: "explore", width: 390 },
  flow_sheet: { label: "4K 流程表", color: "#2563eb", stage: "prototype", width: 760 },
  screen: { label: "独立页面", color: "#0284c7", stage: "prototype", width: 390 },
  state: { label: "状态衍生", color: "#7c3aed", stage: "prototype", width: 390 },
  system_board: { label: "设计系统", color: "#059669", stage: "system", width: 760 },
  asset_sheet: { label: "素材/教学表", color: "#d97706", stage: "assets", width: 680 },
  component: { label: "组件", color: "#ea580c", stage: "assets", width: 360 },
};

export const SHEET_KINDS = new Set(["explore_sheet", "flow_sheet", "asset_sheet"]);

export const STAGE_TABS: Array<{ key: StageKey; label: string }> = [
  { key: "explore", label: "1. 探索" },
  { key: "prototype", label: "2. 原型 & 状态" },
  { key: "system", label: "3. 设计系统" },
  { key: "assets", label: "4. 素材" },
  { key: "all", label: "全景" },
];

/**
 * Canvas stage an operation's output belongs to. Used to follow the gate's next step to the
 * right stage automatically and to steer the stage-empty card toward what the gate suggests.
 */
export const OPERATION_STAGE: Partial<Record<OperationName, Exclude<StageKey, "all">>> = {
  "ai.plan_explore": "explore",
  "studio.explore": "explore",
  "studio.anchor": "explore",
  "ai.analyze_style": "explore",
  "ai.plan_prototype": "prototype",
  "studio.prototype": "prototype",
  "ai.analyze_artboard": "prototype",
  "prototype.link_resolve": "prototype",
  "ai.plan_states": "prototype",
  "studio.iterate": "prototype",
  "studio.system": "system",
  "studio.assets": "assets",
};

export const STAGE_TITLES: Record<Exclude<StageKey, "all">, string> = {
  explore: "01 · 视觉方向探索",
  prototype: "02 · 产品原型 & 交互状态",
  system: "03 · 设计系统规范板",
  assets: "04 · 独立素材 & 教学图",
};

export const OP_LABELS: Record<string, string> = {
  "ai.plan_product": "梳理产品架构",
  "ai.plan_sitemap": "梳理站点地图",
  "ai.plan_explore": "发散视觉方向",
  "studio.explore": "生成探索方向",
  "studio.anchor": "锚定风格 DNA",
  "ai.analyze_style": "提炼 Design Tokens",
  "ai.plan_prototype": "生成页面原型",
  "studio.prototype": "生成多画板原型",
  "ai.analyze_artboard": "解析页面热区",
  "page.adopt": "采纳为主版本",
  "ai.plan_states": "补齐交互状态",
  "studio.iterate": "生成风格改版",
  "studio.batch_transform": "批量重绘为当前风格",
  "studio.accept_style": "接受为同风格",
  "studio.system": "生成设计系统",
  "studio.assets": "生成素材",
  "prototype.export": "导出原型交付包",
  "studio.export": "导出素材包",
  "prototype.link_resolve": "补齐缺失目标页",
};

/**
 * Mirrors domain.normalize_state_key: both short keys ("empty", "completed") and descriptive
 * requirements ("初始：圆环为零…" -> "初始") normalize to the same comparable key.
 */
export function normalizeStateKey(raw: unknown): string {
  const text = String(raw ?? "").trim();
  if (!text) return "";
  const head = text.split(/[：:·]/)[0].trim();
  if (head && head.length <= 24) return head.toLowerCase();
  return text.toLowerCase();
}

export function artboardImageUrl(id: string, cacheBust?: string): string {
  const q = cacheBust ? `?t=${encodeURIComponent(cacheBust)}` : "";
  return `/files/artboard/${encodeURIComponent(id)}${q}`;
}

export function blockImageUrl(id: string, cacheBust?: string): string {
  const q = cacheBust ? `?t=${encodeURIComponent(cacheBust)}` : "";
  return `/files/block/${encodeURIComponent(id)}${q}`;
}

export function assetImageUrl(id: string, transparent = true, cacheBust?: string): string {
  const t = cacheBust ? `&t=${encodeURIComponent(cacheBust)}` : "";
  return `/files/asset/${encodeURIComponent(id)}?transparent=${transparent ? "1" : "0"}${t}`;
}
