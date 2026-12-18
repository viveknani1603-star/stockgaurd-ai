"use strict";
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const inr = n => "\u20B9" + Math.round(n || 0).toLocaleString("en-IN");
const LBL = {PHANTOM:"Phantom",MISPLACED:"Misplaced",DELISTED:"Delisted",DATA_ISSUE:"Data issue",NORMAL:"Normal"};
const SLBL = {none:"Not assigned",pending:"Pending",in_progress:"In progress",completed:"Completed"};
let META = null, ME = null, SB = null, TOK = null, CFGUI = null, charts = [];
async function api(p, o) {
  const h = {"Content-Type": "application/json"};
  if (TOK) h.Authorization = "Bearer " + TOK;
  const r = await fetch("/api" + p, {headers: h, ...o});
  let b = null; try { b = await r.json(); } catch (e) {}
  if (r.status === 401) {
    TOK = null; ME = null;
    if (SB) { try { await SB.auth.signOut(); } catch (e) {} }
    showLogin(p === "/auth/me" ? "" : "Your session expired. Please sign in again.");
    throw new Error("__auth__");
  }
  if (!r.ok) { const d = b && b.detail; throw new Error(!d ? "Request failed (" + r.status + ")" : typeof d === "string" ? d : d.map(x => x.msg).join("; ")); }
  return b;
}
function toast(m) { const t = $("#toast"); t.textContent = m; t.classList.add("show"); clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove("show"), 2600); }
function chart(id, cfg) { const el = document.getElementById(id); if (el) charts.push(new Chart(el, cfg)); }
const badge = (p) => `<span class="badge ${p}">${LBL[p] || p}</span>`;
const sbadge = (s) => `<span class="badge ${s}">${SLBL[s] || s}</span>`;
function bar(score) { const c = score >= 70 ? "" : score >= 40 ? "m" : "l"; return `<div class="bar ${c}"><span class="t"><i style="width:${score}%"></i></span><b>${Math.round(score)}</b></div>`; }
const view = h => { $("#view").innerHTML = h; };

/* ---------- Dashboard ---------- */
async function dashboard() {
  const d = await api("/dashboard"), k = d.kpi, ds = d.data_status || {};
  const kp = (n, l, hot) => `<div class="kpi ${hot ? "hot" : ""}"><b>${n}</b><span>${l}</span></div>`;
  view(`<h1>Executive dashboard</h1><p class="sub">Where shelves may be empty while the system shows stock, and what stores should check first.</p>
  <div class="kpis">${kp(k.stores, "Stores")}${kp(k.pairs, "Store-product pairs monitored")}${kp(k.open_high, "High-risk, not yet resolved", 1)}
  ${kp(k.open_inspections, "Inspections open")}${kp(k.completed, "Inspections completed")}${kp(k.confirmed + " / " + k.false_alarms, "Confirmed / false alarms")}</div>
  <div class="grid g3"><div class="card"><h2>Products with sales gone quiet while stock shows positive (last 30 days)</h2><div class="cv"><canvas id="c-trend"></canvas></div>
  <p class="muted">Counts products with 3 or more zero-sales days in a row and recorded stock above zero. An indicator, not a confirmed count.</p></div>
  <div class="card"><h2>Risk levels</h2><div class="cv"><canvas id="c-dist"></canvas></div><p class="muted">${k.delisted} delisted and ${k.data_issues} data-issue items are excluded.</p></div></div>
  <div class="grid g2" style="margin-top:16px"><div class="card"><h2>Stores compared</h2><div class="cv"><canvas id="c-store"></canvas></div></div>
  <div class="card"><h2>Highest-risk alerts</h2><div class="scroll"><table><thead><tr><th>Product</th><th>Store</th><th>Type</th><th>Risk</th></tr></thead><tbody>
  ${d.alerts.map(a => `<tr class="row" data-go="#/product/${a.store_id}/${a.sku}"><td>${esc(a.product_name)}</td><td>${esc(a.store_name)}</td><td>${badge(a.prediction)}</td><td>${bar(a.risk_score)}</td></tr>`).join("")}
  </tbody></table></div><p style="margin:12px 0 0"><a href="#/inspect">Open the Inspection Centre</a></p></div></div>
  <div class="card" style="margin-top:16px"><h2>Data freshness</h2><dl class="kv"><dt>Data as of</dt><dd>${esc(ds.as_of || "\u2014")}</dd>
  <dt>Latest imported record date</dt><dd>${esc(ds.latest_record_date || "no imports yet")}</dd>
  <dt>Last import</dt><dd>${ds.last_import_at ? esc(ds.last_import_at) : "never"}</dd>
  <dt>Last AI analysis</dt><dd>${ds.last_analysis_at ? esc(ds.last_analysis_at) : "not run yet"}</dd></dl>
  ${ds.warnings && ds.warnings.length ? `<ul class="reasons">${ds.warnings.map(w => `<li>${esc(w)}</li>`).join("")}</ul>` : '<p class="muted">No missing-data warnings for your stores right now.</p>'}
  <p style="margin:10px 0 0"><a href="#/datamanage">Open Data Management</a></p></div>`);
  chart("c-trend", {type:"line", data:{labels:d.trend.dates.map(x => x.slice(5)), datasets:[{data:d.trend.values, borderColor:"#16212C", backgroundColor:"rgba(22,33,44,.08)", fill:true, tension:.25, pointRadius:0}]}, options:{maintainAspectRatio:false, plugins:{legend:{display:false}}, scales:{y:{beginAtZero:true, ticks:{precision:0}}}}});
  chart("c-dist", {type:"doughnut", data:{labels:["High","Medium","Low"], datasets:[{data:[d.distribution.High, d.distribution.Medium, d.distribution.Low], backgroundColor:["#B3261E","#C98A1B","#1E7A4D"]}]}, options:{maintainAspectRatio:false, plugins:{legend:{position:"bottom"}}}});
  chart("c-store", {type:"bar", data:{labels:d.stores.map(s => s.name), datasets:[{label:"High-risk, unresolved", data:d.stores.map(s => s.open_high), backgroundColor:"#B3261E"}, {label:"Open inspections", data:d.stores.map(s => s.open_inspections), backgroundColor:"#2A62A8"}]}, options:{maintainAspectRatio:false, scales:{y:{beginAtZero:true, ticks:{precision:0}}}, plugins:{legend:{position:"bottom"}}}});
}

