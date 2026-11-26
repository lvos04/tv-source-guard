"use strict";
// No-build UI: plain DOM, no external resources. All text set via textContent (no HTML injection).
const T = {
  nl: {skip:"Naar inhoud",nav_start:"Start",nav_channels:"Zenders",nav_recordings:"Opnames",nav_media:"Bibliotheek",
    nav_imports:"Import",nav_sources:"Bronnen",nav_jellyfin:"Jellyfin",logout:"Afmelden",login_title:"Aanmelden",
    login_help:"Plak het beheertoken (/appdata/config/admin_token of `leontv admin-token`) of een API-token.",
    token:"Token",login:"Aanmelden",start_title:"Welke zenders wil je?",
    start_help:"Typ zenders of een zin, bijv. ‘NPO 1, RTL 4 en alle nieuwszenders, neem alles op’.",
    mode:"Opnamemodus",quality:"Kwaliteit",retention:"Bewaartermijn (dagen)",jf:"Publiceren naar Jellyfin",
    dry:"Proefrun (niets opnemen of opslaan)",go:"Start",preview:"Proefrun",ambiguous:"Kies de juiste zender",
    unknown:"Niet herkend",choose:"Kies",status:"Status",channel:"Zender",title:"Titel",start:"Start",end:"Einde",
    actions:"Acties",pause:"Pauzeer",resume:"Hervat",stop:"Stop",cancel:"Annuleer",record:"Neem nu op",
    plan:"Plan",save:"Opslaan",sources:"Bronnen",discover:"Zoek bronnen",pin:"Maak primair",test:"Test",
    search:"Zoeken",del:"Verwijder",keep:"Bewaren",watched:"Bekeken",upload:"Uploaden",magnet:"Magnetlink",
    localpath:"Lokaal pad (in /appdata/downloads of /appdata/config/import)",none:"Niets gevonden",
    providers:"Bronproviders",add:"Toevoegen",name:"Naam",type:"Type",config:"Configuratie (JSON)",
    retention_run:"Opruimen (proefrun)",epg_upload:"XMLTV importeren",categories:"Categorieën (komma)",
    windows:"Tijdvakken JSON, bijv. [{\"days\":[\"mon\",\"tue\",\"wed\",\"thu\",\"fri\"],\"start\":\"18:00\",\"end\":\"23:00\"}]",
    catchup:"Terugkijkvenster (minuten, record_current)",maxgb:"Max GB per dag (0 = geen)",
    m3u_help:"Voeg in Jellyfin een M3U-tuner en een XMLTV-gids toe met deze adressen:",refresh:"Ververs",
    recent:"Recente gebeurtenissen",onboarded:"Actieve zenders"},
  en: {skip:"Skip to content",nav_start:"Start",nav_channels:"Channels",nav_recordings:"Recordings",nav_media:"Library",
    nav_imports:"Import",nav_sources:"Sources",nav_jellyfin:"Jellyfin",logout:"Sign out",login_title:"Sign in",
    login_help:"Paste the admin token (/appdata/config/admin_token or `leontv admin-token`) or an API token.",
    token:"Token",login:"Sign in",start_title:"Which channels do you want?",
    start_help:"Type channels or a sentence, e.g. ‘NPO 1, RTL 4 and all news channels, record everything’.",
    mode:"Recording mode",quality:"Quality",retention:"Retention (days)",jf:"Publish to Jellyfin",
    dry:"Dry run (record or store nothing)",go:"Start",preview:"Dry run",ambiguous:"Pick the right channel",
    unknown:"Not recognised",choose:"Choose",status:"Status",channel:"Channel",title:"Title",start:"Start",end:"End",
    actions:"Actions",pause:"Pause",resume:"Resume",stop:"Stop",cancel:"Cancel",record:"Record now",
    plan:"Plan",save:"Save",sources:"Sources",discover:"Find sources",pin:"Make primary",test:"Test",
    search:"Search",del:"Delete",keep:"Keep",watched:"Watched",upload:"Upload",magnet:"Magnet link",
    localpath:"Local path (in /appdata/downloads or /appdata/config/import)",none:"Nothing found",
    providers:"Source providers",add:"Add",name:"Name",type:"Type",config:"Configuration (JSON)",
    retention_run:"Clean up (dry run)",epg_upload:"Import XMLTV",categories:"Categories (comma)",
    windows:"Time windows JSON, e.g. [{\"days\":[\"mon\",\"tue\",\"wed\",\"thu\",\"fri\"],\"start\":\"18:00\",\"end\":\"23:00\"}]",
    catchup:"Catch-up window (minutes, record_current)",maxgb:"Max GB per day (0 = none)",
    m3u_help:"Add an M3U tuner and an XMLTV guide in Jellyfin with these URLs:",refresh:"Refresh",
    recent:"Recent events",onboarded:"Active channels"},
};
const MODES = ["record_all","record_current","record_epg_categories","record_time_windows","record_manual_only","never"];
const QUAL = ["original","1080p","720p","audio_only"];
let lang = localStorage.getItem("leontv.lang") || (navigator.language.startsWith("nl") ? "nl" : "en");
let token = sessionStorage.getItem("leontv.token") || "";
const t = k => T[lang][k] || k;
const $ = s => document.querySelector(s);

