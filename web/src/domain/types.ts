import type { OperationName, OperationPayloads } from "./operations.generated";

export type Platform = "mobile" | "web" | "desktop";
export type StageKey = "explore" | "prototype" | "system" | "assets" | "all";
export type ScreenExtent = "viewport" | "scroll";

export interface CatalogInfo {
  version: string;
  provider: string;
  model: string;
  intelligence: string;
  intelligence_model: string;
  operations: Record<string, { name: string; summary: string; schema: unknown; example: unknown }>;
}

export interface ProductModuleSpec {
  name: string;
  purpose: string;
  key_screens: string[];
}

export interface UserJourneySpec {
  name: string;
  goal: string;
  steps: string[];
}

export interface SiteMapNode {
  name: string;
  module: string;
  role: string;
  extent: ScreenExtent;
  brief: string;
  key_actions: string[];
  navigates_to: string[];
  required_states: string[];
  linked_artboard_id?: string | null;
  status?: string;
}

export interface DomainEntityField {
  name: string;
  type: string;
  unit?: string;
  sample?: string;
}

export interface DomainEntity {
  id: string;
  name: string;
  description?: string;
  fields: DomainEntityField[];
  lifecycle_states?: string[];
  glossary_banned?: string[];
}

export interface NavigationItem {
  label: string;
  icon?: string;
  target_screen?: string;
}

export interface NavigationShell {
  id: string;
  name: string;
  pattern: "tab_bar" | "sidebar" | "top_nav" | "split" | "immersive" | string;
  items: NavigationItem[];
  chrome_rules?: string;
}

export interface FlowTransition {
  id: string;
  flow_id: string;
  project_id: string;
  source_page_id: string;
  target_page_id: string | null;
  action_label: string;
  trigger: string;
  source_state_key: string;
  target_state_key: string;
  condition: string;
  data_payload: string[];
  transition_kind: string;
  order_index: number;
}

export interface UserFlow {
  id: string;
  project_id: string;
  name: string;
  goal: string;
  persona: string;
  priority: "P0" | "P1" | "P2" | string;
  entry_page_id: string | null;
  transitions: FlowTransition[];
  created_at: string;
}

export interface FlowSliceReadiness {
  flow_id: string;
  flow_name: string;
  priority: string;
  page_count: number;
  s1_blueprint: GateStatus;
  s2_visual: GateStatus;
  s3_states: GateStatus;
  s4_delivery: GateStatus;
  completion: number;
  missing_pages: string[];
}

export interface LintIssue {
  code: string;
  severity: "error" | "warning" | string;
  category: "entity" | "flow" | "action" | "navigation" | string;
  target_id: string;
  target_name: string;
  message: string;
  suggestion: string;
}

export interface LintReport {
  project?: string;
  passed: boolean;
  error_count: number;
  warning_count: number;
  issues: LintIssue[];
}

export interface ProductSpec {
  name: string;
  tagline?: string;
  brief: string;
  platform: Platform;
  target_users?: string;
  constraints: string[];
  modules: ProductModuleSpec[];
  journeys: UserJourneySpec[];
  domain_entities?: DomainEntity[];
  navigation_shells?: NavigationShell[];
  glossary?: string[];
  site_map?: SiteMapNode[];
}

export interface Project {
  id: string;
  name: string;
  brief: string;
  platform: Platform;
  constraints: string[];
  active_style_id: string | null;
  created_at: string;
  product_spec: ProductSpec | null;
}

export interface PageBlueprint {
  surface_type?: "screen" | "modal" | "bottom_sheet" | "drawer" | "immersive" | string;
  host_screen?: string | null;
  used_blocks?: string[];
  [key: string]: unknown;
}

export interface DesignBlock {
  id: string;
  project_id: string;
  name: string;
  category: "business_block" | "component" | "navigation" | "feedback" | "data_display" | string;
  description: string;
  bound_entities: string[];
  slots: string[];
  variants: string[];
  states: string[];
  usage_rules: string;
  reference_artboard_id: string | null;
  crop_bbox?: { x_pct: number; y_pct: number; w_pct: number; h_pct: number } | null;
  crop_image_path?: string | null;
  status: "draft" | "canonical" | "deprecated" | string;
  created_at: string;
  updated_at: string;
}