/* ---------- Inspection Centre ---------- */
const F = {q:"", store:"", prediction:"SUSPECTS", min_risk:"0", status:"", sort:"risk", order:"desc"};
async function inspect() {
  if (!META.stores) META.stores = await api("/stores");
  const opt = (v, l, cur) => `<option value="${v}" ${cur == v ? "selected" : ""}>${l}</option>`;
  view(`<h1>AI Inspection Centre</h1><p class="sub">Products ranked by how unlikely their recent sales silence is, given their own history. Start at the top.</p>
  <div class="filters"><div><label for="f-q">Search</label><input id="f-q" type="search" placeholder="Product, SKU or store" value="${esc(F.q)}"></div>
  <div><label for="f-store">Store</label><select id="f-store">${opt("", "All stores", F.store)}${META.stores.map(s => opt(s.store_id, s.name, F.store)).join("")}</select></div>
  <div><label for="f-pred">Type</label><select id="f-pred">${opt("SUSPECTS", "All needing attention", F.prediction)}${opt("PHANTOM", "Phantom", F.prediction)}${opt("MISPLACED", "Misplaced", F.prediction)}${opt("DELISTED", "Delisted (decoys)", F.prediction)}${opt("DATA_ISSUE", "Data issue", F.prediction)}${opt("NORMAL", "Normal", F.prediction)}</select></div>
  <div><label for="f-min">Minimum risk</label><select id="f-min">${opt("0", "Any", F.min_risk)}${opt("40", "Medium and above (40+)", F.min_risk)}${opt("70", "High only (70+)", F.min_risk)}</select></div>
  <div><label for="f-st">Inspection</label><select id="f-st">${opt("", "Any", F.status)}${["none","pending","in_progress","completed"].map(s => opt(s, SLBL[s], F.status)).join("")}</select></div>
  <div><label for="f-sort">Sort by</label><select id="f-sort">${opt("risk", "Risk score", F.sort)}${opt("confidence", "Confidence", F.sort)}${opt("revenue", "Sales at risk per day", F.sort)}${opt("name", "Product name", F.sort)}${opt("store", "Store", F.sort)}</select></div>
  <div><label for="f-ord">Order</label><select id="f-ord">${opt("desc", "High to low", F.order)}${opt("asc", "Low to high", F.order)}</select></div>
  <button id="f-reset">Reset filters</button></div><div id="list"></div>`);
  const bind = (id, key, ev = "change") => $(id).addEventListener(ev, e => { F[key] = e.target.value; loadList(); });
  bind("#f-store", "store"); bind("#f-pred", "prediction"); bind("#f-min", "min_risk"); bind("#f-st", "status"); bind("#f-sort", "sort"); bind("#f-ord", "order");
  let t; $("#f-q").addEventListener("input", e => { clearTimeout(t); t = setTimeout(() => { F.q = e.target.value; loadList(); }, 250); });
  $("#f-reset").onclick = () => { Object.assign(F, {q:"", store:"", prediction:"SUSPECTS", min_risk:"0", status:"", sort:"risk", order:"desc"}); inspect(); };
  await loadList();
}
async function loadList() {
  const box = $("#list"); box.innerHTML = '<div class="state">Loading\u2026</div>';
  try {
    const p = new URLSearchParams(F), r = await api("/flags?" + p);
    if (!r.items.length) { box.innerHTML = '<div class="state">No products match these filters. Reset the filters or lower the minimum risk.</div>'; return; }
    box.innerHTML = `<p class="muted">${r.total} products</p><div class="card scroll" style="padding:0"><table><thead><tr><th>#</th><th>Product</th><th>Store</th><th>Type</th><th>Risk</th><th>Confidence</th><th>Main reason</th><th>Inspection</th></tr></thead><tbody>
    ${r.items.map((f, i) => `<tr class="row" data-go="#/product/${f.store_id}/${f.sku}"><td>${i + 1}</td><td><b>${esc(f.product_name)}</b><br><span class="muted">${esc(f.sku)}</span></td><td>${esc(f.store_name)}</td><td>${badge(f.prediction)}</td><td>${bar(f.risk_score)}</td>
    <td>${f.confidence_label}</td><td style="max-width:360px">${esc(f.reasons[0] || "")}</td><td>${sbadge(f.inspection_status)}${f.inspection_status === "none" && ["PHANTOM","MISPLACED"].includes(f.prediction) && ME && ME.role !== "store_employee" ? `<br><button class="sm pri" data-assign="${f.store_id}|${f.sku}|${esc(f.product_name)}">Assign</button>` : ""}</td></tr>`).join("")}</tbody></table></div>`;
  } catch (e) { if (e.message === "__auth__") return; box.innerHTML = `<div class="state">Could not load products: ${esc(e.message)}</div>`; }
}

