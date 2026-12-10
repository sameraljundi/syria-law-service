// Typed REST API client for the National Law Service Dashboard.
import { getApiKey } from "./state.js";

export class ApiError extends Error {
  constructor(status, detail, correlationId = null, errorType = null) {
    super(detail || `HTTP ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail || `HTTP ${status}`;
    this.correlationId = correlationId;
    this.errorType = errorType;
  }
}

function buildUrl(path, query) {
  const url = new URL(path, window.location.origin);
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null && value !== "") {
        url.searchParams.set(key, String(value));
      }
    }
  }
  return url.toString();
}

export async function apiFetch(path, { method = "GET", body = undefined, query = undefined } = {}) {
  const headers = { Accept: "application/json" };
  const apiKey = getApiKey();
  if (apiKey) {
    headers["X-API-Key"] = apiKey;
  }
  const init = { method, headers };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }

  const res = await fetch(buildUrl(path, query), init);
  const correlationId = res.headers.get("X-Correlation-ID");

  if (!res.ok) {
    let detail = res.statusText || `HTTP ${res.status}`;
    let errorType = null;
    try {
      const errJson = await res.json();
      if (errJson && typeof errJson === "object") {
        detail = typeof errJson.detail === "string"
          ? errJson.detail
          : JSON.stringify(errJson.detail || errJson);
        errorType = errJson.error_type || null;
      }
    } catch {
      // Ignore non-JSON error body
    }
    throw new ApiError(res.status, detail, correlationId, errorType);
  }

  if (res.status === 204) {
    return null;
  }
  return res.json();
}

export const api = {
  whoami: () => apiFetch("/v1/whoami"),
  summary: (query) => apiFetch("/v1/dashboard/summary", { query }),
  catalog: (query) => apiFetch("/v1/laws", { query }),
  entityOverview: (entityId, query) =>
    apiFetch(`/v1/entities/${encodeURIComponent(entityId)}/overview`, { query }),
  demoIdentities: () => apiFetch("/v1/dashboard/demo-identities"),
  search: (payload) => apiFetch("/v1/laws/search", { method: "POST", body: payload }),
  law: (lawId, asOf) =>
    apiFetch(`/v1/laws/${encodeURIComponent(lawId)}`, { query: { as_of: asOf } }),
  article: (lawId, articleNumber, asOf) =>
    apiFetch(
      `/v1/laws/${encodeURIComponent(lawId)}/articles/${encodeURIComponent(articleNumber)}`,
      { query: { as_of: asOf } }
    ),
  history: (lawId) => apiFetch(`/v1/laws/${encodeURIComponent(lawId)}/history`),
  verifyCitation: (payload) =>
    apiFetch("/v1/laws/verify-citation", { method: "POST", body: payload }),
  checkImpacts: (payload) =>
    apiFetch("/v1/laws/check-impacts", { method: "POST", body: payload }),
  changes: (query) => apiFetch("/v1/releases/changes", { query }),
  latestRelease: () => apiFetch("/v1/releases/latest"),
  admin: {
    enact: (payload) => apiFetch("/v1/admin/laws", { method: "POST", body: payload }),
    amendArticle: (lawId, articleNumber, payload) =>
      apiFetch(
        `/v1/admin/laws/${encodeURIComponent(lawId)}/articles/${encodeURIComponent(articleNumber)}/amend`,
        { method: "POST", body: payload }
      ),
    repealArticle: (lawId, articleNumber, payload) =>
      apiFetch(
        `/v1/admin/laws/${encodeURIComponent(lawId)}/articles/${encodeURIComponent(articleNumber)}/repeal`,
        { method: "POST", body: payload }
      ),
    transition: (lawId, payload) =>
      apiFetch(`/v1/admin/laws/${encodeURIComponent(lawId)}/transitions`, {
        method: "POST",
        body: payload,
      }),
  },
};
