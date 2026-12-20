/**
 * Typed SSE client for `GET /api/jobs/{jobId}/stream`.
 *
 * Subscribes to backend JobEventBus lifecycle frames (`job.snapshot`, `job.created`,
 * `job.updated`, `task.*`, `job.completed`, `job.partial`, `job.failed`, `job.unknown`,
 * `job.cancelled`) and returns a deterministic `unsubscribe()` cleanup handle.
 */

export type JobStatusValue =
  | "planned"
  | "pending"
  | "completed"
  | "partial"
  | "failed"
  | "unknown"
  | "cancelled";

export const TERMINAL_JOB_STATUSES: ReadonlySet<string> = new Set([
  "completed",
  "partial",
  "failed",
  "unknown",
  "cancelled",
]);

export const TERMINAL_JOB_EVENTS: ReadonlySet<string> = new Set([
  "job.completed",
  "job.partial",
  "job.failed",
  "job.unknown",
  "job.cancelled",
]);

export interface JobTaskRecord {
  id: string;
  task_index?: number;
  label?: string;
  status: string;
  error?: string | null;
}

export interface JobRecord {
  id: string;
  project_id?: string;
  operation?: string;
  status: string;
  created_at?: string;
  updated_at?: string;
  tasks?: JobTaskRecord[];
  error?: string | null;
}

export type JobStreamEventType =
  | "job.snapshot"
  | "job.created"
  | "job.updated"
  | "job.completed"
  | "job.partial"
  | "job.failed"
  | "job.unknown"
  | "job.cancelled"
  | "task.submitting"
  | "task.pending"
  | "task.completed"
  | "task.failed"
  | "task.unknown"
  | "task.cancelled"
  | "heartbeat";

export interface JobStreamEvent {
  type: JobStreamEventType | string;
  job_id?: string;
  seq?: number;
  timestamp?: string;
  job?: JobRecord;
  task_id?: string;
  task_index?: number;
  label?: string;
  artboard_id?: string;
  artboard_ids?: string[];
  error?: string | null;
}

export interface JobStreamHandlers {
  onEvent: (event: JobStreamEvent) => void;
  onError?: (error: Error) => void;
  onClose?: () => void;
}

const SUBSCRIBED_EVENTS: readonly JobStreamEventType[] = [
  "job.snapshot",
  "job.created",
  "job.updated",
  "job.completed",
  "job.partial",
  "job.failed",
  "job.unknown",
  "job.cancelled",
  "task.submitting",
  "task.pending",
  "task.completed",
  "task.failed",
  "task.unknown",
  "task.cancelled",
  "heartbeat",
];

export class JobStreamClient {
  constructor(private readonly baseUrl = "") {}

  subscribe(jobId: string, handlers: JobStreamHandlers): () => void {
    if (typeof EventSource === "undefined") {
      handlers.onError?.(new Error("当前环境不支持 EventSource"));
      return () => {};
    }

    const url = `${this.baseUrl}/api/jobs/${encodeURIComponent(jobId)}/stream`;
    const source = new EventSource(url);
    let closed = false;

    const cleanup = () => {
      if (closed) return;
      closed = true;
      source.close();
      handlers.onClose?.();
    };

    const handleFrame = (eventName: string, rawData: string) => {
      if (closed) return;
      let parsed: JobStreamEvent;
      try {
        const data = JSON.parse(rawData) as Record<string, unknown>;
        parsed = {
          ...(data as unknown as JobStreamEvent),
          type: typeof data.type === "string" ? data.type : eventName,
        };
      } catch {
        return;
      }

      if (parsed.type === "heartbeat") return;
      handlers.onEvent(parsed);

      if (TERMINAL_JOB_EVENTS.has(parsed.type)) {
        cleanup();
      }
    };

    for (const eventName of SUBSCRIBED_EVENTS) {
      source.addEventListener(eventName, (ev) => {
        const msg = ev as MessageEvent<string>;
        handleFrame(eventName, msg.data);
      });
    }

    source.onmessage = (ev) => {
      handleFrame("job.updated", ev.data);
    };

    source.onerror = () => {
      if (closed) return;
      if (source.readyState === EventSource.CLOSED) {
        handlers.onError?.(new Error(`任务进度流已断开 (${jobId})`));
        cleanup();
      }
    };

    return cleanup;
  }
}

export const jobStream = new JobStreamClient();