/* ---------- Product investigation ---------- */
async function product(store, sku) {
  const d = await api(`/products/${encodeURIComponent(store)}/${encodeURIComponent(sku)}`), f = d.flag, s = d.series;
  const sc = d.scenario[0];
  view(`<div class="crumb"><a href="#/inspect">Inspection Centre</a> / ${esc(f.product_name)}</div>
  <h1>${esc(f.product_name)} <span class="muted">at ${esc(f.store_name)}</span></h1>
  <p class="sub">${badge(f.prediction)} Risk ${Math.round(f.risk_score)} (${f.level}) \u00B7 Confidence ${f.confidence_label} \u00B7 Inspection: ${sbadge(f.inspection_status)}</p>
  ${META.is_demo ? '<div class="note"><b>DEMO DATA.</b> This record is synthetic and for demonstration only.</div>' : ""}
  <div class="grid g3"><div class="card"><h2>Sales and recorded stock, last 90 days</h2><div class="cv" style="height:300px"><canvas id="c-prod"></canvas></div>
  <p class="muted">Bars are units sold (saffron bars = promotion days). The line is stock the system believes is on hand. Gaps mean the feed sent no value.</p></div>
  <div class="card"><h2>Why this was flagged</h2><ul class="reasons">${f.reasons.map(r => `<li>${esc(r)}</li>`).join("")}</ul>
  <h3 style="margin-top:14px">Risk indicators</h3><dl class="kv"><dt>Quiet days in a row</dt><dd>${f.zero_run_days}</dd><dt>Typical units per day</dt><dd>${f.baseline_daily_units}</dd><dt>Expected units in quiet period</dt><dd>${f.expected_units_in_run}</dd>
  <dt>Sales at risk per day</dt><dd>${f.daily_revenue_at_risk ? inr(f.daily_revenue_at_risk) + " (estimate)" : "\u2014"}</dd><dt>Promotion days (90d)</dt><dd>${d.promo_days}</dd><dt>Festival days (90d)</dt><dd>${d.festival_days}</dd></dl>
  <p class="muted">Confidence reflects how much sales history supports the score. It is not a measured accuracy.</p></div></div>
  <div class="grid g2" style="margin-top:16px"><div class="card"><h2>What to do next</h2><p>${esc(nextStep(f))}</p><div id="act"></div></div>
  <div class="card"><h2>Investigation history</h2>${d.history.length ? `<table><thead><tr><th>Status</th><th>Assigned to</th><th>Outcome</th><th>Notes</th></tr></thead><tbody>${d.history.map(h => `<tr><td>${sbadge(h.status)}<br><span class="muted">${esc(h.updated_at.slice(0, 10))}</span></td><td>${esc(h.assignee)}</td><td>${esc(h.outcome_label || "\u2014")}</td><td>${esc(h.notes)}</td></tr>`).join("")}</tbody></table>` : '<div class="state">No inspections yet for this product.</div>'}</div></div>
  ${sc ? `<div class="card" style="margin-top:16px"><h2>Scenario: ${esc(sc.title)}</h2><p>${esc(sc.what_happened)}</p></div>` : ""}`);
  const cur = d.history[0], open = cur && cur.status !== "completed";
  $("#act").innerHTML = open ? `<button class="pri" data-edit='${esc(JSON.stringify(cur))}'>Update inspection</button>`
    : ["PHANTOM", "MISPLACED"].includes(f.prediction) ? (ME && ME.role !== "store_employee" ? `<button class="pri" data-assign="${f.store_id}|${f.sku}|${esc(f.product_name)}">Assign inspection</button>` : '<span class="muted">Ask your store manager to assign this inspection.</span>') : '<span class="muted">No inspection is needed for this item.</span>';
  chart("c-prod", {data:{labels:s.map(x => x.date.slice(5)), datasets:[
    {type:"bar", label:"Units sold", data:s.map(x => x.sales), backgroundColor:s.map(x => x.promo ? "#E8901C" : "#2A62A8"), yAxisID:"y"},
    {type:"line", label:"Recorded stock", data:s.map(x => x.on_hand), borderColor:"#16212C", stepped:true, pointRadius:0, yAxisID:"y1"}]},
    options:{maintainAspectRatio:false, interaction:{mode:"index", intersect:false}, scales:{y:{beginAtZero:true, title:{display:true, text:"Units sold"}}, y1:{position:"right", beginAtZero:true, grid:{drawOnChartArea:false}, title:{display:true, text:"Stock"}}, x:{ticks:{maxTicksLimit:12}}}, plugins:{legend:{position:"bottom"}}}});
}
function nextStep(f) {
  return {PHANTOM:"Check the shelf and the backroom. If the shelf is empty and stock is found, restock it. If nothing is found, report the stock record as wrong.",
    MISPLACED:"Check the backroom and nearby aisles for recently delivered stock before marking the shelf empty.",
    DELISTED:"No shelf check needed. An empty shelf is expected. Ask head office to clear the leftover stock record.",
    DATA_ISSUE:"Raise a ticket for the store's inventory feed. Shelf risk cannot be judged until it is fixed.",
    NORMAL:"No action needed. Sales are consistent with normal behaviour."}[f.prediction];
}

