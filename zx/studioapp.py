"""TRANSCEND Studio: one page that shows what each extension does, what the review found, which
guarantees Lean checked, its settings, and how the shop's carts held up.

    python3 -m zx studio <folder with *.audit.json and carts.json> -o studio.html [--redact]

The page is a single HTML file with its data inside; it needs no server. `--redact` leaves out every
extension with a high or medium finding and says how many: for a page that is published before the
vendors have been told.
"""
from __future__ import annotations

import glob
import html
import json
import os

def collect(folder):
    reports = []
    for path in sorted(glob.glob(os.path.join(folder, "*.audit.json"))):
        with open(path, encoding="utf-8") as fh:
            reports.append(json.load(fh))
    carts = None
    if os.path.exists(os.path.join(folder, "carts.json")):
        with open(os.path.join(folder, "carts.json"), encoding="utf-8") as fh:
            carts = json.load(fh)
    return reports, carts


def redact(reports):
    """-> (reports to show, how many were left out). An extension with a high or medium finding is left
    out whole: its name next to "SQL from request input" would tell more than the vendor knows yet."""
    keep = [r for r in reports if not any(f["severity"] in ("high", "medium") for f in r["findings"])]
    return keep, len(reports) - len(keep)


def page(reports, carts=None, title="TRANSCEND Studio", withheld=0):
    data = json.dumps({"reports": reports, "carts": carts, "withheld": withheld}, ensure_ascii=False).replace("</", "<\\/")
    return _HTML.replace("__TITLE__", html.escape(title)).replace("__DATA__", data)