function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "on") for (const [ev, fn] of Object.entries(v)) e.addEventListener(ev, fn);
    else if (k === "text") e.textContent = v;
    else if (v !== null && v !== undefined && v !== false) e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) if (c !== null && c !== undefined) e.append(c instanceof Node ? c : String(c));
  return e;
}
const badge = s => el("span", {class: "badge " + (s || ""), text: s || "-"});
const fmt = iso => iso ? new Date(iso).toLocaleString(lang === "nl" ? "nl-NL" : "en-GB",
  {dateStyle: "short", timeStyle: "short"}) : "-";
function toast(msg) {
  const d = el("div", {text: msg}); $("#toast").append(d); setTimeout(() => d.remove(), 6000);
}

async function api(path, opts = {}) {
  const headers = {Authorization: "Bearer " + token};
  let body = opts.body;
  if (body && !(body instanceof FormData)) { headers["Content-Type"] = "application/json"; body = JSON.stringify(body); }
  const r = await fetch("/api/v1" + path, {method: opts.method || (body ? "POST" : "GET"), headers, body});
  if (r.status === 401) { logout(); throw new Error("unauthorized"); }
  const ct = r.headers.get("content-type") || "";
  const data = r.status === 204 ? null : ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) { const m = (data && data.message) || r.statusText; toast(m); throw new Error(m); }
  return data;
}

function logout() { sessionStorage.removeItem("leontv.token"); token = ""; showLogin(); }
function showLogin() { $("#login").hidden = false; $("#view").replaceChildren(); $("#nav").hidden = true; }
function applyLang() {
  document.documentElement.lang = lang;
  document.querySelectorAll("[data-t]").forEach(n => { n.textContent = t(n.dataset.t); });
  $("#lang").textContent = lang === "nl" ? "EN" : "NL";
}

