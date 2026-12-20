import { toast } from "sonner";
import type { StateCreator } from "zustand";
import type {
  AppConfig,
  ConfigSectionKey,
  ConfigSnapshot,
  ConfigTestResult,
  DefaultsConfig,
  ThemeMode,
  UIConfig,
} from "@/domain/types";
import { studioApi } from "@/services/StudioApiClient";
import type { StudioState } from "./studioStore";

export const DEFAULT_UI_CONFIG: UIConfig = {
  theme: "system",
  canvas_surface: "auto",
  canvas_grid: "dots",
  show_proto_links: true,
  show_sheets: false,
  show_minimap: true,
  auto_fit_on_stage_switch: true,
};

export const DEFAULT_CREATION_CONFIG: DefaultsConfig = {
  platform: "mobile",
  image_size: "4K",
  explore_count: 3,
  explore_mode: "sheet",
  auto_extract: true,
  async_mode: true,
  default_states: ["empty", "loading", "error", "dark"],
  copy_language: "zh-CN",
};

export function resolveThemeMode(theme: ThemeMode): "light" | "dark" {
  if (theme === "dark") return "dark";
  if (theme === "light") return "light";
  if (typeof window !== "undefined" && window.matchMedia) {
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  return "light";
}

export function applyUiThemeToDom(ui: Pick<UIConfig, "theme" | "canvas_surface">): "light" | "dark" {
  const resolved = resolveThemeMode(ui.theme);
  if (typeof document !== "undefined") {
    document.documentElement.dataset.theme = resolved;
    document.documentElement.dataset.canvasSurface = ui.canvas_surface;
  }
  try {
    localStorage.setItem("flowdraft.ui.theme", ui.theme);
    localStorage.setItem("flowdraft.ui.canvas_surface", ui.canvas_surface);
  } catch {
    // Ignore storage quota/private mode errors
  }
  return resolved;
}

export interface SettingsSlice {
  configSnapshot: ConfigSnapshot | null;
  configLoading: boolean;
  configSaving: boolean;
  resolvedTheme: "light" | "dark";
  uiPrefs: UIConfig;
  creationDefaults: DefaultsConfig;

  loadConfig: () => Promise<ConfigSnapshot | null>;
  updateConfig: (
    patch: Partial<{ [K in ConfigSectionKey]: Partial<AppConfig[K]> }>,
    options?: { silent?: boolean; refreshCatalog?: boolean },
  ) => Promise<ConfigSnapshot | null>;
  resetConfig: (section?: ConfigSectionKey) => Promise<ConfigSnapshot | null>;
  testConfig: (target?: "all" | "provider" | "intelligence") => Promise<ConfigTestResult>;
  syncSystemTheme: () => void;
}

export const createSettingsSlice: StateCreator<StudioState, [], [], SettingsSlice> = (set, get) => {
  let initialTheme: ThemeMode = "system";
  let initialSurface: UIConfig["canvas_surface"] = "auto";
  try {
    const storedTheme = localStorage.getItem("flowdraft.ui.theme");
    if (storedTheme === "light" || storedTheme === "dark" || storedTheme === "system") {
      initialTheme = storedTheme;
    }
    const storedSurface = localStorage.getItem("flowdraft.ui.canvas_surface");
    if (
      storedSurface === "auto" ||
      storedSurface === "light" ||
      storedSurface === "neutral" ||
      storedSurface === "dark"
    ) {
      initialSurface = storedSurface;
    }
  } catch {
    // ignore
  }
  const initialUi: UIConfig = {
    ...DEFAULT_UI_CONFIG,
    theme: initialTheme,
    canvas_surface: initialSurface,
  };
  const initialResolved = applyUiThemeToDom(initialUi);

  return {
    configSnapshot: null,
    configLoading: false,
    configSaving: false,
    resolvedTheme: initialResolved,
    uiPrefs: initialUi,
    creationDefaults: DEFAULT_CREATION_CONFIG,

    loadConfig: async () => {
      set({ configLoading: true });
      try {
        const snap = await studioApi.invoke<ConfigSnapshot>("config.get", {});
        const ui = snap.effective.ui;
        const resolvedTheme = applyUiThemeToDom(ui);
        set({
          configSnapshot: snap,
          uiPrefs: ui,
          creationDefaults: snap.effective.defaults,
          resolvedTheme,
          showProtoLinks: ui.show_proto_links,
          showSheets: ui.show_sheets,
        });
        return snap;
      } catch {
        return null;
      } finally {
        set({ configLoading: false });
      }
    },

    updateConfig: async (patch, options) => {
      // Optimistically apply UI changes immediately for zero-lag theme/canvas preview.
      if (patch.ui) {
        const nextUi = { ...get().uiPrefs, ...patch.ui };
        const resolvedTheme = applyUiThemeToDom(nextUi);
        set({
          uiPrefs: nextUi,
          resolvedTheme,
          ...(patch.ui.show_proto_links !== undefined ? { showProtoLinks: patch.ui.show_proto_links } : {}),
          ...(patch.ui.show_sheets !== undefined ? { showSheets: patch.ui.show_sheets } : {}),
        });
      }
      set({ configSaving: true });
      try {
        const snap = await studioApi.invoke<ConfigSnapshot>("config.update", patch);
        const ui = snap.effective.ui;
        const resolvedTheme = applyUiThemeToDom(ui);
        set({
          configSnapshot: snap,
          uiPrefs: ui,
          creationDefaults: snap.effective.defaults,
          resolvedTheme,
          showProtoLinks: ui.show_proto_links,
          showSheets: ui.show_sheets,
        });
        if (options?.refreshCatalog || patch.provider || patch.intelligence) {
          const catalog = await studioApi.getCatalog().catch(() => null);
          if (catalog) set({ catalog });
        }
        if (!options?.silent) {
          toast.success("配置已保存到 config.toml 并生效");
        }
        return snap;
      } catch (err) {
        if (!options?.silent) {
          toast.error(err instanceof Error ? err.message : String(err));
        }
        return null;
      } finally {
        set({ configSaving: false });
      }
    },

    resetConfig: async (section) => {
      set({ configSaving: true });
      try {
        const snap = await studioApi.invoke<ConfigSnapshot>("config.reset", section ? { section } : {});
        const ui = snap.effective.ui;
        const resolvedTheme = applyUiThemeToDom(ui);
        set({
          configSnapshot: snap,
          uiPrefs: ui,
          creationDefaults: snap.effective.defaults,
          resolvedTheme,
          showProtoLinks: ui.show_proto_links,
          showSheets: ui.show_sheets,
        });
        const catalog = await studioApi.getCatalog().catch(() => null);
        if (catalog) set({ catalog });
        toast.success(section ? `已恢复「${section}」默认配置` : "已恢复全部默认配置");
        return snap;
      } catch (err) {
        toast.error(err instanceof Error ? err.message : String(err));
        return null;
      } finally {
        set({ configSaving: false });
      }
    },

    testConfig: async (target = "all") => {
      return studioApi.invoke<ConfigTestResult>("config.test", { target });
    },

    syncSystemTheme: () => {
      const ui = get().uiPrefs;
      if (ui.theme === "system") {
        const resolvedTheme = applyUiThemeToDom(ui);
        set({ resolvedTheme });
      }
    },
  };
};
