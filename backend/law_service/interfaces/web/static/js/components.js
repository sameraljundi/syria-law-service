// Reusable safe DOM helpers, badges, sortable tables, toasts, and word-level LCS diff.
import {
  EVENT_LABELS,
  eventLabel,
  impactLabel,
  instrumentLabel,
  statusLabel,
  t,
} from "./i18n.js";

export { EVENT_LABELS };

export function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function el(tag, attrs = null, children = []) {
  const node = document.createElement(tag);
  if (attrs) {
    for (const [key, val] of Object.entries(attrs)) {
      if (val === undefined || val === null || val === false) continue;
      if (key === "className") {
        node.className = String(val);
      } else if (key === "text") {
        node.textContent = String(val);
      } else if (key.startsWith("on") && typeof val === "function") {
        node.addEventListener(key.slice(2).toLowerCase(), val);
      } else if (key === "dataset" && typeof val === "object") {
        for (const [dk, dv] of Object.entries(val)) {
          node.dataset[dk] = String(dv);
        }
      } else if (val === true) {
        node.setAttribute(key, "");
      } else {
        node.setAttribute(key, String(val));
      }
    }
  }
  const list = Array.isArray(children) ? children : [children];
  for (const child of list) {
    if (child === null || child === undefined || child === false) continue;
    if (child instanceof Node) {
      node.appendChild(child);
    } else {
      node.appendChild(document.createTextNode(String(child)));
    }
  }
  return node;
}

export function todayIso() {
  return new Date().toISOString().slice(0, 10);
}

export function shortHash(h) {
  if (!h) return "—";
  return `${String(h).slice(0, 10)}…`;
}

export function formatInstrument(type) {
  return instrumentLabel(type);
}

export function statusBadge(status) {
  const s = String(status || "unknown").toLowerCase();
  return el("span", { className: `badge badge-${s}`, text: statusLabel(s) });
}

export function repealBadge(notice) {
  if (!notice) return null;
  return el("span", { className: "badge badge-needs_legal_review", text: t("repeal.badge") });
}

export function repealNotice(notice) {
  if (!notice) return null;
  const ids = notice.possible_repealing_law_ids || [];
  return el("div", { className: "notice notice-warn" }, [
    el("strong", { text: t("repeal.badge") }),
    el("div", { text: t("repeal.explain") }),
    notice.source_says_not_in_force ? el("div", { text: t("repeal.source") }) : null,
    ids.length
      ? el("div", { className: "chip-list" }, [
          el("span", { text: t("repeal.by") }),
          ...ids.map((id) =>
            el("a", { href: `#/law/${encodeURIComponent(id)}`, className: "mono", text: id })
          ),
        ])
      : null,
  ]);
}

const _TEXT_STATUS_LABELS = {
  missing_body: { en: "Missing text", ar: "نص مفقود" },
  ocr_doubtful: { en: "Doubtful scan", ar: "مسح ضوئي مشكوك فيه" },
  ocr_scan: { en: "Scanned (OCR)", ar: "من مسح ضوئي" },
  full_unsplit: { en: "Unsplit text", ar: "غير مقسم لمواد" },
};

const _TEXT_STATUS_EXPLAIN = {
  missing_body: {
    en: "The official text is missing from this record. Do not cite the title as legal text.",
    ar: "النص الرسمي مفقود من هذا السجل. لا يُستشهد بالعنوان كنص قانوني.",
  },
  ocr_doubtful: {
    en: "This text was read from a scan and may contain mismatched numbers or dates. Verify against the original.",
    ar: "تم استخراج هذا النص من مسح ضوئي وقد يحتوي على أرقام أو تواريخ غير مطابقة. يرجى التحقق من الأصل.",
  },
  ocr_scan: {
    en: "This text was read from a scan and may contain OCR errors.",
    ar: "تم استخراج هذا النص من مسح ضوئي وقد يحتوي على أخطاء.",
  },
  full_unsplit: {
    en: "The text is present but has not been split into individual articles.",
    ar: "النص موجود ولكنه غير مقسم إلى مواد منفصلة.",
  },
};

