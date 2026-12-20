import { AlertTriangle, CheckCircle2, Loader2, X, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { cn } from "@/lib/cn";
import { TERMINAL_JOB_STATUSES } from "@/services/JobStreamClient";
import { useStudioStore, type TrackedJob } from "@/store/studioStore";

const STATUS_LABELS: Record<string, string> = {
  planned: "准备中",
  pending: "执行中",
  completed: "已完成",
  partial: "部分完成",
  failed: "执行失败",
  unknown: "状态未知",
  cancelled: "已取消",
};

function formatElapsed(startedAt: number, endAt: number): string {
  const sec = Math.max(0, Math.floor((endAt - startedAt) / 1000));
  if (sec < 60) return `${sec}s`;
  const min = Math.floor(sec / 60);
  const rem = sec % 60;
  return `${min}m ${String(rem).padStart(2, "0")}s`;
}

function JobStatusIcon({ status }: { status: string }) {
  if (!TERMINAL_JOB_STATUSES.has(status)) {
    return <Loader2 className="w-3.5 h-3.5 shrink-0 animate-spin text-indigo-600" />;
  }
  if (status === "completed") {
    return <CheckCircle2 className="w-3.5 h-3.5 shrink-0 text-emerald-600" />;
  }
  if (status === "cancelled") {
    return <XCircle className="w-3.5 h-3.5 shrink-0 text-slate-400" />;
  }
  return <AlertTriangle className="w-3.5 h-3.5 shrink-0 text-amber-600" />;
}

export function JobProgressBar() {
  const trackedJobs = useStudioStore((s) => s.trackedJobs);
  const cancelTrackedJob = useStudioStore((s) => s.cancelTrackedJob);
  const dismissTrackedJob = useStudioStore((s) => s.dismissTrackedJob);
  const copilotOpen = useStudioStore((s) => s.copilotOpen);
  const vaultOpen = useStudioStore((s) => s.vaultOpen);

  const jobs: TrackedJob[] = Object.values(trackedJobs);
  const hasActive = jobs.some((job) => !TERMINAL_JOB_STATUSES.has(job.status));
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!hasActive) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [hasActive]);

  if (jobs.length === 0) return null;

  const rightOffset = copilotOpen || vaultOpen ? "md:right-[436px]" : "right-4";

  return (
    <aside
      aria-label="异步任务进度"
      data-testid="job-progress-bar"
      className={cn(
        "fixed bottom-4 right-4 z-40 flex flex-col gap-2 w-[312px] max-w-[calc(100vw-2rem)] pointer-events-none transition-[right] duration-200",
        rightOffset,
      )}
    >
      {jobs.map((job) => {
        const isTerminal = TERMINAL_JOB_STATUSES.has(job.status);
        const statusText = job.cancelling
          ? "正在取消…"
          : (STATUS_LABELS[job.status] ?? job.status);
        const elapsed = formatElapsed(job.startedAt, job.completedAt ?? now);
        const progressText =
          job.tasksTotal > 0 ? `${job.tasksDone}/${job.tasksTotal}` : null;

        return (
          <div
            key={job.id}
            data-testid={`job-progress-item-${job.id}`}
            className={cn(
              "pointer-events-auto flex items-center gap-2.5 px-3 py-2 rounded-xl bg-[var(--bg-panel)] backdrop-blur-xl border border-[var(--border)] shadow-[var(--shadow-float)] transition-opacity duration-300",
              isTerminal && "opacity-80",
            )}
          >
            <JobStatusIcon status={job.status} />

            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5 text-[12px] font-medium text-[var(--text)]">
                <span className="truncate">{job.label}</span>
                {progressText && (
                  <span className="shrink-0 font-mono text-[10px] text-[var(--text-dim)]">
                    {progressText}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-1.5 text-[11px] text-[var(--text-dim)]">
                <span>{statusText}</span>
                <span aria-hidden="true">·</span>
                <span className="font-mono tabular-nums">{elapsed}</span>
                {job.detail && !isTerminal && (
                  <>
                    <span aria-hidden="true">·</span>
                    <span className="truncate">{job.detail}</span>
                  </>
                )}
              </div>
            </div>

            {!isTerminal ? (
              <button
                type="button"
                disabled={job.cancelling}
                onClick={() => void cancelTrackedJob(job.id)}
                className="shrink-0 h-6 px-2 rounded-lg text-[11px] font-medium text-rose-600 hover:bg-rose-50 disabled:opacity-50 transition cursor-pointer"
              >
                取消
              </button>
            ) : (
              <button
                type="button"
                aria-label="关闭任务提示"
                onClick={() => dismissTrackedJob(job.id)}
                className="shrink-0 p-1 rounded-lg text-[var(--text-dim)] hover:bg-[var(--bg-hover)] hover:text-[var(--text)] transition cursor-pointer"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        );
      })}
    </aside>
  );
}
