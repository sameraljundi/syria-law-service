import { api } from "../api.js";
import { el, errorPanel, formatInstrument, todayIso, toast } from "../components.js";
import { t, statusLabel } from "../i18n.js";
import { pollNow } from "../monitor.js";
import { store } from "../state.js";

const INSTRUMENTS = [
  "constitution",
  "parliamentary_law",
  "legislative_decree",
  "presidential_decree",
  "cabinet_resolution",
  "national_regulation",
];

function makeInstrumentSelect(defaultVal = "parliamentary_law") {
  return el(
    "select",
    null,
    INSTRUMENTS.map((i) =>
      el("option", { value: i, selected: i === defaultVal, text: formatInstrument(i) })
    )
  );
}

function splitCsv(raw) {
  return String(raw || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

export async function render(container) {
  const isAuthority = Boolean(store.whoami?.is_write_authority);
  let activeTab = "enact";

  const header = el("div", { className: "page-header" }, [
    el("div", null, [
      el("h1", { className: "page-title", text: t("admin.title") }),
      el("div", {
        className: "page-subtitle",
        text: t("admin.subtitle"),
      }),
    ]),
  ]);

  const authNotice = isAuthority
    ? el("div", {
        className: "notice notice-ok",
        text: t("admin.authorized", { id: store.whoami.consumer_id }),
      })
    : el("div", {
        className: "notice notice-warn",
        text: t("admin.readOnly", {
          id: store.whoami?.consumer_id || "anonymous",
          tier: store.whoami?.tier || "private",
        }),
      });

  const outputHost = el("div");
  const formHost = el("div", { className: "panel" });
  const tabsBar = el("div", { className: "tabs" });

  async function executeWrite(label, fn) {
    outputHost.replaceChildren(
      el("div", { className: "panel", text: t("admin.submitting", { label }) })
    );
    try {
      const receipt = await fn();
      outputHost.replaceChildren(
        el("div", { className: "panel" }, [
          el("div", {
            className: "notice notice-ok",
            text: t("admin.committed", { label, seq: receipt.ledger_tip_seq }),
          }),
          el("pre", { className: "json-box", text: JSON.stringify(receipt, null, 2) }),
        ])
      );
      toast(t("admin.committedToast", { label, id: receipt.law_id }), "ok");
      await pollNow();
    } catch (err) {
      outputHost.replaceChildren(errorPanel(err));
    }
  }

  function renderEnactForm() {
    const lawId = el("input", { type: "text", placeholder: "LAW-30-2026", required: true });
    const lawNum = el("input", { type: "text", placeholder: "Law 30/2026", required: true });
    const titleAr = el("input", { type: "text", dir: "auto", placeholder: "عنوان القانون", required: true });
    const titleEn = el("input", { type: "text", placeholder: "English Title" });
    const year = el("input", { type: "number", min: "1900", max: "2100", value: "2026", required: true });
    const inst = makeInstrumentSelect("parliamentary_law");
    const issuer = el("input", { type: "text", value: t("admin.issuerDefault"), required: true });
    const effFrom = el("input", { type: "date", value: todayIso(), required: true });
    const initStatus = el("select", null, [
      el("option", { value: "active", text: statusLabel("active") }),
      el("option", { value: "scheduled", text: statusLabel("scheduled") }),
      el("option", { value: "draft", text: statusLabel("draft") }),
    ]);
    const domains = el("input", { type: "text", value: "general" });
    const entities = el("input", { type: "text", placeholder: "ministry_of_economy, ministry_of_finance" });
    const clearance = el("select", null, [
      el("option", { value: "10", text: t("admin.clearance10") }),
      el("option", { value: "20", text: t("admin.clearance20") }),
      el("option", { value: "30", text: t("admin.clearance30") }),
    ]);
    const supersedes = el("input", { type: "text", placeholder: "Optional law_id superseded" });
    const aliases = el("input", { type: "text", placeholder: "Comma-separated aliases" });
    const summaryAr = el("textarea", { dir: "auto", placeholder: "ملخص بالعربية" });
    const summaryEn = el("textarea", { placeholder: "English summary" });
    const reason = el("input", { type: "text", value: t("admin.reasonDefault") });

    const articlesHost = el("div");
    function addArticleRow() {
      const numIn = el("input", { type: "text", placeholder: "1" });
      const tArIn = el("textarea", { dir: "auto", placeholder: "نص المادة بالعربية" });
      const tEnIn = el("textarea", { placeholder: "Article English text (optional)" });
      const box = el("div", { className: "article-card article-row-item" }, [
        el("div", { className: "filter-bar", style: "margin-bottom:8px" }, [
          el("div", { className: "field", style: "min-width:100px" }, [
            el("label", { text: t("admin.articleNum") }),
            numIn,
          ]),
          el("button", {
            type: "button",
            className: "btn btn-ghost btn-sm",
            text: t("common.remove"),
            onClick: () => box.remove(),
          }),
        ]),
        el("div", { className: "form-grid" }, [
          el("div", { className: "field" }, [el("label", { text: t("admin.textAr") }), tArIn]),
          el("div", { className: "field" }, [el("label", { text: t("admin.textEn") }), tEnIn]),
        ]),
      ]);
      articlesHost.appendChild(box);
    }
    addArticleRow();

    return el(
      "form",
      {
        onSubmit: async (e) => {
          e.preventDefault();
          const articles = [];
          for (const row of articlesHost.querySelectorAll(".article-row-item")) {
            const numVal = row.querySelector("input").value.trim();
            const texts = row.querySelectorAll("textarea");
            const arVal = texts[0].value.trim();
            const enVal = texts[1].value.trim() || null;
            if (numVal && arVal) {
              articles.push({ article_number: numVal, text_ar: arVal, text_en: enVal });
            }
          }
          const defaultReason = t("admin.reasonDefault");
          await executeWrite(t("admin.enactLabel"), () =>
            api.admin.enact({
              law_id: lawId.value.trim(),
              law_number: lawNum.value.trim(),
              title_ar: titleAr.value.trim(),
              title_en: titleEn.value.trim() || null,
              year: Number.parseInt(year.value, 10),
              instrument_type: inst.value,
              issuing_authority: issuer.value.trim(),
              effective_from: effFrom.value,
              initial_status: initStatus.value,
              domains: splitCsv(domains.value),
              implementing_entities: splitCsv(entities.value),
              clearance_level: Number.parseInt(clearance.value, 10),
              supersedes_law_id: supersedes.value.trim() || null,
              aliases: splitCsv(aliases.value),
              summary_ar: summaryAr.value.trim() || null,
              summary_en: summaryEn.value.trim() || null,
              reason: reason.value.trim() || defaultReason,
              articles,
            })
          );
        },
      },
      [
        el("div", { className: "form-grid" }, [
          el("div", { className: "field" }, [el("label", { text: t("admin.lawId") }), lawId]),
          el("div", { className: "field" }, [el("label", { text: t("admin.lawNumber") }), lawNum]),
          el("div", { className: "field" }, [el("label", { text: t("admin.titleAr") }), titleAr]),
          el("div", { className: "field" }, [el("label", { text: t("admin.titleEn") }), titleEn]),
          el("div", { className: "field" }, [el("label", { text: t("admin.year") }), year]),
          el("div", { className: "field" }, [el("label", { text: t("admin.instrument") }), inst]),
          el("div", { className: "field" }, [el("label", { text: t("admin.issuer") }), issuer]),
          el("div", { className: "field" }, [el("label", { text: t("admin.effFrom") }), effFrom]),
          el("div", { className: "field" }, [el("label", { text: t("admin.initStatus") }), initStatus]),
          el("div", { className: "field" }, [el("label", { text: t("admin.domains") }), domains]),
          el("div", { className: "field" }, [el("label", { text: t("admin.entities") }), entities]),
          el("div", { className: "field" }, [el("label", { text: t("admin.clearance") }), clearance]),
          el("div", { className: "field" }, [el("label", { text: t("admin.supersedes") }), supersedes]),
          el("div", { className: "field" }, [el("label", { text: t("admin.aliases") }), aliases]),
          el("div", { className: "field" }, [el("label", { text: t("admin.reason") }), reason]),
        ]),
        el("div", { className: "form-grid" }, [
          el("div", { className: "field" }, [el("label", { text: t("admin.summaryAr") }), summaryAr]),
          el("div", { className: "field" }, [el("label", { text: t("admin.summaryEn") }), summaryEn]),
        ]),
        el("div", { className: "panel-header" }, [
          el("h3", { className: "panel-title", text: t("admin.initialArticles") }),
          el("button", {
            type: "button",
            className: "btn btn-sm",
            text: t("admin.addArticle"),
            onClick: addArticleRow,
          }),
        ]),
        articlesHost,
        el("button", { type: "submit", className: "btn btn-primary", text: t("admin.submitEnact") }),
      ]
    );
  }

  function renderAmendForm() {
    const targetLaw = el("input", { type: "text", placeholder: "LAW-18-2021", required: true });
    const artNum = el("input", { type: "text", placeholder: "1", required: true });
    const amendingLaw = el("input", { type: "text", placeholder: "LAW-30-2026", required: true });
    const amendingInst = makeInstrumentSelect("parliamentary_law");
    const effDate = el("input", { type: "date", value: todayIso(), required: true });
    const newTextAr = el("textarea", { dir: "auto", placeholder: "النص المعدل بالعربية", required: true });
    const newTextEn = el("textarea", { placeholder: "Amended English text" });
    const note = el("input", { type: "text", placeholder: "Amendment note" });

    return el(
      "form",
      {
        onSubmit: async (e) => {
          e.preventDefault();
          await executeWrite(t("admin.amendLabel"), () =>
            api.admin.amendArticle(targetLaw.value.trim(), artNum.value.trim(), {
              new_text_ar: newTextAr.value.trim(),
              new_text_en: newTextEn.value.trim() || null,
              amending_law_id: amendingLaw.value.trim(),
              amending_instrument: amendingInst.value,
              effective_date: effDate.value,
              amendment_note: note.value.trim() || null,
            })
          );
        },
      },
      [
        el("div", { className: "form-grid" }, [
          el("div", { className: "field" }, [el("label", { text: t("admin.targetLaw") }), targetLaw]),
          el("div", { className: "field" }, [el("label", { text: t("admin.articleStar") }), artNum]),
          el("div", { className: "field" }, [el("label", { text: t("admin.amendingLaw") }), amendingLaw]),
          el("div", { className: "field" }, [el("label", { text: t("admin.amendingInst") }), amendingInst]),
          el("div", { className: "field" }, [el("label", { text: t("admin.effDate") }), effDate]),
          el("div", { className: "field" }, [el("label", { text: t("admin.amendNote") }), note]),
        ]),
        el("div", { className: "form-grid" }, [
          el("div", { className: "field" }, [el("label", { text: t("admin.newTextAr") }), newTextAr]),
          el("div", { className: "field" }, [el("label", { text: t("admin.newTextEn") }), newTextEn]),
        ]),
        el("button", { type: "submit", className: "btn btn-primary", text: t("admin.submitAmend") }),
      ]
    );
  }

  function renderRepealForm() {
    const targetLaw = el("input", { type: "text", placeholder: "LAW-18-2021", required: true });
    const artNum = el("input", { type: "text", placeholder: "15", required: true });
    const repealingLaw = el("input", { type: "text", placeholder: "LEG-DECREE-9-2024", required: true });
    const repealingInst = makeInstrumentSelect("legislative_decree");
    const effDate = el("input", { type: "date", value: todayIso(), required: true });
    const reason = el("input", { type: "text", placeholder: "Reason for repeal" });

    return el(
      "form",
      {
        onSubmit: async (e) => {
          e.preventDefault();
          await executeWrite(t("admin.repealLabel"), () =>
            api.admin.repealArticle(targetLaw.value.trim(), artNum.value.trim(), {
              repealing_law_id: repealingLaw.value.trim(),
              repealing_instrument: repealingInst.value,
              effective_date: effDate.value,
              reason: reason.value.trim(),
            })
          );
        },
      },
      [
        el("div", { className: "form-grid" }, [
          el("div", { className: "field" }, [el("label", { text: t("admin.targetLaw") }), targetLaw]),
          el("div", { className: "field" }, [el("label", { text: t("admin.articleStar") }), artNum]),
          el("div", { className: "field" }, [el("label", { text: t("admin.repealingLaw") }), repealingLaw]),
          el("div", { className: "field" }, [el("label", { text: t("admin.repealingInst") }), repealingInst]),
          el("div", { className: "field" }, [el("label", { text: t("admin.effDate") }), effDate]),
          el("div", { className: "field" }, [el("label", { text: t("admin.reason") }), reason]),
        ]),
        el("button", { type: "submit", className: "btn btn-danger", text: t("admin.submitRepeal") }),
      ]
    );
  }

  function renderTransitionForm() {
    const targetLaw = el("input", { type: "text", placeholder: "LAW-5-2026", required: true });
    const actionSelect = el("select", null, [
      el("option", { value: "activate", text: "activate" }),
      el("option", { value: "schedule", text: "schedule" }),
      el("option", { value: "suspend", text: "suspend" }),
      el("option", { value: "resume", text: "resume" }),
      el("option", { value: "cancel", text: "cancel" }),
      el("option", { value: "replace", text: "replace" }),
    ]);
    const effDate = el("input", { type: "date", value: todayIso(), required: true });
    const actingLaw = el("input", {
      type: "text",
      placeholder: "Required for suspend/resume/replace/active cancel",
    });
    const actingInst = makeInstrumentSelect("parliamentary_law");
    const effTo = el("input", { type: "date" });
    const reason = el("input", { type: "text", placeholder: "Lifecycle transition reason" });

    const actingWrap = el("div", { className: "field" }, [
      el("label", { text: t("admin.actingLaw") }),
      actingLaw,
    ]);
    const actingInstWrap = el("div", { className: "field" }, [
      el("label", { text: t("admin.actingInst") }),
      actingInst,
    ]);
    const effToWrap = el("div", { className: "field" }, [
      el("label", { text: t("admin.effTo") }),
      effTo,
    ]);

    function syncVisibility() {
      const act = actionSelect.value;
      const needsActing = ["suspend", "resume", "cancel", "replace"].includes(act);
      actingWrap.classList.toggle("hidden", !needsActing);
      actingInstWrap.classList.toggle("hidden", !needsActing);
      effToWrap.classList.toggle("hidden", act !== "suspend");
    }
    actionSelect.addEventListener("change", syncVisibility);
    syncVisibility();

    return el(
      "form",
      {
        onSubmit: async (e) => {
          e.preventDefault();
          const act = actionSelect.value;
          const payload = {
            action: act,
            effective_date: effDate.value,
            acting_law_id: actingLaw.value.trim() || null,
            acting_instrument: actingLaw.value.trim() ? actingInst.value : null,
            effective_to: act === "suspend" && effTo.value ? effTo.value : null,
            reason: reason.value.trim(),
          };
          await executeWrite(t("admin.transitionLabel", { act }), () =>
            api.admin.transition(targetLaw.value.trim(), payload)
          );
        },
      },
      [
        el("div", { className: "form-grid" }, [
          el("div", { className: "field" }, [el("label", { text: t("admin.targetLaw") }), targetLaw]),
          el("div", { className: "field" }, [el("label", { text: t("admin.action") }), actionSelect]),
          el("div", { className: "field" }, [el("label", { text: t("admin.effDate") }), effDate]),
          actingWrap,
          actingInstWrap,
          effToWrap,
          el("div", { className: "field" }, [el("label", { text: t("admin.reason") }), reason]),
        ]),
        el("button", { type: "submit", className: "btn btn-primary", text: t("admin.executeTransition") }),
      ]
    );
  }

  function redrawTabs() {
    const tabDefs = [
      { id: "enact", label: t("admin.tab.enact"), builder: renderEnactForm },
      { id: "amend", label: t("admin.tab.amend"), builder: renderAmendForm },
      { id: "repeal", label: t("admin.tab.repeal"), builder: renderRepealForm },
      { id: "transition", label: t("admin.tab.transition"), builder: renderTransitionForm },
    ];
    tabsBar.replaceChildren(
      ...tabDefs.map((tab) =>
        el("button", {
          type: "button",
          className: activeTab === tab.id ? "tab-btn active" : "tab-btn",
          text: tab.label,
          onClick: () => {
            activeTab = tab.id;
            redrawTabs();
          },
        })
      )
    );
    const current = tabDefs.find((tab) => tab.id === activeTab) || tabDefs[0];
    formHost.replaceChildren(current.builder());
  }

  redrawTabs();
  container.replaceChildren(header, authNotice, tabsBar, formHost, outputHost);
}