/* ---------- Stores ---------- */
async function stores() {
  const s = await api("/stores");
  view(`<h1>Store intelligence</h1><p class="sub">Compare stores by unresolved risk and inspection backlog.</p><div class="card scroll"><table><thead><tr><th>Store</th><th>High-risk, unresolved</th><th>Suspected items</th><th>Open inspections</th><th>Feed</th></tr></thead><tbody>
  ${s.map(x => `<tr class="row" data-go="#/stores/${x.store_id}"><td><b>${esc(x.name)}</b></td><td>${x.open_high}</td><td>${x.suspects}</td><td>${x.open_inspections}</td><td>${x.data_issue ? '<span class="badge DATA_ISSUE">Feed problem</span>' : "OK"}</td></tr>`).join("")}</tbody></table></div>
  <div class="card" style="margin-top:16px"><h2>Compare stores</h2><div class="cv"><canvas id="c-st2"></canvas></div></div>`);
  chart("c-st2", {type:"bar", data:{labels:s.map(x => x.name), datasets:[{label:"Suspected items", data:s.map(x => x.suspects), backgroundColor:"#B3261E"}, {label:"Open inspections", data:s.map(x => x.open_inspections), backgroundColor:"#2A62A8"}]}, options:{maintainAspectRatio:false, scales:{y:{beginAtZero:true, ticks:{precision:0}}}, plugins:{legend:{position:"bottom"}}}});
}
async function storeDetail(id) {
  const d = await api("/stores/" + encodeURIComponent(id)), sm = d.summary;
  view(`<div class="crumb"><a href="#/stores">Store Intelligence</a> / ${esc(d.name)}</div><h1>${esc(d.name)}</h1>
  ${sm.data_issue ? '<div class="note">This store\'s inventory feed looks broken, so its shelf risk cannot be judged until the feed is fixed.</div>' : ""}
  <div class="kpis"><div class="kpi hot"><b>${sm.open_high}</b><span>High-risk, unresolved</span></div><div class="kpi"><b>${sm.suspects}</b><span>Suspected items</span></div><div class="kpi"><b>${sm.open_inspections}</b><span>Inspection backlog</span></div></div>
  <div class="card"><h2>Products needing attention</h2>${d.flags.filter(f => f.prediction !== "DATA_ISSUE").length ? `<div class="scroll"><table><thead><tr><th>Product</th><th>Type</th><th>Risk</th><th>Inspection</th></tr></thead><tbody>${d.flags.filter(f => f.prediction !== "DATA_ISSUE").map(f => `<tr class="row" data-go="#/product/${f.store_id}/${f.sku}"><td>${esc(f.product_name)}</td><td>${badge(f.prediction)}</td><td>${bar(f.risk_score)}</td><td>${sbadge(f.inspection_status)}</td></tr>`).join("")}</tbody></table></div>` : '<div class="state">Nothing needs attention here right now.</div>'}</div>
  <div class="card" style="margin-top:16px"><h2>Inspection backlog</h2>${d.backlog.length ? `<table><thead><tr><th>Product</th><th>Status</th><th>Assigned to</th></tr></thead><tbody>${d.backlog.map(i => `<tr><td>${esc(i.product_name)}</td><td>${sbadge(i.status)}</td><td>${esc(i.assignee)}</td></tr>`).join("")}</tbody></table>` : '<div class="state">No open inspections.</div>'}</div>`);
}

/* ---------- Inspections list ---------- */
let ISF = "";
async function inspections() {
  const rows = await api("/inspections" + (ISF ? "?status=" + ISF : ""));
  view(`<h1>Inspections</h1><p class="sub">Track every physical check from assignment to outcome. Completing one updates the dashboard.</p>
  <div class="filters"><div><label for="is-f">Show</label><select id="is-f">${["", "pending", "in_progress", "completed"].map(s => `<option value="${s}" ${ISF === s ? "selected" : ""}>${s ? SLBL[s] : "All"}</option>`).join("")}</select></div></div>
  ${rows.length ? `<div class="card scroll" style="padding:0"><table><thead><tr><th>Product</th><th>Store</th><th>Status</th><th>Assigned to</th><th>Outcome</th><th>Notes</th><th></th></tr></thead><tbody>${rows.map(i => `<tr><td><a href="#/product/${i.store_id}/${i.sku}">${esc(i.product_name)}</a></td><td>${esc(i.store_name)}</td><td>${sbadge(i.status)}</td><td>${esc(i.assignee)}</td><td>${esc(i.outcome_label || "\u2014")}</td><td style="max-width:260px">${esc(i.notes)}</td><td><button class="sm" data-edit='${esc(JSON.stringify(i))}'>Update</button></td></tr>`).join("")}</tbody></table></div>` : '<div class="state">No inspections yet. Assign one from the Inspection Centre.</div>'}`);
  $("#is-f").onchange = e => { ISF = e.target.value; inspections(); };
}

/* ---------- Scenarios ---------- */
async function scenarios() {
  const r = await api("/scenarios");
  view(`<h1>Retail scenarios</h1><p class="sub">Eight realistic situations and how StockGuard treats each one. The live result is computed by the risk engine.</p>
  ${META.is_demo ? '<div class="note"><b>DEMO DATA.</b> These records are synthetic.</div>' : ""}
  <div class="grid g2">${r.map(x => `<div class="card"><h2>${esc(x.title)}</h2><p><b>What happened.</b> ${esc(x.what_happened)}</p><p><b>Signals available.</b> ${esc(x.signals)}</p><p><b>System decision.</b> ${esc(x.system_decision)}</p><p><b>Employee next step.</b> ${esc(x.employee_action)}</p>
  ${x.live ? `<p>Live result: ${badge(x.live.prediction)} risk ${Math.round(x.live.risk_score)} \u00B7 <a href="#/product/${x.link_store}/${x.sku}">Open investigation</a></p>` : ""}</div>`).join("")}</div>`);
}

/* ---------- Impact ---------- */
const IMP = {minutes:12, hourly_cost:250, recovery:0.5, horizon_days:7, min_level:"High"};
async function impact() {
  const r = await api("/impact?" + new URLSearchParams(IMP));
  const kp = (n, l) => `<div class="kpi"><b>${n}</b><span>${l}</span></div>`;
  view(`<h1>Business impact (estimate)</h1><p class="sub">${esc(r.disclaimer)}</p>
  <div class="card" style="margin-bottom:16px"><div class="filters" style="margin:0"><div><label for="i-m">Minutes per inspection</label><input id="i-m" type="number" min="1" max="240" value="${IMP.minutes}"></div>
  <div><label for="i-c">Staff cost per hour (INR)</label><input id="i-c" type="number" min="0" max="5000" value="${IMP.hourly_cost}"></div>
  <div><label for="i-r">Share recoverable (0 to 1)</label><input id="i-r" type="number" min="0" max="1" step="0.1" value="${IMP.recovery}"></div>
  <div><label for="i-h">Days to estimate</label><input id="i-h" type="number" min="1" max="30" value="${IMP.horizon_days}"></div>
  <div><label for="i-l">Include</label><select id="i-l"><option ${IMP.min_level === "High" ? "selected" : ""}>High</option><option ${IMP.min_level === "Medium" ? "selected" : ""} value="Medium">Medium and High</option></select></div><button class="pri" id="i-go">Recalculate</button></div><div class="err" id="i-err"></div></div>
  <div class="kpis">${kp(r.inspections, "Inspections to do")}${kp(r.hours + " h", "Inspection workload")}${kp(inr(r.inspection_cost), "Staff time cost")}${kp(inr(r.daily_sales_at_risk), "Sales at risk per day")}${kp(inr(r.horizon_sales_at_risk), "Sales at risk over " + IMP.horizon_days + " days")}${kp(inr(r.recoverable), "Possibly recoverable")}</div>
  <div class="card"><h2>Assumptions</h2><ul class="reasons">${r.assumptions.map(a => `<li>${esc(a)}</li>`).join("")}</ul></div>`);
  $("#i-go").onclick = () => {
    const v = {minutes:+$("#i-m").value, hourly_cost:+$("#i-c").value, recovery:+$("#i-r").value, horizon_days:+$("#i-h").value};
    if (!(v.minutes >= 1 && v.minutes <= 240 && v.hourly_cost >= 0 && v.hourly_cost <= 5000 && v.recovery >= 0 && v.recovery <= 1 && v.horizon_days >= 1 && v.horizon_days <= 30)) { $("#i-err").textContent = "Check the values: minutes 1 to 240, cost 0 to 5000, share 0 to 1, days 1 to 30."; return; }
    Object.assign(IMP, v, {min_level:$("#i-l").value}); impact();
  };
}

