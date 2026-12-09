export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

const TOKEN_KEY = "stocksense_token";

export function getToken() {
  if (typeof window === "undefined") return null;
  window.localStorage.removeItem(TOKEN_KEY);
  return window.sessionStorage.getItem(TOKEN_KEY);
}

export function setToken(token) {
  window.localStorage.removeItem(TOKEN_KEY);
  if (token) window.sessionStorage.setItem(TOKEN_KEY, token);
  else window.sessionStorage.removeItem(TOKEN_KEY);
}

export class ApiError extends Error {
  constructor(status, message, data) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

function errorMessage(data, status) {
  if (!data) return `Request failed (${status})`;
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) {
    return data.detail.map((d) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join("; ");
  }
  return `Request failed (${status})`;
}

export async function api(path, { method = "GET", body, form, raw } = {}) {
  const headers = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  const res = await fetch(`${API_URL}${path}`, { method, headers, body: payload });
  if (raw) return res;
  let data = null;
  const text = await res.text();
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    if (res.status === 401 && typeof window !== "undefined" && !path.startsWith("/api/auth/")) {
      setToken(null);
      window.location.href = "/login";
    }
    throw new ApiError(res.status, errorMessage(data, res.status), data);
  }
  return data;
}

export async function download(path, filename) {
  const res = await api(path, { raw: true });
  if (!res.ok) throw new ApiError(res.status, "Download failed");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export const rs = (v, digits = 0) =>
  v === null || v === undefined ? "-" : "Rs " + Number(v).toLocaleString("en-PK", { maximumFractionDigits: digits, minimumFractionDigits: digits });

export const fmtNum = (v, d = 0) => (v === null || v === undefined ? "-" : Number(v).toLocaleString("en-PK", { maximumFractionDigits: d }));

export function fmtDate(v, withTime = false) {
  if (!v) return "-";
  const d = new Date(typeof v === "string" && !v.endsWith("Z") && v.includes("T") ? v + "Z" : v);
  return withTime
    ? d.toLocaleString("en-GB", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
}

export function timeAgo(v) {
  if (!v) return "";
  const d = new Date(typeof v === "string" && !v.endsWith("Z") ? v + "Z" : v);
  const s = (Date.now() - d.getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 86400 * 7) return `${Math.floor(s / 86400)} d ago`;
  return fmtDate(v);
}
