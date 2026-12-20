import type { StateCreator } from "zustand";
import { toast } from "sonner";
import type { Artboard, PrototypeFlow, PrototypeLink } from "@/domain/types";
import { studioApi } from "@/services/StudioApiClient";
import type { StudioState } from "./studioStore";

export interface PrototypePlayerState {
  open: boolean;
  currentId: string | null;
  entryId: string | null;
  history: string[];
  screens: Artboard[];
  links: PrototypeLink[];
  unresolved: string[];
}

export interface PrototypeSlice {
  proto: PrototypePlayerState;
  openPrototypePlayer: (startBoardId?: string | null) => Promise<void>;
  closePrototypePlayer: () => void;
  navigatePrototype: (targetId: string, pushHistory?: boolean) => void;
  prototypeBack: () => void;
  prototypeHome: () => void;
}

const INITIAL_PROTO_STATE: PrototypePlayerState = {
  open: false,
  currentId: null,
  entryId: null,
  history: [],
  screens: [],
  links: [],
  unresolved: [],
};

export const createPrototypeSlice: StateCreator<StudioState, [], [], PrototypeSlice> = (set, get) => ({
  proto: INITIAL_PROTO_STATE,

  openPrototypePlayer: async (startBoardId = null) => {
    const { projectId, snapshot } = get();
    if (!projectId) {
      toast.error("请先创建或选择项目");
      return;
    }
    if (!snapshot?.artboards.length) {
      toast.error("画布中还没有页面画板");
      return;
    }
    try {
      const flow = await studioApi.invoke<PrototypeFlow>("prototype.flow", {
        project: projectId,
        entry_artboard: startBoardId,
      });
      if (!flow.screens.length) {
        toast.info("还没有已采纳的页面主版本，先完成原型页面生成与绑定");
        set({ modal: { type: "readiness" } });
        return;
      }
      const entryId = flow.entry_artboard_id || flow.screens[0].id;
      set({
        proto: {
          open: true,
          currentId: entryId,
          entryId,
          history: [],
          screens: flow.screens,
          links: flow.links,
          unresolved: flow.unresolved_screens ?? [],
        },
      });
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  },

  closePrototypePlayer: () => set((s) => ({ proto: { ...s.proto, open: false } })),

  navigatePrototype: (targetId, pushHistory = true) => {
    set((s) => {
      const history =
        pushHistory && s.proto.currentId && s.proto.currentId !== targetId
          ? [...s.proto.history, s.proto.currentId]
          : s.proto.history;
      return { proto: { ...s.proto, currentId: targetId, history } };
    });
  },

  prototypeBack: () => {
    set((s) => {
      if (!s.proto.history.length) return s;
      const nextHistory = s.proto.history.slice(0, -1);
      const prev = s.proto.history[s.proto.history.length - 1];
      return { proto: { ...s.proto, currentId: prev, history: nextHistory } };
    });
  },

  prototypeHome: () => {
    set((s) => ({
      proto: { ...s.proto, currentId: s.proto.entryId, history: [] },
    }));
  },
});
