export const API_BASE = "/api/v1";

let accessToken = sessionStorage.getItem("access_token");
let refreshToken = sessionStorage.getItem("refresh_token");
let refreshInFlight: Promise<boolean> | null = null;

export type TokenPair = {
  access_token: string;
  refresh_token: string;
  expires_in: number;
  token_type: "bearer";
};

export function setTokens(tokens: Pick<TokenPair, "access_token" | "refresh_token"> | null) {
  accessToken = tokens?.access_token ?? null;
  refreshToken = tokens?.refresh_token ?? null;
  if (tokens) {
    sessionStorage.setItem("access_token", tokens.access_token);
    sessionStorage.setItem("refresh_token", tokens.refresh_token);
  } else {
    sessionStorage.removeItem("access_token");
    sessionStorage.removeItem("refresh_token");
  }
}

export function hasAccessToken() {
  return Boolean(accessToken);
}

async function refreshSession(): Promise<boolean> {
  if (!refreshToken) return false;
  if (!refreshInFlight) {
    const token = refreshToken;
    refreshInFlight = fetch(`${API_BASE}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: token }),
    })
      .then(async (response) => {
        if (!response.ok) return false;
        setTokens(await response.json() as TokenPair);
        return true;
      })
      .finally(() => { refreshInFlight = null; });
  }
  return refreshInFlight;
}

async function authorizedFetch(path: string, init: RequestInit, retry = true) {
  const headers = new Headers(init.headers);
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (response.status === 401 && retry && await refreshSession()) {
    return authorizedFetch(path, init, false);
  }
  if (response.status === 401 && path !== "/auth/login") {
    setTokens(null);
    window.dispatchEvent(new Event("auth-expired"));
  }
  return response;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await authorizedFetch(path, init);
  if (!response.ok) {
    const body = await response.json().catch(() => ({ detail: "Không thể kết nối máy chủ" }));
    throw new Error(typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail));
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export async function uploadAuthenticated<T>(
  path: string, file: File, onProgress: (percent: number | null) => void, retry = true,
): Promise<T> {
  const request = await new Promise<XMLHttpRequest>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const form = new FormData();
    form.append("file", file);
    xhr.open("POST", `${API_BASE}${path}`);
    xhr.timeout = 360_000;
    if (accessToken) xhr.setRequestHeader("Authorization", `Bearer ${accessToken}`);
    xhr.upload.onprogress = (event) => {
      onProgress(event.lengthComputable ? Math.min(100, Math.floor(event.loaded * 100 / event.total)) : null);
    };
    xhr.upload.onload = () => onProgress(100);
    xhr.onload = () => resolve(xhr);
    xhr.onerror = () => reject(new Error("Mất kết nối trong khi tải tệp. Kiểm tra ứng dụng rồi thử lại."));
    xhr.ontimeout = () => reject(new Error("Máy chủ chưa phản hồi sau 6 phút. Bạn có thể tải lại cùng tệp."));
    xhr.send(form);
  });
  if (request.status === 401 && retry && await refreshSession()) {
    onProgress(null);
    return uploadAuthenticated(path, file, onProgress, false);
  }
  if (request.status === 401) {
    setTokens(null);
    window.dispatchEvent(new Event("auth-expired"));
  }
  if (request.status === 413) throw new Error("Tệp vượt giới hạn tải lên của máy chủ.");
  if (request.status < 200 || request.status >= 300) {
    let detail: unknown;
    try { detail = JSON.parse(request.responseText).detail; } catch { /* Proxy error page. */ }
    throw new Error(typeof detail === "string" ? detail : `Máy chủ trả lỗi HTTP ${request.status}.`);
  }
  return JSON.parse(request.responseText) as T;
}

export async function authenticatedImageUrl(path: string): Promise<string> {
  const response = await authorizedFetch(path, {});
  if (!response.ok) throw new Error("Không tải được ảnh trang");
  return URL.createObjectURL(await response.blob());
}

export async function downloadAuthenticated(path: string, fallbackName: string) {
  const response = await authorizedFetch(path, {});
  if (!response.ok) throw new Error("Không xuất được dữ liệu");
  const blobUrl = URL.createObjectURL(await response.blob());
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = disposition.match(/filename="([^"]+)"/);
  const anchor = document.createElement("a");
  anchor.href = blobUrl;
  anchor.download = match?.[1] ?? fallbackName;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(blobUrl);
}

