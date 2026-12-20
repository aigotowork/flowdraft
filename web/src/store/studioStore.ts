import { create } from "zustand";
import { toast } from "sonner";
import { KIND_META, OP_LABELS } from "@/domain/constants";
import type {
  Artboard,
  CatalogInfo,
  FeedbackPin,
  FlowAuditReport,
  Project,
  ProjectSummary,
  PrototypeExportResult,
  ScreenExtent,
  StageKey,
  WorkspaceSnapshot,
} from "@/domain/types";
import { CanvasEngine, type CameraState } from "@/services/CanvasEngine";
import {
  jobStream,
  TERMINAL_JOB_EVENTS,
  TERMINAL_JOB_STATUSES,
  type JobRecord,
} from "@/services/JobStreamClient";
import { studioApi } from "@/services/StudioApiClient";
import { createCopilotSlice, type CopilotSlice } from "./copilotSlice";
import { createPrototypeSlice, type PrototypePlayerState, type PrototypeSlice } from "./prototypeSlice";
import { createSettingsSlice, type SettingsSlice } from "./settingsSlice";

export type { CopilotSlice, PrototypePlayerState, PrototypeSlice, SettingsSlice };

export interface TrackedJob {
  id: string;
  label: string;
  operation: string | null;
  status: string;
  startedAt: number;
  completedAt: number | null;
  tasksTotal: number;
  tasksDone: number;
  detail: string | null;
  error: string | null;
  cancelling: boolean;
}

export interface TrackJobStreamOptions {
  onComplete?: (status: string) => void | Promise<void>;
}

const jobUnsubscribers = new Map<string, () => void>();
const jobDismissTimers = new Map<string, ReturnType<typeof setTimeout>>();
const jobCompleteCallbacks = new Map<string, Array<(status: string) => void | Promise<void>>>();

function countJobTasks(job?: JobRecord): { total: number; done: number; error: string | null } {
  const tasks = job?.tasks ?? [];
  const done = tasks.filter((t) => TERMINAL_JOB_STATUSES.has(t.status)).length;
  const firstError = job?.error ?? tasks.find((t) => t.error)?.error ?? null;
  return { total: tasks.length, done, error: firstError };
}

export type ActiveModal =
  | { type: "create-project" }
  | { type: "product-spec" }
  | { type: "style-tokens" }
  | { type: "explore"; parentBoard?: Artboard | null }
  | {
      type: "prototype";
      initialScreens?: Array<{ name: string; brief: string; extent: ScreenExtent }> | null;
      referenceArtboardIds?: string[];
    }
  | { type: "system"; referenceArtboardIds?: string[] }
  | { type: "assets" }
  | { type: "review-pin"; board: Artboard; seedPins?: FeedbackPin[] | null }
  | { type: "states"; board: Artboard }
  | { type: "batch-transform"; artboardIds: string[] }
  | { type: "audit-report"; report: FlowAuditReport }
  | { type: "semantic"; boardId: string; autoAnalyzeIfMissing?: boolean }
  | { type: "extract"; board: Artboard }
  | { type: "inspect"; board: Artboard }
  | { type: "readiness" }
  | { type: "export-deliverable"; result: PrototypeExportResult }
  | { type: "version-compare"; pageId?: string | null; leftBoardId: string; rightBoardId?: string | null }
  | { type: "settings" }
  | null;

interface WorkspaceSlice {
  catalog: CatalogInfo | null;
  projects: Project[];
  projectId: string | null;
  snapshot: WorkspaceSnapshot | null;
  summary: ProjectSummary | null;
  stage: StageKey;
  selectedIds: string[];
  showProtoLinks: boolean;
  showSheets: boolean;
  camera: CameraState;
  busyLabel: string | null;
  trackedJobs: Record<string, TrackedJob>;

  // Drawers & Modals
  sitemapOpen: boolean;
  vaultOpen: boolean;
  copilotOpen: boolean;
  mobileWorkspaceOpen: boolean;
  modal: ActiveModal;

  // Actions
  boot: () => Promise<void>;
  guidedStart: (idea: string) => Promise<{ projectId: string; steps: number }>;
  refreshProjects: (selectId?: string | null) => Promise<void>;
  selectProject: (projectId: string | null) => Promise<void>;
  loadSnapshot: () => Promise<void>;
  setStage: (stage: StageKey) => void;
  setSelectedIds: (ids: string[]) => void;
  toggleSelectId: (id: string, multi: boolean) => void;
  toggleProtoLinks: () => void;
  toggleSheets: () => void;
  setCamera: (cam: CameraState) => void;
  fitCanvas: () => void;
  focusArtboard: (artboardId: string) => void;
  moveArtboardLocal: (artboardId: string, x: number, y: number) => void;
  setBusy: (label: string | null) => void;
  trackJobStream: (jobId: string, label?: string, options?: TrackJobStreamOptions) => void;
  cancelTrackedJob: (jobId: string) => Promise<void>;
  dismissTrackedJob: (jobId: string) => void;
  setModal: (modal: ActiveModal) => void;
  setSitemapOpen: (open: boolean) => void;
  setVaultOpen: (open: boolean) => void;
  setCopilotOpen: (open: boolean) => void;
  setMobileWorkspaceOpen: (open: boolean) => void;
}