export interface DesignReview {
  id: string;
  project_id: string;
  summary: string;
  artboard_id: string | null;
  page_id: string | null;
  block_id: string | null;
  author: "human" | "agent" | "vlm" | string;
  kind: "critique" | "decision" | "preference" | "directive" | string;
  severity: "high" | "medium" | "low" | string;
  status: "open" | "resolved" | "superseded" | string;
  rationale: string;
  x_pct: number | null;
  y_pct: number | null;
  resolved_by_artboard_id: string | null;
  created_at: string;
  resolved_at: string | null;
}

export interface Page {
  id: string;
  project_id: string;
  name: string;
  module: string;
  role: string;
  extent: ScreenExtent;
  brief: string;
  key_actions: string[];
  navigates_to: string[];
  required_states: string[];
  primary_artboard_id: string | null;
  status: "planned" | "designed" | "reviewed" | "approved" | string;
  created_at: string;
  blueprint?: PageBlueprint | null;
}

export interface ColorRoleToken {
  role: string;
  hex: string;
  usage: string;
}

export interface DesignTokens {
  style_name: string;
  aesthetic_summary: string;
  color_roles: ColorRoleToken[];
  typography_rules: string;
  spacing_and_radius: string;
  surface_and_elevation: string;
  icon_and_graphic_style: string;
  compiled_rules: string;
}

export interface StyleDNA {
  id: string;
  project_id: string;
  name: string;
  anchor_artboard_id: string;
  rules: string;
  palette: string[];
  created_at: string;
  tokens: DesignTokens | null;
}

export interface FeedbackPin {
  id?: string;
  x_pct: number;
  y_pct: number;
  comment: string;
  author?: string;
  resolved?: boolean;
}

export interface CritiqueIssue {
  area: string;
  severity: "high" | "medium" | "low" | string;
  problem: string;
  suggestion: string;
  x_pct: number;
  y_pct: number;
}

export interface ArtboardSemantic {
  screen_type?: string;
  summary?: string;
  components?: Array<{
    name: string;
    kind: string;
    label?: string;
    x_pct: number;
    y_pct: number;
    w_pct: number;
    h_pct: number;
  }>;
  hotspots?: Array<{
    id: string;
    label: string;
    target_screen?: string;
    x_pct: number;
    y_pct: number;
    w_pct: number;
    h_pct: number;
  }>;
  critique?: {
    score: number;
    strengths: string[];
    issues: CritiqueIssue[];
  };
  missing_screens?: Array<{
    name: string;
    brief: string;
    extent?: ScreenExtent;
    triggered_by?: string;
  }>;
  missing_triggers?: string[];
  contract_violations?: string[];
}

export interface Artboard {
  id: string;
  project_id: string;
  parent_id: string | null;
  job_id: string | null;
  kind: string;
  name: string;
  status: string;
  image_path: string | null;
  source_url: string | null;
  width: number;
  height: number;
  aspect_ratio: string;
  canvas_bg: string | null;
  prompt: string;
  x: number;
  y: number;
  metadata: {
    feedback_pins?: FeedbackPin[];
    expected_labels?: string[];
    [key: string]: unknown;
  };
  created_at: string;
  semantic: ArtboardSemantic | null;
  page_id: string | null;
  style_id: string | null;
}

export interface PrototypeLink {
  id: string;
  project_id: string;
  source_artboard_id: string;
  target_artboard_id: string | null;
  target_page_id?: string | null;
  hotspot_id: string;
  label: string;
  trigger: string;
  transition: string;
  x_pct: number;
  y_pct: number;
  w_pct: number;
  h_pct: number;
  target_screen_name: string | null;
  created_at: string;
}

export interface Asset {
  id: string;
  project_id: string;
  source_artboard_id: string;
  category: string;
  name: string;
  raw_path: string;
  transparent_path: string | null;
  width: number;
  height: number;
  bbox: { x: number; y: number; width: number; height: number };
  metadata: Record<string, unknown>;
  created_at: string;
  style_id?: string | null;
  compile_fingerprint?: Record<string, string>;
}

export interface Deliverable {
  id: string;
  kind: "prototype" | "assets" | string;
  export_id: string;
  format: string;
  url: string | null;
  created_at: string;
}