// ---- views ---------------------------------------------------------------------------------------------
const views = {
  async start(v) {
    const status = await api("/auto/status");
    const text = el("textarea", {id: "nl", "aria-describedby": "nl-help"});
    const mode = el("select", {id: "mode"}, el("option", {value: "", text: "auto"}), MODES.map(m => el("option", {value: m, text: m})));
    const qual = el("select", {id: "qual"}, QUAL.map(m => el("option", {value: m, text: m})));
    const ret = el("input", {id: "ret", type: "number", min: 0, value: 7});
    const jf = el("input", {id: "jf", type: "checkbox", checked: true});
    const out = el("div");
    const run = async dry => {
      const body = {text: text.value, quality_profile: qual.value, retention_days: +ret.value,
        publish_to_jellyfin: jf.checked, dry_run: dry};
      if (mode.value) body.plan_mode = mode.value;
      out.replaceChildren(el("p", {text: "…"}));
      try { renderStart(out, await api("/auto/start", {body})); } catch (e) { out.replaceChildren(); }
    };
    v.append(el("h2", {text: t("start_title")}),
      el("label", {for: "nl", text: t("start_title")}), el("p", {id: "nl-help", class: "muted", text: t("start_help")}), text,
      el("div", {class: "row"},
        el("div", {}, el("label", {for: "mode", text: t("mode")}), mode),
        el("div", {}, el("label", {for: "qual", text: t("quality")}), qual),
        el("div", {}, el("label", {for: "ret", text: t("retention")}), ret),
        el("div", {}, el("label", {for: "jf", text: t("jf")}), jf)),
      el("p", {class: "row"}, el("button", {class: "primary", on: {click: () => run(false)}, text: t("go")}),
        el("button", {on: {click: () => run(true)}, text: t("preview")})), out);
    await renderDesired(v);
    v.append(el("h3", {text: t("status")}),
      el("p", {class: "muted", text: `${t("onboarded")}: ${status.desired_channels.join(", ") || "-"} · ` +
        `jobs: ${Object.entries(status.jobs || {}).map(([k, n]) => `${k} ${n}`).join(", ") || "-"}`}),
      el("details", {}, el("summary", {text: t("recent")}), el("pre", {text: status.recent_events.map(e => JSON.stringify(e)).join("\n")})));
  },
  async channels(v) {
    const rows = await api("/channels");
    const q = el("input", {type: "search", "aria-label": t("search"), placeholder: t("search")});
    const grid = el("div", {class: "grid"});
    const draw = () => grid.replaceChildren(...rows.filter(c => c.is_active && c.name.toLowerCase().includes(q.value.toLowerCase()))
      .map(c => el("article", {class: "card"}, el("h3", {}, el("a", {href: "#channel/" + c.id, text: c.name})),
        el("div", {class: "muted", text: `${c.current_program || "-"} → ${c.next_program || "-"}`}),
        el("div", {}, badge(c.source_health), " ", c.plan ? badge(c.plan.mode) : ""))));
    q.addEventListener("input", draw); draw();
    v.append(el("h2", {text: t("nav_channels")}), q, grid);
  },
  async channel(v, id) {
    const [c, srcs, recs] = await Promise.all([api("/channels/" + id), api(`/channels/${id}/sources`), api(`/channels/${id}/recordings`)]);
    let plan = null; try { plan = await api(`/channels/${id}/plan`); } catch (e) { /* no plan yet */ }
    v.append(el("h2", {text: c.name}), el("p", {class: "muted", text: `${c.current_program || "-"} → ${c.next_program || "-"}`}),
      el("p", {class: "row"}, el("button", {class: "primary", text: t("record"),
        on: {click: async () => { await api(`/channels/${id}/record`, {body: {}}); toast(t("record") + " ✓"); }}}),
        c.live_url ? el("a", {href: c.live_url + "?token=" + encodeURIComponent(token), text: "HLS"}) : ""));
    v.append(planForm(id, plan));
    const tb = el("tbody");
    for (const s of srcs) tb.append(el("tr", {}, el("td", {text: s.rank ?? "-"}), el("td", {text: s.name || s.type}),
      el("td", {}, badge(s.health_status)), el("td", {text: s.score?.toFixed?.(2) ?? "-"}),
      el("td", {}, el("details", {}, el("summary", {text: "?"}), el("pre", {text: JSON.stringify(s.explain, null, 1)}))),
      el("td", {}, el("button", {text: t("pin"), on: {click: async () => { await api(`/channels/${id}/select-source`, {body: {source_id: s.id}}); route(); }}}),
        el("button", {text: t("test"), on: {click: async () => toast(JSON.stringify(await api(`/sources/${s.id}/test`, {body: {}})).slice(0, 200))}}))));
    v.append(el("h3", {text: t("sources")}),
      el("button", {text: t("discover"), on: {click: async () => { toast("…"); await api(`/channels/${id}/discover-live`, {body: {}}); route(); }}}),
      el("table", {}, el("thead", {}, el("tr", {}, ["#", t("name"), t("status"), "score", "", t("actions")].map(h => el("th", {text: h})))), tb));
    v.append(el("h3", {text: t("nav_recordings")}), recTable(recs));
  },
  async recordings(v) {
    v.append(el("h2", {text: t("nav_recordings")}), recTable(await api("/recordings")),
      el("p", {}, el("button", {text: t("retention_run"), on: {click: async () => toast(JSON.stringify(await api("/retention/run?dry_run=true", {body: {}})).slice(0, 300))}})));
  },
  async media(v) {
    const q = el("input", {type: "search", "aria-label": t("search"), placeholder: t("search")});
    const list = el("div", {class: "grid"});
    const draw = items => list.replaceChildren(...(items.length ? items : [el("p", {text: t("none")})]).map(m => m instanceof Node ? m :
      el("article", {class: "card"}, m.thumbnail_url ? el("img", {src: m.thumbnail_url, alt: "", width: 200, loading: "lazy"}) : "",
        el("h3", {text: m.title}), el("div", {class: "muted", text: `${m.show_title || ""} · ${fmt(m.air_date)}`}),
        el("div", {}, badge(m.completeness), " ", el("a", {href: m.stream_url, text: "▶"})),
        m.id ? el("div", {class: "row"},
          el("button", {text: t("keep"), "aria-pressed": String(!!m.keep), on: {click: async () => { await api(`/media/${m.id}/state`, {body: {keep: !m.keep}}); route(); }}}),
          el("button", {text: t("del"), on: {click: async () => { if (confirm(t("del") + "?")) { await api(`/media/${m.id}`, {method: "DELETE"}); route(); } }}})) : "")));
    q.addEventListener("change", async () => {
      if (!q.value) return draw(await api("/media"));
      const r = await api("/search?q=" + encodeURIComponent(q.value));
      draw(r.map(x => ({...x, title: x.title, stream_url: "#"})));
    });
    draw(await api("/media"));
    v.append(el("h2", {text: t("nav_media")}), q, list);
  },
  async imports(v) {
    const file = el("input", {type: "file", id: "imp-file", accept: ".nzb,.torrent"});
    const magnet = el("input", {id: "imp-mag", size: 60});
    const path = el("input", {id: "imp-path", size: 60});
    const up = async () => {
      const f = file.files[0]; if (!f) return;
      const fd = new FormData(); fd.append("file", f);
      await api(f.name.endsWith(".nzb") ? "/import/nzb" : "/import/torrent", {body: fd}); route();
    };
    const jobs = await api("/import/jobs");
    v.append(el("h2", {text: t("nav_imports")}),
      el("label", {for: "imp-file", text: "NZB / torrent"}), file, el("button", {text: t("upload"), on: {click: up}}),
      el("label", {for: "imp-mag", text: t("magnet")}), magnet,
      el("button", {text: t("add"), on: {click: async () => { const fd = new FormData(); fd.append("magnet", magnet.value); await api("/import/torrent", {body: fd}); route(); }}}),
      el("label", {for: "imp-path", text: t("localpath")}), path,
      el("button", {text: t("add"), on: {click: async () => { await api("/import/file", {body: {path: path.value}}); route(); }}}),
      el("table", {}, el("tbody", {}, jobs.map(j => el("tr", {}, el("td", {text: j.kind}), el("td", {text: j.name}),
        el("td", {}, badge(j.status)), el("td", {text: Math.round((j.progress || 0) * 100) + "%"}), el("td", {text: j.error || ""}))))));
  },
  async sources(v) {
    const p = await api("/live-source-providers");
    const name = el("input", {id: "p-name"}), type = el("select", {id: "p-type"}, p.types.map(x => el("option", {text: x})));
    const cfg = el("textarea", {id: "p-cfg", text: '{"url": "${MY_M3U_URL}"}'});
    const tb = el("tbody", {}, p.providers.map(x => el("tr", {}, el("td", {text: x.name}), el("td", {text: x.type}),
      el("td", {}, badge(x.health_status)), el("td", {text: x.last_error || ""}),
      el("td", {}, el("button", {text: t("test"), on: {click: async () => toast(JSON.stringify(await api(`/live-source-providers/${x.id}/test`, {body: {}})).slice(0, 300))}}),
        x.from_file ? "" : el("button", {text: t("del"), on: {click: async () => { await api(`/live-source-providers/${x.id}`, {method: "DELETE"}); route(); }}})))));
    const epgFile = el("input", {type: "file", id: "epg-file", accept: ".xml,.xmltv"});
    v.append(el("h2", {text: t("providers")}), el("table", {}, tb),
      el("h3", {text: t("add")}), el("label", {for: "p-name", text: t("name")}), name,
      el("label", {for: "p-type", text: t("type")}), type, el("label", {for: "p-cfg", text: t("config")}), cfg,
      el("p", {}, el("button", {class: "primary", text: t("add"), on: {click: async () => {
        await api("/live-source-providers", {body: {name: name.value, type: type.value, config: JSON.parse(cfg.value || "{}")}}); route(); }}})),
      el("h3", {text: t("epg_upload")}), el("label", {for: "epg-file", text: "XMLTV"}), epgFile,
      el("button", {text: t("upload"), on: {click: async () => { const fd = new FormData(); fd.append("file", epgFile.files[0]);
        toast(JSON.stringify(await api("/epg/import", {body: fd})).slice(0, 300)); }}}));
  },
  async jellyfin(v) {
    const [pl, st] = await Promise.all([api("/jellyfin/live-playlists"), api("/jellyfin/status")]);
    v.append(el("h2", {text: "Jellyfin / Jelly Leon"}), el("p", {text: t("m3u_help")}),
      el("pre", {text: `M3U:   ${pl.m3u}\nXMLTV: ${pl.xmltv}\n\nLibrary: ${st.library_path}`}),
      el("button", {text: t("refresh"), on: {click: async () => toast(JSON.stringify(await api("/jellyfin/publish", {body: {}})))}}));
  },
};

