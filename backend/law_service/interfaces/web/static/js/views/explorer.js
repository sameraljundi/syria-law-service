import { api } from "../api.js";
import {
  el,
  entityChips,
  errorPanel,
  formatInstrument,
  loadingPanel,
  renderSortableTable,
  statusBadge,
  todayIso,
} from "../components.js";
import { store } from "../state.js";

const PAGE_SIZE = 100;

export async function render(container) {
  const filters = {
    q: "",
    instrument_type: "",
    status: "",
    domain: "",
    entity_id: "",
    as_of: todayIso(),
    include_drafts: false,
    offset: 0,
  };

  const header = el("div", { className: "page-header" }, [
    el("div", null, [
      el("h1", { className: "page-title", text: "Law & Decree Explorer" }),
      el("div", {
        className: "page-subtitle",
        text: "Browse, filter, and inspect point-in-time status across all visible instruments",
      }),
    ]),
  ]);

  const qInput = el("input", { type: "text", placeholder: "ID, number, Arabic/English title…" });
  const instSelect = el("select", null, [
    el("option", { value: "", text: "All instruments" }),
    el("option", { value: "constitution", text: "Constitution" }),
    el("option", { value: "parliamentary_law", text: "Parliamentary Law" }),
    el("option", { value: "legislative_decree", text: "Legislative Decree" }),
    el("option", { value: "presidential_decree", text: "Presidential Decree" }),
    el("option", { value: "cabinet_resolution", text: "Cabinet Resolution" }),
    el("option", { value: "national_regulation", text: "National Regulation" }),
  ]);
  const statusSelect = el("select", null, [
    el("option", { value: "", text: "All statuses" }),
    el("option", { value: "active", text: "active" }),
    el("option", { value: "modified", text: "modified" }),
    el("option", { value: "scheduled", text: "scheduled" }),
    el("option", { value: "suspended", text: "suspended" }),
    el("option", { value: "replaced", text: "replaced" }),
    el("option", { value: "cancelled", text: "cancelled" }),
    el("option", { value: "draft", text: "draft" }),
  ]);
  const domainInput = el("input", { type: "text", placeholder: "e.g. tax, investment" });
  const entityInput = el("input", { type: "text", placeholder: "e.g. ministry_of_finance" });
  const asOfInput = el("input", { type: "date", value: filters.as_of });
  const draftsCheckbox = el("input", { type: "checkbox" });
  const draftsWrap = el("label", { className: "checkbox-inline" }, [
    draftsCheckbox,
    el("span", { text: "Include drafts" }),
  ]);
  if (!store.whoami?.is_write_authority) {
    draftsWrap.classList.add("hidden");
  }

  const resultsHost = el("div");

  async function loadCatalog() {
    resultsHost.replaceChildren(loadingPanel("Querying catalog…"));
    try {
      const data = await api.catalog({
        q: filters.q,
        instrument_type: filters.instrument_type,
        status: filters.status,
        domain: filters.domain,
        entity_id: filters.entity_id,
        as_of: filters.as_of,
        include_drafts: filters.include_drafts ? "true" : "false",
        limit: PAGE_SIZE,
        offset: filters.offset,
      });

      const table = renderSortableTable({
        initialSortKey: "authority_rank",
        initialDesc: true,
        rows: data.items || [],
        columns: [
          {
            key: "law_id",
            label: "Law ID",
            sortable: true,
            render: (r) =>
              el("a", {
                href: `#/law/${encodeURIComponent(r.law_id)}?as_of=${encodeURIComponent(data.as_of_date)}`,
                className: "mono",
                text: r.law_id,
              }),
          },
          { key: "law_number", label: "Number", sortable: true },
          {
            key: "title_en",
            label: "Title (AR / EN)",
            sortable: true,
            dirAuto: true,
            sortValue: (r) => r.title_en || r.title_ar,
            render: (r) =>
              el("div", null, [
                el("div", { dir: "auto", text: r.title_ar }),
                r.title_en ? el("div", { className: "page-subtitle", dir: "auto", text: r.title_en }) : null,
              ]),
          },
          {
            key: "instrument_type",
            label: "Instrument",
            sortable: true,
            render: (r) => formatInstrument(r.instrument_type),
          },
          { key: "authority_rank", label: "Rank", sortable: true },
          {
            key: "status_as_of",
            label: "Status",
            sortable: true,
            render: (r) => statusBadge(r.status_as_of),
          },
          {
            key: "effective_from",
            label: "Effective Range",
            sortable: true,
            render: (r) =>
              el("span", {
                className: "mono",
                text: `${r.effective_from} → ${r.effective_to || "present"}`,
              }),
          },
          {
            key: "implementing_entities",
            label: "Entities",
            render: (r) => entityChips(r.implementing_entities),
          },
          {
            key: "active_article_count",
            label: "Articles",
            sortable: true,
            render: (r) =>
              el("span", {
                className: "mono",
                text: `${r.active_article_count} / ${r.article_count}`,
              }),
          },
        ],
      });

      const startIdx = data.total === 0 ? 0 : data.offset + 1;
      const endIdx = Math.min(data.offset + (data.items || []).length, data.total);
      const pager = el("div", { className: "panel-header", style: "margin-top:12px;margin-bottom:0" }, [
        el("span", {
          className: "page-subtitle",
          text: `Showing ${startIdx}–${endIdx} of ${data.total} laws (as of ${data.as_of_date})`,
        }),
        el("div", { className: "time-travel-bar" }, [
          el("button", {
            type: "button",
            className: "btn btn-sm",
            disabled: data.offset <= 0,
            text: "Prev",
            onClick: () => {
              filters.offset = Math.max(0, filters.offset - PAGE_SIZE);
              loadCatalog();
            },
          }),
          el("button", {
            type: "button",
            className: "btn btn-sm",
            disabled: data.offset + PAGE_SIZE >= data.total,
            text: "Next",
            onClick: () => {
              filters.offset += PAGE_SIZE;
              loadCatalog();
            },
          }),
        ]),
      ]);

      resultsHost.replaceChildren(el("div", { className: "panel" }, [table, pager]));
    } catch (err) {
      resultsHost.replaceChildren(errorPanel(err));
    }
  }

  const filterForm = el(
    "form",
    {
      className: "panel filter-bar",
      onSubmit: (e) => {
        e.preventDefault();
        filters.q = qInput.value.trim();
        filters.instrument_type = instSelect.value;
        filters.status = statusSelect.value;
        filters.domain = domainInput.value.trim();
        filters.entity_id = entityInput.value.trim();
        filters.as_of = asOfInput.value || todayIso();
        filters.include_drafts = draftsCheckbox.checked;
        filters.offset = 0;
        loadCatalog();
      },
    },
    [
      el("div", { className: "field grow" }, [el("label", { text: "Query" }), qInput]),
      el("div", { className: "field" }, [el("label", { text: "Instrument" }), instSelect]),
      el("div", { className: "field" }, [el("label", { text: "Status (as of)" }), statusSelect]),
      el("div", { className: "field" }, [el("label", { text: "Domain" }), domainInput]),
      el("div", { className: "field" }, [el("label", { text: "Entity" }), entityInput]),
      el("div", { className: "field" }, [el("label", { text: "As Of Date" }), asOfInput]),
      draftsWrap,
      el("button", { type: "submit", className: "btn btn-primary", text: "Filter" }),
    ]
  );

  container.replaceChildren(header, filterForm, resultsHost);
  await loadCatalog();
}
