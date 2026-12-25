// Live lifecycle change poller + automatic Module B Watchlist impact re-checker.
import { api } from "./api.js";
import { EVENT_LABELS, eventKey, toast } from "./components.js";
import { t } from "./i18n.js";
import {
  emit,
  getLastSeenSeq,
  getWatchlist,
  setLastSeenSeq,
  store,
} from "./state.js";

const POLL_INTERVAL_MS = 10_000;
let timerId = null;
let currentConsumerId = "anonymous-public";
let pollingInFlight = false;

function updateMonitorUi() {
  const dot = document.getElementById("monitor-dot");
  const text = document.getElementById("monitor-status-text");
  const toggleBtn = document.getElementById("monitor-toggle-btn");
  if (dot) {
    dot.className = store.monitorPaused ? "dot dot-paused" : "dot dot-live";
  }
  if (text) {
    text.textContent = store.monitorPaused ? t("monitor.paused") : t("monitor.polling");
  }
  if (toggleBtn) {
    toggleBtn.textContent = store.monitorPaused ? t("monitor.resume") : t("monitor.pause");
  }
}

export function updateUnreadBadge(count) {
  store.unreadChanges = count;
  const badge = document.getElementById("changes-badge");
  if (!badge) return;
  if (count > 0) {
    badge.textContent = String(count);
    badge.classList.remove("hidden");
  } else {
    badge.textContent = "0";
    badge.classList.add("hidden");
  }
}

export function clearUnreadBadge() {
  updateUnreadBadge(0);
}

async function recheckImpactedWatchlist(changedLawIds) {
  const watchlist = getWatchlist();
  if (!watchlist.length || !changedLawIds.size) return;

  const affected = watchlist.filter((decree) =>
    (decree.anchors || []).some((a) => changedLawIds.has(String(a.law_id || "").toUpperCase()))
  );
  if (!affected.length) return;

  let reviewNeededCount = 0;
  for (const decree of affected) {
    if (!decree.anchors || !decree.anchors.length) continue;
    try {
      const res = await api.checkImpacts({ citations: decree.anchors });
      store.watchlistResults.set(decree.decree_id, res);
      if (res.needs_review_count > 0) {
        reviewNeededCount += 1;
      }
    } catch (err) {
      console.warn("Watchlist impact check failed:", err);
    }
  }
  emit("watchlist:updated", affected);
  if (reviewNeededCount > 0) {
    toast(t("toast.watchlistReview", { n: reviewNeededCount }), "warn");
  }
}

export async function pollNow() {
  if (pollingInFlight) return;
  pollingInFlight = true;
  try {
    let sinceSeq = getLastSeenSeq(currentConsumerId);
    if (sinceSeq === null) {
      const summary = await api.summary({ recent_limit: 5 });
      sinceSeq = summary.ledger_tip_seq || 0;
      setLastSeenSeq(currentConsumerId, sinceSeq);
      return;
    }

    const page = await api.changes({ since_seq: sinceSeq, limit: 200 });
    const events = page.events || [];
    const nextSeq = Math.max(sinceSeq, page.next_seq || 0);
    if (nextSeq > sinceSeq) {
      setLastSeenSeq(currentConsumerId, nextSeq);
    }

    if (events.length) {
      const touchedLawIds = new Set();
      for (const ev of events) {
        touchedLawIds.add(String(ev.law_id || "").toUpperCase());
        const key = eventKey(ev);
        const label = EVENT_LABELS[key] || key;
        const artPart = ev.article_number
          ? ` ${t("common.articleAbbr", { n: ev.article_number })}`
          : "";
        const entPart =
          ev.implementing_entities && ev.implementing_entities.length
            ? ev.implementing_entities.join(", ")
            : t("toast.entitiesNone");
        const toastKind =
          key === "law_cancelled" || key === "article_status_changed"
            ? "warn"
            : "info";
        toast(
          t("toast.changeEvent", {
            label,
            law: ev.law_id,
            art: artPart,
            entities: entPart,
          }),
          toastKind
        );
      }

      updateUnreadBadge(store.unreadChanges + events.length);
      emit("changes:new", events);
      await recheckImpactedWatchlist(touchedLawIds);
    }
  } catch (err) {
    console.warn("Change poll failed:", err);
  } finally {
    pollingInFlight = false;
  }
}

export async function initMonitor(consumerId, initialTipSeq = null) {
  currentConsumerId = consumerId || "anonymous-public";
  if (getLastSeenSeq(currentConsumerId) === null && initialTipSeq !== null) {
    setLastSeenSeq(currentConsumerId, initialTipSeq);
  }
  stopMonitor();
  if (!store.monitorPaused) {
    timerId = setInterval(pollNow, POLL_INTERVAL_MS);
  }
  updateMonitorUi();
}

export function stopMonitor() {
  if (timerId !== null) {
    clearInterval(timerId);
    timerId = null;
  }
}

export function pauseMonitor() {
  store.monitorPaused = true;
  stopMonitor();
  updateMonitorUi();
}

export function resumeMonitor() {
  store.monitorPaused = false;
  stopMonitor();
  timerId = setInterval(pollNow, POLL_INTERVAL_MS);
  updateMonitorUi();
  pollNow();
}

export function toggleMonitor() {
  if (store.monitorPaused) {
    resumeMonitor();
  } else {
    pauseMonitor();
  }
}
