import { api } from "../api.js";
import {
  el,
  entityChips,
  errorPanel,
  formatInstrument,
  loadingPanel,
  repealBadge,
  statusBadge,
  textStatusBadge,
  todayIso,
} from "../components.js";
import { t, statusLabel } from "../i18n.js";

const INSTRUMENTS = [
  "constitution",
  "parliamentary_law",
  "legislative_decree",
  "presidential_decree",
  "cabinet_resolution",
  "national_regulation",
];

function hitKey(hit) {
  return `${hit.law_id}::${hit.article_number || "overview"}`;
}

function renderHitList(title, resp, otherMap = null) {
  const col = el("div", { className: "panel" }, [
    el("div", { className: "panel-header" }, [
      el("h2", { className: "panel-title", text: `${title} (${resp.count})` }),
      el("span", { className: "mono", text: t("common.asOfShort", { date: resp.as_of_date }) }),
    ]),
  ]);

  if (!resp.hits.length) {
    col.appendChild(el("div", { className: "page-subtitle", text: t("search.noHits") }));
    return col;
  }

  for (const hit of resp.hits) {
    const key = hitKey(hit);
    let diffNote = null;
    let isChanged = false;
    if (otherMap) {
      const other = otherMap.get(key);
      if (!other) {
        isChanged = true;
        diffNote = t("search.notPresent");
      } else if (other.article_version !== hit.article_version || other.status_as_of !== hit.status_as_of) {
        isChanged = true;
        diffNote = t("search.differs", {
          v: other.article_version || "?",
          status: statusLabel(other.status_as_of),
        });
      }
    }

    const card = el("div", { className: isChanged ? "hit-card is-changed" : "hit-card" }, [
      el("div", { className: "panel-header", style: "margin-bottom:6px" }, [
        el("div", { className: "chip-list" }, [
          el("a", {
            href: `#/law/${encodeURIComponent(hit.law_id)}?as_of=${encodeURIComponent(resp.as_of_date)}`,
            className: "mono",
            text: `${hit.law_id}${
              hit.article_number ? ` ${t("common.articleAbbr", { n: hit.article_number })}` : ""
            }`,
          }),
          hit.article_version ? el("span", { className: "badge badge-neutral", text: `v${hit.article_version}` }) : null,
          statusBadge(hit.status_as_of),
          repealBadge(hit.repeal_notice),
          textStatusBadge(hit.text_status),
          el("span", {
            className: "badge badge-neutral",
            text: `${formatInstrument(hit.instrument_type)} (${hit.authority_rank})`,
          }),
        ]),
        el("span", {
          className: "mono",
          text: t("common.score", { n: Number(hit.score).toFixed(4) }),
        }),
      ]),
      el("div", { dir: "auto", style: "font-weight:600", text: `${hit.law_number} — ${hit.title_ar}` }),
      hit.title_en ? el("div", { className: "page-subtitle", dir: "auto", text: hit.title_en }) : null,
      el("div", { className: "article-text", dir: "auto", text: hit.snippet_ar }),
      hit.snippet_en ? el("div", { className: "article-text", dir: "auto", text: hit.snippet_en }) : null,
      el("div", { className: "chip-list" }, [
        ...(hit.match_sources || []).map((s) => el("span", { className: "chip", text: `leg:${s}` })),
        entityChips(hit.implementing_entities),
      ]),
      diffNote ? el("div", { className: "notice notice-warn", style: "margin-top:8px;margin-bottom:0", text: diffNote }) : null,
    ]);
    col.appendChild(card);
  }
  return col;
}

