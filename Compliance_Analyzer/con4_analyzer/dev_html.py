"""
Developer self-assessment page (HTML): the same single table as the Indicators workbook
(only red / orange values filled in), followed by zoomable debugging graphs whose values are
read from CSV files written next to the page, and the disclaimer at the end.

    <base>_Indicators.html
    <base>_Indicators_data/ind_01_EMT-25_precov.csv ...

The page fetches the CSV files when it is opened from a web server / intranet. Browsers do not
let a page opened directly from disk (file://) read neighbouring files, so the same CSV text is
also stored inside the page (data_mode="embed", default) and used as fallback; with
data_mode="link" the page is smaller but must be served over http(s).
"""
from __future__ import annotations

import datetime as _dt
import html
import json
import os
import re

from . import concern_data as cd
from .dev_sheet import DISCLAIMER, build_rows, flagged_items

VENDOR = os.path.join(os.path.dirname(__file__), "vendor")


def _vendor(name: str) -> str:
    with open(os.path.join(VENDOR, name), encoding="utf-8") as fh:
        return fh.read()


def _fmt(v, d):
    if isinstance(v, float):
        return f"{v:.{d}f}" if d is not None else f"{v:.3g}"
    return "" if v is None else str(v)


def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", s)


# BEGIN CODEX COMPATIBILITY EXTENSION — 2026-12-03
# Purpose: keep script-safe JSON escaping compatible with Python 3.8–3.11 f-strings.
# Remove this helper and restore the original inline expression to undo this workaround.
def _script_json(data) -> str:
    return json.dumps(data).replace("</", "<" + chr(92) + "/")
# END CODEX COMPATIBILITY EXTENSION — 2026-12-03


CSS = """
:root{--ink:#1d2433;--mute:#5b6577;--line:#d7dce5;--head:#1f3864;--grp:#2f5597;--sub:#e6ecf6;
--red-bg:#ffc7ce;--red-fg:#9c0006;--org-bg:#fcd5b4;--org-fg:#7a3a05;--bg:#ffffff;--card:#f7f9fc;--link:#1f4fbf}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 "Segoe UI",system-ui,-apple-system,Roboto,Arial,sans-serif}
.wrap{max-width:1400px;margin:0 auto;padding:20px 16px 40px}
h1{font-size:20px;margin:0 0 4px;color:var(--head)}
h2{font-size:16px;margin:28px 0 6px;color:var(--head)}
.meta{color:var(--mute);font-size:12.5px}
.legend{margin:10px 0 12px;font-size:12.5px;color:var(--mute);display:flex;gap:14px;flex-wrap:wrap;align-items:center}
.sw{display:inline-block;width:14px;height:14px;border-radius:3px;vertical-align:-2px;margin-right:5px}
.sw.r{background:var(--red-bg);border:1px solid var(--red-fg)}.sw.o{background:var(--org-bg);border:1px solid var(--org-fg)}
.tbl{overflow-x:auto;border:1px solid var(--line);border-radius:6px}
table{border-collapse:collapse;width:auto;font-size:13px}
th,td{border:1px solid var(--line);padding:4px 8px;vertical-align:top}
tr.end td,td[rowspan]{border-bottom:2px solid #b4c3dd}
td.i{white-space:nowrap}td.u{font-size:12px;color:var(--mute);white-space:nowrap}td.s{min-width:110px}
thead th{background:var(--head);color:#fff;font-weight:600;text-align:center;position:sticky;top:0}
thead tr.g th{background:var(--grp);font-size:12px}
thead tr.u th{background:var(--sub);color:var(--head);font-weight:400;font-size:11.5px}
td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;min-width:72px}
td.t{font-weight:700;white-space:nowrap}
td.t a{color:var(--link)}
td.c{font-size:12px;color:var(--mute);min-width:220px}
td.R{background:var(--red-bg);color:var(--red-fg);font-weight:700;cursor:help}
td.O{background:var(--org-bg);color:var(--org-fg);font-weight:700;cursor:help}
.none{padding:14px;color:#375623;font-weight:600}
.hint{color:var(--mute);font-size:12.5px;margin:0 0 10px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(560px,1fr));gap:14px}
@media (max-width:640px){.grid{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:10px 12px;scroll-margin-top:12px}
.card:target{outline:2px solid var(--link)}
.card h3{margin:0;font-size:14px}
.card h3.R{color:var(--red-fg)}.card h3.O{color:var(--org-fg)}
.card .msg{font-size:12.5px;color:var(--ink);margin:2px 0 6px}
.card .bar{display:flex;gap:10px;align-items:center;font-size:12px;color:var(--mute);margin-top:4px;flex-wrap:wrap}
.card .bar a,.card .bar button{color:var(--link);font-size:12px}
.card .bar button{background:none;border:1px solid var(--line);border-radius:4px;padding:2px 8px;cursor:pointer}
.plot{width:100%;min-height:60px}
.err{color:var(--red-fg);font-size:12px}
.disc{margin-top:34px;border-top:2px solid var(--head);padding-top:10px;font-size:12px;font-style:italic;color:#404040}
#tt{position:fixed;z-index:50;max-width:380px;background:#1d2433;color:#fff;font-size:12.5px;line-height:1.4;
padding:7px 9px;border-radius:5px;box-shadow:0 3px 12px rgba(0,0,0,.25);pointer-events:none;display:none}
#tt b{color:#ffd28a}
.u-legend{font-size:12px}
"""

