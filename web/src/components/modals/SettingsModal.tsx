import {
  CheckCircle2,
  Cpu,
  FolderCog,
  Monitor,
  Moon,
  Palette,
  RefreshCw,
  RotateCcw,
  Sliders,
  Sun,
  Wifi,
  XCircle,
} from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import type {
  CanvasGridMode,
  CanvasSurface,
  ConfigSectionKey,
  ConfigTestResult,
  CopyLanguage,
  ExploreMode,
  ImageSizeOption,
  Platform,
  ThemeMode,
} from "@/domain/types";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Field, Input, Select } from "@/components/ui/Field";
import { Modal } from "@/components/ui/Modal";
import { cn } from "@/lib/cn";
import { useStudioStore } from "@/store/studioStore";

type TabKey = "appearance" | "defaults" | "engines" | "workspace";

const TABS: Array<{ key: TabKey; label: string; desc: string; icon: typeof Palette }> = [
  { key: "appearance", label: "外观与画布", desc: "主题、画布底色、视图", icon: Palette },
  { key: "defaults", label: "创作默认", desc: "平台、清晰度、预设态", icon: Sliders },
  { key: "engines", label: "生图与智能", desc: "模型、网关、Copilot", icon: Cpu },
  { key: "workspace", label: "视觉与工作区", desc: "抠图、上传、路径", icon: FolderCog },
];

const THEME_OPTIONS: Array<{ value: ThemeMode; label: string; desc: string; icon: typeof Sun }> = [
  { value: "system", label: "跟随系统", desc: "自动适配系统深浅色", icon: Monitor },
  { value: "light", label: "亮色模式", desc: "明亮清爽的日间工作区", icon: Sun },
  { value: "dark", label: "暗色模式", desc: "低眩光夜间设计工作区", icon: Moon },
];

const SURFACE_OPTIONS: Array<{ value: CanvasSurface; label: string; swatch: string; desc: string }> = [
  { value: "auto", label: "跟随主题", swatch: "linear-gradient(135deg, #f1f4f8 50%, #0c1017 50%)", desc: "与界面一致" },
  { value: "light", label: "浅灰画布", swatch: "#f1f4f8", desc: "适合深色 UI 稿" },
  { value: "neutral", label: "中性灰", swatch: "#cbd5e1", desc: "通用高对比" },
  { value: "dark", label: "深色画布", swatch: "#0b0f16", desc: "适合浅色 UI 稿" },
];

const PRESET_STATES = [
  { key: "empty", label: "空状态 (empty)" },
  { key: "loading", label: "加载态 (loading)" },
  { key: "error", label: "错误态 (error)" },
  { key: "dark", label: "深色模式 (dark)" },
  { key: "offline", label: "离线态 (offline)" },
  { key: "completed", label: "完成态 (completed)" },
];

function EnvLockBadge({ envName }: { envName?: string }) {
  if (!envName) return null;
  return (
    <Badge tone="warn" title={`已被环境变量 ${envName} 覆盖，修改 config.toml 后需取消该环境变量才会生效`}>
      ENV: {envName}
    </Badge>
  );
}

function SwitchRow({
  label,
  desc,
  checked,
  disabled,
  envName,
  onChange,
}: {
  label: string;
  desc: string;
  checked: boolean;
  disabled?: boolean;
  envName?: string;
  onChange: (next: boolean) => void;
}) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] px-3.5 py-2.5">
      <div className="min-w-0 space-y-0.5">
        <div className="flex items-center gap-2">
          <span className="text-[13px] font-medium text-[var(--text)]">{label}</span>
          <EnvLockBadge envName={envName} />
        </div>
        <p className="text-[11.5px] text-[var(--text-dim)]">{desc}</p>
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={cn(
          "relative inline-flex h-6 w-10 shrink-0 items-center rounded-full border transition-colors cursor-pointer disabled:opacity-50",
          checked
            ? "bg-[var(--accent)] border-transparent"
            : "bg-[var(--bg-subtle)] border-[var(--border-strong)]",
        )}
      >
        <span
          className={cn(
            "inline-block h-4 w-4 rounded-full bg-white shadow-xs transition-transform",
            checked ? "translate-x-5" : "translate-x-0.5",
          )}
        />
      </button>
    </div>
  );
}

