import {api} from "./api";
import type {DeletionJob, ReviewJob} from "./types";

export class PollingTimeoutError extends Error {
  constructor(message = "任务等待超时，请稍后在最近检视中查看结果") {
    super(message);
    this.name = "PollingTimeoutError";
  }
}

function abortError(): DOMException {
  return new DOMException("任务已取消", "AbortError");
}

export async function waitForNextPoll(signal: AbortSignal, delayMs: number): Promise<void> {
  if (signal.aborted) throw abortError();
  await new Promise<void>((resolve, reject) => {
    const onAbort = () => {
      window.clearTimeout(timer);
      reject(abortError());
    };
    const timer = window.setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, delayMs);
    signal.addEventListener("abort", onAbort, {once: true});
  });
}

export async function pollReviewJob(
  jobId: string,
  signal: AbortSignal,
  onUpdate: (job: ReviewJob) => void,
  {intervalMs = 1500, timeoutMs = 20 * 60 * 1000} = {},
): Promise<ReviewJob> {
  const started = Date.now();
  while (true) {
    if (signal.aborted) throw abortError();
    const state = await api<ReviewJob>(`/api/v1/review-jobs/${jobId}`, {signal});
    onUpdate(state);
    if (["completed", "failed", "expired", "awaiting_password"].includes(state.status)) return state;
    if (Date.now() - started >= timeoutMs) throw new PollingTimeoutError();
    await waitForNextPoll(signal, intervalMs);
  }
}

export async function pollDeletionJob(
  jobId: string,
  signal: AbortSignal,
  onUpdate: (job: DeletionJob) => void,
  {intervalMs = 1500, timeoutMs = 5 * 60 * 1000} = {},
): Promise<DeletionJob> {
  const started = Date.now();
  while (true) {
    if (signal.aborted) throw abortError();
    const state = await api<DeletionJob>(`/api/v1/customer-deletions/${jobId}`, {signal});
    onUpdate(state);
    if (["completed", "failed", "needs_attention"].includes(state.status)) return state;
    if (Date.now() - started >= timeoutMs) throw new PollingTimeoutError("删除任务仍在后台处理中，请稍后刷新查看");
    await waitForNextPoll(signal, intervalMs);
  }
}