export type StudioState = WorkspaceSlice & PrototypeSlice & CopilotSlice & SettingsSlice;

export const useStudioStore = create<StudioState>()((...a) => {
  const [set, get] = a;
  return {
    ...createPrototypeSlice(...a),
    ...createCopilotSlice(...a),
    ...createSettingsSlice(...a),

    catalog: null,
    projects: [],
    projectId: null,
    snapshot: null,
    summary: null,
    stage: "prototype",
    selectedIds: [],
    showProtoLinks: true,
    showSheets: false,
    camera: { x: 48, y: 88, scale: 0.78 },
    busyLabel: null,
    trackedJobs: {},

    sitemapOpen: false,
    vaultOpen: false,
    copilotOpen: false,
    mobileWorkspaceOpen: false,
    modal: null,

    boot: async () => {
      try {
        const [catalog] = await Promise.all([studioApi.getCatalog(), get().loadConfig()]);
        set({ catalog });
        await get().refreshProjects();
      } catch (err) {
        toast.error(`初始化失败: ${err instanceof Error ? err.message : String(err)}`);
      }
    },

    guidedStart: async (idea) => {
      const planned = await studioApi.invoke<{ project: { id: string } }>("ai.plan_product", {
        idea,
        platform: "mobile",
        create_project: true,
      });
      const pid = planned.project.id;
      set({ projectId: pid, selectedIds: [], summary: null });
      await get().loadSnapshot();
      let steps = 0;
      const executed = new Set<string>();
      for (let i = 0; i < 30; i += 1) {
        const summary = await studioApi.invoke<ProjectSummary>("project.summary", { project: pid });
        set({ summary });
        const step = summary.next_recommended_steps[0];
        if (!step) break;
        const key = `${step.operation}:${JSON.stringify(step.payload)}`;
        if (executed.has(key)) {
          throw new Error(`下一步动作未推进状态：${step.operation}，已停止以免重复生成`);
        }
        executed.add(key);
        set({ busyLabel: `${OP_LABELS[step.operation] ?? step.operation}…` });
        await studioApi.invoke(step.operation, step.payload);
        steps += 1;
        await get().loadSnapshot();
      }
      await get().refreshProjects(pid);
      get().fitCanvas();
      return { projectId: pid, steps };
    },

    refreshProjects: async (selectId = null) => {
      const projects = await studioApi.invoke<Project[]>("project.list", {});
      const cur = get().projectId;
      const nextId = selectId ?? (cur && projects.some((p) => p.id === cur) ? cur : projects[0]?.id ?? null);
      set({ projects, projectId: nextId });
      if (nextId) {
        await get().loadSnapshot();
        get().fitCanvas();
        void get().loadCopilotSessions();
      } else {
        set({ snapshot: null, summary: null, selectedIds: [] });
      }
    },

    selectProject: async (projectId) => {
      set({ projectId, selectedIds: [], copilotSessionId: null, summary: null });
      if (projectId) {
        await get().loadSnapshot();
        get().fitCanvas();
        void get().loadCopilotSessions();
      } else {
        set({ snapshot: null, summary: null });
      }
    },

    loadSnapshot: async () => {
      const pid = get().projectId;
      if (!pid) return;
      const [snapshot, summary] = await Promise.all([
        studioApi.invoke<WorkspaceSnapshot>("project.snapshot", { project: pid }),
        studioApi.invoke<ProjectSummary>("project.summary", { project: pid }).catch(() => null),
      ]);
      const validIds = new Set(snapshot.artboards.map((b) => b.id));
      set((s) => ({
        snapshot,
        summary: summary ?? s.summary,
        selectedIds: s.selectedIds.filter((id) => validIds.has(id)),
      }));
    },

    setStage: (stage) => {
      set({ stage });
      if (get().uiPrefs.auto_fit_on_stage_switch) {
        get().fitCanvas();
      }
    },

    setSelectedIds: (ids) => set({ selectedIds: ids }),

    toggleSelectId: (id, multi) => {
      set((s) => {
        if (!multi) return { selectedIds: [id] };
        const exists = s.selectedIds.includes(id);
        return { selectedIds: exists ? s.selectedIds.filter((x) => x !== id) : [...s.selectedIds, id] };
      });
    },

    toggleProtoLinks: () => {
      const next = !get().showProtoLinks;
      set({ showProtoLinks: next });
      void get().updateConfig({ ui: { show_proto_links: next } }, { silent: true });
    },

    toggleSheets: () => {
      const next = !get().showSheets;
      set({ showSheets: next });
      get().fitCanvas();
      void get().updateConfig({ ui: { show_sheets: next } }, { silent: true });
    },

    setCamera: (camera) => set({ camera }),

    fitCanvas: () => {
      const { snapshot, stage, showSheets, vaultOpen, copilotOpen } = get();
      const boards = CanvasEngine.filterVisible(snapshot?.artboards ?? [], stage, showSheets);
      const rightInset = vaultOpen || copilotOpen ? 420 : 0;
      const camera = CanvasEngine.fitBounds(boards, window.innerWidth, window.innerHeight, rightInset);
      set({ camera });
    },

    focusArtboard: (artboardId) => {
      const { snapshot, vaultOpen, copilotOpen } = get();
      const board = snapshot?.artboards.find((b) => b.id === artboardId);
      if (!board) return;
      const nextStage = KIND_META[board.kind]?.stage ?? "prototype";
      const rightInset = vaultOpen || copilotOpen ? 420 : 0;
      const camera = CanvasEngine.focusBoard(board, window.innerWidth, window.innerHeight, rightInset);
      set({ stage: nextStage, selectedIds: [artboardId], camera });
    },

    moveArtboardLocal: (artboardId, x, y) => {
      set((s) => {
        if (!s.snapshot) return s;
        return {
          snapshot: {
            ...s.snapshot,
            artboards: s.snapshot.artboards.map((b) => (b.id === artboardId ? { ...b, x, y } : b)),
          },
        };
      });
    },

    setBusy: (busyLabel) => set({ busyLabel }),

    dismissTrackedJob: (jobId) => {
      const unsub = jobUnsubscribers.get(jobId);
      if (unsub) {
        unsub();
        jobUnsubscribers.delete(jobId);
      }
      const timer = jobDismissTimers.get(jobId);
      if (timer) {
        clearTimeout(timer);
        jobDismissTimers.delete(jobId);
      }
      jobCompleteCallbacks.delete(jobId);
      set((s) => {
        if (!(jobId in s.trackedJobs)) return s;
        const next = { ...s.trackedJobs };
        delete next[jobId];
        return { trackedJobs: next };
      });
    },

    trackJobStream: (jobId, label, options) => {
      const existingTimer = jobDismissTimers.get(jobId);
      if (existingTimer) {
        clearTimeout(existingTimer);
        jobDismissTimers.delete(jobId);
      }

      if (options?.onComplete) {
        const list = jobCompleteCallbacks.get(jobId) ?? [];
        list.push(options.onComplete);
        jobCompleteCallbacks.set(jobId, list);
      }

      const fallbackLabel = label?.trim() || "异步生成任务";
      set((s) => {
        const prev = s.trackedJobs[jobId];
        return {
          trackedJobs: {
            ...s.trackedJobs,
            [jobId]: prev
              ? { ...prev, label: label?.trim() || prev.label }
              : {
                  id: jobId,
                  label: fallbackLabel,
                  operation: null,
                  status: "pending",
                  startedAt: Date.now(),
                  completedAt: null,
                  tasksTotal: 0,
                  tasksDone: 0,
                  detail: null,
                  error: null,
                  cancelling: false,
                },
          },
        };
      });

      if (jobUnsubscribers.has(jobId)) return;

      const finalizeJob = (status: string, errMsg: string | null) => {
        const current = get().trackedJobs[jobId];
        const wasAlreadyTerminal = current ? TERMINAL_JOB_STATUSES.has(current.status) : false;
        const jobLabel = current?.label ?? fallbackLabel;

        const unsub = jobUnsubscribers.get(jobId);
        if (unsub) {
          jobUnsubscribers.delete(jobId);
          unsub();
        }
        set((s) => {
          const item = s.trackedJobs[jobId];
          if (!item) return s;
          return {
            trackedJobs: {
              ...s.trackedJobs,
              [jobId]: {
                ...item,
                status,
                completedAt: item.completedAt ?? Date.now(),
                error: errMsg ?? item.error,
                cancelling: false,
              },
            },
          };
        });

        const callbacks = jobCompleteCallbacks.get(jobId) ?? [];
        jobCompleteCallbacks.delete(jobId);

        if (!wasAlreadyTerminal) {
          void get()
            .loadSnapshot()
            .then(async () => {
              if (status === "completed" || status === "partial") {
                for (const cb of callbacks) {
                  await cb(status);
                }
              }
            })
            .catch(() => {});
          if (status === "completed") {
            toast.success(`${jobLabel}已完成`);
          } else if (status === "partial") {
            toast.warning(`${jobLabel}部分完成`);
          } else if (status === "cancelled") {
            toast.info(`${jobLabel}已取消`);
          } else {
            toast.error(`${jobLabel}失败${errMsg ? `: ${errMsg}` : ""}`);
          }
        }

        const prevTimer = jobDismissTimers.get(jobId);
        if (prevTimer) clearTimeout(prevTimer);
        jobDismissTimers.set(
          jobId,
          setTimeout(() => {
            jobDismissTimers.delete(jobId);
            get().dismissTrackedJob(jobId);
          }, 3200),
        );
      };

      const unsubscribe = jobStream.subscribe(jobId, {
        onEvent: (ev) => {
          const job = ev.job;
          const counts = job ? countJobTasks(job) : null;
          const isTerminalSnapshot = Boolean(job?.status && TERMINAL_JOB_STATUSES.has(job.status));

          if (TERMINAL_JOB_EVENTS.has(ev.type) || isTerminalSnapshot) {
            const finalStatus = job?.status ?? ev.type.replace(/^job\./, "");
            if (counts) {
              set((s) => {
                const item = s.trackedJobs[jobId];
                if (!item) return s;
                return {
                  trackedJobs: {
                    ...s.trackedJobs,
                    [jobId]: {
                      ...item,
                      operation: job?.operation ?? item.operation,
                      tasksTotal: counts.total || item.tasksTotal,
                      tasksDone: counts.done || item.tasksDone,
                    },
                  },
                };
              });
            }
            finalizeJob(finalStatus, ev.error ?? counts?.error ?? null);
            return;
          }

          set((s) => {
            const item = s.trackedJobs[jobId];
            if (!item) return s;
            const op = job?.operation ?? item.operation;
            const resolvedLabel =
              item.label === "异步生成任务" && op && OP_LABELS[op] ? OP_LABELS[op] : item.label;
            const nextDone =
              counts !== null
                ? counts.done
                : ev.type === "task.completed" ||
                    ev.type === "task.failed" ||
                    ev.type === "task.cancelled"
                  ? item.tasksDone + 1
                  : item.tasksDone;

            return {
              trackedJobs: {
                ...s.trackedJobs,
                [jobId]: {
                  ...item,
                  label: resolvedLabel,
                  operation: op,
                  status: job?.status ?? item.status,
                  tasksTotal: counts ? counts.total : item.tasksTotal,
                  tasksDone: nextDone,
                  detail: ev.label ?? item.detail,
                  error: ev.error ?? counts?.error ?? item.error,
                },
              },
            };
          });
        },
        onError: () => {
          jobUnsubscribers.delete(jobId);
          jobCompleteCallbacks.delete(jobId);
        },
      });

      jobUnsubscribers.set(jobId, unsubscribe);
    },

    cancelTrackedJob: async (jobId) => {
      set((s) => {
        const item = s.trackedJobs[jobId];
        if (!item || item.cancelling) return s;
        return {
          trackedJobs: {
            ...s.trackedJobs,
            [jobId]: { ...item, cancelling: true },
          },
        };
      });

      try {
        await studioApi.invoke("job.cancel", { job: jobId });
        if (!jobUnsubscribers.has(jobId)) {
          const item = get().trackedJobs[jobId];
          const jobLabel = item?.label ?? "异步生成任务";
          set((s) => {
            const cur = s.trackedJobs[jobId];
            if (!cur) return s;
            return {
              trackedJobs: {
                ...s.trackedJobs,
                [jobId]: {
                  ...cur,
                  status: "cancelled",
                  completedAt: Date.now(),
                  cancelling: false,
                },
              },
            };
          });
          await get().loadSnapshot();
          toast.info(`${jobLabel}已取消`);
          jobDismissTimers.set(
            jobId,
            setTimeout(() => {
              jobDismissTimers.delete(jobId);
              get().dismissTrackedJob(jobId);
            }, 3200),
          );
        }
      } catch (err) {
        set((s) => {
          const item = s.trackedJobs[jobId];
          if (!item) return s;
          return {
            trackedJobs: {
              ...s.trackedJobs,
              [jobId]: { ...item, cancelling: false },
            },
          };
        });
        toast.error(err instanceof Error ? err.message : String(err));
      }
    },

    setModal: (modal) => set({ modal }),
    setSitemapOpen: (sitemapOpen) => set({ sitemapOpen }),
    setVaultOpen: (vaultOpen) => set((s) => ({ vaultOpen, copilotOpen: vaultOpen ? false : s.copilotOpen })),
    setMobileWorkspaceOpen: (mobileWorkspaceOpen) => set({ mobileWorkspaceOpen }),
    setCopilotOpen: (copilotOpen) => {
      set((s) => ({ copilotOpen, vaultOpen: copilotOpen ? false : s.vaultOpen }));
      if (copilotOpen) void get().loadCopilotSessions();
    },
  };
});
