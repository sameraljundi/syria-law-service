import { api } from "../api.js";
import {
  el,
  entityChips,
  errorPanel,
  eventBadge,
  formatInstrument,
  loadingPanel,
  shortHash,
} from "../components.js";
import { clearUnreadBadge, pauseMonitor, pollNow, resumeMonitor } from "../monitor.js";
import { on, store } from "../state.js";

function makeKpiCard(label, value, sub = "") {
  return el("div", { className: "kpi-card" }, [
    el("div", { className: "kpi-label", text: label }),
    el("div", { className: "kpi-value", text: String(value) }),
    sub ? el("div", { className: "kpi-sub", text: sub }) : null,
  ]);
}

function makeBars(title, countsMap) {
  const panel = el("div", { className: "panel" }, [
    el("div", { className: "panel-header" }, [el("h2", { className: "panel-title", text: title })]),
  ]);
  const entries = Object.entries(countsMap || {}).sort((a, b) => b[1] - a[1]);
  if (!entries.length) {
    panel.appendChild(el("div", { className: "page-subtitle", text: "No records." }));
    return panel;
  }
  const maxVal = Math.max(...entries.map(([, v]) => v), 1);
  for (const [label, count] of entries) {
    const pct = Math.round((count / maxVal) * 100);
    panel.appendChild(
      el("div", { className: "bar-row" }, [
        el("span", { text: formatInstrument(label) }),
        el("div", { className: "bar-track" }, [
          el("div", { className: "bar-fill", style: `width: ${pct}%` }),
        ]),
        el("strong", { className: "mono", text: String(count) }),
      ])
    );
  }
  return panel;
}

function makeEventRow(ev) {
  return el("tr", null, [
    el("td", { className: "mono", text: String(ev.seq) }),
    el("td", { className: "mono", text: ev.effective_date }),
    el("td", null, [eventBadge(ev.event_type)]),
    el("td", null, [
      el("a", {
        href: `#/law/${encodeURIComponent(ev.law_id)}`,
        className: "mono",
        text: ev.law_id,
      }),
    ]),
    el("td", { className: "mono", text: ev.article_number ? `Art.${ev.article_number} (v${ev.article_version || "?"})` : "—" }),
    el("td", null, [
      ev.acting_law_id
        ? el("a", {
            href: `#/law/${encodeURIComponent(ev.acting_law_id)}`,
            className: "mono",
            text: ev.acting_law_id,
          })
        : el("span", { className: "mono", text: "—" }),
    ]),
    el("td", null, [entityChips(ev.implementing_entities)]),
    el("td", { dir: "auto", text: ev.reason || "—" }),
  ]);
}