function planForm(id, plan) {
  plan = plan || {mode: "record_manual_only", quality_profile: "original", retention_days: 7, categories: [], windows: [],
    catchup_minutes: 60, max_daily_gb: 0, jellyfin_publish: true, enabled: true};
  const f = el("form", {class: "card"});
  const mode = el("select", {id: "pl-mode"}, MODES.map(m => el("option", {value: m, text: m, selected: m === plan.mode})));
  const qual = el("select", {id: "pl-q"}, QUAL.map(m => el("option", {value: m, text: m, selected: m === plan.quality_profile})));
  const ret = el("input", {id: "pl-r", type: "number", min: 0, value: plan.retention_days});
  const cats = el("input", {id: "pl-c", value: (plan.categories || []).join(", ")});
  const wins = el("input", {id: "pl-w", size: 60, value: JSON.stringify(plan.windows || [])});
  const cu = el("input", {id: "pl-cu", type: "number", min: 1, value: plan.catchup_minutes});
  const gb = el("input", {id: "pl-gb", type: "number", min: 0, step: "0.5", value: plan.max_daily_gb});
  const jf = el("input", {id: "pl-jf", type: "checkbox", checked: plan.jellyfin_publish});
  f.append(el("h3", {text: t("plan") + (plan.status ? " · " + plan.status : "")}),
    el("label", {for: "pl-mode", text: t("mode")}), mode, el("label", {for: "pl-q", text: t("quality")}), qual,
    el("label", {for: "pl-r", text: t("retention")}), ret, el("label", {for: "pl-c", text: t("categories")}), cats,
    el("label", {for: "pl-w", text: t("windows")}), wins, el("label", {for: "pl-cu", text: t("catchup")}), cu,
    el("label", {for: "pl-gb", text: t("maxgb")}), gb, el("label", {for: "pl-jf", text: t("jf")}), jf,
    el("p", {}, el("button", {class: "primary", type: "submit", text: t("save")})));
  f.addEventListener("submit", async e => {
    e.preventDefault();
    const r = await api(`/channels/${id}/plan`, {method: "PUT", body: {mode: mode.value, quality_profile: qual.value,
      retention_days: +ret.value, categories: cats.value.split(",").map(s => s.trim()).filter(Boolean),
      windows: JSON.parse(wins.value || "[]"), catchup_minutes: +cu.value, max_daily_gb: +gb.value, jellyfin_publish: jf.checked}});
    toast(`${t("save")} ✓ ${JSON.stringify(r.jobs)}`);
  });
  return f;
}