export function textStatusBadge(textStatus) {
  const s = String(textStatus || "full_split").toLowerCase();
  if (s === "full_split" || !_TEXT_STATUS_LABELS[s]) return null;
  const lang = document.documentElement.lang === "ar" ? "ar" : "en";
  return el("span", {
    className: "badge badge-needs_legal_review",
    text: _TEXT_STATUS_LABELS[s][lang],
  });
}

export function textStatusNotice(textStatus) {
  const s = String(textStatus || "full_split").toLowerCase();
  if (s === "full_split" || !_TEXT_STATUS_EXPLAIN[s]) return null;
  const lang = document.documentElement.lang === "ar" ? "ar" : "en";
  return el("div", { className: "notice notice-warn" }, [
    el("strong", { text: _TEXT_STATUS_LABELS[s][lang] }),
    el("div", { text: _TEXT_STATUS_EXPLAIN[s][lang] }),
  ]);
}

export function impactBadge(status) {
  const s = String(status || "not_found").toLowerCase();
  return el("span", { className: `badge badge-${s}`, text: impactLabel(s) });
}

const EVENT_TYPE_CLASS = {
  law_created: "active",
  law_scheduled: "scheduled",
  law_activated: "active",
  law_amended: "modified",
  article_status_changed: "cancelled",
  law_suspended: "suspended",
  law_resumed: "active",
  law_cancelled: "cancelled",
  law_replaced: "replaced",
  record_corrected: "neutral",
  record_withdrawn: "neutral",
};

// An import that corrects a record reuses the event types of legal acts and says so in its metadata
export function eventKey(ev) {
  const change = ev?.metadata?.record_change;
  return String(change ? `record_${change}` : ev?.event_type || "").toLowerCase();
}

export function eventBadge(ev) {
  const key = eventKey(ev);
  const variant = EVENT_TYPE_CLASS[key] || "neutral";
  return el("span", {
    className: `badge badge-${variant}`,
    text: eventLabel(key),
  });
}

export function entityChips(entities, onClick = null) {
  const wrap = el("div", { className: "chip-list" });
  if (!entities || !entities.length) {
    wrap.appendChild(el("span", { className: "mono", text: "—" }));
    return wrap;
  }
  for (const ent of entities) {
    const attrs = {
      className: "chip",
      href: `#/entities?entity=${encodeURIComponent(ent)}`,
      text: ent,
    };
    if (onClick) {
      attrs.onClick = (e) => {
        e.preventDefault();
        onClick(ent);
      };
    }
    wrap.appendChild(el("a", attrs));
  }
  return wrap;
}

export function loadingPanel(message = null) {
  return el("div", { className: "panel", text: message || t("common.loading") });
}

export function errorPanel(err) {
  const box = el("div", { className: "notice notice-error" });
  const title = err?.status
    ? t("common.requestFailed", { status: err.status })
    : t("common.error");
  box.appendChild(el("strong", { text: `${title}: ` }));
  box.appendChild(el("span", { text: err?.detail || err?.message || String(err) }));
  if (err?.correlationId) {
    box.appendChild(
      el("div", {
        className: "mono",
        text: t("common.correlationId", { id: err.correlationId }),
      })
    );
  }
  return box;
}

export function toast(message, kind = "info") {
  const container = document.getElementById("toast-container");
  if (!container) return;
  const node = el("div", { className: `toast toast-${kind}` }, [
    el("span", { dir: "auto", text: message }),
    el("button", {
      type: "button",
      className: "toast-close",
      "aria-label": t("common.dismiss"),
      text: "×",
      onClick: () => node.remove(),
    }),
  ]);
  container.prepend(node);
  setTimeout(() => {
    if (node.isConnected) node.remove();
  }, 8000);
}

