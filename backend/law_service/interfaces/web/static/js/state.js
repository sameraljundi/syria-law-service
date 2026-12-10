// Browser storage & reactive pub/sub state store.
const API_KEY_STORAGE = "nls_api_key";
const WATCHLIST_STORAGE = "nls_watchlist";

const listeners = new Map();

export const store = {
  whoami: null,
  summary: null,
  unreadChanges: 0,
  monitorPaused: false,
  watchlistResults: new Map(), // decree_id -> CheckImpactsResponse
};

export function on(eventName, callback) {
  if (!listeners.has(eventName)) {
    listeners.set(eventName, new Set());
  }
  listeners.get(eventName).add(callback);
  return () => off(eventName, callback);
}

export function off(eventName, callback) {
  const set = listeners.get(eventName);
  if (set) {
    set.delete(callback);
  }
}

export function emit(eventName, payload) {
  const set = listeners.get(eventName);
  if (!set) return;
  for (const cb of set) {
    try {
      cb(payload);
    } catch (err) {
      console.error(`Listener error for ${eventName}:`, err);
    }
  }
}

export function getApiKey() {
  try {
    return sessionStorage.getItem(API_KEY_STORAGE) || "";
  } catch {
    return "";
  }
}

export function setApiKey(key) {
  try {
    const cleaned = (key || "").trim();
    if (cleaned) {
      sessionStorage.setItem(API_KEY_STORAGE, cleaned);
    } else {
      sessionStorage.removeItem(API_KEY_STORAGE);
    }
  } catch {
    // Ignore storage errors in restricted contexts
  }
}

export function getLastSeenSeq(consumerId) {
  try {
    const raw = localStorage.getItem(`lastSeenSeq:${consumerId || "anonymous-public"}`);
    if (raw === null) return null;
    const n = Number.parseInt(raw, 10);
    return Number.isFinite(n) ? n : null;
  } catch {
    return null;
  }
}

export function setLastSeenSeq(consumerId, seq) {
  try {
    localStorage.setItem(`lastSeenSeq:${consumerId || "anonymous-public"}`, String(seq));
  } catch {
    // Ignore
  }
}

export function getWatchlist() {
  try {
    const raw = localStorage.getItem(WATCHLIST_STORAGE);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function saveWatchlist(items) {
  try {
    localStorage.setItem(WATCHLIST_STORAGE, JSON.stringify(items));
  } catch {
    // Ignore
  }
  emit("watchlist:changed", items);
}

export function upsertWatchlistDecree(decree) {
  const list = getWatchlist().filter((d) => d.decree_id !== decree.decree_id);
  list.push(decree);
  saveWatchlist(list);
}

export function deleteWatchlistDecree(decreeId) {
  const list = getWatchlist().filter((d) => d.decree_id !== decreeId);
  store.watchlistResults.delete(decreeId);
  saveWatchlist(list);
}
