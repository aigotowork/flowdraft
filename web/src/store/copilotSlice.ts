import type { StateCreator } from "zustand";
import { toast } from "sonner";
import type { AgentSession, CopilotMessage, ToolReceipt } from "@/domain/types";
import { copilotStream } from "@/services/CopilotStreamClient";
import { studioApi } from "@/services/StudioApiClient";
import type { StudioState } from "./studioStore";

export interface CopilotSlice {
  copilotSessions: AgentSession[];
  copilotSessionId: string | null;
  copilotMessages: CopilotMessage[];
  copilotBusy: boolean;
  loadCopilotSessions: (selectId?: string | null) => Promise<void>;
  selectCopilotSession: (sessionId: string | null) => Promise<void>;
  createCopilotSession: () => Promise<void>;
  deleteCopilotSession: () => Promise<void>;
  sendCopilotMessage: (text: string) => Promise<void>;
}

const WELCOME_MSG: CopilotMessage = {
  id: "welcome",
  role: "assistant",
  content:
    "我是基于 **OpenAI Agents SDK** 的持久化 Design Copilot。我能按需读取产品架构、StyleDNA Tokens，亲自看图审阅画板，并自主编排探索、原型、状态扩展、跨页审计与排版。",
  receipts: [],
};

export const createCopilotSlice: StateCreator<StudioState, [], [], CopilotSlice> = (set, get) => ({
  copilotSessions: [],
  copilotSessionId: null,
  copilotMessages: [WELCOME_MSG],
  copilotBusy: false,

  loadCopilotSessions: async (selectId = null) => {
    try {
      const list = await studioApi.invoke<AgentSession[]>("agent.session_list", {
        project: get().projectId || null,
      });
      const sessions = Array.isArray(list) ? list : [];
      const cur = get().copilotSessionId;
      const nextId = selectId ?? (cur && sessions.some((s) => s.id === cur) ? cur : sessions[0]?.id ?? null);
      set({ copilotSessions: sessions, copilotSessionId: nextId });
      if (nextId) {
        await get().selectCopilotSession(nextId);
      } else {
        set({ copilotMessages: [WELCOME_MSG] });
      }
    } catch {
      // ignore offline boot error
    }
  },

  selectCopilotSession: async (sessionId) => {
    set({ copilotSessionId: sessionId });
    if (!sessionId) {
      set({ copilotMessages: [WELCOME_MSG] });
      return;
    }
    try {
      const detail = await studioApi.invoke<{
        session: AgentSession;
        messages: Array<{ role: "user" | "assistant"; content: string; receipts?: ToolReceipt[] }>;
      }>("agent.session_get", { session: sessionId });
      const msgs: CopilotMessage[] = (detail.messages ?? []).map((m, idx) => ({
        id: `${sessionId}_${idx}`,
        role: m.role,
        content: m.content,
        receipts: m.receipts ?? [],
      }));
      set({ copilotMessages: msgs.length ? msgs : [WELCOME_MSG] });
    } catch {
      set({ copilotMessages: [WELCOME_MSG] });
    }
  },

  createCopilotSession: async () => {
    try {
      const ses = await studioApi.invoke<AgentSession>("agent.session_create", {
        project: get().projectId || null,
        title: "新设计会话",
      });
      set((s) => ({
        copilotSessions: [ses, ...s.copilotSessions],
        copilotSessionId: ses.id,
        copilotMessages: [WELCOME_MSG],
      }));
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  },

  deleteCopilotSession: async () => {
    const sid = get().copilotSessionId;
    if (!sid) return;
    try {
      await studioApi.invoke("agent.session_delete", { session: sid });
      set({ copilotSessionId: null });
      await get().loadCopilotSessions();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  },

  sendCopilotMessage: async (text) => {
    const trimmed = text.trim();
    if (!trimmed || get().copilotBusy) return;

    const userMsg: CopilotMessage = { id: `u_${Date.now()}`, role: "user", content: trimmed, receipts: [] };
    const aiMsgId = `a_${Date.now() + 1}`;
    const liveAiMsg: CopilotMessage = {
      id: aiMsgId,
      role: "assistant",
      content: "",
      receipts: [],
      streaming: true,
      activeTool: null,
    };

    set((s) => ({
      copilotBusy: true,
      copilotMessages: [...s.copilotMessages.filter((m) => m.id !== "welcome"), userMsg, liveAiMsg],
    }));

    let mutated = false;
    let createdProj: string | null = null;

    const updateLive = (updater: (msg: CopilotMessage) => CopilotMessage) => {
      set((s) => ({
        copilotMessages: s.copilotMessages.map((m) => (m.id === aiMsgId ? updater(m) : m)),
      }));
    };

    try {
      const { copilotSessionId, projectId, selectedIds, stage } = get();
      await copilotStream.stream(
        {
          message: trimmed,
          session: copilotSessionId,
          project: projectId,
          selected_artboards: selectedIds,
          stage,
        },
        (ev) => {
          if (ev.type === "session") {
            set((s) => {
              const exists = s.copilotSessions.some((x) => x.id === ev.session.id);
              const nextList = exists
                ? s.copilotSessions.map((x) => (x.id === ev.session.id ? ev.session : x))
                : [ev.session, ...s.copilotSessions];
              return { copilotSessionId: ev.session.id, copilotSessions: nextList };
            });
          } else if (ev.type === "tool_start") {
            updateLive((m) => ({ ...m, activeTool: ev.operation }));
          } else if (ev.type === "tool_end") {
            if (ev.mutated) mutated = true;
            updateLive((m) => ({
              ...m,
              activeTool: null,
              receipts: [
                ...m.receipts,
                {
                  operation: ev.operation,
                  arguments: ev.arguments,
                  ok: ev.ok,
                  result: ev.result,
                  error: ev.error,
                },
              ],
            }));
          } else if (ev.type === "text_delta") {
            updateLive((m) => ({ ...m, content: m.content + ev.delta }));
          } else if (ev.type === "done") {
            if (ev.mutated) mutated = true;
            if (ev.created_project_id) createdProj = ev.created_project_id;
            updateLive((m) => ({
              ...m,
              content: ev.reply || m.content || "已完成操作。",
              streaming: false,
              activeTool: null,
            }));
          } else if (ev.type === "error") {
            updateLive((m) => ({
              ...m,
              content: `执行出错：${ev.message}`,
              streaming: false,
              activeTool: null,
            }));
          }
        },
      );
      if (mutated) {
        if (createdProj) await get().refreshProjects(createdProj);
        else await get().loadSnapshot();
      }
    } catch (err) {
      updateLive((m) => ({
        ...m,
        content: `执行出错：${err instanceof Error ? err.message : String(err)}`,
        streaming: false,
        activeTool: null,
      }));
    } finally {
      set({ copilotBusy: false });
      updateLive((m) => ({ ...m, streaming: false, activeTool: null }));
    }
  },
});
