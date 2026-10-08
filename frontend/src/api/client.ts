/** Minimal typed fetch wrapper. All calls go through `/api`; errors are `{"detail": str}`. */

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

const TOKEN_KEY = "openpipe.token";

/** API token typed by the user (only needed when the server sets `security.api_token`). */
export function getToken(): string {
  try {
    return localStorage.getItem(TOKEN_KEY) ?? "";
  } catch {
    return "";
  }
}

function setToken(token: string): void {
  try {
    localStorage.setItem(TOKEN_KEY, token);
  } catch {
    // storage unavailable: the token only lives for this request
  }
}

/** Adds the token to an event-stream URL (`EventSource` cannot send headers). */
export function withToken(url: string): string {
  const token = getToken();
  return token ? `${url}${url.includes("?") ? "&" : "?"}token=${encodeURIComponent(token)}` : url;
}

function detailOf(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((d) =>
          d && typeof d === "object" && "msg" in d
            ? String((d as { msg: unknown }).msg)
            : String(d),
        )
        .join("; ");
    }
  }
  return fallback;
}

export async function request<T>(
  method: string,
  path: string,
  options: { body?: unknown; query?: Record<string, string | number | undefined | null> } = {},
  retried = false,
): Promise<T> {
  let url = `/api${path}`;
  if (options.query) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(options.query)) {
      if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
    }
    const qs = params.toString();
    if (qs) url += `?${qs}`;
  }
  const init: RequestInit = { method, headers: { Accept: "application/json" } };
  const token = getToken();
  if (token) (init.headers as Record<string, string>).Authorization = `Bearer ${token}`;
  if (options.body !== undefined) {
    init.body = JSON.stringify(options.body);
    (init.headers as Record<string, string>)["Content-Type"] = "application/json";
  }
  let response: Response;
  try {
    response = await fetch(url, init);
  } catch {
    throw new ApiError(0, "Cannot reach the OpenPipe server");
  }
  if (response.status === 401 && !retried) {
    const entered = window.prompt("This OpenPipe server requires an API token:");
    if (entered) {
      setToken(entered.trim());
      return request<T>(method, path, options, true);
    }
  }
  if (response.status === 204) return undefined as T;
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    // not JSON
  }
  if (!response.ok)
    throw new ApiError(response.status, detailOf(body, `Request failed (${response.status})`));
  return body as T;
}

export const get = <T>(path: string, query?: Record<string, string | number | undefined | null>) =>
  request<T>("GET", path, { query });
export const post = <T>(path: string, body?: unknown) =>
  request<T>("POST", path, { body: body ?? {} });
export const patch = <T>(path: string, body: unknown) => request<T>("PATCH", path, { body });
export const del = <T = void>(
  path: string,
  query?: Record<string, string | number | undefined | null>,
) => request<T>("DELETE", path, { query });