export function SettingsModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { configSnapshot, configLoading, configSaving, loadConfig, updateConfig, resetConfig, testConfig } =
    useStudioStore();
  const [tab, setTab] = useState<TabKey>("appearance");
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<ConfigTestResult | null>(null);

  // Local form state for non-instant sections (defaults / engines / workspace)
  const eff = configSnapshot?.effective;
  const overrides = configSnapshot?.env_overrides ?? {};

  const [platform, setPlatform] = useState<Platform>("mobile");
  const [imageSize, setImageSize] = useState<ImageSizeOption>("4K");
  const [exploreCount, setExploreCount] = useState<number>(3);
  const [exploreMode, setExploreMode] = useState<ExploreMode>("sheet");
  const [autoExtract, setAutoExtract] = useState<boolean>(true);
  const [asyncMode, setAsyncMode] = useState<boolean>(true);
  const [defaultStates, setDefaultStates] = useState<string[]>(["empty", "loading", "error", "dark"]);
  const [copyLanguage, setCopyLanguage] = useState<CopyLanguage>("zh-CN");

  const [providerName, setProviderName] = useState<"mock" | "api">("mock");
  const [providerModel, setProviderModel] = useState("gpt-image-2.6-flare");
  const [providerBaseUrl, setProviderBaseUrl] = useState("https://kaiyuncode.com/v1");
  const [apiKeyFile, setApiKeyFile] = useState("");

  const [intelMode, setIntelMode] = useState<"auto" | "openai" | "mock">("auto");
  const [intelBaseUrl, setIntelBaseUrl] = useState("http://127.0.0.1:8317/v1");
  const [textModel, setTextModel] = useState("gpt-6.2-sol");
  const [visionModel, setVisionModel] = useState("gemini-4-neon");
  const [maxTokens, setMaxTokens] = useState(32768);
  const [copilotMaxTurns, setCopilotMaxTurns] = useState(12);
  const [copilotTemp, setCopilotTemp] = useState(0.25);

  const [visionMode, setVisionMode] = useState<"auto" | "pillow" | "enhanced">("auto");
  const [rembgModel, setRembgModel] = useState("isnet-general-use");
  const [visionOffline, setVisionOffline] = useState(false);
  const [maxUploadMb, setMaxUploadMb] = useState(25);

  useEffect(() => {
    if (open) {
      void loadConfig();
    }
  }, [open, loadConfig]);

  useEffect(() => {
    if (!eff) return;
    setPlatform(eff.defaults.platform);
    setImageSize(eff.defaults.image_size);
    setExploreCount(eff.defaults.explore_count);
    setExploreMode(eff.defaults.explore_mode);
    setAutoExtract(eff.defaults.auto_extract);
    setAsyncMode(eff.defaults.async_mode);
    setDefaultStates(eff.defaults.default_states);
    setCopyLanguage(eff.defaults.copy_language);

    setProviderName(eff.provider.name);
    setProviderModel(eff.provider.model);
    setProviderBaseUrl(eff.provider.base_url);
    setApiKeyFile(eff.provider.api_key_file ?? "");

    setIntelMode(eff.intelligence.mode);
    setIntelBaseUrl(eff.intelligence.base_url);
    setTextModel(eff.intelligence.text_model);
    setVisionModel(eff.intelligence.vision_model);
    setMaxTokens(eff.intelligence.max_tokens);
    setCopilotMaxTurns(eff.intelligence.copilot_max_turns);
    setCopilotTemp(eff.intelligence.copilot_temperature);

    setVisionMode(eff.vision.mode);
    setRembgModel(eff.vision.rembg_model);
    setVisionOffline(eff.vision.offline);
    setMaxUploadMb(eff.workspace.max_upload_mb);
  }, [eff]);

  const ui = eff?.ui;

  const handleSaveDefaults = async () => {
    await updateConfig({
      defaults: {
        platform,
        image_size: imageSize,
        explore_count: exploreCount,
        explore_mode: exploreMode,
        auto_extract: autoExtract,
        async_mode: asyncMode,
        default_states: defaultStates.length ? defaultStates : ["empty", "loading", "error"],
        copy_language: copyLanguage,
      },
    });
  };

  const handleSaveEngines = async () => {
    await updateConfig(
      {
        provider: {
          name: providerName,
          model: providerModel.trim() || "gpt-image-2.6-flare",
        },
        intelligence: {
          mode: intelMode,
          text_model: textModel.trim() || "gpt-6.2-sol",
          vision_model: visionModel.trim() || "gemini-4-neon",
          max_tokens: Math.max(4096, Math.min(131072, Number(maxTokens) || 32768)),
          copilot_max_turns: Math.max(4, Math.min(30, Number(copilotMaxTurns) || 12)),
          copilot_temperature: Math.max(0, Math.min(1, Number(copilotTemp) || 0.25)),
        },
      },
      { refreshCatalog: true },
    );
  };

  const handleSaveWorkspace = async () => {
    await updateConfig({
      vision: {
        mode: visionMode,
        rembg_model: rembgModel.trim() || "isnet-general-use",
        offline: visionOffline,
      },
      workspace: {
        max_upload_mb: Math.max(5, Math.min(200, Number(maxUploadMb) || 25)),
      },
    });
  };

  const handleTest = async () => {
    setTesting(true);
    try {
      const res = await testConfig("all");
      setTestResult(res);
      const allOk = (!res.provider || res.provider.ok) && (!res.intelligence || res.intelligence.ok);
      if (allOk) toast.success("引擎连通性探测通过");
      else toast.warning("部分引擎探测未通过，请查看详情");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setTesting(false);
    }
  };

  const handleResetSection = async (section?: ConfigSectionKey) => {
    await resetConfig(section);
  };

  const toggleDefaultState = (key: string) => {
    setDefaultStates((prev) => (prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]));
  };

  return (
    <Modal
      open={open}
      onOpenChange={(v) => !v && onClose()}
      title="工作区设置 · config.toml"
      subtitle={configSnapshot?.config_path ?? "~/.flowdraft/config.toml"}
      size="xl"
    >
      <div className="grid grid-cols-1 md:grid-cols-[200px_1fr] gap-5 min-h-[460px]">
        {/* Left Navigation */}
        <nav className="flex md:flex-col gap-1 overflow-x-auto pb-1 md:pb-0 md:border-r md:border-[var(--border)] md:pr-4">
          {TABS.map((t) => {
            const Icon = t.icon;
            const active = tab === t.key;
            return (
              <button
                key={t.key}
                type="button"
                onClick={() => setTab(t.key)}
                className={cn(
                  "flex items-center gap-2.5 rounded-xl px-3 py-2.5 text-left transition cursor-pointer shrink-0",
                  active
                    ? "bg-[var(--accent-soft)] text-[var(--accent)] font-semibold"
                    : "text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text)]",
                )}
              >
                <Icon className="w-4 h-4 shrink-0" />
                <div className="min-w-0">
                  <div className="text-[13px] leading-tight">{t.label}</div>
                  <div className="hidden md:block text-[11px] opacity-75 truncate">{t.desc}</div>
                </div>
              </button>
            );
          })}

          <div className="hidden md:block mt-auto pt-4 border-t border-[var(--border)] space-y-2">
            <div className="text-[11px] text-[var(--text-dim)] leading-relaxed">
              优先级：<code className="px-1 py-0.5 rounded bg-[var(--bg-subtle)]">ENV</code> &gt;{" "}
              <code className="px-1 py-0.5 rounded bg-[var(--bg-subtle)]">config.toml</code> &gt; 默认值
            </div>
            <Button
              variant="ghost"
              size="sm"
              className="w-full justify-start text-xs"
              disabled={configSaving}
              onClick={() => void handleResetSection()}
            >
              <RotateCcw className="w-3.5 h-3.5" />
              恢复全部默认
            </Button>
          </div>
        </nav>

        {/* Right Content */}
        <div className="min-w-0 space-y-4">
          {configLoading && !configSnapshot ? (
            <div className="py-12 text-center text-xs text-[var(--text-muted)]">正在读取配置…</div>
          ) : null}

          {/* Tab 1: Appearance & Canvas */}
          {tab === "appearance" && ui && (
            <div className="space-y-4">
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-dim)]">界面主题</h3>
                  <span className="text-[11px] text-[var(--text-dim)]">点选即刻生效并写入 config.toml</span>
                </div>
                <div className="grid grid-cols-3 gap-2.5">
                  {THEME_OPTIONS.map((opt) => {
                    const Icon = opt.icon;
                    const active = ui.theme === opt.value;
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        onClick={() => void updateConfig({ ui: { theme: opt.value } }, { silent: true })}
                        className={cn(
                          "flex flex-col items-start gap-1.5 rounded-xl border p-3 text-left transition cursor-pointer",
                          active
                            ? "border-[var(--accent)] bg-[var(--accent-soft)]"
                            : "border-[var(--border)] bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)]",
                        )}
                      >
                        <div className="flex w-full items-center justify-between">
                          <Icon className={cn("w-4 h-4", active ? "text-[var(--accent)]" : "text-[var(--text-muted)]")} />
                          {active && <Badge tone="accent">当前</Badge>}
                        </div>
                        <div className="text-[13px] font-semibold text-[var(--text)]">{opt.label}</div>
                        <div className="text-[11px] text-[var(--text-dim)]">{opt.desc}</div>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="space-y-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-dim)]">
                  画布底色（独立于界面主题）
                </h3>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                  {SURFACE_OPTIONS.map((opt) => {
                    const active = ui.canvas_surface === opt.value;
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        onClick={() => void updateConfig({ ui: { canvas_surface: opt.value } }, { silent: true })}
                        className={cn(
                          "flex flex-col gap-1.5 rounded-xl border p-2.5 text-left transition cursor-pointer",
                          active
                            ? "border-[var(--accent)] bg-[var(--accent-soft)]"
                            : "border-[var(--border)] bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)]",
                        )}
                      >
                        <span
                          className="h-7 w-full rounded-lg border border-[var(--border-strong)]"
                          style={{ background: opt.swatch }}
                        />
                        <div className="text-xs font-semibold text-[var(--text)]">{opt.label}</div>
                        <div className="text-[10.5px] text-[var(--text-dim)]">{opt.desc}</div>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="space-y-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-dim)]">画布与视图行为</h3>
                <div className="space-y-2">
                  <SwitchRow
                    label="画布点阵网格"
                    desc="在无限画布背景显示 22px 辅助对齐点阵"
                    checked={ui.canvas_grid === "dots"}
                    onChange={(v) => {
                      const grid: CanvasGridMode = v ? "dots" : "none";
                      void updateConfig({ ui: { canvas_grid: grid } }, { silent: true });
                    }}
                  />
                  <SwitchRow
                    label="原型跳转连线"
                    desc="在画布上显示页面之间的交互热区连线"
                    checked={ui.show_proto_links}
                    onChange={(v) => void updateConfig({ ui: { show_proto_links: v } }, { silent: true })}
                  />
                  <SwitchRow
                    label="显示 4K 合图原稿"
                    desc="默认隐藏已切割的 4K 合图原稿，开启后可在画布中检视"
                    checked={ui.show_sheets}
                    onChange={(v) => void updateConfig({ ui: { show_sheets: v } }, { silent: true })}
                  />
                  <SwitchRow
                    label="右下角画布小地图"
                    desc="在桌面宽屏下显示画布鸟瞰缩略图"
                    checked={ui.show_minimap}
                    onChange={(v) => void updateConfig({ ui: { show_minimap: v } }, { silent: true })}
                  />
                  <SwitchRow
                    label="切换分区时自动适配视野"
                    desc="在探索 / 原型 / 设计系统 / 素材分区之间切换时自动居中缩放"
                    checked={ui.auto_fit_on_stage_switch}
                    onChange={(v) => void updateConfig({ ui: { auto_fit_on_stage_switch: v } }, { silent: true })}
                  />
                </div>
              </div>
            </div>
          )}

          {/* Tab 2: Creation Defaults */}
          {tab === "defaults" && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                <Field label="新建项目默认平台">
                  <Select value={platform} onChange={(e) => setPlatform(e.target.value as Platform)}>
                    <option value="mobile">移动端 (Mobile)</option>
                    <option value="web">网页端 (Web)</option>
                    <option value="desktop">桌面端 (Desktop)</option>
                  </Select>
                </Field>
                <Field label="默认界面文案语言">
                  <Select value={copyLanguage} onChange={(e) => setCopyLanguage(e.target.value as CopyLanguage)}>
                    <option value="zh-CN">简体中文 (zh-CN)</option>
                    <option value="en-US">English (en-US)</option>
                    <option value="auto">随提示词自动判断</option>
                  </Select>
                </Field>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                <Field label="默认生图清晰度" hint="快速草图可选 2K / 1K">
                  <div className="grid grid-cols-3 gap-1.5">
                    {(["4K", "2K", "1K"] as const).map((sz) => (
                      <button
                        key={sz}
                        type="button"
                        onClick={() => setImageSize(sz)}
                        className={cn(
                          "h-9 rounded-lg border text-xs font-semibold transition cursor-pointer",
                          imageSize === sz
                            ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]"
                            : "border-[var(--border-strong)] bg-[var(--bg-elevated)] text-[var(--text-muted)] hover:text-[var(--text)]",
                        )}
                      >
                        {sz}
                      </button>
                    ))}
                  </div>
                </Field>
                <Field label="默认视觉探索方向数">
                  <div className="grid grid-cols-3 gap-1.5">
                    {[2, 3, 4].map((n) => (
                      <button
                        key={n}
                        type="button"
                        onClick={() => setExploreCount(n)}
                        className={cn(
                          "h-9 rounded-lg border text-xs font-semibold transition cursor-pointer",
                          exploreCount === n
                            ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]"
                            : "border-[var(--border-strong)] bg-[var(--bg-elevated)] text-[var(--text-muted)] hover:text-[var(--text)]",
                        )}
                      >
                        {n} 方向
                      </button>
                    ))}
                  </div>
                </Field>
              </div>

              <Field label="默认探索生成模式">
                <Select value={exploreMode} onChange={(e) => setExploreMode(e.target.value as ExploreMode)}>
                  <option value="sheet">4K 合图探索表（推荐，对比直观且省次）</option>
                  <option value="individual">独立单张逐一精绘</option>
                </Select>
              </Field>

              <div className="space-y-2">
                <SwitchRow
                  label="4K 合图生成后自动切割画板"
                  desc="探索表、原型流程表生成完成后自动识别并切分为独立页面"
                  checked={autoExtract}
                  onChange={setAutoExtract}
                />
                <SwitchRow
                  label="默认启用后台异步生成队列"
                  desc="提交后立即返回并在右下角流式追踪进度，不阻塞画布操作"
                  checked={asyncMode}
                  onChange={setAsyncMode}
                />
              </div>

              <Field label="常用状态衍生快捷集" hint="用于状态扩展与批注快捷勾选">
                <div className="flex flex-wrap gap-2">
                  {PRESET_STATES.map((st) => {
                    const selected = defaultStates.includes(st.key);
                    return (
                      <button
                        key={st.key}
                        type="button"
                        onClick={() => toggleDefaultState(st.key)}
                        className={cn(
                          "px-2.5 py-1.5 rounded-lg border text-xs font-medium transition cursor-pointer",
                          selected
                            ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]"
                            : "border-[var(--border-strong)] bg-[var(--bg-elevated)] text-[var(--text-muted)] hover:text-[var(--text)]",
                        )}
                      >
                        {st.label}
                      </button>
                    );
                  })}
                </div>
              </Field>

              <div className="flex items-center justify-between pt-2 border-t border-[var(--border)]">
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={configSaving}
                  onClick={() => void handleResetSection("defaults")}
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  重置本页默认
                </Button>
                <Button variant="primary" size="sm" disabled={configSaving} onClick={() => void handleSaveDefaults()}>
                  保存创作默认
                </Button>
              </div>
            </div>
          )}

          {/* Tab 3: Image Provider & Intelligence */}
          {tab === "engines" && (
            <div className="space-y-4">
              {/* Credential & Connectivity Banner */}
              <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-3.5 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs font-semibold text-[var(--text)]">网关和密钥文件仅可在主机配置，密钥不回传</div>
                  <Button variant="secondary" size="sm" disabled={testing} onClick={() => void handleTest()}>
                    {testing ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Wifi className="w-3.5 h-3.5" />}
                    测试连通性
                  </Button>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                  <div className="flex items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--bg-panel-solid)] px-2.5 py-2">
                    {configSnapshot?.credentials.image_provider_ready ? (
                      <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                    ) : (
                      <XCircle className="w-4 h-4 text-amber-500 shrink-0" />
                    )}
                    <div className="min-w-0">
                      <div className="font-medium text-[var(--text)]">生图凭据</div>
                      <div className="text-[11px] text-[var(--text-dim)] truncate">
                        {configSnapshot?.credentials.image_provider_source ?? "未配置（仅 Mock 可用）"}
                      </div>
                    </div>
                  </div>
                  <div className="flex items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--bg-panel-solid)] px-2.5 py-2">
                    {configSnapshot?.credentials.intelligence_ready ? (
                      <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                    ) : (
                      <XCircle className="w-4 h-4 text-amber-500 shrink-0" />
                    )}
                    <div className="min-w-0">
                      <div className="font-medium text-[var(--text)]">智能网关凭据</div>
                      <div className="text-[11px] text-[var(--text-dim)] truncate">
                        {configSnapshot?.credentials.intelligence_source ?? "未配置（将降级 Mock）"}
                      </div>
                    </div>
                  </div>
                </div>
                {testResult && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11.5px] pt-1">
                    {testResult.provider && (
                      <div className="flex items-center justify-between rounded-lg bg-[var(--bg-subtle)] px-2.5 py-1.5">
                        <span className="truncate">生图：{testResult.provider.detail}</span>
                        <Badge tone={testResult.provider.ok ? "ok" : "danger"}>
                          {testResult.provider.ok ? `${testResult.provider.latency_ms}ms` : "失败"}
                        </Badge>
                      </div>
                    )}
                    {testResult.intelligence && (
                      <div className="flex items-center justify-between rounded-lg bg-[var(--bg-subtle)] px-2.5 py-1.5">
                        <span className="truncate">智能：{testResult.intelligence.detail}</span>
                        <Badge tone={testResult.intelligence.ok ? "ok" : "danger"}>
                          {testResult.intelligence.ok ? `${testResult.intelligence.latency_ms}ms` : "失败"}
                        </Badge>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Image Provider */}
              <div className="space-y-3">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-dim)]">生图引擎 ([provider])</h3>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <Field
                    label="生图模式"
                    hint={overrides["provider.name"] ? `ENV: ${overrides["provider.name"]}` : undefined}
                  >
                    <Select
                      value={providerName}
                      disabled={Boolean(overrides["provider.name"])}
                      onChange={(e) => setProviderName(e.target.value as "mock" | "api")}
                    >
                      <option value="api">真实 4K API (api)</option>
                      <option value="mock">离线 Mock 渲染 (mock)</option>
                    </Select>
                  </Field>
                  <Field
                    label="生图模型"
                    hint={overrides["provider.model"] ? `ENV: ${overrides["provider.model"]}` : undefined}
                  >
                    <Input
                      value={providerModel}
                      disabled={Boolean(overrides["provider.model"])}
                      onChange={(e) => setProviderModel(e.target.value)}
                      placeholder="gpt-image-2.6-flare"
                    />
                  </Field>
                  <Field
                    label="生图 API Base URL"
                    hint={overrides["provider.base_url"] ? `ENV: ${overrides["provider.base_url"]}` : undefined}
                  >
                    <Input
                      value={providerBaseUrl}
                      readOnly
                      placeholder="https://kaiyuncode.com/v1"
                    />
                  </Field>
                  <Field
                    label="Token 文件路径（可选）"
                    hint={overrides["provider.api_key_file"] ? `ENV: ${overrides["provider.api_key_file"]}` : "主机配置"}
                  >
                    <Input
                      value={apiKeyFile}
                      readOnly
                      placeholder="未指定"
                    />
                  </Field>
                </div>
              </div>

              {/* Intelligence & Copilot */}
              <div className="space-y-3 pt-2 border-t border-[var(--border)]">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-dim)]">
                  智能引擎与 Copilot ([intelligence])
                </h3>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <Field
                    label="智能模式"
                    hint={overrides["intelligence.mode"] ? `ENV: ${overrides["intelligence.mode"]}` : undefined}
                  >
                    <Select
                      value={intelMode}
                      disabled={Boolean(overrides["intelligence.mode"])}
                      onChange={(e) => setIntelMode(e.target.value as "auto" | "openai" | "mock")}
                    >
                      <option value="auto">自动探测 (auto)</option>
                      <option value="openai">强制在线网关 (openai)</option>
                      <option value="mock">离线 Mock (mock)</option>
                    </Select>
                  </Field>
                  <Field
                    label="LLM 网关 Base URL"
                    hint={overrides["intelligence.base_url"] ? `ENV: ${overrides["intelligence.base_url"]}` : undefined}
                  >
                    <Input
                      value={intelBaseUrl}
                      readOnly
                      placeholder="http://127.0.0.1:8317/v1"
                    />
                  </Field>
                  <Field
                    label="文本规划 / Copilot 模型"
                    hint={overrides["intelligence.text_model"] ? `ENV: ${overrides["intelligence.text_model"]}` : undefined}
                  >
                    <Input
                      value={textModel}
                      disabled={Boolean(overrides["intelligence.text_model"])}
                      onChange={(e) => setTextModel(e.target.value)}
                      placeholder="gpt-6.2-sol"
                    />
                  </Field>
                  <Field
                    label="视觉 VLM 解析模型"
                    hint={overrides["intelligence.vision_model"] ? `ENV: ${overrides["intelligence.vision_model"]}` : undefined}
                  >
                    <Input
                      value={visionModel}
                      disabled={Boolean(overrides["intelligence.vision_model"])}
                      onChange={(e) => setVisionModel(e.target.value)}
                      placeholder="gemini-4-neon"
                    />
                  </Field>
                </div>
                <div className="grid grid-cols-3 gap-3">
                  <Field
                    label="最大输出 Tokens"
                    hint={overrides["intelligence.max_tokens"] ? "ENV" : "4096–131072"}
                  >
                    <Input
                      type="number"
                      min={4096}
                      max={131072}
                      step={1024}
                      disabled={Boolean(overrides["intelligence.max_tokens"])}
                      value={maxTokens}
                      onChange={(e) => setMaxTokens(Number(e.target.value))}
                    />
                  </Field>
                  <Field label="Copilot 最大步数" hint="4–30">
                    <Input
                      type="number"
                      min={4}
                      max={30}
                      value={copilotMaxTurns}
                      onChange={(e) => setCopilotMaxTurns(Number(e.target.value))}
                    />
                  </Field>
                  <Field label="Copilot 温度" hint="0.0–1.0">
                    <Input
                      type="number"
                      min={0}
                      max={1}
                      step={0.05}
                      value={copilotTemp}
                      onChange={(e) => setCopilotTemp(Number(e.target.value))}
                    />
                  </Field>
                </div>
              </div>

              <div className="flex items-center justify-between pt-2 border-t border-[var(--border)]">
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={configSaving}
                  onClick={async () => {
                    await handleResetSection("provider");
                    await handleResetSection("intelligence");
                  }}
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  重置引擎默认
                </Button>
                <Button variant="primary" size="sm" disabled={configSaving} onClick={() => void handleSaveEngines()}>
                  保存并即时生效
                </Button>
              </div>
            </div>
          )}

          {/* Tab 4: Vision & Workspace */}
          {tab === "workspace" && (
            <div className="space-y-4">
              <div className="space-y-3">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-dim)]">
                  本地视觉与透明抠图 ([vision])
                </h3>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <Field
                    label="视觉后端模式"
                    hint={overrides["vision.mode"] ? `ENV: ${overrides["vision.mode"]}` : undefined}
                  >
                    <Select
                      value={visionMode}
                      disabled={Boolean(overrides["vision.mode"])}
                      onChange={(e) => setVisionMode(e.target.value as "auto" | "pillow" | "enhanced")}
                    >
                      <option value="auto">自动 (auto · 优先 OpenCV+rembg)</option>
                      <option value="pillow">纯 Pillow 轻量模式 (pillow)</option>
                      <option value="enhanced">强制增强模式 (enhanced)</option>
                    </Select>
                  </Field>
                  <Field
                    label="rembg ONNX 模型"
                    hint={overrides["vision.rembg_model"] ? `ENV: ${overrides["vision.rembg_model"]}` : undefined}
                  >
                    <Input
                      value={rembgModel}
                      disabled={Boolean(overrides["vision.rembg_model"])}
                      onChange={(e) => setRembgModel(e.target.value)}
                      placeholder="isnet-general-use"
                    />
                  </Field>
                </div>
                <SwitchRow
                  label="视觉引擎离线保护"
                  desc="严禁请求期隐式联网下载 ONNX 权重，仅使用本地缓存"
                  checked={visionOffline}
                  disabled={Boolean(overrides["vision.offline"])}
                  envName={overrides["vision.offline"]}
                  onChange={setVisionOffline}
                />
                {configSnapshot?.vision_status && (
                  <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-3 text-xs space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-[var(--text)]">当前视觉探针状态</span>
                      <Badge tone={configSnapshot.vision_status.degraded ? "warn" : "ok"}>
                        {configSnapshot.vision_status.active_backend}
                      </Badge>
                    </div>
                    <div className="text-[11px] text-[var(--text-dim)]">
                      切图：{configSnapshot.vision_status.detect_backend ?? "—"} · 抠图：
                      {configSnapshot.vision_status.matting_backend ?? "—"} · 模型：
                      {configSnapshot.vision_status.model_name ?? "—"}
                    </div>
                    {configSnapshot.vision_status.reason && (
                      <div className="text-[11px] text-amber-600 dark:text-amber-400">
                        {configSnapshot.vision_status.reason}
                      </div>
                    )}
                  </div>
                )}
              </div>

              <div className="space-y-3 pt-2 border-t border-[var(--border)]">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-dim)]">
                  工作区与路径 ([workspace])
                </h3>
                <Field
                  label="单张参考图上传上限 (MB)"
                  hint={overrides["workspace.max_upload_mb"] ? `ENV: ${overrides["workspace.max_upload_mb"]}` : "5–200 MB"}
                >
                  <Input
                    type="number"
                    min={5}
                    max={200}
                    disabled={Boolean(overrides["workspace.max_upload_mb"])}
                    value={maxUploadMb}
                    onChange={(e) => setMaxUploadMb(Number(e.target.value))}
                  />
                </Field>
                {configSnapshot?.paths && (
                  <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-elevated)] p-3 space-y-1.5 text-[11.5px] font-mono text-[var(--text-muted)]">
                    <div className="flex justify-between gap-2">
                      <span className="text-[var(--text-dim)]">config.toml</span>
                      <span className="truncate">{configSnapshot.paths.config}</span>
                    </div>
                    <div className="flex justify-between gap-2">
                      <span className="text-[var(--text-dim)]">SQLite DB</span>
                      <span className="truncate">{configSnapshot.paths.db}</span>
                    </div>
                    <div className="flex justify-between gap-2">
                      <span className="text-[var(--text-dim)]">产物目录</span>
                      <span className="truncate">{configSnapshot.paths.output}</span>
                    </div>
                    <div className="flex justify-between gap-2">
                      <span className="text-[var(--text-dim)]">局域网主机</span>
                      <span>{configSnapshot.paths.public_host}</span>
                    </div>
                  </div>
                )}
              </div>

              <div className="flex items-center justify-between pt-2 border-t border-[var(--border)]">
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={configSaving}
                  onClick={async () => {
                    await handleResetSection("vision");
                    await handleResetSection("workspace");
                  }}
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  重置本页默认
                </Button>
                <Button variant="primary" size="sm" disabled={configSaving} onClick={() => void handleSaveWorkspace()}>
                  保存视觉与工作区
                </Button>
              </div>
            </div>
          )}
        </div>
      </div>
    </Modal>
  );
}