JS = r"""
(function(){
var tt=document.getElementById('tt');
document.querySelectorAll('td[data-tip]').forEach(function(td){
  td.addEventListener('mouseenter',function(){tt.innerHTML=td.getAttribute('data-tip');tt.style.display='block';});
  td.addEventListener('mousemove',function(e){var x=e.clientX+14,y=e.clientY+14;
    if(x+390>innerWidth)x=e.clientX-390; if(y+120>innerHeight)y=e.clientY-120; tt.style.left=x+'px';tt.style.top=y+'px';});
  td.addEventListener('mouseleave',function(){tt.style.display='none';});
});

function parseCSV(txt){
  var lines=txt.trim().split(/\r?\n/), head=lines[0].split(','), cols=head.map(function(){return [];});
  for(var i=1;i<lines.length;i++){var p=lines[i].split(',');
    for(var j=0;j<head.length;j++){var v=p[j];cols[j].push(v===''||v===undefined?null:+v);}}
  return {head:head,cols:cols};
}
function load(spec){
  var emb=document.getElementById(spec.id);
  var fallback=function(){ if(emb) return Promise.resolve(emb.textContent);
    return Promise.reject('CSV not reachable - open the page from a web server or keep the _data folder next to it'); };
  if(location.protocol.indexOf('http')===0){
    return fetch(spec.csv,{cache:'no-store'}).then(function(r){ if(!r.ok) throw 0; return r.text(); }).catch(fallback);
  }
  return fallback();
}
var PAL=['#2a78d6','#7b3fa0','#0b7a75'], CMP={RMS:'#2a78d6',EMT:'#eb6834'}, LIM='#c00000';
function colour(name,i,overlay){ if(overlay){return /EMT/.test(name)?CMP.EMT:CMP.RMS;} return PAL[i%PAL.length]; }

function vlinePlugin(vl){
  return {hooks:{draw:[function(u){
    var c=u.ctx; c.save(); c.setLineDash([4,4]); c.lineWidth=1*devicePixelRatio; c.font=(11*devicePixelRatio)+'px sans-serif';
    vl.forEach(function(v,k){ var x=u.valToPos(v[0],'x',true);
      if(x<u.bbox.left||x>u.bbox.left+u.bbox.width) return;
      var isLim=/limit|ms|\+/.test(v[1]); c.strokeStyle=isLim?LIM:'#888'; c.fillStyle=isLim?LIM:'#666';
      c.beginPath(); c.moveTo(x,u.bbox.top); c.lineTo(x,u.bbox.top+u.bbox.height); c.stroke();
      c.fillText(v[1],x+3*devicePixelRatio,u.bbox.top+(12+13*(k%3))*devicePixelRatio); });
    c.restore(); }]}};
}

function build(card,spec,txt){
  var d=parseCSV(txt), t=d.cols[0], n=t.length, idx={};
  d.head.forEach(function(h,i){idx[h]=i;});
  var w=card.querySelector('.plots').clientWidth||560;
  var plots=[], syncing=false;
  var sync=uPlot.sync('s'+spec.id);
  function panel(el,names,labels,ylabel,hl,height,xlab){
    var data=[t], series=[{label:xlab, value:function(u,v){return v==null?'':v.toFixed(3)+' s';}}];
    names.forEach(function(nm,i){ data.push(d.cols[idx[nm]]);
      series.push({label:labels[i]||nm, stroke:colour(nm,i,spec.overlay), width:1.6,
        value:function(u,v){return v==null?'':v.toFixed(4);}}); });
    hl.forEach(function(h){ var c=new Array(n).fill(h[0]); data.push(c);
      series.push({label:h[1], stroke:LIM, width:1.2, dash:[6,4], points:{show:false},
        value:function(){return h[0].toFixed(3);}}); });
    var opts={width:w,height:height,series:series,
      scales:{x:{time:false}},
      axes:[{label:xlab,size:38,labelSize:16},{label:ylabel,size:58,labelSize:18}],
      cursor:{sync:{key:sync.key,setSeries:false,scales:['x',null]},drag:{x:true,y:true,uni:40,setScale:true}},
      legend:{live:true},
      plugins:[vlinePlugin(spec.vlines)],
      hooks:{setScale:[function(u,key){
        if(key!=='x'||syncing) return; syncing=true;
        plots.forEach(function(p){ if(p!==u) p.setScale('x',{min:u.scales.x.min,max:u.scales.x.max}); });
        syncing=false; }]}};
    var p=new uPlot(opts,data,el); plots.push(p); return p;
  }
  var els=card.querySelectorAll('.plot');
  var hlTop=spec.hlines.filter(function(h){return h[0]==='top';}).map(function(h){return [h[1],h[2]];});
  var hlBot=spec.hlines.filter(function(h){return h[0]==='bottom';}).map(function(h){return [h[1],h[2]];});
  panel(els[0],spec.top,spec.top.map(function(s){return s.replace(/_/g,' ');}),spec.top_label,hlTop,170,spec.x_label);
  panel(els[1],spec.bottom,spec.bottom_names,spec.bottom_label,hlBot,230,spec.x_label);
  card.querySelector('.reset').addEventListener('click',function(){
    var x0=t[0], x1=t[n-1];
    plots.forEach(function(p){ p.setScale('x',{min:x0,max:x1});
      Object.keys(p.scales).forEach(function(k){ if(k!=='x') p.setScale(k,{min:null,max:null}); });
      p.setData(p.data,true); });
  });
  window.addEventListener('resize',function(){var ww=card.querySelector('.plots').clientWidth;
    plots.forEach(function(p){p.setSize({width:ww,height:p.height});});});
}

var specs=JSON.parse(document.getElementById('specs').textContent);
var start=function(card){ if(card._done) return; card._done=true;
  var spec=specs[card.getAttribute('data-k')];
  load(spec).then(function(txt){ build(card,spec,txt); })
    .catch(function(e){ card.querySelector('.plots').innerHTML='<div class="err">'+e+'</div>'; }); };
var cards=document.querySelectorAll('.card[data-k]');
if('IntersectionObserver' in window){
  var io=new IntersectionObserver(function(es){es.forEach(function(e){ if(e.isIntersecting){ start(e.target); io.unobserve(e.target);} });},{rootMargin:'300px'});
  cards.forEach(function(c){io.observe(c);});
} else cards.forEach(start);
if(location.hash){ var c=document.querySelector(location.hash); if(c&&c.getAttribute('data-k')) start(c); }
document.querySelectorAll('td.t a').forEach(function(a){ a.addEventListener('click',function(){
  var c=document.querySelector(a.getAttribute('href')); if(c) start(c); }); });
})();
"""