export async function render(container) {
  const header = el("div", { className: "page-header" }, [
    el("div", null, [
      el("h1", { className: "page-title", text: t("search.title") }),
      el("div", {
        className: "page-subtitle",
        text: t("search.subtitle"),
      }),
    ]),
  ]);

  const queryInput = el("input", {
    type: "text",
    placeholder: t("search.queryPh"),
  });
  const asOfAInput = el("input", { type: "date", value: todayIso() });
  const compareCheckbox = el("input", { type: "checkbox" });
  const asOfBInput = el("input", { type: "date", value: "2022-06-01" });
  const asOfBWrap = el("div", { className: "field hidden" }, [
    el("label", { text: t("search.compareAsOfB") }),
    asOfBInput,
  ]);
  compareCheckbox.addEventListener("change", () => {
    asOfBWrap.classList.toggle("hidden", !compareCheckbox.checked);
  });

  const domainsInput = el("input", { type: "text", placeholder: t("search.domainsPh") });
  const entityInput = el("input", { type: "text", placeholder: t("search.entityPh") });
  const limitInput = el("input", { type: "number", min: "1", max: "50", value: "10" });
  const inactiveCheckbox = el("input", { type: "checkbox" });

  const instBoxes = new Map();
  const instWrap = el(
    "div",
    { className: "chip-list" },
    INSTRUMENTS.map((inst) => {
      const cb = el("input", { type: "checkbox", value: inst });
      instBoxes.set(inst, cb);
      return el("label", { className: "checkbox-inline" }, [
        cb,
        el("span", { text: formatInstrument(inst) }),
      ]);
    })
  );

  const resultsHost = el("div");

  const form = el(
    "form",
    {
      className: "panel",
      onSubmit: async (e) => {
        e.preventDefault();
        const q = queryInput.value.trim();
        if (!q) return;
        const selectedInst = [...instBoxes.entries()]
          .filter(([, cb]) => cb.checked)
          .map(([name]) => name);
        const domains = domainsInput.value
          .split(",")
          .map((d) => d.trim())
          .filter(Boolean);

        const basePayload = {
          query: q,
          as_of: asOfAInput.value || todayIso(),
          domains,
          entity_id: entityInput.value.trim() || null,
          instrument_types: selectedInst,
          include_inactive: inactiveCheckbox.checked,
          limit: Number.parseInt(limitInput.value || "10", 10),
        };

        resultsHost.replaceChildren(loadingPanel(t("search.running")));
        try {
          if (compareCheckbox.checked) {
            const payloadB = { ...basePayload, as_of: asOfBInput.value || "2022-06-01" };
            const [resA, resB] = await Promise.all([api.search(basePayload), api.search(payloadB)]);
            const mapA = new Map(resA.hits.map((h) => [hitKey(h), h]));
            const mapB = new Map(resB.hits.map((h) => [hitKey(h), h]));
            resultsHost.replaceChildren(
              el("div", { className: "compare-grid" }, [
                renderHitList(t("search.dateA", { date: resA.as_of_date }), resA, mapB),
                renderHitList(t("search.dateB", { date: resB.as_of_date }), resB, mapA),
              ])
            );
          } else {
            const res = await api.search(basePayload);
            resultsHost.replaceChildren(renderHitList(t("search.results"), res));
          }
        } catch (err) {
          resultsHost.replaceChildren(errorPanel(err));
        }
      },
    },
    [
      el("div", { className: "filter-bar" }, [
        el("div", { className: "field grow" }, [el("label", { text: t("search.queryLabel") }), queryInput]),
        el("div", { className: "field" }, [el("label", { text: t("search.asOfDate") }), asOfAInput]),
        asOfBWrap,
        el("div", { className: "field" }, [el("label", { text: t("search.domains") }), domainsInput]),
        el("div", { className: "field" }, [el("label", { text: t("search.entityId") }), entityInput]),
        el("div", { className: "field", style: "min-width:85px" }, [el("label", { text: t("search.limit") }), limitInput]),
      ]),
      el("div", { style: "margin-top:10px" }, [
        el("div", { className: "kpi-label", text: t("search.instrumentFilter") }),
        instWrap,
      ]),
      el("div", { className: "filter-bar", style: "margin-top:10px;justify-content:space-between" }, [
        el("div", { className: "time-travel-bar" }, [
          el("label", { className: "checkbox-inline" }, [
            compareCheckbox,
            el("span", { text: t("search.compareDates") }),
          ]),
          el("label", { className: "checkbox-inline" }, [
            inactiveCheckbox,
            el("span", { text: t("search.includeInactive") }),
          ]),
        ]),
        el("button", { type: "submit", className: "btn btn-primary", text: t("search.run") }),
      ]),
    ]
  );

  container.replaceChildren(header, form, resultsHost);
}