/* ---------- Data and model ---------- */
async function dataPage() {
  const m = await api("/meta"), q = m.quality;
  if (!q || !("rows_total" in q)) {
    view(`<h1>Data and model</h1><div class="state">This page is for the regional admin only. Ask your admin for data-quality details.</div>`); return;
  }
  view(`<h1>Data and model</h1><p class="sub">What data is loaded and what the risk engine can and cannot do.</p>
  <div class="card" style="margin-bottom:16px"><h2>Data source</h2><dl class="kv"><dt>Source</dt><dd><span class="src ${m.is_demo ? "demo" : "official"}">${m.is_demo ? "DEMO DATA (synthetic)" : "OFFICIAL DATA"}</span></dd><dt>Date range</dt><dd>${q.date_from} to ${q.date_to}</dd>
  <dt>Rows loaded</dt><dd>${q.rows_total.toLocaleString()}</dd><dt>Store-product series</dt><dd>${q.series_count}</dd><dt>Missing sales values</dt><dd>${q.missing_sales_values} (kept as missing, never guessed)</dd><dt>Missing stock values</dt><dd>${q.missing_on_hand_values} (last known value carried forward)</dd>
  <dt>Duplicates removed</dt><dd>${q.duplicates_dropped}</dd><dt>Invalid dates removed</dt><dd>${q.bad_dates_dropped}</dd><dt>Negative values clipped</dt><dd>${q.negative_on_hand_clipped + q.negative_sales_clipped}</dd></dl>
  ${q.issues.length ? `<p class="muted">${q.issues.map(esc).join("; ")}</p>` : ""}</div>
  <div class="card"><h2>How the risk engine works</h2><ul class="reasons"><li>It learns each product's normal daily sales at each store from the previous 60 days, excluding promotion and festival days, and adjusts for weekdays.</li>
  <li>It measures how unlikely the current run of zero-sales days is while stock is recorded as positive. Promotions and festivals raise the expected sales, which makes silence more unusual.</li>
  <li>It adds weight when stock is frozen or rises with no delivery, and labels MISPLACED when a delivery arrived after stock was low but nothing sold.</li>
  <li>High risk is 70 or more. Medium is 40 to 69.</li></ul>
  <h3 style="margin-top:14px">Limits</h3><ul class="reasons"><li>This is a statistical baseline, not a trained model. No accuracy has been measured.</li><li>History alone cannot confirm what is on a physical shelf. Only an inspection can.</li>
  <li>MISPLACED is a hypothesis from delivery patterns. Products that sell less than 0.5 units a day are capped at a low score.</li><li>Weekday effects are simple. Local events and stock-outs caused by supply are not modelled.</li></ul></div>`);
}

