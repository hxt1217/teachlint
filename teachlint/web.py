"""teachlint.web — 交互式 HTML 审计报告（单文件、零依赖）

这个渲染器是「网页形态」的核心资产：
  · 本地直接产出单个 .html，双击浏览器打开，不装任何东西
  · 之后要接进 Instructional Agents 的 FastAPI，只要把同一段 HTML 挂到路由上

界面要回答评审最想看的一件事：**这条问题，凭什么说它存在？**
所以每个问题都能点开，直接跳到原文的那张表、那一行。
"""
from __future__ import annotations

import html
import json
from typing import Any

from .model import DesignSpec
from .report import AuditReport

SEV_LABEL = {"high": "严重", "medium": "中等", "low": "提示"}


def _item_index(spec: DesignSpec) -> dict[str, dict[str, Any]]:
    """条目 ID -> 条目（含来源表行）。"""
    idx: dict[str, dict[str, Any]] = {}
    for g in spec.goals:
        idx[g.id] = {"kind": "goal", "id": g.id, "name": g.text, "table": g.src_table,
                     "row": g.src_row, "module": g.module}
    for a in spec.activities:
        idx[a.id] = {"kind": "activity", "id": a.id, "name": a.name, "table": a.src_table,
                     "row": a.src_row, "module": a.module}
    for e in spec.assessments:
        idx[e.id] = {"kind": "assessment", "id": e.id, "name": e.method, "table": e.src_table,
                     "row": e.src_row, "module": e.module}
    for t in spec.tools:
        idx[t.id] = {"kind": "tool", "id": t.id, "name": t.name, "table": t.src_table,
                     "row": t.src_row, "module": t.module}
    return idx


def _locations(spec: DesignSpec, rule_id: str, targets: list[str]) -> list[dict[str, Any]]:
    """算出这条问题应该让人去看文档的哪些位置。"""
    idx = _item_index(spec)
    locs: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    for tid in targets:
        it = idx.get(tid)
        if not it or not it["table"]:
            continue
        key = (it["table"], it["row"])
        if key in seen:
            continue
        seen.add(key)
        locs.append({"table": it["table"], "row": it["row"], "item": tid,
                     "name": it["name"], "note": it["kind"]})
    # R5 是跨表问题：工具没进评价设计，光看工具那行看不出毛病，
    # 必须同时把评价表摆出来，让人看到那一列是空的。
    if rule_id == "R5":
        eval_tables = sorted({e.src_table for e in spec.assessments if e.src_table})
        for t in eval_tables:
            if (t, 0) in seen:
                continue
            seen.add((t, 0))
            locs.append({"table": t, "row": 0, "item": "", "name": "", "note": "eval_table"})
    return locs


