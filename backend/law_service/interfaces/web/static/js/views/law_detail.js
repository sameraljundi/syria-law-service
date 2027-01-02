import { api } from "../api.js";
import {
  el,
  entityChips,
  errorPanel,
  eventBadge,
  formatInstrument,
  impactBadge,
  loadingPanel,
  repealBadge,
  repealNotice,
  shortHash,
  statusBadge,
  textStatusBadge,
  textStatusNotice,
  todayIso,
  wordDiff,
} from "../components.js";
import { t, statusLabel } from "../i18n.js";
import { navigate } from "../router.js";

function buildArticleVersionDates(law, events, articleNumber) {
  const versionDates = new Map();
  for (const ev of events || []) {
    if (ev.article_number === articleNumber && ev.article_version) {
      if (!versionDates.has(ev.article_version)) {
        versionDates.set(ev.article_version, ev.effective_date);
      }
    }
  }
  if (!versionDates.has(1)) {
    versionDates.set(1, law.effective_from);
  }
  return [...versionDates.entries()].sort((a, b) => a[0] - b[0]);
}

function buildStatusSegments(law, events) {
  const lifecycleEvents = (events || []).filter(
    (ev) => !ev.article_number && ev.to_status
  );
  const present = t("common.present");
  if (!lifecycleEvents.length) {
    return [
      {
        status: law.current_status,
        from: law.effective_from,
        to: law.effective_to || present,
      },
    ];
  }
  const segments = [];
  for (let i = 0; i < lifecycleEvents.length; i += 1) {
    const curr = lifecycleEvents[i];
    const next = lifecycleEvents[i + 1];
    segments.push({
      status: curr.to_status,
      from: curr.effective_date,
      to: next ? next.effective_date : (law.effective_to || present),
    });
  }
  return segments;
}

