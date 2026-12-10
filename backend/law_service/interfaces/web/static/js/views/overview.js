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
import { t, statusLabel } from "../i18n.js";
import { clearUnreadBadge, pauseMonitor, pollNow, resumeMonitor } from "../monitor.js";
import { on, store } from "../state.js";

function makeKpiCard(label, value, sub = "") {
  return el("div", { className: "kpi-card" }, [
    el("div", { className: "kpi-label", text: label }),
    el("div", { className: "kpi-value", text: String(value) }),
    sub ? el("div", { className: "kpi-sub", text: sub }) : null,
  ]);
}

function makeBars(title, countsMap, formatLabel = formatInstrument) {
  const panel = el("div", { className: "panel" }, [
    el("div", { className: "panel-header" }, [el("h2", { className: "panel-title", text: title })]),
  ]);
  const entries = Object.entries(countsMap || {}).sort((a, b) => b[1] - a[1]);
  if (!entries.length) {
    panel.appendChild(el("div", { className: "page-subtitle", text: t("overview.noRecords") }));
    return panel;
  }
  const maxVal = Math.max(...entries.map(([, v]) => v), 1);
  for (const [label, count] of entries) {
    const pct = Math.round((count / maxVal) * 100);
    panel.appendChild(
      el("div", { className: "bar-row" }, [
        el("span", { text: formatLabel(label) }),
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
    el("td", {
      className: "mono",
      text: ev.article_number
        ? t("common.articleVer", { n: ev.article_number, v: ev.article_version || "?" })
        : t("common.none"),
    }),
    el("td", null, [
      ev.acting_law_id
        ? el("a", {
            href: `#/law/${encodeURIComponent(ev.acting_law_id)}`,
            className: "mono",
            text: ev.acting_law_id,
          })
        : el("span", { className: "mono", text: t("common.none") }),
    ]),
    el("td", null, [entityChips(ev.implementing_entities)]),
    el("td", { dir: "auto", text: ev.reason || t("common.none") }),
  ]);
}

export async function render(container) {
  clearUnreadBadge();
  container.replaceChildren(loadingPanel(t("overview.loading")));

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
      el("h1", { className: "page-title", text: t("overview.title") }),
      el("div", {
        className: "page-subtitle",
        text: t("overview.subtitle", { date: summary.as_of_date }),
      }),
    ]),
    el("div", { className: "time-travel-bar" }, [
      el("button", {
        type: "button",
        className: "btn btn-sm",
        text: store.monitorPaused ? t("overview.resumePolling") : t("overview.pausePolling"),
        onClick: () => {
          if (store.monitorPaused) resumeMonitor();
          else pauseMonitor();
          render(container);
        },
      }),
      el("button", {
        type: "button",
        className: "btn btn-sm",
        text: t("monitor.pollNow"),
        onClick: () => pollNow(),
      }),
      el("button", {
        type: "button",
        className: "btn btn-primary btn-sm",
        text: t("common.refresh"),
        onClick: () => render(container),
      }),
    ]),
  ]);

  const chainBadge = summary.chain_verified
    ? el("span", { className: "badge badge-active", text: t("overview.chainVerified") })
    : el("span", {
        className: "badge badge-cancelled",
        text: t("overview.chainError", {
          error: summary.chain_error || t("overview.chainTamper"),
        }),
      });

  const kpis = el("div", { className: "grid-kpis" }, [
    makeKpiCard(
      t("overview.kpi.visibleLaws"),
      summary.total_laws,
      t("overview.kpi.asOf", { date: summary.as_of_date })
    ),
    makeKpiCard(
      t("overview.kpi.inForce"),
      inForceCount,
      t("overview.kpi.inForceSub", { active: byAsOf.active || 0, modified: byAsOf.modified || 0 })
    ),
    makeKpiCard(t("overview.kpi.suspended"), suspendedCount),
    makeKpiCard(t("overview.kpi.scheduled"), scheduledCount),
    makeKpiCard(
      t("overview.kpi.retired"),
      retiredCount,
      t("overview.kpi.retiredSub", { replaced: byAsOf.replaced || 0, cancelled: byAsOf.cancelled || 0 })
    ),
    makeKpiCard(t("overview.kpi.articleVersions"), summary.total_article_versions),
    el("div", { className: "kpi-card" }, [
      el("div", { className: "kpi-label", text: t("overview.kpi.ledgerTip") }),
      el("div", { className: "kpi-value", text: `#${summary.ledger_tip_seq}` }),
      el("div", { className: "kpi-sub", text: shortHash(summary.ledger_tip_hash) }),
      el("div", { style: "margin-top:6px" }, [chainBadge]),
    ]),
  ]);

  const breakdownGrid = el("div", { className: "grid-2" }, [
    makeBars(t("overview.byInstrument"), summary.by_instrument_type),
    makeBars(t("overview.byStatus"), summary.by_status_as_of, statusLabel),
  ]);

  // Top implementing entities panel
  const entitiesPanel = el("div", { className: "panel" }, [
    el("div", { className: "panel-header" }, [
      el("h2", { className: "panel-title", text: t("overview.entities") }),
      el("a", { href: "#/entities", text: t("overview.openEntities") }),
    ]),
  ]);
  if (!summary.entities.length) {
    entitiesPanel.appendChild(el("div", { className: "page-subtitle", text: t("overview.noEntities") }));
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
      el("tr", null, [el("td", { colspan: 8, text: t("overview.noEvents") })])
    );
  } else {
    for (const ev of recentEvents) {
      tbody.appendChild(makeEventRow(ev));
    }
  }

  const feedPanel = el("div", { className: "panel" }, [
    el("div", { className: "panel-header" }, [
      el("h2", { className: "panel-title", text: t("overview.feed") }),
      el("span", { className: "page-subtitle", text: t("overview.feedHint") }),
    ]),
    el("div", { className: "table-wrap" }, [
      el("table", null, [
        el("thead", null, [
          el("tr", null, [
            el("th", { text: t("overview.col.seq") }),
            el("th", { text: t("overview.col.effective") }),
            el("th", { text: t("overview.col.event") }),
            el("th", { text: t("overview.col.law") }),
            el("th", { text: t("overview.col.article") }),
            el("th", { text: t("overview.col.acting") }),
            el("th", { text: t("overview.col.entities") }),
            el("th", { text: t("overview.col.reason") }),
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