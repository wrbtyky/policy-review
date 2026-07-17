const configuredBase = (import.meta.env.VITE_API_BASE_URL || "").trim();
export const API_BASE = configuredBase.replace(/\/$/, "");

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

export function apiUrl(path: string): string {
  if (/^https?:\/\//.test(path)) return path;
  const normalized = path.startsWith("/") ? path : `/${path}`;
  return `${API_BASE}${normalized}`;
}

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