export function renderSortableTable({ columns, rows, initialSortKey = null, initialDesc = false }) {
  let sortKey = initialSortKey;
  let sortDesc = initialDesc;

  const wrap = el("div", { className: "table-wrap" });

  function redraw() {
    wrap.replaceChildren();
    const sorted = [...rows];
    if (sortKey) {
      const col = columns.find((c) => c.key === sortKey);
      sorted.sort((a, b) => {
        const av = col?.sortValue ? col.sortValue(a) : a[sortKey];
        const bv = col?.sortValue ? col.sortValue(b) : b[sortKey];
        if (av === bv) return 0;
        if (av === undefined || av === null) return 1;
        if (bv === undefined || bv === null) return -1;
        const cmp = typeof av === "number" && typeof bv === "number"
          ? av - bv
          : String(av).localeCompare(String(bv));
        return sortDesc ? -cmp : cmp;
      });
    }

    const thead = el("thead");
    const headRow = el("tr");
    for (const col of columns) {
      const thAttrs = {};
      let label = col.label;
      if (col.sortable) {
        thAttrs.className = "sortable";
        if (sortKey === col.key) {
          label += sortDesc ? " ▼" : " ▲";
        }
        thAttrs.onClick = () => {
          if (sortKey === col.key) {
            sortDesc = !sortDesc;
          } else {
            sortKey = col.key;
            sortDesc = false;
          }
          redraw();
        };
      }
      headRow.appendChild(el("th", thAttrs, [label]));
    }
    thead.appendChild(headRow);

    const tbody = el("tbody");
    if (!sorted.length) {
      tbody.appendChild(
        el("tr", null, [
          el("td", { colspan: columns.length, text: t("common.noRecords") }),
        ])
      );
    } else {
      for (const row of sorted) {
        const tr = el("tr");
        for (const col of columns) {
          const td = el("td", col.dirAuto ? { dir: "auto" } : null);
          const rendered = col.render ? col.render(row) : row[col.key];
          if (rendered instanceof Node) {
            td.appendChild(rendered);
          } else {
            td.textContent = rendered === undefined || rendered === null ? "" : String(rendered);
          }
          tr.appendChild(td);
        }
        tbody.appendChild(tr);
      }
    }

    wrap.appendChild(el("table", null, [thead, tbody]));
  }

  redraw();
  return wrap;
}

// Word-level LCS diff capped at 600 tokens per side.
export function wordDiff(oldText, newText) {
  const a = String(oldText || "").trim().split(/\s+/).filter(Boolean).slice(0, 600);
  const b = String(newText || "").trim().split(/\s+/).filter(Boolean).slice(0, 600);

  const m = a.length;
  const n = b.length;
  const dp = Array.from({ length: m + 1 }, () => new Uint16Array(n + 1));

  for (let i = m - 1; i >= 0; i -= 1) {
    for (let j = n - 1; j >= 0; j -= 1) {
      if (a[i] === b[j]) {
        dp[i][j] = dp[i + 1][j + 1] + 1;
      } else {
        dp[i][j] = dp[i + 1][j] >= dp[i][j + 1] ? dp[i + 1][j] : dp[i][j + 1];
      }
    }
  }

  const frag = document.createDocumentFragment();
  let i = 0;
  let j = 0;
  while (i < m && j < n) {
    if (a[i] === b[j]) {
      frag.appendChild(document.createTextNode(`${a[i]} `));
      i += 1;
      j += 1;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      frag.appendChild(el("span", { className: "diff-del", text: `${a[i]} ` }));
      i += 1;
    } else {
      frag.appendChild(el("span", { className: "diff-ins", text: `${b[j]} ` }));
      j += 1;
    }
  }
  while (i < m) {
    frag.appendChild(el("span", { className: "diff-del", text: `${a[i]} ` }));
    i += 1;
  }
  while (j < n) {
    frag.appendChild(el("span", { className: "diff-ins", text: `${b[j]} ` }));
    j += 1;
  }
  return frag;
}