export interface NextAction {
  operation: OperationName;
  reason: string;
  /** Guaranteed by the server to satisfy the operation's request contract. */
  payload: OperationPayloads[OperationName];
  gate: string;
  mode?: "execute" | "decide" | "review";
}

export interface ActiveJobSummary {
  id: string;
  operation: string;
  status: string;
  created_at: string;
}

export interface QualityWarning {
  page_id: string;
  page_name: string;
  artboard_id: string;
  score: number | null;
  high_issues_count: number;
}

export type GateStatus = "passed" | "partial" | "blocked";

export interface GateResult {
  key: "G1" | "G2" | "G3" | "G4" | "G5" | string;
  title: string;
  status: GateStatus;
  summary: string;
  evidence: Record<string, unknown>;
}

export interface Readiness {
  completion: number;
  current_stage: string;
  gates: GateResult[];
  flow_slices?: FlowSliceReadiness[];
}

export type ProjectReadiness = Readiness;

export interface ProjectSummary {
  project: {
    id: string;
    name: string;
    platform: Platform;
    brief: string;
    constraints: string[];
    has_product_spec: boolean;
  };
  active_style: {
    id: string;
    name: string;
    palette: string[];
    has_tokens: boolean;
    anchor_artboard_id: string;
  } | null;
  sitemap: {
    total: number;
    approved: number;
    reviewed: number;
    designed: number;
    planned: number;
    nodes: Array<{
      id: string;
      name: string;
      module: string;
      status: string;
      extent: ScreenExtent;
      primary_artboard_id: string | null;
      style_id: string | null;
      state_count: number;
      required_states: string[];
    }>;
  };
  style_drift: Array<{
    page_id: string;
    page_name: string;
    artboard_id: string;
    artboard_style_id: string | null;
    active_candidates: string[];
  }>;
  artboards: Array<{
    id: string;
    kind: string;
    name: string;
    status: string;
    page_id: string | null;
    style_id: string | null;
    parent_id: string | null;
    size: string;
    image_path: string | null;
    score: number | null;
    hotspots: number;
  }>;
  assets: { count: number; by_category: Record<string, number> };
  prototype: {
    entry_artboard_id: string | null;
    screen_count: number;
    total_links: number;
    bound_links: number;
    unresolved_screens: string[];
  };
  deliverables: Deliverable[];
  readiness: Readiness;
  next_recommended_steps: NextAction[];
  active_jobs?: ActiveJobSummary[];
  quality_warnings?: QualityWarning[];
  design_memory?: {
    blocks_total: number;
    canonical_blocks: number;
    open_critiques: number;
    active_decisions: number;
  };
  staleness?: {
    stale_count: number;
    fresh_count: number;
    stale_artboard_ids: string[];
    items?: Array<{
      page_id: string;
      page_name: string;
      artboard_id: string;
      reasons: string[];
      details: string[];
    }>;
  };
}

export interface PrototypeFlow {
  project: Project;
  entry_artboard_id: string | null;
  screens: Artboard[];
  links: PrototypeLink[];
  unresolved_screens: string[];
  unresolved_details: Array<{ name: string; source_artboard_id: string; triggered_by: string }>;
}

export interface WorkspaceSnapshot {
  project: Project;
  styles: StyleDNA[];
  artboards: Artboard[];
  assets: Asset[];
  jobs: unknown[];
  links: PrototypeLink[];
  pages: Page[];
  flows?: UserFlow[];
  blocks?: DesignBlock[];
  reviews?: DesignReview[];
  deliverables?: Deliverable[];
}

export interface AgentSession {
  id: string;
  project_id: string | null;
  title: string;
  model: string;
  created_at: string;
  updated_at: string;
}

export interface ToolReceipt {
  operation: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  result?: Record<string, unknown>;
  error?: string | null;
}

export interface CopilotMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  receipts: ToolReceipt[];
  streaming?: boolean;
  activeTool?: string | null;
}

