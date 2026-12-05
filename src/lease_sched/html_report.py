"""Self-contained frosted-glass HTML report. No external URLs, fonts or scripts."""

from __future__ import annotations

import html
import json
from importlib import resources
from pathlib import Path

from .engine import LeaseResult
from .export import to_jsonable
from .model import Settings, parse_period, period_label
from .reports import maturity, rollforward, rollforward_total

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lease Schedules</title>
<style>
__CSS__
.disclaimer { font-size: 12px; color: var(--ink-2); margin-top: 6px }
.tests { display: flex; gap: 4px; flex-wrap: wrap }
.mini { font-size: 11px; color: var(--ink-3) }
td.acct { white-space: nowrap }
select.pick { font: inherit; font-size: 13px; color: var(--ink); background: var(--card-hi); border: 1px solid var(--glass-edge); border-radius: var(--r-pill); padding: 6px 12px }
</style>
</head>
<body>
<div class="room" aria-hidden="true"><i class="panel"></i><i class="window"></i><i class="tower"></i><i class="tower b"></i><i class="sign"></i><i class="lamp"></i><i class="sofa"></i><i class="plant"></i><i class="table"></i></div>
<div class="app">
  <header class="bar glass">
    <div class="who" data-tip="who" tabindex="0"><b>LS</b><span>lease-sched</span></div>
    <div class="mid"><span class="orb" aria-hidden="true"></span>__ENTITY__, lease schedules through __PERIOD__</div>
    <span class="chip" data-tip="data" tabindex="0">__STANDARD__, synthetic data</span>
  </header>
  <main class="stage glass" id="stage"></main>
</div>
<nav class="dock glass" aria-label="Views">
  <button type="button" data-view="overview">Overview</button>
  <button type="button" data-view="leases">Leases</button>
  <button type="button" data-view="schedule">Schedule</button>
  <button type="button" data-view="maturity">Maturity</button>
  <button type="button" data-view="rollforward">Roll-forward</button>
  <button type="button" data-view="entries">Entries</button>
  <button type="button" data-view="method">Method</button>
