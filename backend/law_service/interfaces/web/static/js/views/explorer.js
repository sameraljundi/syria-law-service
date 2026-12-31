import { api } from "../api.js";
import {
  el,
  entityChips,
  errorPanel,
  formatInstrument,
  loadingPanel,
  repealBadge,
  renderSortableTable,
  statusBadge,
  textStatusBadge,
  todayIso,
} from "../components.js";
import { t, statusLabel } from "../i18n.js";
import { store } from "../state.js";

const PAGE_SIZE = 100;

const INSTRUMENT_VALUES = [
  "constitution",
  "parliamentary_law",
  "legislative_decree",
  "presidential_decree",
  "cabinet_resolution",
  "national_regulation",
];

const STATUS_VALUES = [
  "active",
  "modified",
  "scheduled",
  "suspended",
  "replaced",
  "cancelled",
  "draft",
];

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
      el("h1", { className: "page-title", text: t("explorer.title") }),
      el("div", {
        className: "page-subtitle",
        text: t("explorer.subtitle"),
      }),
    ]),
  ]);

  const qInput = el("input", { type: "text", placeholder: t("explorer.queryPh") });
  const instSelect = el("select", null, [
    el("option", { value: "", text: t("explorer.allInstruments") }),
    ...INSTRUMENT_VALUES.map((value) =>
      el("option", { value, text: formatInstrument(value) })
    ),
  ]);
  const statusSelect = el("select", null, [
    el("option", { value: "", text: t("explorer.allStatuses") }),
    ...STATUS_VALUES.map((value) => el("option", { value, text: statusLabel(value) })),
  ]);
  const domainInput = el("input", { type: "text", placeholder: t("explorer.domainPh") });
  const entityInput = el("input", { type: "text", placeholder: t("explorer.entityPh") });
  const asOfInput = el("input", { type: "date", value: filters.as_of });
  const draftsCheckbox = el("input", { type: "checkbox" });
  const draftsWrap = el("label", { className: "checkbox-inline" }, [
    draftsCheckbox,
    el("span", { text: t("explorer.includeDrafts") }),
  ]);
  if (!store.whoami?.is_write_authority) {
    draftsWrap.classList.add("hidden");
  }

  const resultsHost = el("div");

  async function loadCatalog() {
    resultsHost.replaceChildren(loadingPanel(t("explorer.querying")));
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
            label: t("explorer.col.lawId"),
            sortable: true,
            render: (r) =>
              el("a", {
                href: `#/law/${encodeURIComponent(r.law_id)}?as_of=${encodeURIComponent(data.as_of_date)}`,
                className: "mono",
                text: r.law_id,
              }),
          },
          { key: "law_number", label: t("explorer.col.number"), sortable: true },
          {
            key: "title_en",
            label: t("explorer.col.title"),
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
            label: t("explorer.col.instrument"),
            sortable: true,
            render: (r) => formatInstrument(r.instrument_type),
          },
          { key: "authority_rank", label: t("explorer.col.rank"), sortable: true },
          {
            key: "status_as_of",
            label: t("explorer.col.status"),
            sortable: true,
            render: (r) =>
              el("div", { className: "chip-list" }, [
                statusBadge(r.status_as_of),
                repealBadge(r.repeal_notice),
                textStatusBadge(r.text_status),
              ]),
          },
          {
            key: "effective_from",
            label: t("explorer.col.range"),
            sortable: true,
            render: (r) =>
              el("span", {
                className: "mono",
                text: `${r.effective_from} → ${r.effective_to || t("common.present")}`,
              }),
          },
          {
            key: "implementing_entities",
            label: t("explorer.col.entities"),
            render: (r) => entityChips(r.implementing_entities),
          },
          {
            key: "active_article_count",
            label: t("explorer.col.articles"),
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
          text: t("explorer.showing", {
            start: startIdx,
            end: endIdx,
            total: data.total,
            date: data.as_of_date,
          }),
        }),
        el("div", { className: "time-travel-bar" }, [
          el("button", {
            type: "button",
            className: "btn btn-sm",
            disabled: data.offset <= 0,
            text: t("common.prev"),
            onClick: () => {
              filters.offset = Math.max(0, filters.offset - PAGE_SIZE);
              loadCatalog();
            },
          }),
          el("button", {
            type: "button",
            className: "btn btn-sm",
            disabled: data.offset + PAGE_SIZE >= data.total,
            text: t("common.next"),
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
      el("div", { className: "field grow" }, [el("label", { text: t("explorer.query") }), qInput]),
      el("div", { className: "field" }, [el("label", { text: t("explorer.instrument") }), instSelect]),
      el("div", { className: "field" }, [el("label", { text: t("explorer.statusAsOf") }), statusSelect]),
      el("div", { className: "field" }, [el("label", { text: t("explorer.domain") }), domainInput]),
      el("div", { className: "field" }, [el("label", { text: t("explorer.entity") }), entityInput]),
      el("div", { className: "field" }, [el("label", { text: t("explorer.asOfDate") }), asOfInput]),
      draftsWrap,
      el("button", { type: "submit", className: "btn btn-primary", text: t("common.filter") }),
    ]
  );

  container.replaceChildren(header, filterForm, resultsHost);
  await loadCatalog();
}