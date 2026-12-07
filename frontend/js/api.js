// Fetch API wrapper: adds the bearer token, sends/receives JSON, surfaces errors.

const TOKEN_KEY = "procurehub_token";
const USER_KEY = "procurehub_user";

export const session = {
  get token() { return localStorage.getItem(TOKEN_KEY); },
  get user() { return JSON.parse(localStorage.getItem(USER_KEY) || "null"); },
  save(token, user) { localStorage.setItem(TOKEN_KEY, token); localStorage.setItem(USER_KEY, JSON.stringify(user)); },
  clear() { localStorage.removeItem(TOKEN_KEY); localStorage.removeItem(USER_KEY); },
};

// A fresh key per user action; retries of the same action reuse it (idempotency).
export const newIdempotencyKey = () => crypto.randomUUID();

export async function api(method, path, body, { idempotencyKey, form } = {}) {
  const headers = {};
  if (session.token) headers["Authorization"] = `Bearer ${session.token}`;
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  let payload;
  if (form) payload = form;                                   // multipart upload
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }

  const res = await fetch(path, { method, headers, body: payload });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && path !== "/api/auth/login") {
    session.clear();
    location.reload();
  }
  if (!res.ok) throw new Error(errorText(data) || `Request failed (${res.status})`);
  return data;
}

function errorText(data) {
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail))                      // Pydantic validation errors
    return data.detail.map(e => `${e.loc.slice(1).join(".")}: ${e.msg}`).join("; ");
  return "";
}

export const get = (p) => api("GET", p);
export const post = (p, b, o) => api("POST", p, b ?? {}, o);
export const put = (p, b) => api("PUT", p, b);
export const patch = (p, b) => api("PATCH", p, b);
export const del = (p) => api("DELETE", p);
