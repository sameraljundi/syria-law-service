// Lightweight hash router for the National Law Dashboard SPA.
const routes = [];
let fallbackRoute = "#/overview";

export function registerRoute(pattern, handler) {
  routes.push({ pattern, handler });
}

export function navigate(hash) {
  if (window.location.hash === hash) {
    dispatch();
  } else {
    window.location.hash = hash;
  }
}

export function parseHash(rawHash = window.location.hash) {
  const cleaned = (rawHash || "").replace(/^#/, "") || "/overview";
  const [pathPart, queryPart = ""] = cleaned.split("?");
  const normalizedPath = pathPart.startsWith("/") ? pathPart : `/${pathPart}`;
  const query = {};
  if (queryPart) {
    const sp = new URLSearchParams(queryPart);
    for (const [k, v] of sp.entries()) {
      query[k] = v;
    }
  }
  return { path: normalizedPath, query };
}

function matchRoute(path) {
  for (const r of routes) {
    if (typeof r.pattern === "string") {
      if (r.pattern === path) {
        return { handler: r.handler, pathParams: {} };
      }
    } else if (r.pattern instanceof RegExp) {
      const m = path.match(r.pattern);
      if (m) {
        return { handler: r.handler, pathParams: m.groups || {} };
      }
    }
  }
  return null;
}

let activeNavCallback = null;
let currentCleanup = null;

export function setOnRouteMatch(cb) {
  activeNavCallback = cb;
}

export async function dispatch() {
  const view = document.getElementById("view");
  if (!view) return;
  const { path, query } = parseHash();
  const matched = matchRoute(path);
  if (!matched) {
    window.location.hash = fallbackRoute;
    return;
  }
  if (typeof currentCleanup === "function") {
    try {
      currentCleanup();
    } catch {
      // Ignore cleanup errors
    }
    currentCleanup = null;
  }
  if (activeNavCallback) {
    activeNavCallback(path);
  }
  const maybeCleanup = await matched.handler(view, { ...matched.pathParams, ...query });
  if (typeof maybeCleanup === "function") {
    currentCleanup = maybeCleanup;
  }
}

export function startRouter(defaultHash = "#/overview") {
  fallbackRoute = defaultHash;
  window.addEventListener("hashchange", dispatch);
  if (!window.location.hash) {
    window.location.hash = fallbackRoute;
  } else {
    dispatch();
  }
}
