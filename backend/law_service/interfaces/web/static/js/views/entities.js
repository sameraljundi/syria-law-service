import { api } from "../api.js";
import {
  el,
  errorPanel,
  eventBadge,
  formatInstrument,
  impactBadge,
  loadingPanel,
  renderSortableTable,
  statusBadge,
  todayIso,
  toast,
} from "../components.js";
import { navigate } from "../router.js";
import {
  deleteWatchlistDecree,
  getWatchlist,
  on,
  store,
  upsertWatchlistDecree,
} from "../state.js";

function renderDecreeSyncBadge(res) {
  if (!res) {
    return el("span", { className: "badge badge-neutral", text: "NOT CHECKED" });
  }
  return res.needs_review_count > 0
    ? el("span", { className: "badge badge-needs_legal_review", text: "NEEDS_LEGAL_REVIEW" })
    : el("span", { className: "badge badge-aligned", text: "ALIGNED" });
}

export async function render(container, params) {
  container.replaceChildren(loadingPanel("Loading entity overview…"));

  let summary = store.summary;
  if (!summary) {
    try {
      summary = await api.summary({ recent_limit: 10 });
      store.summary = summary;
    } catch (err) {
      container.replaceChildren(errorPanel(err));
      return;
    }
  }

  const knownEntities = (summary.entities || []).map((e) => e.entity_id);
  const selectedEntity =
    (params.entity || "").trim().toLowerCase() ||
    store.whoami?.entity_id ||
    knownEntities[0] ||
    "ministry_of_economy";

  let overview;
  try {
    overview = await api.entityOverview(selectedEntity, { recent_limit: 50 });
  } catch (err) {
    container.replaceChildren(errorPanel(err));
    return;
  }

  const header = el("div", { className: "page-header" }, [
    el("div", null, [
      el("h1", { className: "page-title", text: "Entities & Impact Watchlist" }),
      el("div", {
        className: "page-subtitle",
        text: "Monitor national laws & decrees affecting each entity and verify Module B Admin Decree legal_basis anchors",
      }),
    ]),
  ]);

  const entitySelect = el("select", null, [
    ...knownEntities.map((id) =>
      el("option", { value: id, selected: id === selectedEntity, text: id })
    ),
    !knownEntities.includes(selectedEntity)
      ? el("option", { value: selectedEntity, selected: true, text: selectedEntity })
      : null,
  ]);
  const customEntityInput = el("input", {
    type: "text",
    value: selectedEntity,
    placeholder: "Enter entity_id…",
  });
  entitySelect.addEventListener("change", () => {
    navigate(`#/entities?entity=${encodeURIComponent(entitySelect.value)}`);
  });

  const selectorPanel = el(
    "form",
    {
      className: "panel filter-bar",
      onSubmit: (e) => {
        e.preventDefault();
        const target = customEntityInput.value.trim().toLowerCase();
        if (target) {
          navigate(`#/entities?entity=${encodeURIComponent(target)}`);
        }
      },
    },
    [
      el("div", { className: "field" }, [el("label", { text: "Known Entities" }), entitySelect]),
      el("div", { className: "field grow" }, [el("label", { text: "Or Enter Entity ID" }), customEntityInput]),
      el("button", { type: "submit", className: "btn btn-primary", text: "Load Entity" }),
    ]
  );

  // Event-type counts
  const eventCountChips = el("div", { className: "chip-list" });
  const countEntries = Object.entries(overview.event_counts || {});
  if (!countEntries.length) {
    eventCountChips.appendChild(el("span", { className: "page-subtitle", text: "No events recorded for this entity." }));
  } else {
    for (const [evType, cnt] of countEntries) {
      eventCountChips.appendChild(
        el("span", { className: "chip", text: `${evType}: ${cnt}` })
      );
    }
  }

  // Entity laws table
  const lawsTable = renderSortableTable({
    initialSortKey: "authority_rank",
    initialDesc: true,
    rows: overview.laws || [],
    columns: [
      {
        key: "law_id",
        label: "Law ID",
        sortable: true,
        render: (r) =>
          el("a", {
            href: `#/law/${encodeURIComponent(r.law_id)}`,
            className: "mono",
            text: r.law_id,
          }),
      },
      { key: "law_number", label: "Number", sortable: true },
      { key: "title_ar", label: "Title", dirAuto: true, render: (r) => r.title_en || r.title_ar },
      { key: "instrument_type", label: "Instrument", render: (r) => formatInstrument(r.instrument_type) },
      { key: "status_as_of", label: "Status", render: (r) => statusBadge(r.status_as_of) },
      { key: "active_article_count", label: "Articles", render: (r) => `${r.active_article_count} / ${r.article_count}` },
    ],
  });

  // Entity recent events table
  const eventsTable = renderSortableTable({
    initialSortKey: "seq",
    initialDesc: true,
    rows: overview.recent_events || [],
    columns: [
      { key: "seq", label: "Seq", sortable: true },
      { key: "effective_date", label: "Effective", sortable: true },
      { key: "event_type", label: "Event", render: (ev) => eventBadge(ev.event_type) },
      {
        key: "law_id",
        label: "Law",
        render: (ev) =>
          el("a", { href: `#/law/${encodeURIComponent(ev.law_id)}`, className: "mono", text: ev.law_id }),
      },
      {
        key: "article_number",
        label: "Article",
        render: (ev) => (ev.article_number ? `Art.${ev.article_number} v${ev.article_version || "?"}` : "—"),
      },
      { key: "reason", label: "Reason", dirAuto: true },
    ],
  });

  // Watchlist panel (Module B Admin Decree simulator)
  const watchlistPanel = el("div", { className: "panel" });

  function addAnchorRow(anchorsBox, initial = { law_id: "", article_number: "", pinned_version: 1 }) {
    const lawIn = el("input", { type: "text", placeholder: "LAW-18-2021", value: initial.law_id || "" });
    const artIn = el("input", { type: "text", placeholder: "14 (optional)", value: initial.article_number || "" });
    const verIn = el("input", {
      type: "number",
      min: "1",
      placeholder: "1",
      value: initial.pinned_version ? String(initial.pinned_version) : "1",
    });
    const row = el("div", { className: "filter-bar anchor-row", style: "margin-bottom:6px" }, [
      el("div", { className: "field" }, [el("label", { text: "Superior Law ID" }), lawIn]),
      el("div", { className: "field" }, [el("label", { text: "Article #" }), artIn]),
      el("div", { className: "field", style: "min-width:90px" }, [el("label", { text: "Pinned Ver" }), verIn]),
      el("button", {
        type: "button",
        className: "btn btn-ghost btn-sm",
        text: "Remove",
        onClick: () => row.remove(),
      }),
    ]);
    anchorsBox.appendChild(row);
  }

  async function runImpactCheckForEntity() {
    const decrees = getWatchlist().filter((d) => d.entity_id === selectedEntity);
    for (const d of decrees) {
      if (!d.anchors?.length) continue;
      try {
        const res = await api.checkImpacts({ citations: d.anchors, as_of: todayIso() });
        store.watchlistResults.set(d.decree_id, res);
      } catch (err) {
        toast(`Impact check failed for ${d.decree_id}: ${err.detail}`, "error");
      }
    }
    drawWatchlist();
  }

  function drawWatchlist() {
    watchlistPanel.replaceChildren();
    const decrees = getWatchlist().filter((d) => d.entity_id === selectedEntity);

    const decIdIn = el("input", { type: "text", placeholder: "e.g. MOE-DEC-1" });
    const decTitleIn = el("input", { type: "text", placeholder: "Ministerial order title" });
    const anchorsBox = el("div");
    addAnchorRow(anchorsBox, { law_id: "LAW-18-2021", article_number: "14", pinned_version: 1 });

    const addForm = el(
      "form",
      {
        style: "border:1px solid var(--border);border-radius:8px;padding:12px;margin-bottom:14px;background:var(--surface-alt)",
        onSubmit: async (e) => {
          e.preventDefault();
          const decreeId = decIdIn.value.trim();
          if (!decreeId) return;
          const anchors = [];
          for (const row of anchorsBox.querySelectorAll(".anchor-row")) {
            const inputs = row.querySelectorAll("input");
            const lid = inputs[0].value.trim().toUpperCase();
            if (!lid) continue;
            const art = inputs[1].value.trim() || null;
            const ver = inputs[2].value ? Number.parseInt(inputs[2].value, 10) : null;
            anchors.push({
              law_id: lid,
              article_number: art,
              pinned_version: ver,
              relation: "IMPLEMENTS",
            });
          }
          if (!anchors.length) {
            toast("Add at least one legal_basis anchor law_id", "warn");
            return;
          }
          upsertWatchlistDecree({
            decree_id: decreeId,
            entity_id: selectedEntity,
            title: decTitleIn.value.trim() || decreeId,
            anchors,
          });
          await runImpactCheckForEntity();
          toast(`Saved watched decree ${decreeId}`, "ok");
        },
      },
      [
        el("div", { className: "filter-bar", style: "margin-bottom:8px" }, [
          el("div", { className: "field" }, [el("label", { text: "Admin Decree ID" }), decIdIn]),
          el("div", { className: "field grow" }, [el("label", { text: "Title" }), decTitleIn]),
        ]),
        anchorsBox,
        el("div", { className: "time-travel-bar", style: "margin-top:8px" }, [
          el("button", {
            type: "button",
            className: "btn btn-sm",
            text: "+ Add Anchor",
            onClick: () => addAnchorRow(anchorsBox),
          }),
          el("button", { type: "submit", className: "btn btn-primary btn-sm", text: "Save Admin Decree" }),
        ]),
      ]
    );

    watchlistPanel.append(
      el("div", { className: "panel-header" }, [
        el("div", null, [
          el("h2", { className: "panel-title", text: `Module B Admin Decree Watchlist (${selectedEntity})` }),
          el("div", {
            className: "page-subtitle",
            text: "Stored in browser localStorage · re-checked automatically via POST /v1/laws/check-impacts on live changes",
          }),
        ]),
        el("button", {
          type: "button",
          className: "btn btn-primary btn-sm",
          text: "Check impacts now",
          onClick: runImpactCheckForEntity,
        }),
      ]),
      addForm
    );

    if (!decrees.length) {
      watchlistPanel.appendChild(
        el("div", { className: "page-subtitle", text: `No watched admin decrees registered for ${selectedEntity}.` })
      );
      return;
    }

    for (const dec of decrees) {
      const checkRes = store.watchlistResults.get(dec.decree_id);
      const card = el("div", { className: "article-card" }, [
        el("div", { className: "panel-header", style: "margin-bottom:8px" }, [
          el("div", { className: "chip-list" }, [
            el("strong", { className: "mono", text: dec.decree_id }),
            el("span", { dir: "auto", text: dec.title }),
            renderDecreeSyncBadge(checkRes),
          ]),
          el("div", { className: "time-travel-bar" }, [
            el("button", {
              type: "button",
              className: "btn btn-xs",
              text: "Edit",
              onClick: () => {
                decIdIn.value = dec.decree_id;
                decTitleIn.value = dec.title;
                anchorsBox.replaceChildren();
                for (const a of dec.anchors || []) {
                  addAnchorRow(anchorsBox, a);
                }
              },
            }),
            el("button", {
              type: "button",
              className: "btn btn-danger btn-xs",
              text: "Delete",
              onClick: () => {
                deleteWatchlistDecree(dec.decree_id);
                drawWatchlist();
              },
            }),
          ]),
        ]),
      ]);

      if (checkRes && checkRes.results?.length) {
        card.appendChild(
          renderSortableTable({
            rows: checkRes.results,
            columns: [
              {
                key: "citation",
                label: "Anchor",
                render: (r) =>
                  el("a", {
                    href: `#/law/${encodeURIComponent(r.citation.law_id)}`,
                    className: "mono",
                    text: `${r.citation.law_id}${r.citation.article_number ? ` Art.${r.citation.article_number}` : ""}${r.citation.pinned_version ? ` (pin v${r.citation.pinned_version})` : ""}`,
                  }),
              },
              { key: "status", label: "Impact", render: (r) => impactBadge(r.status) },
              { key: "needs_legal_review", label: "Review?", render: (r) => (r.needs_legal_review ? "YES" : "no") },
              {
                key: "current_article_version",
                label: "Current Ver",
                render: (r) => (r.current_article_version ? `v${r.current_article_version}` : "—"),
              },
              {
                key: "affecting_law_id",
                label: "Affecting Law",
                render: (r) =>
                  r.affecting_law_id
                    ? el("a", {
                        href: `#/law/${encodeURIComponent(r.affecting_law_id)}`,
                        className: "mono",
                        text: r.affecting_law_id,
                      })
                    : "—",
              },
              { key: "effective_change_date", label: "Change Date", render: (r) => r.effective_change_date || "—" },
              { key: "detail", label: "Detail", dirAuto: true },
            ],
          })
        );
      } else {
        card.appendChild(
          el("div", {
            className: "mono",
            text: `Anchors: ${(dec.anchors || []).map((a) => `${a.law_id}${a.article_number ? ` Art.${a.article_number}` : ""} v${a.pinned_version || "?"}`).join(", ")}`,
          })
        );
      }
      watchlistPanel.appendChild(card);
    }
  }

  drawWatchlist();

  const lawsPanel = el("div", { className: "panel" }, [
    el("div", { className: "panel-header" }, [
      el("h2", { className: "panel-title", text: `National Laws & Decrees for ${selectedEntity} (${overview.laws.length})` }),
      eventCountChips,
    ]),
    lawsTable,
  ]);

  const eventsPanel = el("div", { className: "panel" }, [
    el("h2", { className: "panel-title", style: "margin-bottom:10px", text: `Recent Entity Lifecycle Events (${overview.recent_events.length})` }),
    eventsTable,
  ]);

  container.replaceChildren(header, selectorPanel, watchlistPanel, lawsPanel, eventsPanel);

  // Auto-refresh on watchlist impact updates or entity-relevant changes
  const unsubWatch = on("watchlist:updated", () => {
    if (!watchlistPanel.isConnected) {
      unsubWatch();
      return;
    }
    drawWatchlist();
  });
  const unsubChanges = on("changes:new", (newEvents) => {
    if (!watchlistPanel.isConnected) {
      unsubChanges();
      return;
    }
    const relevant = newEvents.some((ev) =>
      (ev.implementing_entities || []).includes(selectedEntity)
    );
    if (relevant) {
      render(container, { entity: selectedEntity });
    }
  });

  return () => {
    unsubWatch();
    unsubChanges();
  };
}