export async function render(container, params) {
  const lawId = decodeURIComponent(params.lawId || "");
  const asOf = params.as_of || todayIso();

  container.replaceChildren(loadingPanel(t("law.loading", { id: lawId, date: asOf })));

  let law;
  let history;
  try {
    [law, history] = await Promise.all([
      api.law(lawId, asOf),
      api.history(lawId),
    ]);
  } catch (err) {
    container.replaceChildren(
      el("div", null, [
        el("div", { className: "page-header" }, [
          el("a", { href: "#/explorer", text: t("law.back") }),
        ]),
        errorPanel(err),
      ])
    );
    return;
  }

  const events = history?.events || [];
  const relations = history?.relations || [];
  const distinctDates = [...new Set(events.map((ev) => ev.effective_date).filter(Boolean))];
  const today = todayIso();
  if (!distinctDates.includes(today)) {
    distinctDates.push(today);
  }
  distinctDates.sort();

  // Header
  const header = el("div", { className: "page-header" }, [
    el("div", null, [
      el("div", { style: "margin-bottom:6px" }, [
        el("a", { href: "#/explorer", text: t("law.back") }),
      ]),
      el("h1", { className: "page-title", dir: "auto", text: `${law.law_id} · ${law.law_number}` }),
      el("div", { className: "page-subtitle", dir: "auto", text: law.title_ar }),
      law.title_en ? el("div", { className: "page-subtitle", dir: "auto", text: law.title_en }) : null,
    ]),
    el("div", { className: "chip-list" }, [
      statusBadge(law.status_as_of),
      repealBadge(law.repeal_notice),
      textStatusBadge(law.text_status),
      el("span", { className: "badge badge-neutral", text: formatInstrument(law.instrument_type) }),
      el("span", { className: "badge badge-neutral", text: t("law.rank", { n: law.authority_rank }) }),
      el("span", { className: "badge badge-neutral", text: `v${law.version}` }),
    ]),
  ]);

  // Metadata panel
  const metaPanel = el("div", { className: "panel" }, [
    el("div", { className: "form-grid" }, [
      el("div", null, [
        el("div", { className: "kpi-label", text: t("law.issuing") }),
        el("div", { text: law.issuing_authority }),
      ]),
      el("div", null, [
        el("div", { className: "kpi-label", text: t("law.range") }),
        el("div", {
          className: "mono",
          text: `${law.effective_from} → ${law.effective_to || t("common.present")}`,
        }),
      ]),
      el("div", null, [
        el("div", { className: "kpi-label", text: t("law.currentSuperseded") }),
        el("div", { className: "chip-list" }, [
          statusBadge(law.current_status),
          law.superseded_by_law_id
            ? el("a", {
                href: `#/law/${encodeURIComponent(law.superseded_by_law_id)}`,
                className: "mono",
                text: `→ ${law.superseded_by_law_id}`,
              })
            : null,
        ]),
      ]),
      el("div", null, [
        el("div", { className: "kpi-label", text: t("law.entities") }),
        entityChips(law.implementing_entities),
      ]),
    ]),
  ]);

  // Time-travel bar
  const dateInput = el("input", { type: "date", value: asOf });
  const quickBtns = distinctDates.map((d) =>
    el("button", {
      type: "button",
      className: d === asOf ? "btn btn-primary btn-xs mono" : "btn btn-xs mono",
      text: d === today ? t("law.todaySuffix", { date: d }) : d,
      onClick: () => navigate(`#/law/${encodeURIComponent(law.law_id)}?as_of=${encodeURIComponent(d)}`),
    })
  );
  const timeTravelPanel = el("div", { className: "panel" }, [
    el("div", { className: "panel-header" }, [
      el("h2", { className: "panel-title", text: t("law.pit", { date: asOf }) }),
      el("div", { className: "time-travel-bar" }, [
        dateInput,
        el("button", {
          type: "button",
          className: "btn btn-primary btn-sm",
          text: t("law.loadDate"),
          onClick: () => {
            const val = dateInput.value || today;
            navigate(`#/law/${encodeURIComponent(law.law_id)}?as_of=${encodeURIComponent(val)}`);
          },
        }),
      ]),
    ]),
    el("div", { className: "time-travel-bar" }, [
      el("span", { className: "page-subtitle", text: t("law.timelineJumps") }),
      ...quickBtns,
    ]),
  ]);

  // Status ribbon
  const segments = buildStatusSegments(law, events);
  const ribbonPanel = el("div", { className: "panel" }, [
    el("h2", { className: "panel-title", text: t("law.ribbon") }),
    el(
      "div",
      { className: "status-ribbon" },
      segments.map((seg) =>
        el("div", { className: "ribbon-seg" }, [
          statusBadge(seg.status),
          el("div", { className: "mono", style: "margin-top:4px", text: `${seg.from} → ${seg.to}` }),
        ])
      )
    ),
  ]);

  // Consolidated articles as of `asOf` + version history & word diff
  const articlesPanel = el("div", { className: "panel" }, [
    el("div", { className: "panel-header" }, [
      el("h2", {
        className: "panel-title",
        text: t("law.articles", { n: law.articles.length }),
      }),
      el("span", { className: "page-subtitle", text: t("law.evaluated", { date: law.as_of_date }) }),
    ]),
  ]);

  if (!law.articles.length) {
    articlesPanel.appendChild(
      el("div", {
        className: "notice notice-warn",
        text: t("law.noArticles", {
          date: law.as_of_date,
          status: statusLabel(law.status_as_of),
        }),
      })
    );
  } else {
    for (const art of law.articles) {
      const historyHost = el("div", { className: "hidden", style: "margin-top:10px" });
      let loadedHistory = false;

      const toggleBtn = el("button", {
        type: "button",
        className: "btn btn-sm",
        text: t("law.versionHistory"),
        onClick: async () => {
          historyHost.classList.toggle("hidden");
          if (loadedHistory || historyHost.classList.contains("hidden")) return;
          loadedHistory = true;
          historyHost.replaceChildren(el("div", { className: "page-subtitle", text: t("law.loadingVersions") }));

          const pairs = buildArticleVersionDates(law, events, art.article_number);
          const fetched = [];
          for (const [verNum, effDate] of pairs) {
            try {
              const verObj = await api.article(law.law_id, art.article_number, effDate);
              fetched.push(verObj);
            } catch {
              // Article may not be active on that fallback date if repealed/draft
            }
          }
          // Deduplicate by version number
          const uniqueByVer = [];
          const seenVer = new Set();
          for (const item of fetched) {
            if (!seenVer.has(item.version)) {
              seenVer.add(item.version);
              uniqueByVer.push(item);
            }
          }
          uniqueByVer.sort((a, b) => a.version - b.version);

          if (!uniqueByVer.length) {
            historyHost.replaceChildren(
              el("div", { className: "page-subtitle", text: t("law.noVersions") })
            );
            return;
          }

          historyHost.replaceChildren();
          for (let idx = 0; idx < uniqueByVer.length; idx += 1) {
            const ver = uniqueByVer[idx];
            const prev = idx > 0 ? uniqueByVer[idx - 1] : null;
            const card = el("div", { className: "timeline-item", style: "margin-bottom:8px" }, [
              el("div", { className: "chip-list" }, [
                el("strong", { className: "mono", text: `v${ver.version}` }),
                statusBadge(ver.status),
                el("span", {
                  className: "mono",
                  text: `${ver.effective_from} → ${ver.effective_to || t("common.present")}`,
                }),
                el("span", { className: "mono", text: t("law.enactedBy", { id: ver.enacted_by_law_id }) }),
                el("span", { className: "mono", text: t("law.sha", { h: shortHash(ver.content_hash) }) }),
              ]),
              el("div", { className: "article-text", dir: "auto", text: ver.text_ar }),
              ver.text_en
                ? el("div", { className: "article-text", dir: "auto", text: ver.text_en })
                : null,
            ]);
            if (prev) {
              const diffBox = el("div", { className: "diff-box", dir: "auto" }, [
                el("div", { className: "kpi-label", text: t("law.diffAr", { n: prev.version }) }),
                wordDiff(prev.text_ar, ver.text_ar),
              ]);
              if (prev.text_en || ver.text_en) {
                diffBox.appendChild(
                  el("div", { className: "kpi-label", style: "margin-top:6px", text: t("law.diffEn", { n: prev.version }) })
                );
                diffBox.appendChild(wordDiff(prev.text_en || "", ver.text_en || ""));
              }
              card.appendChild(diffBox);
            }
            historyHost.appendChild(card);
          }
        },
      });

      articlesPanel.appendChild(
        el("div", { className: "article-card" }, [
          el("div", { className: "panel-header", style: "margin-bottom:6px" }, [
            el("div", { className: "chip-list" }, [
              el("strong", { text: t("law.article", { n: art.article_number }) }),
              el("span", { className: "badge badge-neutral", text: `v${art.version}` }),
              statusBadge(art.status),
              el("span", {
                className: "mono",
                text: `${art.effective_from} → ${art.effective_to || t("common.present")}`,
              }),
              el("span", { className: "mono", text: t("law.by", { id: art.enacted_by_law_id }) }),
            ]),
            toggleBtn,
          ]),
          el("div", { className: "article-text", dir: "auto", text: art.text_ar }),
          art.text_en
            ? el("div", { className: "article-text", dir: "auto", text: art.text_en })
            : null,
          el("div", { className: "mono", text: t("law.hash", { h: art.content_hash }) }),
          historyHost,
        ])
      );
    }
  }

  // Lifecycle timeline + relations + citation verifier
  const chainBadge = history?.chain_verified
    ? el("span", { className: "badge badge-active", text: t("law.chainVerified") })
    : el("span", { className: "badge badge-cancelled", text: t("law.chainUnverified") });

  const timelinePanel = el("div", { className: "panel" }, [
    el("div", { className: "panel-header" }, [
      el("h2", { className: "panel-title", text: t("law.timeline", { n: events.length }) }),
      chainBadge,
    ]),
    el(
      "div",
      { className: "timeline" },
      events.map((ev) =>
        el("div", { className: "timeline-item" }, [
          el("div", { className: "chip-list" }, [
            el("span", { className: "mono", text: `#${ev.seq}` }),
            eventBadge(ev),
            el("span", { className: "mono", text: t("law.eff", { date: ev.effective_date }) }),
            el("span", {
              className: "mono",
              text: `${ev.from_status ? statusLabel(ev.from_status) : t("common.none")} → ${statusLabel(ev.to_status)}`,
            }),
            ev.article_number
              ? el("span", {
                  className: "mono",
                  text: `${t("common.articleAbbr", { n: ev.article_number })} v${ev.article_version || "?"}`,
                })
              : null,
            ev.acting_law_id
              ? el("a", {
                  href: `#/law/${encodeURIComponent(ev.acting_law_id)}`,
                  className: "mono",
                  text: t("law.acting", { id: ev.acting_law_id }),
                })
              : null,
          ]),
          ev.reason ? el("div", { dir: "auto", style: "margin-top:4px", text: ev.reason }) : null,
          el("div", {
            className: "mono",
            style: "margin-top:4px;color:#475569",
            text: t("law.actor", {
              id: ev.actor_id,
              prev: shortHash(ev.prev_hash),
              next: shortHash(ev.event_hash),
            }),
          }),
        ])
      )
    ),
  ]);

  const incoming = relations.filter((r) => r.target_law_id === law.law_id);
  const outgoing = relations.filter((r) => r.source_law_id === law.law_id);

  function relationList(title, list, pickOther) {
    const box = el("div", { className: "panel" }, [el("h2", { className: "panel-title", text: title })]);
    if (!list.length) {
      box.appendChild(el("div", { className: "page-subtitle", text: t("law.noneRecorded") }));
      return box;
    }
    for (const rel of list) {
      const other = pickOther(rel);
      box.appendChild(
        el("div", { className: "timeline-item", style: "margin-top:8px" }, [
          el("div", { className: "chip-list" }, [
            el("span", { className: "badge badge-neutral", text: rel.relation_type }),
            el("a", { href: `#/law/${encodeURIComponent(other)}`, className: "mono", text: other }),
            el("span", { className: "mono", text: rel.effective_date }),
            rel.target_articles?.length
              ? el("span", {
                  className: "mono",
                  text: t("law.arts", { list: rel.target_articles.join(", ") }),
                })
              : null,
          ]),
          rel.note ? el("div", { dir: "auto", text: rel.note }) : null,
        ])
      );
    }
    return box;
  }

  const relationsGrid = el("div", { className: "grid-2" }, [
    relationList(t("law.incoming", { n: incoming.length }), incoming, (r) => r.source_law_id),
    relationList(t("law.outgoing", { n: outgoing.length }), outgoing, (r) => r.target_law_id),
  ]);

  // Verify a citation mini-form
  const citArt = el("input", { type: "text", placeholder: t("law.articlePh") });
  const citVer = el("input", { type: "number", min: "1", placeholder: t("law.pinnedPh") });
  const citAsOf = el("input", { type: "date", value: asOf });
  const citOut = el("div", { style: "margin-top:10px" });

  const verifyPanel = el("div", { className: "panel" }, [
    el("h2", { className: "panel-title", text: t("law.verifyTitle") }),
    el(
      "form",
      {
        className: "filter-bar",
        style: "margin-top:10px",
        onSubmit: async (e) => {
          e.preventDefault();
          citOut.replaceChildren(el("div", { className: "page-subtitle", text: t("law.verifying") }));
          try {
            const payload = {
              citation: {
                law_id: law.law_id,
                article_number: citArt.value.trim() || null,
                pinned_version: citVer.value ? Number.parseInt(citVer.value, 10) : null,
                relation: "IMPLEMENTS",
              },
              as_of: citAsOf.value || today,
            };
            const res = await api.verifyCitation(payload);
            citOut.replaceChildren(
              el("div", { className: "chip-list" }, [
                impactBadge(res.status),
                repealBadge(res.repeal_notice),
                res.needs_legal_review && !res.repeal_notice
                  ? el("span", {
                      className: "badge badge-needs_legal_review",
                      text: t("needs_legal_review"),
                    })
                  : null,
                el("span", {
                  className: "mono",
                  text: `needs_legal_review=${res.needs_legal_review}`,
                }),
                res.affecting_law_id
                  ? el("span", { className: "mono", text: `affecting=${res.affecting_law_id}` })
                  : null,
              ]),
              el("div", { dir: "auto", style: "margin-top:6px", text: res.detail || t("law.aligned") })
            );
          } catch (err) {
            citOut.replaceChildren(errorPanel(err));
          }
        },
      },
      [
        el("div", { className: "field" }, [el("label", { text: t("law.articleNum") }), citArt]),
        el("div", { className: "field" }, [el("label", { text: t("law.pinnedVersion") }), citVer]),
        el("div", { className: "field" }, [el("label", { text: t("law.asOf") }), citAsOf]),
        el("button", { type: "submit", className: "btn btn-primary", text: t("law.verifyBtn") }),
      ]
    ),
    citOut,
  ]);

  container.replaceChildren(
    header,
    ...(law.repeal_notice ? [repealNotice(law.repeal_notice)] : []),
    ...(textStatusNotice(law.text_status) ? [textStatusNotice(law.text_status)] : []),
    metaPanel,
    timeTravelPanel,
    ribbonPanel,
    articlesPanel,
    timelinePanel,
    relationsGrid,
    verifyPanel
  );
}