</nav>
<div class="tip" id="tip" role="tooltip"></div>
<script id="data" type="application/json">__DATA__</script>
<script>
const DATA = JSON.parse(document.getElementById("data").textContent);
const TIPS = {
  who: `<span class="t">lease-sched</span>Lease accounting schedules for small companies and bookkeepers. A calculator, not accounting advice.`,
  data: `<span class="t">Where the numbers come from</span>A synthetic lease register (made-up leases, no real companies) run through the schedule engine.`,
  liab: `<span class="t">Lease liability</span>Present value of the payments still owed, discounted monthly at the lease's rate.`,
  rou: `<span class="t">Right-of-use asset</span>Starts at liability + initial direct costs + prepaid rent - incentives, then runs down to zero over the term.`,
  cost: `<span class="t">Lease cost, last 12 months</span>Finance interest + ROU amortization + straight-line operating cost + exempt lease cost, less gains, for the 12 months ending at the report period.`,
  wa: `<span class="t">Weighted averages</span>Remaining term and discount rate weighted by each lease's liability at period end. Other weightings exist; this is the convention used here.`,
  mat: `<span class="t">Maturity analysis</span>Undiscounted payments still owed, by year after the period end. Total less imputed interest equals the liability on the balance sheet.`,
  bar: `<span class="t">Chart</span>Bar = lease liability at period end. Dark tick = ROU asset. Operating leases with free rent or incentives often carry an ROU asset below the liability.`,
  tests: `<span class="t">ASC 842 tests</span>T = transfer of ownership, P = purchase option reasonably certain, L = major part of economic life, V = substantially all of fair value, S = specialized asset. The 75% and 90% cut-offs are common practice thresholds set in the TOML, not rules.`
};
const stage = document.getElementById("stage"), tip = document.getElementById("tip");
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const info = key => `<span class="i" data-tip="${key}" tabindex="0" aria-label="What does this mean?">?</span>`;
const money = v => v == null ? "" : Number(v).toLocaleString("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2});
const k = v => v == null ? "" : Math.abs(v) >= 1e6 ? (v / 1e6).toFixed(2) + "M" : Math.abs(v) >= 1e3 ? (v / 1e3).toFixed(1) + "k" : Number(v).toFixed(0);
const D = DATA.disclosures, S = DATA.summary;
const modelPill = m => `<span class="pill ${m === "finance" ? "warn" : m === "operating" ? "good" : "flat"}">${esc(m)}</span>`;

function tiles() {
  const op = D.operating, fi = D.finance, cost = D.lease_cost_12m;
  return `<div class="tiles">
    <div class="card lift tile solid"><span class="lbl">Lease liability ${info("liab")}</span><span class="big num">${k(op.lease_liability + fi.lease_liability)}</span><span class="note">${money(op.liability_current + fi.liability_current)} current</span></div>
    <div class="card lift tile"><span class="lbl">ROU assets ${info("rou")}</span><span class="big num">${k(op.rou_asset + fi.rou_asset)}</span><span class="pill flat">${op.leases + fi.leases} leases on balance sheet</span></div>
    <div class="card lift tile"><span class="lbl">Lease cost, 12 months ${info("cost")}</span><span class="big num">${k(cost.total_lease_cost)}</span><span class="pill flat">${esc(D.twelve_months_from)} to ${esc(D.period_end)}</span></div>
    <div class="card lift tile"><span class="lbl">Avg rate, operating ${info("wa")}</span><span class="big num">${op.weighted_avg_discount_rate_pct ?? "-"}<small>%</small></span><span class="note">op. term ${op.weighted_avg_remaining_term_years ?? "-"} yrs, fin. ${fi.weighted_avg_remaining_term_years ?? "-"} yrs</span></div>
  </div>`;
}
function barChart() {
  const rows = DATA.leases.filter(l => l.liab_now > 0).sort((a, b) => b.liab_now - a.liab_now).slice(0, 14);
  const max = Math.max(1, ...rows.map(r => Math.max(r.liab_now, r.rou_now)));
  return `<div class="fc">${rows.map((r, i) => `<div class="row" data-f="${i}" tabindex="0" aria-label="${esc(r.lease_id)} liability ${money(r.liab_now)}">
      <div class="name">${esc(r.lease_id)} ${esc(r.description)}<small>${esc(r.asset_class)}, ${esc(r.model)}</small></div>
      <div class="ftrack"><i class="fill" style="width:${(r.liab_now / max * 100).toFixed(2)}%;--c:${r.model === "finance" ? "var(--warn)" : "var(--good)"}"></i><i class="base" style="left:${(r.rou_now / max * 100).toFixed(2)}%"></i></div>
      <div class="val num">${k(r.liab_now)} <span style="color:var(--ink-3)">ROU ${k(r.rou_now)}</span></div></div>`).join("")}</div>`;
}
let CHART_ROWS = [];
function overview() {
  CHART_ROWS = DATA.leases.filter(l => l.liab_now > 0).sort((a, b) => b.liab_now - a.liab_now).slice(0, 14);
  return `<div class="head"><div><h1>Lease schedules at ${esc(S.period)}</h1>
    <p class="sub">${S.lease_count} leases under ${esc(S.standard_label)}: ${S.by_model.operating} operating, ${S.by_model.finance} finance, ${S.by_model.exempt} exempt. ${S.events} modification or termination events. Every journal entry balances and the maturity table ties to the liability.</p></div><span class="tag">${esc(S.standard_label)}</span></div>
  ${tiles()}
  <section class="card panel-card"><div class="row-head"><h2>Liability by lease ${info("bar")}</h2>
    <div class="legend"><span><i class="sw" style="--c:var(--good)"></i>Operating</span><span><i class="sw" style="--c:var(--warn)"></i>Finance</span><span><i class="tk"></i>ROU asset</span></div></div>
    ${barChart()}<p class="hint">Largest 14 leases by liability. Hover or tap a row for detail.</p></section>
  <p class="disclaimer">Not accounting advice. A calculator for schedules; it does not replace an accountant or auditor, and it does not judge lease term, discount rates or classification for you.</p>`;
}
function leases() {
  const t = l => Object.entries(l.tests).map(([key, v]) => `<span class="pill ${v ? "warn" : v === null ? "flat" : "flat"}" title="${esc(key)}">${key[0].toUpperCase()}${v === null ? "?" : v ? "" : "-"}</span>`).join("");
  return `<div class="head"><div><h1>Lease register and classification</h1><p class="sub">Model used for each lease, why, and the five ASC 842 tests. A question mark means the register had no input for that test.</p></div></div>
  <section class="card panel-card solid-read"><h2>Leases ${info("tests")}</h2><div class="scroll"><table style="min-width:900px"><thead><tr>
    <th>Lease</th><th>Class</th><th>Model</th><th class="n">Term</th><th class="n">Rate %</th><th class="n">Initial liability</th><th class="n">Initial ROU</th><th class="n">Liability now</th><th>Tests</th><th>Reason</th></tr></thead><tbody>
    ${DATA.leases.map(l => `<tr><td>${esc(l.lease_id)}<div class="mini">${esc(l.description)}</div></td><td>${esc(l.asset_class)}</td><td>${modelPill(l.model)}</td>
      <td class="n num">${l.term_months}</td><td class="n num">${l.rate_pct}</td><td class="n num">${money(l.initial_liability)}</td><td class="n num">${money(l.initial_rou)}</td><td class="n num">${money(l.liab_now)}</td>
      <td><div class="tests">${t(l)}</div></td><td class="mini">${esc(l.reason)}</td></tr>`).join("")}
  </tbody></table></div></section>`;
}
let PICK = null;
function schedule() {
  const ids = Object.keys(DATA.schedules);
  if (!PICK || !DATA.schedules[PICK]) PICK = ids.find(id => DATA.schedules[id].some(r => r.event === "remeasurement")) || ids[0];
  const rows = DATA.schedules[PICK] || [];
  const l = DATA.leases.find(x => x.lease_id === PICK) || {};
  const fin = l.model === "finance", ex = l.model === "exempt";
  return `<div class="head"><div><h1>Monthly schedule</h1><p class="sub">${esc(PICK)} ${esc(l.description)}: ${esc(l.model)} model, ${l.term_months} months at ${l.rate_pct}%. Liability carried unrounded and shown in cents; the last month closes at zero.</p></div>
    <select class="pick" id="pick" aria-label="Pick a lease">${ids.map(id => `<option ${id === PICK ? "selected" : ""}>${esc(id)}</option>`).join("")}</select></div>
  <section class="card panel-card solid-read"><div class="scroll"><table style="min-width:860px"><thead><tr><th>Month</th><th>Period</th><th>Event</th>
    ${ex ? `<th class="n">Payment</th><th class="n">Cost</th><th class="n">Deferred rent</th>` :
      `<th class="n">Liability open</th><th class="n">Payment</th><th class="n">Interest</th><th class="n">Liability close</th><th class="n">ROU close</th><th class="n">${fin ? "Amortization" : "Straight-line cost"}</th>`}
    </tr></thead><tbody>${rows.map(r => `<tr><td class="num">${r.month}</td><td class="num">${esc(r.period)}</td><td class="mini">${esc(r.event)}</td>
    ${ex ? `<td class="n num">${money(r.payment)}</td><td class="n num">${money(r.exempt_cost)}</td><td class="n num">${money(r.deferred_rent_close)}</td>` :
      `<td class="n num">${money(r.liab_open + r.liab_addition + r.liab_remeasure)}</td><td class="n num">${money(r.payment)}</td><td class="n num">${money(r.interest)}</td><td class="n num">${money(r.liab_close)}</td><td class="n num">${money(r.rou_close)}</td><td class="n num">${money(fin ? r.amortization_expense : r.operating_cost)}</td>`}
    </tr>`).join("")}</tbody></table></div></section>`;
}
function matTable(m, title) {
  const keys = [["year_1", "Year 1"], ["year_2", "Year 2"], ["year_3", "Year 3"], ["year_4", "Year 4"], ["year_5", "Year 5"], ["thereafter", "Thereafter"]];
  return `<section class="card panel-card solid-read"><h2>${title} ${info("mat")}</h2><div class="scroll"><table><tbody>
    ${keys.map(([key, lbl]) => `<tr><td>${lbl}</td><td class="n num">${money(m[key])}</td></tr>`).join("")}
    <tr class="total"><td>Total undiscounted payments</td><td class="n num">${money(m.total_undiscounted)}</td></tr>
    <tr><td>Less imputed interest</td><td class="n num">(${money(m.imputed_interest)})</td></tr>
    <tr class="total"><td>Lease liability</td><td class="n num">${money(m.lease_liability)}</td></tr></tbody></table></div></section>`;
}
function maturity() {
  const row = (lbl, key, fmt) => `<tr><td>${lbl}</td><td class="n num">${fmt(D.operating[key])}</td><td class="n num">${fmt(D.finance[key])}</td></tr>`;
  const id = v => v ?? "-";
  return `<div class="head"><div><h1>Maturity analysis and disclosures</h1><p class="sub">Payments still owed after ${esc(D.period_end)}, by year. Each table reconciles to the liability on the balance sheet.</p></div></div>
  <div class="grid2">${matTable(DATA.maturity.operating, "Operating leases")}${matTable(DATA.maturity.finance, "Finance leases")}</div>
  <section class="card panel-card solid-read"><h2>Balance sheet and averages ${info("wa")}</h2><div class="scroll"><table><thead><tr><th></th><th class="n">Operating</th><th class="n">Finance</th></tr></thead><tbody>
    ${row("ROU assets", "rou_asset", money)}${row("Lease liability, current", "liability_current", money)}${row("Lease liability, noncurrent", "liability_noncurrent", money)}
    ${row("Weighted-average remaining term (years)", "weighted_avg_remaining_term_years", id)}${row("Weighted-average discount rate (%)", "weighted_avg_discount_rate_pct", id)}</tbody></table></div></section>
  <section class="card panel-card solid-read"><h2>Lease cost, 12 months ${info("cost")}</h2><div class="scroll"><table><tbody>
    <tr><td>Finance lease: ROU amortization</td><td class="n num">${money(D.lease_cost_12m.finance_amortization)}</td></tr>
    <tr><td>Finance lease: interest on liability</td><td class="n num">${money(D.lease_cost_12m.finance_interest)}</td></tr>
    <tr><td>Operating lease cost</td><td class="n num">${money(D.lease_cost_12m.operating_lease_cost)}</td></tr>
    <tr><td>Short-term and low-value lease cost</td><td class="n num">${money(D.lease_cost_12m.exempt_lease_cost)}</td></tr>
    <tr><td>Gain or (loss) on modifications and terminations, subtracted</td><td class="n num">${money(D.lease_cost_12m.gain_loss)}</td></tr>
    <tr class="total"><td>Total lease cost</td><td class="n num">${money(D.lease_cost_12m.total_lease_cost)}</td></tr></tbody></table></div></section>`;
}
function rollforward() {
  const cols = [["liab_opening", "Open"], ["liab_additions", "New"], ["liab_interest", "Interest"], ["liab_payments", "Paid"], ["liab_remeasurements", "Remeasured"], ["liab_derecognized", "Ended"], ["liab_closing", "Close"]];
  const rcols = [["rou_opening", "Open"], ["rou_additions", "New"], ["rou_remeasurements", "Remeasured"], ["rou_amortization", "Amortized"], ["rou_derecognized", "Ended"], ["rou_closing", "Close"]];
  const tbl = (title, cs) => `<section class="card panel-card solid-read"><h2>${title}</h2><div class="scroll"><table style="min-width:760px"><thead><tr><th>Lease</th>${cs.map(c => `<th class="n">${c[1]}</th>`).join("")}</tr></thead><tbody>
    ${DATA.rollforward.map(r => `<tr class="${r.lease_id === "TOTAL" ? "total" : ""}"><td>${esc(r.lease_id)}</td>${cs.map(c => `<td class="n num">${money(r[c[0]])}</td>`).join("")}</tr>`).join("")}</tbody></table></div></section>`;
  return `<div class="head"><div><h1>Roll-forward ${esc(DATA.rf_from)} to ${esc(D.period_end)}</h1><p class="sub">Opening + new leases + interest - payments + remeasurements - terminations = closing, for every lease. The engine refuses to write a roll-forward that does not foot.</p></div></div>
  ${tbl("Lease liability", cols)}${tbl("Right-of-use asset", rcols)}`;
}
function entries() {
  const lines = DATA.entries;
  const dr = lines.reduce((a, l) => a + l.debit, 0), cr = lines.reduce((a, l) => a + l.credit, 0);
  return `<div class="head"><div><h1>Journal entries for ${esc(S.period)}</h1><p class="sub">${lines.length} lines. Debits ${money(dr)}, credits ${money(cr)}. Account names come from the [accounts] table in the settings file.</p></div><span class="tag">${Math.abs(dr - cr) < 0.005 ? "balanced" : "OUT OF BALANCE"}</span></div>
  <section class="card panel-card solid-read"><div class="scroll"><table style="min-width:820px"><thead><tr><th>Entry</th><th>Date</th><th>Type</th><th>Account</th><th class="n">Debit</th><th class="n">Credit</th></tr></thead><tbody>
  ${lines.map(l => `<tr><td class="num mini">${esc(l.je_id)}</td><td class="num">${esc(l.date)}</td><td>${esc(l.entry_type)}</td><td class="acct">${esc(l.account)}</td><td class="n num">${l.debit ? money(l.debit) : ""}</td><td class="n num">${l.credit ? money(l.credit) : ""}</td></tr>`).join("")}
  </tbody></table></div></section>`;
}
function method() {
  return `<div class="head"><div><h1>Method and limits</h1><p class="sub">How the numbers are built. Standards are summarized from general knowledge, not quoted.</p></div></div>
  <div class="grid2">
  <section class="card panel-card solid-read"><h2>Conventions</h2><ol class="steps">
    <li>Discount rate is an annual nominal rate compounded monthly: r = annual / 12 per month.</li>
    <li>Payments in advance fall at the start of each payment period, in arrears at the end. Escalation steps up every 12 months from commencement. Free rent zeroes payment periods that start inside the free window.</li>
    <li>Commencement is treated as the first day of its month. No daily proration.</li>
    <li>Liability carried unrounded and reported in cents (half up). Interest is the amount that makes each row tie.</li>
    <li>ROU = liability + initial direct costs + prepaid rent - incentives.</li>
    <li>Straight-line amounts use cumulative rounding, so totals land on the cent.</li></ol></section>
  <section class="card panel-card solid-read"><h2>Models</h2><ol class="steps">
    <li><b>Finance</b>: effective interest on the liability, straight-line ROU amortization over the term.</li>
    <li><b>Operating (ASC 842)</b>: one straight-line cost; ROU reduction = cost - liability accretion.</li>
    <li><b>IFRS 16 mode</b>: every lease on the finance-style model, with optional short-term and low-value exemptions.</li>
    <li><b>Modifications</b>: remeasure remaining payments at a new rate; ROU moves by the liability change. Early termination derecognizes both and books a gain or loss.</li></ol></section>
  <section class="card panel-card"><h2>Not covered</h2><p>Variable payments, residual value guarantees, partial terminations, separate-contract modifications, sale and leaseback, lessor accounting, impairment, foreign currency, and the end-of-economic-life carve-out in the classification tests.</p>
  <p><b>Not accounting advice.</b> Use it to build and check schedules; have an accountant or auditor review the policy choices.</p></section></div>`;
}
const VIEWS = {overview, leases, schedule, maturity, rollforward, entries, method};
const SEL = "[data-tip],[data-f]";
let tipFor = null;
function tipHTML(el) {
  if (el.dataset.tip) return TIPS[el.dataset.tip] || "";
  const r = CHART_ROWS[+el.dataset.f];
  if (!r) return "";
  return `<span class="t">${esc(r.lease_id)} ${esc(r.description)}</span>${esc(r.asset_class)}, ${esc(r.model)} model<hr>
    <div class="r"><span>Liability</span><span class="v">${money(r.liab_now)}</span></div><div class="r"><span>ROU asset</span><span class="v">${money(r.rou_now)}</span></div>
    <div class="r"><span>Rate</span><span class="v">${r.rate_pct}%</span></div><div class="r"><span>Term</span><span class="v">${r.term_months} months</span></div><hr>${esc(r.reason)}`;
}
function showTip(el) {
  const h = tipHTML(el);
  if (!h) return hideTip();
  tipFor = el; tip.innerHTML = h; tip.classList.add("on");
  const r = (el.classList.contains("row") ? el.querySelector(".ftrack") : el).getBoundingClientRect();
  const t = tip.getBoundingClientRect(), pad = 12;
  const left = Math.max(pad, Math.min(r.left + r.width / 2 - t.width / 2, innerWidth - t.width - pad));
  let top = r.top - t.height - 10;
  if (top < pad) top = Math.min(r.bottom + 10, innerHeight - t.height - pad);
  tip.style.left = left + "px"; tip.style.top = Math.max(pad, top) + "px";
}
function hideTip() { tipFor = null; tip.classList.remove("on") }
document.addEventListener("pointerover", e => { if (e.pointerType !== "mouse") return; const el = e.target.closest(SEL); if (el && el !== tipFor) showTip(el); else if (!el && tipFor) hideTip() });
document.addEventListener("click", e => { const el = e.target.closest(SEL); if (el) { el === tipFor && e.pointerType !== "mouse" ? hideTip() : showTip(el) } else hideTip() });
document.addEventListener("focusin", e => { const el = e.target.closest(SEL); if (el && e.target === el) showTip(el) });
document.addEventListener("focusout", hideTip);
document.addEventListener("keydown", e => { if (e.key === "Escape") hideTip() });
addEventListener("scroll", hideTip, {passive: true});
let current = "overview";
function show(name, keepHash) {
  hideTip();
  current = VIEWS[name] ? name : "overview";
  stage.innerHTML = `<div class="view">${VIEWS[current]()}</div>`;
  const pick = document.getElementById("pick");
  if (pick) pick.addEventListener("change", () => { PICK = pick.value; show("schedule", true) });
  document.querySelectorAll(".dock button").forEach(b => b.dataset.view === current ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  if (!keepHash) { try { history.replaceState(null, "", "#" + current) } catch (_) {} scrollTo({top: 0}) }
}
document.querySelectorAll(".dock button").forEach(b => b.addEventListener("click", () => show(b.dataset.view)));
addEventListener("hashchange", () => show(location.hash.slice(1), true));
show(location.hash.slice(1), true);
</script>
</body>
</html>
"""


def _css() -> str:
    return resources.files("lease_sched").joinpath("_glass.css").read_text(encoding="utf-8")


def build_payload(results: list[LeaseResult], settings: Settings, disclosures: dict, entries: list[dict]) -> dict:
    p = parse_period(settings.reporting_period)
    rf_from = period_label(p - 11)
    rf = rollforward(results, rf_from, settings.reporting_period)
    rf.append(rollforward_total(rf))
    leases = []
    by_model = {"operating": 0, "finance": 0, "exempt": 0}
    events = 0
    for res in results:
        by_model[res.model] += 1
        events += sum(1 for e in res.events if e["type"] != "commencement")
        L, R = res.balances_at(p)
        _, rate, term = res.terms_at(p)
        leases.append(
            {
                "lease_id": res.lease.lease_id,
                "description": res.lease.description,
                "asset_class": res.lease.asset_class,
                "model": res.model,
                "reason": res.cls.reason,
                "tests": res.cls.tests,
                "term_months": term,
                "rate_pct": rate,
                "initial_liability": res.initial_liability,
                "initial_rou": res.initial_rou,
                "liab_now": L,
                "rou_now": R,
            }
        )
    label = "ASC 842" if settings.standard == "asc842" else "IFRS 16"
    return to_jsonable(  # type: ignore[return-value]
        {
            "summary": {
                "period": settings.reporting_period,
                "standard_label": label,
                "lease_count": len(results),
                "by_model": by_model,
                "events": events,
            },
            "leases": leases,
            "schedules": {res.lease.lease_id: res.rows for res in results},
            "maturity": maturity(results, settings.reporting_period),
            "disclosures": disclosures,
            "rollforward": rf,
            "rf_from": rf_from,
            "entries": entries,
        }
    )


def render(results: list[LeaseResult], settings: Settings, disclosures: dict, entries: list[dict]) -> str:
    payload = json.dumps(build_payload(results, settings, disclosures, entries), separators=(",", ":"))
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    label = "ASC 842" if settings.standard == "asc842" else "IFRS 16"
    return (
        PAGE.replace("__CSS__", _css())
        .replace("__ENTITY__", html.escape(settings.entity))
        .replace("__PERIOD__", html.escape(settings.reporting_period))
        .replace("__STANDARD__", label)
        .replace("__DATA__", payload)
    )


def write_html(path: str | Path, results: list[LeaseResult], settings: Settings, disclosures: dict, entries: list[dict]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(results, settings, disclosures, entries), encoding="utf-8")
    return path