def write_dev_html(res, path: str, label: str = "", data_mode: str = "embed") -> str:
    cols, rows = build_rows(res)
    proj = res.project
    data_dir = os.path.splitext(path)[0] + "_data"
    rel_dir = os.path.basename(data_dir)
    by_name = {c.name: c for c in res.cases}
    pair_of = {x.rms_case: x.emt_case for x in res.cmp_rows}

    # ---- graphs: one CSV per flagged metric type of each test
    specs, cards, embeds, first_card = {}, [], [], {}
    n = 0
    for row in rows:
        c = row["case"]
        worst = "R" if any(lab == "Non-compliance" for _v, lab, _t in row["cells"].values()) else "O"
        for kind in cd.concerns_for(row["cells"]):
            pair = (c, by_name[pair_of[c.name]]) if kind == "cmp" and c.name in pair_of else None
            try:
                d = cd.build(c, kind, res.criteria, pair)
            except Exception:                         # a graph must never stop the report
                d = None
            if d is None or d["data"].size == 0:
                continue
            n += 1
            key = f"g{n:02d}"
            fname = f"ind_{n:02d}_{_safe(row['test'])}_{kind}.csv"
            cd.write_csv(d, os.path.join(data_dir, fname))
            msgs = [tip for k, (_v, lab, tip) in row["cells"].items()
                    if lab and (("cmp" if k.startswith("CMP_") else cd.CONCERN.get(k)) == kind or (kind == "trip" and k == "ride"))]
            msg = (msgs[0] if msgs else "").split(" | ")[0]
            specs[key] = dict(id="csv-" + key, csv=f"{rel_dir}/{fname}", top=d["top"], bottom=d["bottom"],
                              bottom_names=d["bottom_names"], top_label=d["top_label"], bottom_label=d["bottom_label"],
                              x_label=d["x_label"], overlay=d["overlay"],
                              hlines=[[p, float(v), l] for p, v, l in d["hlines"]],
                              vlines=[[float(v), l] for v, l in d["vlines"]])
            anchor = f"g-{key}"
            first_card.setdefault(row["test"], anchor)
            cards.append(
                f'<div class="card" id="{anchor}" data-k="{key}"><h3 class="{worst}">{html.escape(row["test"])} – '
                f'{html.escape(d["title"])}</h3><div class="msg">{html.escape(msg)}</div>'
                f'<div class="plots"><div class="plot"></div><div class="plot"></div></div>'
                f'<div class="bar"><button class="reset" type="button">Reset zoom</button>'
                f'<a href="{rel_dir}/{fname}" download>CSV data</a><span>{html.escape(row["conditions"])}</span></div></div>')
            if data_mode == "embed":
                embeds.append(f'<script type="text/csv" id="csv-{key}">\n{cd.csv_text(os.path.join(data_dir, fname))}</script>')

    # ---- compact table: only the red / orange indicators, one line each, grouped by test
    th = ("<tr><th>Test</th><th>Study</th><th>Conditions (CTUIL list)</th><th>Indicator</th>"
          "<th>Value</th><th>Unit / target</th></tr>")
    body = []
    for row in rows:
        items = flagged_items(cols, row)
        if not items:
            continue
        a = first_card.get(row["test"])
        tcell = f'<a href="#{a}">{html.escape(row["test"])}</a>' if a else html.escape(row["test"])
        span = f' rowspan="{len(items)}"' if len(items) > 1 else ""
        for i, (h, u, dcm, v, lab, tip) in enumerate(items):
            cls = "R" if lab == "Non-compliance" else "O"
            word = "Beyond the limit" if cls == "R" else "Close to the limit / review"
            tip_html = f"<b>{word}</b><br>" + "<br>".join(html.escape(x) for x in (tip or "").split(" | ") if x)
            lead = (f'<td class="t"{span}>{tcell}</td><td class="s"{span}>{html.escape(row["study"])}</td>'
                    f'<td class="c"{span}>{html.escape(row["conditions"])}</td>') if i == 0 else ""
            last = ' class="end"' if i == len(items) - 1 else ""
            body.append(f'<tr{last}>{lead}<td class="i">{html.escape(h)}</td>'
                        f'<td class="n {cls}" data-tip="{html.escape(tip_html, quote=True)}" '
                        f'aria-label="{html.escape(word + ": " + (tip or ""), quote=True)}">{html.escape(_fmt(v, dcm))}</td>'
                        f'<td class="u">{html.escape(u or "")}</td></tr>')
    if body:
        table = f'<div class="tbl"><table><thead>{th}</thead><tbody>{"".join(body)}</tbody></table></div>'
    else:
        table = '<div class="tbl"><div class="none">No red or orange indicator in the analysed results.</div></div>'

    graphs = ""
    if cards:
        graphs = ('<h2>Graphs for debugging</h2><p class="hint">Top: input applied by the test. Bottom: quantity concerned. '
                  'Red dashed = limit. Drag to zoom (horizontal, vertical or box), double-click or “Reset zoom” to go back; '
                  'the two panels zoom together and the legend shows the values under the cursor. '
                  'Each graph reads its values from the CSV file linked below it.</p>'
                  f'<div class="grid">{"".join(cards)}</div>')

    meta = (f"{html.escape(str(proj.get('project_name', '')))}{'  |  ' + html.escape(label) if label else ''}  |  "
            f"{proj.get('connectivity_quantum_mw')} MW, POI {proj.get('vbase_kv')} kV  |  CTUIL List of Studies Rev.0 "
            f"(09.03.2025)  |  {len(res.cases)} result files analysed  |  generated {_dt.datetime.now():%d-%m-%Y %H:%M}")
    lic = _vendor("uPlot_LICENSE.txt").replace("--", "- -")
    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CON-4 Model Indicators</title>
<!-- Charts: uPlot v1.6.30, MIT licence:
{lic}
-->
<style>{_vendor("uPlot.min.css")}</style><style>{CSS}</style></head>
<body><div class="wrap">
<h1>CON-4 model self-assessment – tests with red / orange indicators</h1>
<div class="meta">{meta}</div>
<div class="legend"><span><span class="sw r"></span>Red = beyond the limit</span>
<span><span class="sw o"></span>Orange = close to the limit / needs review</span>
<span>Only indicators to be improved are listed (a test with several appears on several lines); hover a value for the reason. Click a test ID for its graph.</span></div>
{table}
{graphs}
<div class="disc">{html.escape(DISCLAIMER.replace("in this sheet", "on this page"))}</div>
</div><div id="tt"></div>
<script type="application/json" id="specs">{_script_json(specs)}</script>
{"".join(embeds)}
<script>{_vendor("uPlot.iife.min.js")}</script>
<script>{JS}</script>
</body></html>"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(doc)
    return path