/* ---------- Data management (daily ingestion) ---------- */
async function apiRaw(p, opts) {
  const h = {};
  if (TOK) h.Authorization = "Bearer " + TOK;
  const r = await fetch("/api" + p, {headers: h, ...opts});
  let b = null; try { b = await r.json(); } catch (e) {}
  if (r.status === 401) { showLogin("Your session expired. Please sign in again."); throw new Error("__auth__"); }
  if (!r.ok) throw new Error(b && b.detail ? b.detail : "Request failed (" + r.status + ")");
  return b;
}
async function dataMgmt() {
  const st = await api("/data/status");
  const stores = META.stores || await api("/stores");
  const isAdmin = ME && ME.role === "regional_admin";
  const lastImport = st.last_import, lastRun = st.last_analysis, job = st.last_job;
  const tile = (n, l) => `<div class="kpi"><b>${n}</b><span>${l}</span></div>`;
  const opt = (v, l, cur) => `<option value="${v}" ${cur === v ? "selected" : ""}>${l}</option>`;
  view(`<h1>Data Management</h1><p class="sub">Upload each store's daily sales and inventory file, preview it, then import. Imports never silently overwrite history; corrections are audited.</p>
  <div class="kpis">${tile(st.as_of || "\u2014", "Data as of")}${tile(st.latest_record_date || "none", "Latest imported record date")}${tile(st.imported_rows ?? 0, "Imported rows stored")}${tile(lastImport ? esc(lastImport.created_at.slice(0, 16).replace("T", " ")) : "never", "Last import")}${tile(lastRun ? esc(lastRun.finished_at.slice(0, 16).replace("T", " ")) : "not run", "Last AI analysis")}</div>
  ${st.warnings && st.warnings.length ? `<div class="note"><b>Warnings.</b><ul class="reasons">${st.warnings.map(w => `<li>${esc(w)}</li>`).join("")}</ul></div>` : ""}
  <div class="card" style="margin-top:16px"><h2>Upload daily data</h2>
  <div class="filters"><div><label for="dm-st">Store</label><select id="dm-st">${stores.map(s => opt(s.store_id, s.name, stores.length === 1 ? s.store_id : "")).join("")}</select></div>
  <div><label for="dm-d">Business date</label><input id="dm-d" type="date" value="${new Date().toISOString().slice(0, 10)}"></div>
  <div><label for="dm-f">File (CSV${window.supabase ? "; XLSX needs openpyxl on the server" : ""})</label><input id="dm-f" type="file" accept=".csv,.xlsx,.xls,text/csv"></div>
  <div><label for="dm-r">Correction mode</label><select id="dm-r">${opt("false", "Skip rows already imported", "false")}${opt("true", "Replace existing rows (audited)", "")}</select></div>
  <button id="dm-prev" class="pri">Preview</button><button id="dm-imp" class="pri" disabled>Import</button></div>
  <div id="dm-msg" class="err" role="alert"></div><div id="dm-out"></div></div>
  <div class="card" style="margin-top:16px"><h2>Import history</h2><div id="dm-batches"><div class="state">Loading\u2026</div></div></div>
  ${isAdmin ? `<div class="card" style="margin-top:16px"><h2>Daily AI job</h2><p class="muted">Last job: ${job ? esc(job.status) + " on " + esc(job.run_date) : "never run"}. The job validates stored records, reruns the risk engine and refreshes dashboards; it is idempotent per business date.</p>
  <div class="filters" style="margin:0"><button id="dm-job" class="pri">Run daily job now</button><button id="dm-jobf">Run again (force)</button></div><div id="dm-jobout" class="muted" style="margin-top:10px"></div><div id="dm-jobs"></div></div>` : ""}`);
  await loadBatches();
  if (isAdmin) await loadJobs();
  const file = () => $("#dm-f").files[0];
  const send = (kind, replace) => {
    const f = file();
    if (!f) { $("#dm-msg").textContent = "Choose a file first."; return null; }
    const q = `store_id=${encodeURIComponent($("#dm-st").value)}&business_date=${encodeURIComponent($("#dm-d").value)}&filename=${encodeURIComponent(f.name)}${replace ? "&replace=true" : ""}`;
    return apiRaw(`/data/${kind}?${q}`, {method: "POST", body: f});
  };
  $("#dm-prev").onclick = async () => {
    const btn = $("#dm-prev"); btn.disabled = true; btn.textContent = "Checking\u2026"; $("#dm-msg").textContent = ""; $("#dm-out").innerHTML = '<div class="state">Validating\u2026</div>';
    try {
      const p = await send("preview", false);
      const bad = p.rows_invalid, dup = p.already_imported;
      $("#dm-out").innerHTML = `<p class="muted">${p.rows_total} rows read \u00B7 ${p.rows_valid} valid \u00B7 ${bad} invalid \u00B7 ${dup} already imported for this store and date.</p>
      ${p.sample.length ? `<div class="scroll"><table><thead><tr><th>SKU</th><th>Date</th><th>Sales</th><th>Stock</th><th>Receipts</th><th>Promo</th><th>Festival</th></tr></thead><tbody>${p.sample.map(r => `<tr><td>${esc(r.sku)}</td><td>${esc(r.business_date)}</td><td>${r.sales ?? "missing"}</td><td>${r.on_hand ?? "missing"}</td><td>${r.receipts}</td><td>${r.promo}</td><td>${r.festival}</td></tr>`).join("")}</tbody></table></div>` : ""}
      ${p.errors.length ? `<h3 style="margin-top:12px">Problems found (first ${p.errors.length})</h3><div class="scroll"><table><thead><tr><th>Row</th><th>Problem</th></tr></thead><tbody>${p.errors.map(e => `<tr><td>${e.row_number}</td><td>${esc(e.problems.map(x => x[0] + ": " + x[1]).join("; "))}</td></tr>`).join("")}</tbody></table></div>` : '<div class="state">No validation problems in this file.</div>'}`;
      $("#dm-imp").disabled = p.rows_valid === 0;
      $("#dm-msg").textContent = p.rows_valid === 0 ? "No valid rows to import. Fix the problems above." : (bad || dup ? "Import will skip invalid and duplicate rows." : "");
    } catch (e) { if (e.message !== "__auth__") $("#dm-msg").textContent = e.message; $("#dm-out").innerHTML = ""; }
    btn.disabled = false; btn.textContent = "Preview";
  };
  $("#dm-imp").onclick = async () => {
    const btn = $("#dm-imp"); btn.disabled = true; btn.textContent = "Importing\u2026"; $("#dm-msg").textContent = "";
    try {
      const r = await send("import", $("#dm-r").value === "true");
      $("#dm-out").innerHTML = `<div class="state"><b>Import ${r.rows_valid > 0 ? "successful" : "recorded with no valid rows"}.</b> Batch ${r.batch_id}: ${r.rows_valid} rows stored, ${r.rows_invalid} invalid rows logged, ${r.duplicates_skipped} duplicates skipped, ${r.replaced} replaced (audited). AI analysis rerun: ${r.analysis.alerts} suspects from ${r.analysis.records_used} rows. Supabase mirror: ${esc(r.mirror)}.</div>`;
      toast("Import complete; dashboards refreshed");
      META = await api("/meta"); await dataMgmt();
    } catch (e) { if (e.message !== "__auth__") $("#dm-msg").textContent = e.message; btn.disabled = false; }
  };
}
async function loadBatches() {
  try {
    const rows = await api("/data/batches");
    $("#dm-batches").innerHTML = rows.length ? `<div class="scroll"><table><thead><tr><th>Batch</th><th>Store</th><th>Date</th><th>File</th><th>Valid/Invalid</th><th>Dupes skipped</th><th>Replaced</th><th>By</th><th>When</th><th></th></tr></thead><tbody>
    ${rows.map(b => `<tr><td>${b.id}</td><td>${esc(b.store_id)}</td><td>${esc(b.business_date)}</td><td>${esc(b.filename)}</td><td>${b.rows_valid}/${b.rows_invalid}</td><td>${b.duplicates_skipped}</td><td>${b.replaced}</td><td>${esc(b.created_by)}</td><td>${esc(b.created_at.slice(0, 16).replace("T", " "))}</td><td><button class="sm" data-errs="${b.id}">Errors</button></td></tr>`).join("")}</tbody></table></div>` : '<div class="state">No imports yet for your stores.</div>';
  } catch (e) { $("#dm-batches").innerHTML = `<div class="state">Could not load import history.</div>`; }
}
async function loadJobs() {
  try {
    const j = await api("/jobs/status");
    $("#dm-jobs").innerHTML = j.history.length ? `<div class="scroll" style="margin-top:12px"><table><thead><tr><th>Date</th><th>Status</th><th>Message</th><th>Finished</th></tr></thead><tbody>${j.history.map(r => `<tr><td>${esc(r.run_date)}</td><td>${esc(r.status)}</td><td>${esc(r.message)}</td><td>${esc((r.finished_at || "").slice(0, 16).replace("T", " "))}</td></tr>`).join("")}</tbody></table></div>` : '<div class="state">No job runs yet.</div>';
    $("#dm-job").onclick = async () => { await runJob(""); };
    $("#dm-jobf").onclick = async () => { await runJob("?force=true"); };
  } catch (e) { $("#dm-jobout").textContent = ""; }
}
async function runJob(q) {
  const out = $("#dm-jobout"); out.textContent = "Running the daily job\u2026";
  try {
    const r = await apiRaw("/jobs/run" + q, {method: "POST"});
    out.textContent = `Job ${r.status} for ${r.run_date}.` + (r.analysis ? ` Analysis used ${r.analysis.records_used} rows and produced ${r.analysis.alerts} suspects.` : "");
    await loadJobs();
  } catch (e) { if (e.message !== "__auth__") out.textContent = e.message; }
}
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-errs]"); if (!b) return;
  try {
    const r = await api(`/data/errors/${b.dataset.errs}`);
    const blob = new Blob([r.csv], {type: "text/csv"}), a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = `import-errors-batch-${b.dataset.errs}.csv`; a.click(); URL.revokeObjectURL(a.href);
    toast(r.errors.length ? `${r.errors.length} invalid rows were logged for this batch.` : "No invalid rows were logged for this batch.");
  } catch (x) { toast("Could not load the error report."); }
});

