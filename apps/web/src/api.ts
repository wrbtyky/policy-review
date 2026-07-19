const configuredEndpointBase = (import.meta.env.VITE_API_BASE || "").trim();
const configuredOriginBase = (import.meta.env.VITE_API_BASE_URL || "").trim();
export const API_BASE = (configuredEndpointBase || configuredOriginBase).replace(/\/$/, "");

let unauthorizedHandler: (() => void) | null = null;

export class ApiError extends Error {
  constructor(message: string, public readonly status: number, public readonly body?: unknown) {
    super(message);
    this.name = "ApiError";
  }
}

export function setUnauthorizedHandler(handler: (() => void) | null) {
  unauthorizedHandler = handler;
}

export function buildApiUrl(
  path: string,
  endpointBase = configuredEndpointBase,
  originBase = configuredOriginBase,
): string {
  if (/^https?:\/\//.test(path)) return path;
  const normalized = path.startsWith("/") ? path : `/${path}`;
  // VITE_API_BASE 表示完整 API 根路径（默认 /api/v1），因此替换调用方的
  // /api/v1 前缀；VITE_API_BASE_URL 则仅表示域名或反向代理前缀。
  if (endpointBase.trim()) {
    const base = endpointBase.trim().replace(/\/$/, "");
    const suffix = normalized === "/api/v1"
      ? ""
      : normalized.startsWith("/api/v1/")
        ? normalized.slice("/api/v1".length)
        : normalized;
    return `${base}${suffix}` || "/";
  }
  return `${originBase.trim().replace(/\/$/, "")}${normalized}`;
}

export function apiUrl(path: string): string { return buildApiUrl(path); }

function detailFrom(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as {detail?: unknown}).detail;
    if (typeof detail === "string" && detail.trim()) return detail;
  }
  return fallback;
}

export async function apiResponse(path: string, options?: RequestInit): Promise<Response> {
  const response = await fetch(apiUrl(path), {credentials: "include", ...options});
  if (response.status === 401) unauthorizedHandler?.();
  return response;
}

export async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await apiResponse(path, options);
  const contentType = response.headers.get("content-type") || "";
  const body: unknown = response.status === 204
    ? null
    : contentType.includes("application/json")
      ? await response.json().catch(() => null)
      : await response.text().catch(() => "");
  if (!response.ok) {
    throw new ApiError(detailFrom(body, `请求失败（HTTP ${response.status}）`), response.status, body);
  }
  return body as T;
}
