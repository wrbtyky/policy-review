import {afterEach, describe, expect, it, vi} from "vitest";
import {pollReviewJob} from "./polling";

afterEach(() => vi.restoreAllMocks());

describe("pollReviewJob", () => {
  it("收到完成状态立即结束且不会创建重叠定时请求", async () => {
    const completed = {
      id: "job-1", status: "completed", progress: 100,
      message: "完成", review_id: "review-1",
    };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(completed), {
      status: 200, headers: {"Content-Type": "application/json"},
    }));
    vi.stubGlobal("fetch", fetchMock);
    const update = vi.fn();

    await expect(pollReviewJob("job-1", new AbortController().signal, update)).resolves.toMatchObject(completed);
    expect(fetchMock).toHaveBeenCalledOnce();
    expect(update).toHaveBeenCalledWith(expect.objectContaining({progress: 100}));
  });

  it("在请求前响应取消信号", async () => {
    const controller = new AbortController(); controller.abort();
    vi.stubGlobal("fetch", vi.fn());
    await expect(pollReviewJob("job-1", controller.signal, vi.fn())).rejects.toMatchObject({name: "AbortError"});
    expect(fetch).not.toHaveBeenCalled();
  });
});