export async function render(container) {
  clearUnreadBadge();
  container.replaceChildren(loadingPanel("Loading dashboard summary…"));

  let summary;
  try {
    summary = await api.summary({ recent_limit: 25 });
    store.summary = summary;
  } catch (err) {
    container.replaceChildren(errorPanel(err));
    return;
  }

  const byAsOf = summary.by_status_as_of || {};
  const inForceCount = (byAsOf.active || 0) + (byAsOf.modified || 0);
  const suspendedCount = byAsOf.suspended || 0;
  const scheduledCount = byAsOf.scheduled || 0;
  const retiredCount = (byAsOf.replaced || 0) + (byAsOf.cancelled || 0);

  const header = el("div", { className: "page-header" }, [
    el("div", null, [
      el("h1", { className: "page-title", text: "Legislative Overview" }),
      el("div", {
        className: "page-subtitle",
        text: `As of ${summary.as_of_date} · Real-time state machine & WORM audit ledger monitor`,
      }),
    ]),
    el("div", { className: "time-travel-bar" }, [
      el("button", {
        type: "button",
        className: "btn btn-sm",
        text: store.monitorPaused ? "Resume polling" : "Pause polling",
        onClick: () => {
          if (store.monitorPaused) resumeMonitor();
          else pauseMonitor();
          render(container);
        },
      }),
      el("button", {
        type: "button",
        className: "btn btn-sm",
        text: "Poll now",
        onClick: () => pollNow(),
      }),
      el("button", {
        type: "button",
        className: "btn btn-primary btn-sm",
        text: "Refresh",
        onClick: () => render(container),
      }),
    ]),
  ]);

  const chainBadge = summary.chain_verified
    ? el("span", { className: "badge badge-active", text: "WORM chain verified" })
    : el("span", {
        className: "badge badge-cancelled",
        text: `Chain error: ${summary.chain_error || "tamper"}`,
      });

  const kpis = el("div", { className: "grid-kpis" }, [
    makeKpiCard("Visible Laws", summary.total_laws, `as of ${summary.as_of_date}`),
    makeKpiCard("In Force", inForceCount, `active ${byAsOf.active || 0} · modified ${byAsOf.modified || 0}`),
    makeKpiCard("Suspended", suspendedCount),
    makeKpiCard("Scheduled", scheduledCount),
    makeKpiCard("Replaced / Cancelled", retiredCount, `replaced ${byAsOf.replaced || 0} · cancelled ${byAsOf.cancelled || 0}`),
    makeKpiCard("Article Versions", summary.total_article_versions),
    el("div", { className: "kpi-card" }, [
      el("div", { className: "kpi-label", text: "Ledger Tip" }),
      el("div", { className: "kpi-value", text: `#${summary.ledger_tip_seq}` }),
      el("div", { className: "kpi-sub", text: shortHash(summary.ledger_tip_hash) }),
      el("div", { style: "margin-top:6px" }, [chainBadge]),
    ]),
  ]);

  const breakdownGrid = el("div", { className: "grid-2" }, [
    makeBars("By Instrument Type", summary.by_instrument_type),
    makeBars("By Status (as of today)", summary.by_status_as_of),
  ]);

  // Top implementing entities panel
  const entitiesPanel = el("div", { className: "panel" }, [
    el("div", { className: "panel-header" }, [
      el("h2", { className: "panel-title", text: "Implementing Government Entities" }),
      el("a", { href: "#/entities", text: "Open Entities & Impact →" }),
    ]),
  ]);
  if (!summary.entities.length) {
    entitiesPanel.appendChild(el("div", { className: "page-subtitle", text: "No implementing entities tagged yet." }));
  } else {
    const entWrap = el("div", { className: "chip-list" });
    for (const item of summary.entities) {
      entWrap.appendChild(
        el("a", {
          className: "chip",
          href: `#/entities?entity=${encodeURIComponent(item.entity_id)}`,
          text: `${item.entity_id} (${item.law_count})`,
        })
      );
    }
    entitiesPanel.appendChild(entWrap);
  }

  // Live change feed table
  const tbody = el("tbody");
  const recentEvents = summary.recent_events || [];
  if (!recentEvents.length) {
    tbody.appendChild(
      el("tr", null, [el("td", { colspan: 8, text: "No lifecycle events recorded yet." })])
    );
  } else {
    for (const ev of recentEvents) {
      tbody.appendChild(makeEventRow(ev));
    }
  }

  const feedPanel = el("div", { className: "panel" }, [
    el("div", { className: "panel-header" }, [
      el("h2", { className: "panel-title", text: "Live Lifecycle Change Feed" }),
      el("span", { className: "page-subtitle", text: "Newest first · auto-updates every 10s" }),
    ]),
    el("div", { className: "table-wrap" }, [
      el("table", null, [
        el("thead", null, [
          el("tr", null, [
            el("th", { text: "Seq" }),
            el("th", { text: "Effective" }),
            el("th", { text: "Event" }),
            el("th", { text: "Law / Decree" }),
            el("th", { text: "Article" }),
            el("th", { text: "Acting Instrument" }),
            el("th", { text: "Affected Entities" }),
            el("th", { text: "Reason" }),
          ]),
        ]),
        tbody,
      ]),
    ]),
  ]);

  container.replaceChildren(header, kpis, breakdownGrid, entitiesPanel, feedPanel);

  // Subscribe to new live events while this view stays mounted
  const unsub = on("changes:new", (newEvents) => {
    if (!tbody.isConnected) {
      unsub();
      return;
    }
    clearUnreadBadge();
    if (tbody.children.length === 1 && tbody.children[0].children.length === 1) {
      tbody.replaceChildren();
    }
    for (const ev of newEvents) {
      tbody.prepend(makeEventRow(ev));
    }
  });

  return unsub;
}