_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root{
  --blue:#189eff; --blue-ink:#0870c8; --blue-soft:#e8f4ff;
  --ink:#1c2733; --ink-2:#52667a; --ink-3:#7f8fa4; --line:#d9e1e8; --line-2:#eef1f4;
  --bg:#f3f5f7; --card:#fff; --side:#fff;
  --crit:#de294c; --crit-soft:#fdecef; --crit-ink:#b01a38;
  --warn:#f0a52b; --warn-soft:#fff5e5; --warn-ink:#8a5300;
  --low:#7f8fa4; --low-soft:#eef1f4;
  --ok:#37b24d; --ok-soft:#eaf7ed; --ok-ink:#1e7a30;
  --radius:8px; --shadow:0 1px 2px rgba(16,32,48,.06),0 2px 8px rgba(16,32,48,.05);
  --font:Inter,"Source Sans Pro",-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
  --mono:"SF Mono",Menlo,Consolas,"Liberation Mono",monospace;
}
*{box-sizing:border-box}
html,body{margin:0;height:100%}
body{font:14px/1.5 var(--font);color:var(--ink);background:var(--bg);display:flex;flex-direction:column}
a{color:var(--blue-ink)}
header.top{height:56px;flex:none;display:flex;align-items:center;gap:14px;padding:0 20px;background:#fff;border-bottom:1px solid var(--line)}
.logo{width:28px;height:28px;border-radius:7px;background:var(--blue);display:grid;place-items:center;color:#fff;font-weight:700;font-size:15px}
.brand{font-weight:600;font-size:15px}.brand small{color:var(--ink-3);font-weight:400;margin-left:6px}
.top .grow{flex:1}
.top .meta{color:var(--ink-3);font-size:12px}
.app{flex:1;display:flex;min-height:0}
nav.side{width:320px;flex:none;background:var(--side);border-right:1px solid var(--line);display:flex;flex-direction:column;min-height:0}
.side .search{padding:12px}
.side input[type=search]{width:100%;height:36px;border:1px solid var(--line);border-radius:6px;padding:0 10px;font:inherit;color:var(--ink);background:#fff}
.side input[type=search]:focus{outline:2px solid var(--blue-soft);border-color:var(--blue)}
.side .list{overflow:auto;padding:0 8px 16px}
.side h3{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--ink-3);margin:14px 10px 6px;font-weight:600}
.item{display:flex;align-items:center;gap:10px;width:100%;border:0;background:none;text-align:left;padding:8px 10px;border-radius:6px;cursor:pointer;font:inherit;color:var(--ink)}
.item:hover{background:var(--line-2)}
.item.on{background:var(--blue-soft);color:var(--blue-ink)}
.item .nm{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.item .ic{width:20px;text-align:center;color:var(--ink-3)}
main{flex:1;overflow:auto;padding:24px 32px 48px}
.wrap{max-width:1120px;margin:0 auto}
.crumbs{font-size:12px;color:var(--ink-3);margin-bottom:6px}
h1{font-size:24px;line-height:1.25;margin:0 0 6px;font-weight:600}
.lead{color:var(--ink-2);margin:0 0 14px;max-width:820px}
.tags{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:18px}
.tag{display:inline-flex;align-items:center;gap:5px;font-size:12px;padding:2px 8px;border-radius:999px;background:var(--line-2);color:var(--ink-2);border:1px solid var(--line)}
.tabs{display:flex;gap:2px;border-bottom:1px solid var(--line);margin:0 0 20px}
.tabs button{border:0;background:none;font:inherit;padding:10px 14px;cursor:pointer;color:var(--ink-2);border-bottom:2px solid transparent;margin-bottom:-1px}
.tabs button.on{color:var(--blue-ink);border-bottom-color:var(--blue);font-weight:600}
.tabs .n{font-size:11px;background:var(--line-2);border-radius:999px;padding:1px 7px;margin-left:6px;color:var(--ink-2)}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);box-shadow:var(--shadow);padding:18px 20px;margin-bottom:16px}
.card h2{font-size:15px;margin:0 0 12px;font-weight:600}
.card h2 small{font-weight:400;color:var(--ink-3);margin-left:6px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:16px}
.tile{background:#fff;border:1px solid var(--line);border-radius:var(--radius);padding:14px 16px;box-shadow:var(--shadow)}
.tile .v{font-size:26px;font-weight:600;line-height:1.1}
.tile .k{color:var(--ink-2);font-size:12px;margin-top:4px}
.tile .s{color:var(--ink-3);font-size:12px}
.sev{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:600;padding:2px 9px;border-radius:999px;white-space:nowrap}
.sev svg{width:12px;height:12px}
.sev.high{background:var(--crit-soft);color:var(--crit-ink)}
.sev.medium{background:var(--warn-soft);color:var(--warn-ink)}
.sev.low{background:var(--low-soft);color:var(--ink-2)}
.sev.clean{background:var(--ok-soft);color:var(--ok-ink)}
.does{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px}
.area{border:1px solid var(--line);border-radius:6px;padding:10px 12px}
.area b{display:block;font-size:12px;color:var(--ink-3);text-transform:uppercase;letter-spacing:.05em;margin-bottom:4px}
.area div{color:var(--ink)}
.filters{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:14px}
.chip{border:1px solid var(--line);background:#fff;border-radius:999px;padding:4px 12px;font:inherit;font-size:13px;cursor:pointer;color:var(--ink-2)}
.chip.on{border-color:var(--blue);background:var(--blue-soft);color:var(--blue-ink)}
.filters select{height:30px;border:1px solid var(--line);border-radius:6px;font:inherit;padding:0 8px;background:#fff;color:var(--ink)}
.filters label{display:inline-flex;gap:6px;align-items:center;color:var(--ink-2);font-size:13px}
.finding{border:1px solid var(--line);border-radius:var(--radius);background:#fff;margin-bottom:12px;box-shadow:var(--shadow)}
.finding>summary{list-style:none;cursor:pointer;display:flex;gap:12px;align-items:flex-start;padding:14px 16px}
.finding>summary::-webkit-details-marker{display:none}
.finding .t{flex:1;min-width:0}
.finding .t b{display:block;font-weight:600}
.finding .where{font-family:var(--mono);font-size:12px;color:var(--ink-2);word-break:break-all}
.finding .body{padding:0 16px 16px 16px;border-top:1px solid var(--line-2)}
.finding pre{font:12px/1.5 var(--mono);background:#0f1c2b;color:#e6edf3;border-radius:6px;padding:10px 12px;overflow:auto;margin:12px 0}
.finding h4{font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--ink-3);margin:14px 0 4px}
.finding p{margin:0}
.finding ol{margin:4px 0 0;padding-left:20px;font-family:var(--mono);font-size:12px;color:var(--ink-2)}
.reach{font-size:12px;color:var(--ok-ink);background:var(--ok-soft);border-radius:4px;padding:1px 6px;margin-left:6px;font-weight:500}
.empty{color:var(--ink-2);padding:28px;text-align:center;border:1px dashed var(--line);border-radius:var(--radius);background:#fff}
.stmt{display:flex;gap:12px;padding:12px 0;border-top:1px solid var(--line-2)}
.stmt:first-of-type{border-top:0}
.stmt .mark{width:24px;height:24px;border-radius:50%;display:grid;place-items:center;flex:none;font-size:13px;font-weight:700}
.stmt .mark.ok{background:var(--ok-soft);color:var(--ok-ink)}
.stmt .mark.open{background:var(--crit-soft);color:var(--crit-ink)}
.stmt .x{flex:1}
.stmt code{font:12px var(--mono);color:var(--ink-2)}
.stmt .kind{font-size:11px;color:var(--ink-3);text-transform:uppercase;letter-spacing:.05em}
.form{display:grid;grid-template-columns:1fr 1fr;gap:14px 24px}
.field label{display:block;font-weight:600;font-size:13px;margin-bottom:6px}
.field .help{font-size:12px;color:var(--ink-3);margin-top:4px}
.field input[type=text],.field input[type=number],.field select,.field textarea{width:100%;height:36px;border:1px solid var(--line);border-radius:6px;padding:0 10px;font:inherit;background:#f9fafb;color:var(--ink)}
.field textarea{height:72px;padding:8px 10px}
.switch{display:inline-flex;align-items:center;gap:10px}
.switch i{width:36px;height:20px;border-radius:999px;background:var(--line);position:relative;display:inline-block}
.switch i:after{content:"";position:absolute;top:2px;left:2px;width:16px;height:16px;border-radius:50%;background:#fff;box-shadow:0 1px 2px rgba(0,0,0,.2)}
.switch.on i{background:var(--blue)}.switch.on i:after{left:18px}
table{width:100%;border-collapse:collapse;font-size:13px}
th{text-align:left;color:var(--ink-3);font-weight:600;font-size:12px;border-bottom:1px solid var(--line);padding:8px 10px;white-space:nowrap}
td{border-bottom:1px solid var(--line-2);padding:8px 10px;vertical-align:top}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
tr.click{cursor:pointer}tr.click:hover td{background:var(--line-2)}
.note{background:var(--blue-soft);border:1px solid #cfe6ff;color:#14456e;border-radius:var(--radius);padding:12px 14px;margin-bottom:16px;font-size:13px}
.muted{color:var(--ink-3)}
@media (max-width:900px){nav.side{display:none}main{padding:16px}.form{grid-template-columns:1fr}}
</style>
</head>
<body>
<header class="top">
  <div class="logo" aria-hidden="true">T</div>
  <div class="brand">TRANSCEND Studio <small>review of virtualized extensions</small></div>
  <div class="grow"></div>
  <div class="meta" id="meta"></div>
</header>
<div class="app">
  <nav class="side" aria-label="Extensions">
    <div class="search"><input type="search" id="q" placeholder="Search extensions" aria-label="Search extensions"></div>
    <div class="list" id="list"></div>
  </nav>
  <main id="main" tabindex="-1"><div class="wrap" id="view"></div></main>
</div>
<script id="data" type="application/json">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById('data').textContent);
const R = D.reports, C = D.carts;
const KIND = {plugin:'Shopware plugin', app:'Shopware app', woocommerce:'WooCommerce extension'};
const RULE = {sql:'SQL from input', code:'Code, commands, files', output:'Output and redirects', access:'Access control'};
const ICON = {
  high:'<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M6 1 11 10H1z" fill="currentColor"/></svg>',
  medium:'<svg viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="5" fill="currentColor"/></svg>',
  low:'<svg viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="4.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>',
  clean:'<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2 6.5 5 9l5-6" fill="none" stroke="currentColor" stroke-width="2"/></svg>'};
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const leanv = v => 'Lean ' + ((String(v||'').match(/\d+\.\d+\.\d+/)||[''])[0]);
const md = s => esc(s).replace(/`([^`]+)`/g, '<code>$1</code>');
const sev = (s, n) => `<span class="sev ${s}">${ICON[s]}${n !== undefined ? n + ' ' : ''}${s === 'clean' ? 'no findings' : s}</span>`;
function status(r){
  const c = r.counts;
  if (c.high) return sev('high', c.high);
  if (c.medium) return sev('medium', c.medium);
  if (c.low) return sev('low', c.low);
  return sev('clean');
}
let state = {page:'all', tab:'overview', sev:new Set(['high','medium','low']), rule:'', shopOnly:false};

function nav(){
  const q = document.getElementById('q').value.toLowerCase();
  const groups = {};
  R.forEach((r, i) => { if (!q || (r.name + ' ' + r.about.title).toLowerCase().includes(q)) (groups[r.kind] ||= []).push([r, i]); });
  let h = `<button class="item ${state.page==='all'?'on':''}" data-p="all"><span class="ic">▦</span><span class="nm">All extensions</span></button>`;
  if (C) h += `<button class="item ${state.page==='shop'?'on':''}" data-p="shop"><span class="ic">🛒</span><span class="nm">Shop: generated carts</span></button>`;
  for (const k of ['plugin','woocommerce','app']) {
    if (!groups[k]) continue;
    h += `<h3>${KIND[k]}s</h3>`;
    for (const [r, i] of groups[k]) h += `<button class="item ${state.page===i?'on':''}" data-p="${i}"><span class="nm" title="${esc(r.about.title)}">${esc(r.name)}</span>${status(r)}</button>`;
  }
  const el = document.getElementById('list');
  el.innerHTML = h;
  el.querySelectorAll('.item').forEach(b => b.onclick = () => go(b.dataset.p === 'all' || b.dataset.p === 'shop' ? b.dataset.p : +b.dataset.p));
}
function go(p, tab){ state.page = p; state.tab = tab || 'overview'; render(); document.getElementById('main').scrollTo(0,0); }

function all(){
  const t = R.reduce((a, r) => { for (const s of ['high','medium','low']) a[s] += r.counts[s]; a.p += r.statements.filter(x=>x.proved).length; a.n += r.statements.length;
    a.files += (r.stats.phpFiles||0); a.sql += (r.stats.sqlCalls||0); a.tpl += (r.stats.templates||0); return a; }, {high:0,medium:0,low:0,p:0,n:0,files:0,sql:0,tpl:0});
  const rows = R.map((r,i)=>[r,i]).sort((a,b)=> (b[0].counts.high-a[0].counts.high)||(b[0].counts.medium-a[0].counts.medium)||a[0].name.localeCompare(b[0].name));
  return `<div class="crumbs">TRANSCEND Studio</div><h1>All extensions</h1>
  <p class="lead">Every extension was read without running it: its PHP, its storefront templates and, for WooCommerce, which of its code a shop request reaches. Findings are places to look at, each with the line and the reason. Statements are checked by Lean: a statement with no finding against it is proved, one with a finding stays open.</p>
  <div class="tiles">
   <div class="tile"><div class="v">${R.length + (D.withheld||0)}</div><div class="k">extensions reviewed</div>${D.withheld?`<div class="s">${R.length} shown here</div>`:''}</div>
   <div class="tile"><div class="v">${t.high}</div><div class="k">${sev('high')} findings${D.withheld?' in those shown':''}</div></div>
   <div class="tile"><div class="v">${t.medium}</div><div class="k">${sev('medium')} findings${D.withheld?' in those shown':''}</div></div>
   <div class="tile"><div class="v">${t.p}/${t.n}</div><div class="k">Lean statements proved</div></div>
   <div class="tile"><div class="v">${t.files}</div><div class="k">PHP files read</div><div class="s">${t.sql} SQL calls, ${t.tpl} templates</div></div>
  </div>
  ${D.withheld ? `<div class="note"><b>${D.withheld} extension${D.withheld>1?'s are':' is'} left out of this page</b>: they have findings at high or medium that their vendors are being told about first. The page shows them once that is done.</div>` : ''}
  <div class="card"><h2>Extensions <small>sorted by findings</small></h2>
  <table><thead><tr><th>Extension</th><th>Type</th><th class="num">High</th><th class="num">Medium</th><th class="num">Low</th><th class="num">Statements proved</th></tr></thead><tbody>
  ${rows.map(([r,i]) => `<tr class="click" data-p="${i}"><td><b>${esc(r.name)}</b><div class="muted">${esc(r.about.title)}</div></td><td>${KIND[r.kind]}</td>
    <td class="num">${r.counts.high||'–'}</td><td class="num">${r.counts.medium||'–'}</td><td class="num">${r.counts.low||'–'}</td>
    <td class="num">${r.statements.filter(x=>x.proved).length}/${r.statements.length}</td></tr>`).join('')}
  </tbody></table></div>`;
}

function overview(r){
  const s = r.stats, proved = r.statements.filter(x=>x.proved).length;
  const notReached = r.findings.filter(f => f.reached === false).length;
  const areas = {};
  (r.about.does||[]).forEach(d => (areas[d.area] ||= []).push(d.text));
  return `<div class="tiles">
    <div class="tile"><div class="v">${r.counts.high}</div><div class="k">${sev('high')}</div></div>
    <div class="tile"><div class="v">${r.counts.medium}</div><div class="k">${sev('medium')}</div></div>
    <div class="tile"><div class="v">${r.counts.low}</div><div class="k">${sev('low')}</div></div>
    <div class="tile"><div class="v">${proved}/${r.statements.length}</div><div class="k">Lean statements proved</div>${r.kernel?`<div class="s">${r.kernel.ok?'accepted by':'rejected by'} ${esc(leanv(r.kernel.version))}</div>`:''}</div>
    <div class="tile"><div class="v">${s.phpFiles}</div><div class="k">PHP files read</div><div class="s">${s.functions} functions, ${s.sqlCalls} SQL calls${s.templates?`, ${s.templates} templates`:''}</div></div>
  </div>
  ${notReached ? `<div class="note"><b>${notReached} finding${notReached>1?'s':''} not reached in the shop.</b> The code lies in WordPress admin pages, AJAX or REST handlers. TRANSCEND carries only the hooks a storefront request needs, so in Shopware this code does not run. The findings matter for the extension in WordPress.</div>` : ''}
  ${s.skipped && s.skipped.length ? `<div class="note">Not read: bundled code of other vendors and minified files (${s.skipped.map(esc).join(', ')}).</div>` : ''}
  <div class="card"><h2>What it does</h2>${Object.keys(areas).length ? `<div class="does">${Object.entries(areas).map(([a, xs]) => `<div class="area"><b>${esc(a)}</b><div>${xs.map(esc).join('<br>')}</div></div>`).join('')}</div>` : '<p class="muted">Nothing the shop calls.</p>'}</div>
  ${r.findings.length ? `<div class="card"><h2>Most important findings</h2>${r.findings.slice(0,3).map(f => finding(f, false)).join('')}<p><a href="#" data-tab="findings">All ${r.findings.length} findings</a></p></div>` : ''}
  <div class="card"><h2>Expert view</h2><p>The whole document, the extension as a capability graph with the statements below, is <code>${esc(r.name)}.leanui.json</code>. Open it in <a href="https://wieslawsoltes.github.io/LeanUI/" rel="noopener">LeanUI Studio</a> with <i>Export ▸ Load Module Graph</i>; <code>${esc(r.name)}.lean</code> is the same document for Lean 4.</p></div>`;
}

function finding(f, open){
  const where = f.withheld ? `<span class="where">${esc(f.file)}</span>` : `<span class="where">${esc(f.file)}:${f.line}${f.detail ? ' · ' + esc(f.detail) : ''}</span>`;
  const reach = f.reached === false ? `<span class="reach">not reached in the shop</span>` : '';
  return `<details class="finding" ${open?'open':''}><summary>${sev(f.severity)}<div class="t"><b>${esc(f.title)}${reach}</b>${where}</div><span class="tag">${RULE[f.rule]||f.rule}</span></summary>
   <div class="body">${f.code ? `<pre>${esc(f.code)}</pre>` : ''}
   <h4>Why it matters</h4><p>${md(f.why)}</p>
   <h4>How to fix it</h4><p>${md(f.fix)}</p>
   ${f.via && f.via.length ? `<h4>How the input gets there</h4><ol>${f.via.map(v=>`<li>${esc(v)}</li>`).join('')}</ol>` : ''}</div></details>`;
}

function findings(r){
  const rules = [...new Set(r.findings.map(f=>f.rule))];
  const list = r.findings.filter(f => state.sev.has(f.severity) && (!state.rule || f.rule === state.rule) && (!state.shopOnly || f.reached !== false));
  return `<div class="filters" role="group" aria-label="Filter findings">
    ${['high','medium','low'].map(s => `<button class="chip ${state.sev.has(s)?'on':''}" data-sev="${s}" aria-pressed="${state.sev.has(s)}">${s} (${r.countsAll[s]})</button>`).join('')}
    <select id="rule" aria-label="Rule"><option value="">All rules</option>${rules.map(x=>`<option value="${x}" ${state.rule===x?'selected':''}>${RULE[x]||x}</option>`).join('')}</select>
    ${r.kind==='woocommerce' ? `<label><input type="checkbox" id="shopOnly" ${state.shopOnly?'checked':''}> only what runs in the shop</label>` : ''}
  </div>
  ${list.length ? list.map((f, i) => finding(f, i === 0 && f.severity !== 'low')).join('') : `<div class="empty">${r.findings.length ? 'No finding matches the filter.' : 'The review found nothing in this extension.'}</div>`}
  <p class="muted">What the review follows: request input through assignments and into the extension's own functions, until a sanitizer ends it. It does not follow values kept in properties and read elsewhere. A finding is a place to look at; a person decides.</p>`;
}

function guarantees(r){
  const groups = {review: r.statements.filter(s => /Findings/.test(s.statement)), model: r.statements.filter(s => !/Findings/.test(s.statement))};
  const row = s => `<div class="stmt"><div class="mark ${s.proved?'ok':'open'}" aria-label="${s.proved?'proved':'open'}">${s.proved?'✓':'!'}</div><div class="x"><div>${md(s.text)}</div><code>theorem ${esc(s.name)} : ${esc(s.statement)}</code></div><span class="sev ${s.proved?'clean':'high'}">${s.proved?'proved':'open'}</span></div>`;
  return `<div class="card"><h2>Security and correctness <small>from the review</small></h2>${groups.review.map(row).join('')}</div>
  <div class="card"><h2>Migration <small>from the capability graph</small></h2>${groups.model.map(row).join('')}</div>
  <p class="muted">${r.kernel ? `Checked by ${esc(leanv(r.kernel.version))}: ${r.kernel.ok ? 'every definition and every proof accepted' : 'rejected'}${r.kernel.open?`, ${r.kernel.open} statement(s) open`:''}.` : 'Proved by the generator; run zx audit --kernel to let Lean check them.'} An open statement is false for this extension until the finding behind it is fixed.</p>`;
}

function control(f){
  const t = (f.type||'').toLowerCase(), d = f.default ?? '';
  if (['bool','checkbox','switch'].includes(t)) return `<span class="switch ${String(d)==='true'||d==='1'||d==='yes'?'on':''}"><i></i><span>${String(d)==='true'||d==='1'||d==='yes'?'On':'Off'}</span></span>`;
  if (t.includes('select')) return `<select disabled ${t.startsWith('multi')?'multiple':''}>${(f.options||[]).map(o=>`<option ${o.id===d?'selected':''}>${esc(o.name||o.id)}</option>`).join('') || `<option>${esc(d)}</option>`}</select>`;
  if (['textarea','text-editor','json'].includes(t)) return `<textarea disabled>${esc(d)}</textarea>`;
  if (['int','float','number'].includes(t)) return `<input type="number" disabled value="${esc(d)}">`;
  return `<input type="text" disabled value="${esc(d)}">`;
}
function settings(r){
  const cards = r.about.settings || [];
  if (!cards.length) return `<div class="empty">This extension has no settings.</div>`;
  return `<div class="note">This is how the settings appear in the administration under <i>Extensions ▸ My extensions ▸ Configure</i>, with their default values. Change them there; the extension reads them on the next request.</div>` +
    cards.map(c => `<div class="card"><h2>${esc(c.title)}</h2><div class="form">${c.fields.map(f => `<div class="field"><label>${esc(f.label)}</label>${control(f)}${f.help?`<div class="help">${esc(f.help)}</div>`:''}<div class="help"><code>${esc(f.name)}</code> · ${esc(f.type)}</div></div>`).join('')}</div></div>`).join('');
}

function extension(i){
  const r = R[i];
  const tabs = [['overview','Overview'],['findings','Findings', r.countsAll.high + r.countsAll.medium + r.countsAll.low],['guarantees','Guarantees', r.statements.filter(s=>s.proved).length + '/' + r.statements.length],['settings','Settings', (r.about.settings||[]).reduce((a,c)=>a+c.fields.length,0)]];
  const body = {overview, findings, guarantees, settings}[state.tab](r);
  return `<div class="crumbs"><a href="#" data-p="all">All extensions</a> / ${KIND[r.kind]}</div>
  <h1>${esc(r.about.title || r.name)}</h1>${r.about.description ? `<p class="lead">${esc(r.about.description)}</p>` : ''}
  <div class="tags"><span class="tag">${KIND[r.kind]}</span><span class="tag">${esc(r.name)}</span>${r.about.version?`<span class="tag">version ${esc(r.about.version)}</span>`:''}${status(r)}</div>
  <div class="tabs" role="tablist">${tabs.map(([k,l,n]) => `<button role="tab" aria-selected="${state.tab===k}" class="${state.tab===k?'on':''}" data-tab="${k}">${l}${n!==undefined?`<span class="n">${n}</span>`:''}</button>`).join('')}</div>${body}`;
}

function shop(){
  const c = C, viol = c.scenarios.filter(s => s.violations.length).length;
  return `<div class="crumbs"><a href="#" data-p="all">All extensions</a> / Shop</div><h1>Generated carts</h1>
  <p class="lead">${c.scenarios.length} carts with products and quantities from a seeded generator (seed ${c.seed}), filled through the Store API of the shop with all its extensions active. Each cart was read twice and switched through every payment method (${c.payments.map(esc).join(', ')}) and back.${c.scenarios.some(s=>s.lines===0) ? ` ${c.scenarios.filter(s=>s.lines===0).length} carts stayed empty: the generator drew a product with variants, which no cart takes (fixed in the generator since).` : ''}</p>
  <div class="tiles"><div class="tile"><div class="v">${c.scenarios.length}</div><div class="k">carts</div></div>
   <div class="tile"><div class="v">${c.rules.filter(r=>!r.violations).length}/${c.rules.length}</div><div class="k">rules kept in every cart</div></div>
   <div class="tile"><div class="v">${viol}</div><div class="k">carts with a violation</div></div>
   <div class="tile"><div class="v">${c.latency.median} ms</div><div class="k">cart read, median</div><div class="s">p95 ${c.latency.p95} ms, ${c.latency.reads} reads</div></div></div>
  <div class="card"><h2>Rules</h2>${c.rules.map(r => `<div class="stmt"><div class="mark ${r.violations?'open':'ok'}">${r.violations?'!':'✓'}</div><div class="x"><div>${esc(r.text)}</div><code>${esc(r.name)}</code></div><span class="sev ${r.violations?'high':'clean'}">${r.violations? r.violations + ' violation(s)' : 'kept'}</span></div>`).join('')}
   <p class="muted">${c.kernel ? `As a Lean statement (carts_keep_invariants), checked by ${esc(leanv(c.kernel.version))}: ${c.kernel.ok ? (c.kernel.open ? 'open' : 'proved') : 'rejected'}.` : ''}</p></div>
  <div class="card"><h2>What the extensions added</h2><table><thead><tr><th>Line item or error</th><th class="num">Carts</th></tr></thead><tbody>
   ${Object.entries(c.added).map(([k,v])=>`<tr><td>${esc(k)}</td><td class="num">${v}</td></tr>`).join('')}${Object.entries(c.errors).map(([k,v])=>`<tr><td>cart error: ${esc(k)}</td><td class="num">${v}</td></tr>`).join('')}</tbody></table></div>
  <div class="card"><h2>Carts</h2><table><thead><tr><th>Cart</th><th>Products</th><th class="num">Total</th><th>Per payment method</th><th>Result</th></tr></thead><tbody>
   ${c.scenarios.map(s=>`<tr><td>${s.id}</td><td>${s.items.map(x=>`${x.quantity} × ${esc(x.product)}`).join('<br>')}</td><td class="num">${s.total.toFixed(2)}</td><td>${(s.byPayment||[]).map(p=>`${esc(p.payment)}: ${p.total.toFixed(2)}`).join('<br>')}</td><td>${s.violations.length ? s.violations.map(v=>`<span class="sev high">${esc(v.rule)}</span> ${esc(v.detail)}`).join('<br>') : s.lines === 0 ? '<span class="sev low">empty</span> <span class="muted">no product could be added</span>' : sev('clean').replace('no findings','kept')}</td></tr>`).join('')}</tbody></table></div>`;
}

function render(){
  nav();
  const v = document.getElementById('view');
  v.innerHTML = state.page === 'all' ? all() : state.page === 'shop' ? shop() : extension(state.page);
  v.querySelectorAll('[data-p]').forEach(el => el.onclick = e => { e.preventDefault(); go(el.dataset.p === 'all' || el.dataset.p === 'shop' ? el.dataset.p : +el.dataset.p); });
  v.querySelectorAll('[data-tab]').forEach(el => el.onclick = e => { e.preventDefault(); state.tab = el.dataset.tab; render(); });
  v.querySelectorAll('[data-sev]').forEach(el => el.onclick = () => { const s = el.dataset.sev; state.sev.has(s) ? state.sev.delete(s) : state.sev.add(s); render(); });
  const rule = document.getElementById('rule'); if (rule) rule.onchange = () => { state.rule = rule.value; render(); };
  const so = document.getElementById('shopOnly'); if (so) so.onchange = () => { state.shopOnly = so.checked; render(); };
}
document.getElementById('q').oninput = nav;
document.getElementById('meta').textContent = R.length + ' extensions' + (C ? ' · ' + C.scenarios.length + ' carts' : '');
render();
</script>
</body>
</html>
"""
