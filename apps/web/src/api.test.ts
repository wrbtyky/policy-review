import {afterEach, describe, expect, it, vi} from "vitest";
import {api, buildApiUrl, setUnauthorizedHandler} from "./api";

afterEach(() => {
  vi.restoreAllMocks();
  setUnauthorizedHandler(null);
});

describe("api", () => {
  it("支持独立域名和 Hermes 子路径 API 根地址", () => {
    expect(buildApiUrl("/api/v1/reviews", "/api/v1", "")).toBe("/api/v1/reviews");
    expect(buildApiUrl("/api/v1/reviews", "/api/insurance-review/api/v1", ""))
      .toBe("/api/insurance-review/api/v1/reviews");
    expect(buildApiUrl("/api/v1/reviews", "", "https://review.example.com/proxy"))
      .toBe("https://review.example.com/proxy/api/v1/reviews");
  });

  it("支持 204 空响应", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, {status: 204})));
    await expect(api<void>("/api/v1/test")).resolves.toBeNull();
  });

  it("遇到 401 时统一清理登录态并保留服务端错误", async () => {
    const unauthorized = vi.fn();
    setUnauthorizedHandler(unauthorized);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(
      JSON.stringify({detail: "登录已过期"}),
      {status: 401, headers: {"Content-Type": "application/json"}},
    )));

    await expect(api("/api/v1/reviews")).rejects.toEqual(expect.objectContaining({
      status: 401,
      message: "登录已过期",
    }));
    expect(unauthorized).toHaveBeenCalledOnce();
  });
});