def build_payload(spec: DesignSpec, report: AuditReport,
                  suggestions: dict[str, str] | None = None,
                  tables: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    suggestions = suggestions or {}
    rules = []
    for r in report.results:
        rules.append({
            "id": r.rule_id, "name": r.name, "weight": r.weight,
            "coverage": round(r.coverage, 4), "passed": r.passed,
            "desc": r.description,
            "issues": len(r.findings),
        })
    findings = []
    for f in report.findings:
        key = f"{f.rule_id}::{','.join(f.targets)}::{f.title}"
        findings.append({
            "rule_id": f.rule_id, "title": f.title, "detail": f.detail,
            "severity": f.severity, "sev_label": SEV_LABEL.get(f.severity, f.severity),
            "targets": f.targets,
            "suggestion": suggestions.get(key, ""),
            "locations": _locations(spec, f.rule_id, f.targets),
        })
    return {
        "title": spec.title or report.title,
        "score": report.score,
        "meta": report.meta,
        "rules": rules,
        "findings": findings,
        "tables": tables or [],
        "spec": {
            "goals": [{"id": g.id, "name": g.text, "module": g.module,
                       "table": g.src_table, "row": g.src_row} for g in spec.goals],
            "activities": [{"id": a.id, "name": a.name, "module": a.module,
                            "table": a.src_table, "row": a.src_row} for a in spec.activities],
            "assessments": [{"id": e.id, "name": e.method, "module": e.module,
                             "table": e.src_table, "row": e.src_row} for e in spec.assessments],
            "tools": [{"id": t.id, "name": t.name, "module": t.module,
                       "table": t.src_table, "row": t.src_row,
                       "in_list": t.in_resource_list,
                       "in_content": t.used_in_content,
                       "in_assess": t.used_in_assessment,
                       "role": t.role_note} for t in spec.tools],
        },
    }


CSS = """
:root{
  --bg:#f6f7f9; --card:#fff; --ink:#1b1f24; --sub:#5b6470; --line:#e3e6ea;
  --ok:#2f855a; --ok-bg:#e8f5ee; --bad:#c53030; --bad-bg:#fdecec; --warn:#b7791f;
  --accent:#1f4e79;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
  font-family:"Microsoft YaHei","PingFang SC","Source Han Sans SC",sans-serif;
  font-size:14px;line-height:1.7}
header{background:var(--card);border-bottom:1px solid var(--line);padding:20px 28px;
  display:flex;align-items:center;gap:28px;flex-wrap:wrap}
header h1{font-size:18px;margin:0;font-weight:700}
.meta{color:var(--sub);font-size:13px}
.meta b{color:var(--ink)}
.score{margin-left:auto;text-align:right}
.score b{font-size:34px;color:var(--accent);line-height:1}
.score span{color:var(--sub);font-size:12px;display:block}
main{display:grid;grid-template-columns:minmax(420px,46%) 1fr;gap:0;height:calc(100vh - 96px)}
#left{overflow:auto;padding:18px 20px 60px;border-right:1px solid var(--line)}
#right{overflow:auto;padding:18px 22px 60px;background:#fbfcfd}
h2.sec{font-size:12px;color:var(--sub);font-weight:700;letter-spacing:.1em;
  margin:22px 0 10px}
h2.sec:first-child{margin-top:0}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;margin-bottom:10px;overflow:hidden}
.rule{display:grid;grid-template-columns:1fr 130px 96px;gap:10px;align-items:center;
  padding:9px 12px;border-bottom:1px solid var(--line);font-size:13px}
.rule:last-child{border-bottom:0}
.rule .rid{font-weight:700;color:var(--accent);margin-right:6px}
.bar{height:7px;background:#eceff2;border-radius:4px;overflow:hidden}
.bar i{display:block;height:100%;background:var(--ok)}
.bar.bad i{background:var(--bad)}
.rule .num{text-align:right;color:var(--sub);font-variant-numeric:tabular-nums}
.finding{border:1px solid var(--line);border-radius:8px;background:var(--card);margin-bottom:8px}
.fhead{display:flex;gap:10px;align-items:flex-start;padding:11px 13px;cursor:pointer}
.fhead:hover{background:#fafbfc}
.sev{flex:none;font-size:11px;padding:1px 7px;border-radius:4px;font-weight:700}
.sev.high{background:var(--bad-bg);color:var(--bad)}
.sev.medium{background:#fdf6e3;color:var(--warn)}
.sev.low{background:#eef2f7;color:var(--sub)}
.ftitle{flex:1;font-size:13.5px}
.fbody{display:none;padding:2px 13px 13px;border-top:1px dashed var(--line)}
.finding.open .fbody{display:block}
.fbody dl{margin:10px 0 0}
.fbody dt{color:var(--sub);font-size:12px;margin-top:8px}
.fbody dd{margin:2px 0 0;font-size:13px}
.locbtn{display:inline-block;margin:4px 6px 0 0;padding:4px 10px;font-size:12px;
  border:1px solid var(--accent);color:var(--accent);border-radius:5px;cursor:pointer;
  background:#fff;transition:.15s;font-family:inherit}
.locbtn:hover{background:var(--accent);color:#fff}
table{border-collapse:collapse;width:100%;background:var(--card);font-size:12.5px}
th{background:#eef3f7;border:1px solid var(--line);padding:6px 8px;text-align:left}
td{border:1px solid var(--line);padding:6px 8px;vertical-align:top}
tr.hit td{background:#fff4d6;box-shadow:inset 3px 0 0 #d69e2e}
.empty{color:var(--sub);padding:20px;text-align:center}
.hint{font-size:12px;color:var(--sub);margin-bottom:12px}
.tblhd{padding:9px 12px;cursor:pointer;font-size:13px;font-weight:700;
  display:flex;align-items:center;gap:6px}
.tblhd:hover{background:#f7f9fa}
.tblhd .cnt{color:var(--sub);font-weight:400;font-size:12px;margin-left:auto}
.tblbody{display:none;padding:0 0 2px}
"""

JS = """
const D = window.__TEACHLINT__;
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;')
  .replace(/>/g,'&gt;').replace(/"/g,'&quot;');}
function el(tag, cls, h){const e=document.createElement(tag); if(cls)e.className=cls;
  if(h!==undefined)e.innerHTML=h; return e;}

function renderHead(){
  const m = D.meta||{};
  document.getElementById('h-title').textContent = D.title||'（无标题）';
  document.getElementById('h-meta').innerHTML =
    '目标 <b>'+(m.goals||0)+'</b> · 活动 <b>'+(m.activities||0)+'</b> · 评价 <b>'+
    (m.assessments||0)+'</b> · 工具 <b>'+(m.tools||0)+'</b> · 运行 <b>'+(m.rules_run||0)+'</b> 条规则';
  document.getElementById('h-score').innerHTML =
    '<b>'+D.score+'</b><span>一致性得分 / 100</span>';
}

function renderRules(){
  const box = document.getElementById('rules');
  D.rules.forEach(r=>{
    const pct = Math.round(r.coverage*100);
    const c = el('div','rule');
    c.innerHTML = '<div><span class="rid">'+r.id+'</span>'+esc(r.name)+'</div>'
      +'<div class="bar '+(r.passed?'':'bad')+'"><i style="width:'+pct+'%"></i></div>'
      +'<div class="num">'+pct+'% · '+(r.issues?r.issues+' 项':'通过')+'</div>';
    c.title = r.desc||'';
    box.appendChild(c);
  });
}

function renderFindings(){
  const box = document.getElementById('findings');
  if(!D.findings.length){
    box.appendChild(el('div','card','<div class="empty">没有发现问题，7 条规则全部通过。</div>'));
    return;
  }
  D.findings.forEach(f=>{
    const c = el('div','finding');
    const head = el('div','fhead');
    head.innerHTML = '<span class="sev '+f.severity+'">'+esc(f.sev_label)+'</span>'
      +'<div class="ftitle"><b>'+esc(f.rule_id)+'</b> '+esc(f.title)+'</div>';
    c.appendChild(head);
    const body = el('div','fbody');
    let h = '<dl><dt>涉及条目</dt><dd>'+esc(f.targets.join('、')||'全局')+'</dd>'
      +'<dt>问题</dt><dd>'+esc(f.detail)+'</dd>';
    if(f.suggestion) h += '<dt>修复建议</dt><dd>'+esc(f.suggestion)+'</dd>';
    h += '</dl>';
    body.innerHTML = h;
    if(f.locations.length){
      const w = el('div');
      w.innerHTML = '<div style="color:var(--sub);font-size:12px;margin-top:10px">到原文里看</div>';
      const wrap = el('div');
      f.locations.forEach(L=>{
        const b = el('button','locbtn','表'+L.table+(L.row?(' 第'+L.row+' 行'):'')
          +(L.name?(' · '+String(L.name).slice(0,20)):''));
        b.onclick = (ev)=>{ ev.stopPropagation(); locate(L.table, L.row); };
        wrap.appendChild(b);
      });
      w.appendChild(wrap);
      body.appendChild(w);
    }
    c.appendChild(body);
    head.onclick = ()=>{ c.classList.toggle('open');
      if(c.classList.contains('open')){ const f0=f.locations[0]; if(f0) locate(f0.table,f0.row); } };
    box.appendChild(c);
  });
}

function locate(tableIdx, rowIdx){
  const acc = document.getElementById('tbl-'+tableIdx);
  if(!acc) return;
  const body = acc.querySelector('.tblbody');
  body.style.display='block';
  acc.querySelector('.tblhd .arrow').textContent='▾';
  body.querySelectorAll('tr.hit').forEach(tr=>tr.classList.remove('hit'));
  if(rowIdx>0){
    const tr = body.querySelector('tr[data-row="'+rowIdx+'"]');
    if(tr){ tr.classList.add('hit'); tr.scrollIntoView({behavior:'smooth',block:'center'}); }
  } else {
    acc.scrollIntoView({behavior:'smooth',block:'start'});
  }
}

function renderTables(){
  const box = document.getElementById('tables');
  if(!D.tables.length){ box.innerHTML='<div class="empty">未载入原文表格。</div>'; return; }
  D.tables.forEach(t=>{
    const wrap = el('div','card'); wrap.id='tbl-'+t.index;
    const hd = el('div','tblhd');
    hd.innerHTML = '<span class="arrow">▸</span><span>表'+t.index+'　'+esc(t.caption||'')
      +'</span><span class="cnt">'+(t.rows||[]).length+' 行 × '+(t.header||[]).length+' 列</span>';
    const body = el('div','tblbody');
    let h='<table><thead><tr>'+(t.header||[]).map(x=>'<th>'+esc(x)+'</th>').join('')+'</tr></thead><tbody>';
    (t.rows||[]).forEach((r,i)=>{
      h += '<tr data-row="'+(i+1)+'">'+r.map(c=>'<td>'+esc(c)+'</td>').join('')+'</tr>';
    });
    h += '</tbody></table>';
    body.innerHTML = h;
    hd.onclick = ()=>{ const open = body.style.display==='block';
      body.style.display = open?'none':'block';
      hd.querySelector('.arrow').textContent = open?'▸':'▾'; };
    wrap.appendChild(hd); wrap.appendChild(body);
    box.appendChild(wrap);
  });
}

renderHead(); renderRules(); renderFindings(); renderTables();

// 深链：#f0 打开第 1 条问题并自动定位，方便演示与分享
(function(){
  const m = /^#f(\d+)$/.exec(location.hash||'');
  if(!m) return;
  const cards = document.querySelectorAll('#findings .finding');
  const c = cards[parseInt(m[1],10)];
  if(c) c.querySelector('.fhead').click();
})();
"""


def render_html(payload: dict[str, Any]) -> str:
    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>教学设计一致性审计报告 · {html.escape(payload.get('title', ''))}</title>
<style>{CSS}</style></head>
<body>
<header>
  <div>
    <h1 id="h-title"></h1>
    <div class="meta" id="h-meta"></div>
  </div>
  <div class="score" id="h-score"></div>
</header>
<main>
  <section id="left">
    <h2 class="sec">规则体检表</h2>
    <div class="card" id="rules"></div>
    <h2 class="sec">问题清单</h2>
    <div id="findings"></div>
  </section>
  <section id="right">
    <div class="hint">点左边任一问题，右边自动定位到原文对应位置并高亮；点表标题展开或收起。</div>
    <div id="tables"></div>
  </section>
</main>
<script>window.__TEACHLINT__ = {data};</script>
<script>{JS}</script>
</body></html>"""