export type AgentStreamEvent =
  | { type: "session"; session: AgentSession }
  | { type: "tool_start"; operation: string; arguments: Record<string, unknown> }
  | {
      type: "tool_end";
      operation: string;
      arguments: Record<string, unknown>;
      ok: boolean;
      result?: Record<string, unknown>;
      error?: string | null;
      mutated?: boolean;
    }
  | { type: "text_delta"; delta: string }
  | {
      type: "done";
      session_id: string;
      reply: string;
      model: string;
      tool_calls: ToolReceipt[];
      mutated: boolean;
      created_project_id?: string | null;
    }
  | { type: "error"; message: string };

export interface FlowAuditIssue {
  category: string;
  severity: string;
  affected_screens: string[];
  problem: string;
  suggestion: string;
}

export interface FlowAuditReport {
  overall_score: number;
  summary: string;
  visual_consistency_issues: FlowAuditIssue[];
  navigation_and_data_gaps: FlowAuditIssue[];
}

export interface PrototypeExportResult {
  export_id: string;
  screen_count: number;
  link_count: number;
  prototype_url: string;
  tokens_css_url: string;
  tokens_w3c_url?: string;
  theme_tailwind_url?: string;
  design_ir_ts_url?: string;
  handoff_url: string;
  design_system_url?: string;
}

export interface BoundingBox {
  name: string;
  x: number;
  y: number;
  width: number;
  height: number;
}

export type ThemeMode = "system" | "light" | "dark";
export type CanvasSurface = "auto" | "light" | "neutral" | "dark";
export type CanvasGridMode = "dots" | "none";
export type ImageSizeOption = "4K" | "2K" | "1K";
export type ExploreMode = "sheet" | "individual";
export type CopyLanguage = "zh-CN" | "en-US" | "auto";

export interface UIConfig {
  theme: ThemeMode;
  canvas_surface: CanvasSurface;
  canvas_grid: CanvasGridMode;
  show_proto_links: boolean;
  show_sheets: boolean;
  show_minimap: boolean;
  auto_fit_on_stage_switch: boolean;
}

export interface DefaultsConfig {
  platform: Platform;
  image_size: ImageSizeOption;
  explore_count: number;
  explore_mode: ExploreMode;
  auto_extract: boolean;
  async_mode: boolean;
  default_states: string[];
  copy_language: CopyLanguage;
}

export interface ProviderConfig {
  name: "mock" | "api";
  model: string;
  base_url: string;
  api_key_file: string | null;
}

export interface IntelligenceConfig {
  mode: "auto" | "openai" | "mock";
  base_url: string;
  text_model: string;
  vision_model: string;
  max_tokens: number;
  copilot_max_turns: number;
  copilot_temperature: number;
}

export interface VisionConfig {
  mode: "auto" | "pillow" | "enhanced";
  rembg_model: string;
  offline: boolean;
}

export interface WorkspaceConfig {
  max_upload_mb: number;
}

export interface AppConfig {
  ui: UIConfig;
  defaults: DefaultsConfig;
  provider: ProviderConfig;
  intelligence: IntelligenceConfig;
  vision: VisionConfig;
  workspace: WorkspaceConfig;
}

export type ConfigSectionKey = keyof AppConfig;

export interface ConfigCredentials {
  image_provider_ready: boolean;
  image_provider_source: string | null;
  intelligence_ready: boolean;
  intelligence_source: string | null;
}

export interface ConfigVisionStatus {
  mode: string;
  active_backend: string;
  detect_backend?: string;
  matting_backend?: string;
  opencv_available?: boolean;
  rembg_available?: boolean;
  local_model_cached?: boolean;
  offline?: boolean;
  model_name?: string;
  model_cache_dir?: string;
  degraded?: boolean;
  reason?: string | null;
}

export interface ConfigPaths {
  config: string;
  home: string;
  db: string;
  output: string;
  public_host: string;
}

export interface ConfigSnapshot {
  config_path: string;
  exists: boolean;
  effective: AppConfig;
  stored: AppConfig;
  env_overrides: Record<string, string>;
  credentials: ConfigCredentials;
  vision_status: ConfigVisionStatus;
  paths: ConfigPaths;
}

export interface ConfigTestEntry {
  ok: boolean;
  mode: string;
  status_code?: number;
  latency_ms: number;
  detail: string;
}

export interface ConfigTestResult {
  provider?: ConfigTestEntry;
  intelligence?: ConfigTestEntry;
}