function recTable(recs) {
  const act = (j, a) => el("button", {text: t(a), on: {click: async () => {
    await api(a === "cancel" ? `/recordings/${j.id}` : `/recordings/${j.id}/${a}`, {method: a === "cancel" ? "DELETE" : "POST"}); route(); }}});
  return el("table", {}, el("thead", {}, el("tr", {}, [t("channel"), t("title"), t("start"), t("end"), t("status"), "", t("actions")].map(h => el("th", {text: h})))),
    el("tbody", {}, recs.map(j => el("tr", {}, el("td", {text: j.channel_id}), el("td", {text: j.title}), el("td", {text: fmt(j.start_at)}),
      el("td", {text: fmt(j.end_at)}), el("td", {}, badge(j.status)), el("td", {}, j.completeness ? badge(j.completeness) : ""),
      el("td", {}, j.status === "recording" ? [act(j, "pause"), act(j, "stop")] : j.status === "paused" ? [act(j, "resume"), act(j, "stop")]
        : j.status === "queued" ? act(j, "cancel") : "")))));
}

function renderStart(out, r) {
  out.replaceChildren(el("h3", {text: r.status === "dry_run" ? t("dry") : r.status}));
  if (r.ambiguous?.length) out.append(el("p", {class: "ambiguous", text: t("ambiguous")}),
    ...r.ambiguous.map(a => el("p", {}, `“${a.input}”: `, a.options.map(o => el("button", {text: o.name,
      on: {click: async () => { await api("/auto/start", {body: {channels: [o.id], plan_mode: r.plan_mode}}); toast(o.name + " ✓"); }}})))));
  if (r.unknown?.length) out.append(el("p", {class: "unknown", text: `${t("unknown")}: ${r.unknown.join(", ")}`}));
  const prev = r.plan_preview?.channels;
  out.append(el("table", {}, el("tbody", {}, (r.source_resolution || []).map(s => {
    const p = prev?.find(x => x.channel_id === s.channel_id);
    return el("tr", {}, el("td", {text: s.channel_id}), el("td", {text: s.best ? `${s.best.title || ""} (${(s.best.score ?? 0).toFixed(2)})` : "geen bron / no source"}),
      el("td", {text: `fallbacks: ${s.fallbacks}`}), el("td", {text: p ? `${p.recordings} rec · ${p.estimated_storage_gb} GB` : ""}));
  }))), el("details", {}, el("summary", {text: "JSON"}), el("pre", {text: JSON.stringify(r, null, 1)})));
}

