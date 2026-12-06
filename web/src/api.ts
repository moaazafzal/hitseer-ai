// Tiny API client: same-origin session cookie + CSRF header on writes. The online version answers from static files.
import { STATIC } from "./brand";

let csrf = "";
export const setCsrf = (t: string) => { csrf = t || ""; };

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; form?: FormData } = {}, retried = false): Promise<T> {
  const method = opts.method || (opts.body || opts.form ? "POST" : "GET");
  if (STATIC) return (await import("./static")).staticApi(path, method) as Promise<T>;
  const headers: Record<string, string> = {};
  if (method !== "GET") headers["X-CSRF-Token"] = csrf;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(opts.body); }
  const r = await fetch(path, { method, headers, body, credentials: "same-origin" });
  if (r.status === 401 && !path.startsWith("/api/auth/login")) window.dispatchEvent(new Event("scout:logout"));
  const text = await r.text();
  let data: any = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (r.status === 403 && method !== "GET" && !retried && String(data?.detail || "").includes("X-CSRF-Token")) {
    // The session was renewed (open access, or an expired cookie): fetch its token once and send the write again.
    try { setCsrf((await api<any>("/api/auth/me")).csrf); return await api<T>(path, opts, true); } catch { /* report the 403 */ }
  }
  if (!r.ok) throw new ApiError(r.status, (data && (data.detail || data.error)) ? String(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || data.error)) : `HTTP ${r.status}`);
  return data as T;
}

export function qs(params: Record<string, any>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "" || v === false) continue;
    u.set(k, String(v));
  }
  const s = u.toString();
  return s ? `?${s}` : "";
}
