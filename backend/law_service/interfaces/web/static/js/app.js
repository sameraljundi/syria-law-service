import { api } from "./api.js";
import { toast } from "./components.js";
import { initI18n, t } from "./i18n.js";
import { initMonitor, pollNow, toggleMonitor } from "./monitor.js";
import { dispatch, registerRoute, setOnRouteMatch, startRouter } from "./router.js";
import { getApiKey, setApiKey, store } from "./state.js";
import { render as renderAdmin } from "./views/admin.js";
import { render as renderEntities } from "./views/entities.js";
import { render as renderExplorer } from "./views/explorer.js";
import { render as renderLawDetail } from "./views/law_detail.js";
import { render as renderOverview } from "./views/overview.js";
import { render as renderSearch } from "./views/search.js";

function updateIdentityBadge(whoami) {
  const badge = document.getElementById("identity-badge");
  if (!badge) return;
  if (!whoami) {
    badge.textContent = t("identity.unavailable");
    badge.classList.remove("is-authority");
    return;
  }
  const entPart = whoami.entity_id ? ` · ${whoami.entity_id}` : "";
  const writePart = whoami.is_write_authority
    ? ` · ${t("identity.write")}`
    : ` · ${t("identity.readOnly")}`;
  badge.textContent = `${whoami.consumer_id} (${whoami.tier}${entPart}${writePart})`;
  badge.classList.toggle("is-authority", Boolean(whoami.is_write_authority));
}

async function refreshIdentity({ reDispatch = false } = {}) {
  try {
    const whoami = await api.whoami();
    store.whoami = whoami;
    updateIdentityBadge(whoami);
    let tipSeq = null;
    try {
      const summary = await api.summary({ recent_limit: 5 });
      store.summary = summary;
      tipSeq = summary.ledger_tip_seq;
    } catch {
      // Ignore secondary summary fetch failure
    }
    await initMonitor(whoami.consumer_id, tipSeq);
  } catch (err) {
    store.whoami = null;
    updateIdentityBadge(null);
    toast(
      t("identity.authFailed", {
        status: err.status || "error",
        detail: err.detail || err.message,
      }),
      "error"
    );
  }
  if (reDispatch) {
    await dispatch();
  }
}

async function loadDemoIdentities() {
  const wrap = document.getElementById("demo-identity-wrap");
  const select = document.getElementById("demo-identity-select");
  if (!wrap || !select) return;
  try {
    const identities = await api.demoIdentities();
    if (!Array.isArray(identities) || !identities.length) {
      wrap.classList.add("hidden");
      return;
    }
    select.replaceChildren(
      new Option(t("identity.demoPlaceholder"), ""),
      ...identities.map((id) => new Option(id.label, id.api_key))
    );
    const currentKey = getApiKey();
    if (currentKey && identities.some((i) => i.api_key === currentKey)) {
      select.value = currentKey;
    }
    wrap.classList.remove("hidden");
  } catch {
    wrap.classList.add("hidden");
  }
}

function wireIdentityControls() {
  const input = document.getElementById("api-key-input");
  const applyBtn = document.getElementById("api-key-apply");
  const clearBtn = document.getElementById("api-key-clear");
  const demoSelect = document.getElementById("demo-identity-select");

  if (input) {
    input.value = getApiKey();
  }
  if (applyBtn && input) {
    applyBtn.addEventListener("click", async () => {
      setApiKey(input.value);
      await refreshIdentity({ reDispatch: true });
    });
  }
  if (clearBtn && input) {
    clearBtn.addEventListener("click", async () => {
      input.value = "";
      if (demoSelect) demoSelect.value = "";
      setApiKey("");
      await refreshIdentity({ reDispatch: true });
    });
  }
  if (demoSelect && input) {
    demoSelect.addEventListener("change", async () => {
      input.value = demoSelect.value;
      setApiKey(demoSelect.value);
      await refreshIdentity({ reDispatch: true });
    });
  }

  const toggleBtn = document.getElementById("monitor-toggle-btn");
  const pollBtn = document.getElementById("monitor-poll-btn");
  if (toggleBtn) toggleBtn.addEventListener("click", toggleMonitor);
  if (pollBtn) pollBtn.addEventListener("click", pollNow);
}

function highlightActiveNav(path) {
  const links = document.querySelectorAll(".sidebar .nav-link");
  for (const link of links) {
    const route = link.dataset.route;
    const match =
      path === `/${route}` ||
      (route === "explorer" && path.startsWith("/law/"));
    link.classList.toggle("active", Boolean(match));
  }
}

async function boot() {
  initI18n();
  wireIdentityControls();

  registerRoute("/overview", renderOverview);
  registerRoute("/explorer", renderExplorer);
  registerRoute(/^\/law\/(?<lawId>[^/]+)$/, renderLawDetail);
  registerRoute("/search", renderSearch);
  registerRoute("/entities", renderEntities);
  registerRoute("/admin", renderAdmin);
  setOnRouteMatch(highlightActiveNav);

  await refreshIdentity();
  await loadDemoIdentities();
  startRouter("#/overview");
}

boot();