/* ---------- Dialog (assign / update) ---------- */
function openDlg(html, onSubmit) {
  const d = $("#dlg"); d.innerHTML = html + '<div class="err" id="d-err" role="alert"></div>';
  d.querySelector("form").addEventListener("submit", async e => {
    e.preventDefault(); const btn = d.querySelector("button.pri"); btn.disabled = true;
    try { await onSubmit(new FormData(e.target)); d.close(); route(); } catch (x) { if (x.message === "__auth__") { d.close(); return; } $("#d-err").textContent = x.message; btn.disabled = false; }
  });
  d.querySelector("[data-close]").onclick = () => d.close();
  d.showModal();
}
function assignDialog(store, sku, name) {
  openDlg(`<h2>Assign inspection</h2><p class="muted">${esc(name)}</p><form><div><label for="d-a">Assign to</label><input id="d-a" name="assignee" required minlength="2" maxlength="40" placeholder="Employee name"></div>
  <div><label for="d-n">Notes (optional)</label><textarea id="d-n" name="notes" maxlength="500"></textarea></div><div class="actions"><button type="button" data-close>Cancel</button><button class="pri">Assign inspection</button></div></form>`,
    async fd => { await api("/inspections", {method:"POST", body:JSON.stringify({store_id:store, sku, assignee:fd.get("assignee"), notes:fd.get("notes")})}); toast("Inspection assigned"); });
}
function editDialog(i) {
  const so = ["pending", "in_progress", "completed"].map(s => `<option value="${s}" ${i.status === s ? "selected" : ""}>${SLBL[s]}</option>`).join("");
  const oo = '<option value="">Choose outcome\u2026</option>' + Object.entries(META.outcomes).map(([k, v]) => `<option value="${k}" ${i.outcome === k ? "selected" : ""}>${esc(v)}</option>`).join("");
  openDlg(`<h2>Update inspection</h2><p class="muted">${esc(i.product_name)} at ${esc(i.store_name)}</p><form><div><label for="d-s">Status</label><select id="d-s" name="status">${so}</select></div>
  <div><label for="d-a">Assigned to</label><input id="d-a" name="assignee" required minlength="2" maxlength="40" value="${esc(i.assignee)}"></div>
  <div><label for="d-o">Physical outcome (required to complete)</label><select id="d-o" name="outcome">${oo}</select></div>
  <div><label for="d-n">Notes</label><textarea id="d-n" name="notes" maxlength="500">${esc(i.notes)}</textarea></div><div class="actions"><button type="button" data-close>Cancel</button><button class="pri">Save changes</button></div></form>`,
    async fd => { await api("/inspections/" + i.id, {method:"PATCH", body:JSON.stringify({status:fd.get("status"), assignee:fd.get("assignee"), outcome:fd.get("outcome") || null, notes:fd.get("notes")})}); toast("Inspection saved"); });
}