async function renderDesired(v) {
  const rows = (await api("/desired-channels")).filter(r => r.status === "ambiguous" && r.active);
  if (!rows.length) return;
  v.append(el("h3", {class: "ambiguous", text: t("ambiguous")}), ...rows.map(r => el("p", {}, `“${r.requested_name}”: `,
    r.options.map(o => el("button", {text: o.name, on: {click: async () => {
      await api(`/desired-channels/${r.id}`, {method: "PUT", body: {channel_id: o.id}});
      await api("/auto/start", {body: {channels: [o.id]}}); route(); }}})))));
}

async function route() {
  if (!token) return showLogin();
  $("#login").hidden = true; $("#nav").hidden = false;
  const [name, arg] = (location.hash.slice(1) || "start").split("/");
  document.querySelectorAll("#nav button").forEach(b => b.dataset.view === name ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  const v = el("div");
  try { await (views[name] || views.start)(v, arg); } catch (e) { v.append(el("p", {class: "failed", text: String(e.message || e)})); }
  $("#view").replaceChildren(v);
}

$("#nav").addEventListener("click", e => { if (e.target.dataset.view) location.hash = e.target.dataset.view; });
$("#login-form").addEventListener("submit", e => { e.preventDefault(); token = $("#token").value.trim();
  sessionStorage.setItem("leontv.token", token); route(); });
$("#logout").addEventListener("click", logout);
$("#lang").addEventListener("click", () => { lang = lang === "nl" ? "en" : "nl"; localStorage.setItem("leontv.lang", lang); applyLang(); route(); });
window.addEventListener("hashchange", route);
applyLang(); route();