/* ---------- Router ---------- */
async function route() {
  charts.forEach(c => c.destroy()); charts = [];
  const [, name = "dashboard", a, b] = location.hash.slice(1).split("/");
  const isAdmin = ME && ME.role === "regional_admin";
  const canManageData = isAdmin || (ME && ME.role === "store_manager");
  if ((name === "impact" || name === "data") && !isAdmin) { view('<div class="state">This page is for the regional admin only.</div>'); return; }
  if (name === "datamanage" && !canManageData) { view('<div class="state">Data uploads are for store managers and admins. Ask your manager to import daily data.</div>'); return; }
  document.querySelectorAll("[data-nav]").forEach(l => l.classList.toggle("on", l.dataset.nav === (name === "product" ? "inspect" : name)));
  view('<div class="state">Loading\u2026</div>');
  try {
    if (name === "dashboard") await dashboard(); else if (name === "inspect") await inspect(); else if (name === "product") await product(a, b);
    else if (name === "stores") await (a ? storeDetail(a) : stores()); else if (name === "inspections") await inspections();
    else if (name === "scenarios") await scenarios(); else if (name === "impact") await impact(); else if (name === "data") await dataPage();
    else if (name === "datamanage") await dataMgmt();
    else view('<div class="state">Page not found. <a href="#/dashboard">Go to the dashboard</a></div>');
  } catch (e) { if (e.message === "__auth__") return; view(`<div class="state">Something went wrong: ${esc(e.message)}<br><br><button id="retry">Try again</button></div>`); $("#retry").onclick = route; }
  $("#view").focus({preventScroll:true});
}
document.addEventListener("click", e => {
  const a = e.target.closest("[data-assign]"); if (a) { e.stopPropagation(); const [s, k, n] = a.dataset.assign.split("|"); assignDialog(s, k, n); return; }
  const ed = e.target.closest("[data-edit]"); if (ed) { editDialog(JSON.parse(ed.dataset.edit)); return; }
  const g = e.target.closest("[data-go]"); if (g) location.hash = g.dataset.go;
});
window.addEventListener("hashchange", route);
function ensureSB() {
  if (SB) return true;
  if (!window.supabase || !CGUI || !CGUI.url || !CGUI.anon_key) return false;
  SB = window.supabase.createClient(CFGUI.url, CFGUI.anon_key);
  SB.auth.onAuthStateChange((ev, s) => {
    TOK = s && s.access_token || null;
    if (ev === "SIGNED_OUT") { ME = null; showLogin(); }
  });
  return true;
}
function showLogin(msg) {
  document.body.classList.add("locked"); charts.forEach(c => c.destroy()); charts = [];
  view(`<div class="card login"><h1>StockGuard AI</h1><p class="sub">Sign in with your work email and password.</p>
  <form id="lf" novalidate><div><label for="l-e">Email</label><input id="l-e" type="email" autocomplete="username" required maxlength="120" placeholder="you@company.com"></div>
  <div><label for="l-p">Password</label><div class="pw"><input id="l-p" type="password" autocomplete="current-password" required maxlength="128" placeholder="Your password"><button type="button" id="l-eye" aria-label="Show or hide password">Show</button></div></div>
  <div class="err" id="l-err" role="alert">${esc(msg || "")}</div><button class="pri" id="l-go" style="width:100%">Sign in</button></form>
  <p class="muted">Accounts and roles are managed by your administrator in Supabase.</p></div>`);
  const pw = $("#l-p"), eye = $("#l-eye");
  eye.onclick = () => { const show = pw.type === "password"; pw.type = show ? "text" : "password"; eye.textContent = show ? "Hide" : "Show"; pw.focus(); };
  $("#lf").onsubmit = async e => {
    e.preventDefault();
    const btn = $("#l-go"), err = $("#l-err"), email = $("#l-e").value.trim(), password = $("#l-p").value;
    err.textContent = "";
    if (!email) { err.textContent = "Enter your email address."; $("#l-e").focus(); return; }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) { err.textContent = "That email address does not look valid."; return; }
    if (!password) { err.textContent = "Enter your password."; $("#l-p").focus(); return; }
    if (!ensureSB()) { err.textContent = "Supabase is not configured for this server yet. Ask your administrator."; return; }
    btn.disabled = true; btn.textContent = "Signing in\u2026";
    try {
      const { error } = await SB.auth.signInWithPassword({ email, password });
      if (error) {
        err.textContent = /invalid login credentials/i.test(error.message) ? "Email or password is incorrect." :
          /email not confirmed/i.test(error.message) ? "Confirm your email address first (check your inbox)." : error.message;
        btn.disabled = false; btn.textContent = "Sign in"; return;
      }
      await boot(true);
    } catch (x) {
      err.textContent = "Could not reach Supabase. Check your connection and try again.";
      btn.disabled = false; btn.textContent = "Sign in";
    }
  };
}
async function boot(afterLogin) {
  document.body.classList.add("locked");
  let cfg; try { cfg = await fetch("/api/auth/config").then(r => r.json()); } catch (e) { cfg = null; }
  CFGUI = cfg || null;
  if (!window.supabase || !cfg || !cfg.configured) {
    showLogin("Supabase is not connected yet. Fill SUPABASE_URL, SUPABASE_ANON_KEY and SUPABASE_JWT_SECRET in .env, restart the server, then sign in.");
    return;
  }
  if (!ensureSB()) { showLogin("The Supabase library failed to load. Restart the server and refresh."); return; }
  const { data } = await SB.auth.getSession(); TOK = data && data.session && data.session.access_token || null;   // restore session after refresh
  let me; try { me = await api("/auth/me"); } catch (e) { return; }
  try { META = await api("/meta"); } catch (e) { if (e.message !== "__auth__") view('<div class="state">Cannot reach the server. Start it with the command in START_HERE.md, then refresh.</div>'); return; }
  document.body.classList.remove("locked");
  ME = me;
  const isAdmin = me.role === "regional_admin";
  document.querySelectorAll('[data-nav="impact"],[data-nav="data"]').forEach(a => { a.hidden = !isAdmin; });
  document.querySelectorAll('[data-nav="datamanage"]').forEach(a => { a.hidden = !(isAdmin || me.role === "store_manager"); });
  $("#who").textContent = me.display_name; $("#signout").hidden = false;
  $("#src").textContent = META.is_demo ? "DEMO DATA (synthetic)" : "OFFICIAL DATA"; $("#src").className = "src " + (META.is_demo ? "demo" : "official"); $("#asof").textContent = "Data as of " + META.as_of;
  if (afterLogin || !location.hash || location.hash === "#/" || location.hash === "#") {
    location.hash = {regional_admin: "#/dashboard", store_manager: "#/dashboard", store_employee: "#/inspections"}[me.role] || "#/dashboard";
  }
  route();
}
$("#signout").onclick = async () => { TOK = null; ME = null; try { if (SB) await SB.auth.signOut(); } catch (e) {} $("#signout").hidden = true; showLogin(); };
boot();
