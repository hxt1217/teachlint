/* teachlint 前端 —— 教学设计质量工作台
 *
 * 核心循环：看问题 → 找到原文那一格 → 自己动手改 → 保存并复审 → 看轨迹
 * 系统只做核对与提示，写什么由人决定。
 */
"use strict";

const S = {
  docId: "",
  data: null,
  findings: [],
  tables: [],
  active: null,        // 当前选中的问题
  cell: null,          // 当前选中的单元格 {t,r,c}
  editor: null,        // {ta, t, r, c, editStart}
  tableView: "all",
  strokes: [],
  inkMode: null,
  tasks: [],
  groups: {},
  groupOrder: [],
  activeTask: "",
  rejectFor: null,
};

const $ = (id) => document.getElementById(id);
const SEV_CLASS = { high: "high", medium: "medium", low: "low" };
const STATUS_CLASS = { "未处理": "s0", "仍待改": "s1", "已解决": "s2", "已驳回": "s3" };

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
}

function toast(msg, kind) {
  const t = $("toast");
  t.textContent = msg;
  t.className = "toast" + (kind ? " " + kind : "");
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { t.hidden = true; }, 4200);
}

async function api(path, opts) {
  const res = await fetch(path, opts);
  if (!res.ok) {
    let detail = res.statusText;
    try { const j = await res.json(); detail = j.detail || detail; } catch (e) { /* 非 JSON 错误 */ }
    throw new Error(detail);
  }
  return res.json();
}

/* ================================================================ 启动 */

function init() {
  document.querySelectorAll(".tab").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll(".tab").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
      $("panel-" + b.dataset.tab).classList.add("active");
      if (b.dataset.tab === "trajectory") renderTrajectory();
      if (b.dataset.tab === "rules") loadRules();
    };
  });

  $("btn-upload").onclick = () => $("file-input").click();
  $("file-input").onchange = onUpload;
  $("doc-select").onchange = (e) => { if (e.target.value) loadDoc(e.target.value); };
  $("filter-sev").onchange = renderFindings;
  $("filter-status").onchange = renderFindings;
  $("btn-compare").onclick = renderExperiment;
  $("btn-export").onclick = (e) => {
    if (!S.docId) { e.preventDefault(); toast("先载入一份方案"); return; }
    e.currentTarget.href = "/api/documents/" + S.docId + "/export";
  };

  $("tables").addEventListener("click", onCellClick);
  $("tables").addEventListener("dblclick", onCellDblClick);

  document.querySelectorAll(".inkbar .tool").forEach((b) => {
    b.onclick = () => onInkTool(b.dataset.ink);
  });

  $("btn-submit").onclick = onSubmit;

  loadDocs();
  loadRules();
}

async function loadDocs() {
  try {
    const j = await api("/api/documents");
    const sel = $("doc-select");
    const cur = sel.value;
    sel.innerHTML = "";
    const first = el("option", null, "（文档库）");
    first.value = "";
    sel.appendChild(first);
    (j.items || []).forEach((d) => {
      const o = el("option", null, `${d.title || d.name} · ${d.score} 分`);
      o.value = d.id;
      sel.appendChild(o);
    });
    sel.value = cur;
    if (!S.docId && (j.items || []).length) loadDoc(j.items[0].id);
  } catch (e) { console.warn(e); }
}

async function onUpload() {
  const f = $("file-input").files[0];
  if (!f) return;
  const fd = new FormData();
  fd.append("file", f);
  fd.append("use_llm", "false");
  toast("正在抽取与审计……");
  try {
    const j = await api("/api/documents", { method: "POST", body: fd });
    await loadDocs();
    $("doc-select").value = j.doc_id;
    applyDoc(j);
    toast(`已载入：${j.score} 分，${(j.findings || []).length} 项问题`, "good");
  } catch (e) {
    toast("载入失败：" + e.message, "bad");
  }
  $("file-input").value = "";
}

async function loadDoc(id) {
  try {
    const j = await api("/api/documents/" + id);
    applyDoc(j);
  } catch (e) { toast("载入失败：" + e.message, "bad"); }
}

function applyDoc(j) {
  S.docId = j.doc_id || "";
  S.data = j;
  S.findings = j.findings || [];
  S.tables = j.tables || [];
  S.active = null;
  S.cell = null;
  S.editor = null;
  S.tableView = "all";
  S.rejectFor = null;
  $("audit-empty").hidden = true;
  $("workbench").hidden = false;
  $("tasks-empty").hidden = true;
  $("tasks-layout").hidden = false;
  $("learner-empty").hidden = true;
  $("learner-body").hidden = false;
  $("exp-empty").hidden = true;
  $("exp-body").hidden = false;
  $("traj-empty").hidden = true;
  $("traj-body").hidden = false;
  renderAll();
  loadAdvice();
  loadTasks();
  loadSubmissions();
  renderTrajectory();
}

/* ================================================================ 渲染 */

function renderAll() {
  renderScore();
  renderFindings();
  renderTables();
  renderAnnotation();
}

function renderScore() {
  const d = S.data;
  if (!d) return;
  $("score").textContent = d.score;
  const m = d.meta || {};
  $("score-meta").textContent =
    `目标 ${m.goals || 0} · 活动 ${m.activities || 0} · 评价 ${m.assessments || 0} · 工具 ${m.tools || 0} · 规则 ${m.rules_run || 0} 条`;
  const bar = $("rulebar");
  bar.innerHTML = "";
  (d.rules || []).forEach((r) => {
    const row = el("div", "rb");
    row.appendChild(el("b", null, r.id));
    const b = el("div", "bar");
    const i = el("i");
    const cov = Math.round((r.coverage || 0) * 100);
    i.style.width = cov + "%";
    if (r.issues) i.className = cov < 50 ? "low" : "mid";
    b.appendChild(i);
    row.appendChild(b);
    row.appendChild(el("span", null, cov + "%"));
    row.title = r.name + " · " + r.desc;
    row.onclick = () => {
      const f = S.findings.find((x) => x.rule_id === r.id);
      if (f) selectFinding(f);
    };
    bar.appendChild(row);
  });
}

function renderFindings() {
  const box = $("findings");
  box.innerHTML = "";
  const sev = $("filter-sev").value;
  const st = $("filter-status").value;
  const list = S.findings.filter((f) =>
    (!sev || f.severity === sev) && (!st || (f.status || "未处理") === st));
  if (!list.length) {
    box.appendChild(el("p", "hint", "没有符合条件的问题。"));
    return;
  }
  list.forEach((f) => {
    const card = el("div", "finding" + (S.active === f ? " sel" : ""));
    const head = el("div", "f-head");
    head.appendChild(el("span", "sev " + SEV_CLASS[f.severity], f.sev_label));
    head.appendChild(el("span", "f-title", f.title));
    head.appendChild(el("span", "f-rule", f.rule_id));
    const status = f.status || "未处理";
    head.appendChild(el("span", "st-tag " + (STATUS_CLASS[status] || "s0"), status));
    card.appendChild(head);
    card.appendChild(el("div", "f-detail", f.detail));

    const loc = (f.locations || [])[0];
    const acts = el("div", "f-acts");
    if (loc && loc.table) {
      const b = el("button", "btn small", `到原文：表${loc.table} 第${loc.row} 行 第${loc.col} 列`);
      b.onclick = (e) => { e.stopPropagation(); selectFinding(f); };
      acts.appendChild(b);
    }
    if (f.reject_note) acts.appendChild(el("span", "hint", "驳回理由：" + f.reject_note));
    card.appendChild(acts);

    card.onclick = () => selectFinding(f);
    box.appendChild(card);
  });
}

function renderTables() {
  const box = $("tables");
  box.innerHTML = "";
  const tabs = $("table-tabs");
  tabs.innerHTML = "";

  const mk = (label, key, on) => {
    const b = el("button", on ? "on" : "", label);
    b.onclick = () => { S.tableView = key; renderTables(); };
    tabs.appendChild(b);
  };
  mk("全部 " + S.tables.length + " 张", "all", S.tableView === "all");
  S.tables.forEach((t) => {
    const hit = S.findings.some((f) => (f.locations || []).some((l) => l.table === t.index));
    mk((hit ? "● " : "") + "表" + t.index, t.index, S.tableView === t.index);
  });

  const list = S.tableView === "all" ? S.tables : S.tables.filter((t) => t.index === S.tableView);
  list.forEach((t) => box.appendChild(buildTable(t)));
  mountInk();
  if (S.active) {
    const loc = (S.active.locations || [])[0];
    if (loc && loc.table) highlight(loc);
  }
}

function buildTable(t) {
  const wrap = el("div", "tbl");
  wrap.dataset.table = t.index;
  wrap.appendChild(el("div", "tbl-cap", t.caption || ("表" + t.index)));
  const tb = el("table");
  const thead = el("thead");
  const trh = el("tr");
  (t.header || []).forEach((h) => trh.appendChild(el("th", null, h)));
  thead.appendChild(trh);
  tb.appendChild(thead);
  const tbody = el("tbody");
  (t.rows || []).forEach((row, ri) => {
    const tr = el("tr");
    row.forEach((cell, ci) => {
      const td = el("td", null, cell);
      td.dataset.t = t.index;
      td.dataset.r = ri + 1;
      td.dataset.c = ci + 1;
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  });
  tb.appendChild(tbody);
  wrap.appendChild(tb);
  return wrap;
}

function cellEl(t, r, c) {
  return $("tables").querySelector(`td[data-t="${t}"][data-r="${r}"][data-c="${c}"]`);
}

function highlight(loc) {
  $("tables").querySelectorAll("td.hit, td.sel").forEach((n) => n.classList.remove("hit", "sel"));
  const td = cellEl(loc.table, loc.row, loc.col);
  if (td) {
    td.classList.add("hit", "sel");
    td.scrollIntoView({ block: "center", behavior: "smooth" });
  }
}

/* ================================================================ 交互 */

function onCellClick(ev) {
  const td = ev.target.closest("td");
  if (!td || td.querySelector("textarea")) return;
  selectCell(+td.dataset.t, +td.dataset.r, +td.dataset.c);
}

function onCellDblClick(ev) {
  const td = ev.target.closest("td");
  if (!td) return;
  enterEdit(+td.dataset.t, +td.dataset.r, +td.dataset.c);
}

function findingsAtCell(t, r, c) {
  return S.findings.filter((f) =>
    (f.locations || []).some((l) => l.table === t && l.row === r && l.col === c));
}

function selectCell(t, r, c) {
  S.cell = { t, r, c };
  const fs = findingsAtCell(t, r, c);
  S.active = fs[0] || null;
  $("tables").querySelectorAll("td.sel").forEach((n) => n.classList.remove("sel"));
  const td = cellEl(t, r, c);
  if (td) td.classList.add("sel");
  renderFindings();
  renderAnnotation();
}

function selectFinding(f) {
  S.active = f;
  S.rejectFor = null;
  const loc = (f.locations || [])[0];
  if (loc && loc.table) {
    S.tableView = loc.table;
    renderTables();
    highlight(loc);
    S.cell = { t: loc.table, r: loc.row, c: loc.col };
  }
  if (window.Ink) Ink.setActiveFinding(f.key);
  $("ink-hint").textContent = f.key
    ? "圈画会绑到：" + f.rule_id + " " + f.title.slice(0, 18)
    : "先选一条问题，圈画会绑到它";
  renderFindings();
  renderAnnotation();
}

/* ---- 批注面板 ---- */

function renderAnnotation() {
  const box = $("annotation");
  box.innerHTML = "";
  const f = S.active;
  if (!f) {
    if (S.cell) {
      const snap = cellSnapshot(S.cell.t, S.cell.r, S.cell.c);
      const b = el("div", "anno-block");
      b.appendChild(el("div", "anno-h", el("b", null,
        "表" + S.cell.t + " 第" + S.cell.r + " 行 第" + S.cell.c + " 列")));
      b.appendChild(el("div", "anno-sec", "列名：" + (snap.col_name || "（未知）")));
      b.appendChild(el("div", "anno-sec", snap.text));
      const rel = findingsAtCell(S.cell.t, S.cell.r, S.cell.c);
      if (rel.length) {
        const sec = el("div", "anno-sec");
        sec.appendChild(el("div", "k", "这一格关联的问题"));
        rel.forEach((x) => {
          const bb = el("button", "btn small", x.rule_id + " " + x.title);
          bb.style.marginRight = "6px";
          bb.onclick = () => selectFinding(x);
          sec.appendChild(bb);
        });
        b.appendChild(sec);
      }
      const tools = el("div", "anno-sec");
      const eb = el("button", "btn primary", "修改这一格");
      eb.onclick = () => enterEdit(S.cell.t, S.cell.r, S.cell.c);
      tools.appendChild(eb);
      b.appendChild(tools);
      box.appendChild(b);
      return;
    }
    const e = el("div", "anno-empty");
    e.appendChild(el("p", null, "选中一个单元格，或点左侧任一问题。"));
    e.appendChild(el("p", "hint", "这里会显示：判定依据、标准出处、AI 参考文案、改完怎么复审。"));
    box.appendChild(e);
    return;
  }

  // ---- 选中了问题 ----
  const head = el("div", "anno-block");
  const hh = el("div", "anno-h");
  hh.appendChild(el("span", "sev " + SEV_CLASS[f.severity], f.sev_label));
  hh.appendChild(el("b", null, f.title));
  hh.appendChild(el("span", "st-tag " + (STATUS_CLASS[f.status || "未处理"] || "s0"), f.status || "未处理"));
  head.appendChild(hh);
  head.appendChild(el("div", "f-detail", f.detail));

  const loc = (f.locations || [])[0];
  if (loc && loc.table) {
    const sec = el("div", "anno-sec");
    sec.appendChild(el("div", "k", "落点"));
    sec.appendChild(el("div", null,
      `表${loc.table} 第${loc.row} 行 第${loc.col} 列` + (loc.name ? "　·　" + loc.name : "")));
    head.appendChild(sec);
  }

  const std = f.standard || {};
  if (std.dimension) {
    const sec = el("div", "anno-sec");
    sec.appendChild(el("div", "k", `判定依据　${std.dimension} ${std.dimension_name}`));
    sec.appendChild(el("div", null, std.criterion || ""));
    sec.appendChild(el("div", "advice-src", "出处：" + (std.source || "")));
    head.appendChild(sec);
  }

  // AI 参考文案：只给方向，不写进文档
  const asec = el("div", "anno-sec");
  asec.appendChild(el("div", "k", "AI 参考文案（不会自动写入）"));
  if (f.advice) {
    asec.appendChild(el("div", "advice-box", f.advice));
    if (f.advice_evidence) asec.appendChild(el("div", "advice-src", f.advice_evidence));
    const row = el("div", "cell-tools");
    const fill = el("button", "btn small", "填入编辑框");
    fill.onclick = () => fillAdvice();
    const cp = el("button", "btn small", "复制");
    cp.onclick = () => {
      if (!navigator.clipboard) { toast("浏览器不支持剪贴板，请手动选取", "bad"); return; }
      navigator.clipboard.writeText(f.advice).then(
        () => toast("已复制参考文案", "good"),
        () => toast("复制失败，请手动选取", "bad"));
    };
    row.appendChild(fill);
    row.appendChild(cp);
    asec.appendChild(row);
  } else {
    asec.appendChild(el("div", "advice-empty", "暂无参考文案（零模型调用时用规则模板生成）。"));
  }
  head.appendChild(asec);

  // 修复动作（带落点）
  if ((f.repairs || []).length) {
    const sec = el("div", "anno-sec");
    sec.appendChild(el("div", "k", "可执行的修复动作"));
    f.repairs.forEach((h) => {
      const item = el("div", "repair-item");
      item.appendChild(el("div", "repair-act", h.action));
      if (h.note) item.appendChild(el("div", "repair-note", h.note));
      if (h.template) item.appendChild(el("div", "repair-tpl", h.template));
      if (h.loc && h.loc.table) {
        const b = el("button", "btn small", `到原文：表${h.loc.table} 第${h.loc.row} 行 第${h.loc.col} 列`);
        b.onclick = () => {
          S.tableView = h.loc.table;
          renderTables();
          highlight(h.loc);
        };
        item.appendChild(b);
      }
      sec.appendChild(item);
    });
    head.appendChild(sec);
  }

  // 操作区
  const act = el("div", "anno-sec");
  if (loc && loc.table) {
    const eb = el("button", "btn primary", "修改这一格");
    eb.onclick = () => enterEdit(loc.table, loc.row, loc.col);
    act.appendChild(eb);
  }
  const rb = el("button", "btn", "不采纳（写理由）");
  rb.style.marginLeft = "8px";
  rb.onclick = () => openReject(f);
  act.appendChild(rb);
  head.appendChild(act);
  box.appendChild(head);

  if (S.rejectFor === f.key) renderReject(box, f);
}

function cellSnapshot(t, r, c) {
  const tb = S.tables.find((x) => x.index === t);
  if (!tb) return { text: "", col_name: "" };
  const row = (tb.rows || [])[r - 1] || [];
  const header = tb.header || [];
  return { text: row[c - 1] || "", col_name: header[c - 1] || "" };
}

/* ---- 单元格编辑 ---- */

function enterEdit(t, r, c) {
  if (S.editor) saveEditor(false);
  const td = cellEl(t, r, c);
  if (!td) return;
  const snap = cellSnapshot(t, r, c);
  const ta = el("textarea", "cell-edit");
  ta.value = snap.text;
  td.innerHTML = "";
  td.classList.add("editing");
  td.appendChild(ta);

  const tools = el("div", "cell-tools");
  const save = el("button", "btn primary", "保存并复审");
  save.onclick = (e) => { e.stopPropagation(); saveEditor(true); };
  const cancel = el("button", "btn", "取消");
  cancel.onclick = (e) => { e.stopPropagation(); saveEditor(false); };
  tools.appendChild(save);
  tools.appendChild(cancel);
  tools.appendChild(el("span", "hint", "改的是原文这一格，保存后自动回写文档并复审"));
  td.appendChild(tools);

  S.editor = { ta, t, r, c, editStart: Date.now(), usedAdvice: false };
  ta.focus();
  ta.setSelectionRange(ta.value.length, ta.value.length);
}

function fillAdvice() {
  if (!S.editor) {
    const loc = S.active && (S.active.locations || [])[0];
    if (loc) enterEdit(loc.table, loc.row, loc.col);
    else { toast("先选中一格", "bad"); return; }
  }
  if (!S.active || !S.active.advice) { toast("这条没有参考文案", "bad"); return; }
  const ta = S.editor.ta;
  ta.value = ta.value ? ta.value + "\n" + S.active.advice : S.active.advice;
  S.editor.usedAdvice = true;
  ta.focus();
  toast("参考文案已填入编辑框。文档还没变，改完自己点保存。");
}

async function saveEditor(doSave) {
  const ed = S.editor;
  if (!ed) return;
  S.editor = null;
  const td = cellEl(ed.t, ed.r, ed.c);
  if (!doSave) {
    if (td) td.classList.remove("editing");
    renderTables();
    return;
  }
  const text = ed.ta.value;
  const elapsed = Date.now() - ed.editStart;
  const f = S.active;
  const body = {
    table: ed.t, row: ed.r, col: ed.c, text,
    finding_key: f ? f.key : "",
    rule_id: f ? f.rule_id : "",
    severity: f ? f.severity : "",
    advice: f ? (f.advice || "") : "",
    advice_source: f ? (f.advice_source || "") : "",
    used_advice: !!ed.usedAdvice,
    elapsed_ms: elapsed,
  };
  toast("正在回写文档并复审……");
  try {
    const j = await api(`/api/documents/${S.docId}/cells/edit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    S.data = j;
    S.findings = j.findings || [];
    S.tables = j.tables || S.tables;
    const ch = j.change || {};
    renderAll();
    const d = ch.delta || 0;
    toast(
      `复审完成：${ch.score_before} → ${ch.score_after} 分（${d >= 0 ? "+" : ""}${d}），` +
      `问题 ${ch.findings_before} → ${ch.findings_after} 项` + (ch.resolved ? "　这条已解决" : "　这条还没过"),
      ch.resolved ? "good" : "");
    renderTrajectory();
  } catch (e) {
    toast("保存失败：" + e.message, "bad");
    renderTables();
  }
}

/* ---- 驳回 ---- */

function openReject(f) {
  S.rejectFor = f.key;
  renderAnnotation();
  const ta = $("reject-text");
  if (ta) ta.focus();
}

function renderReject(box, f) {
  const sec = el("div", "anno-block");
  sec.appendChild(el("div", "anno-h", el("b", null, "不采纳：写一句理由")));
  sec.appendChild(el("div", "hint",
    "理由会进入规则健康度统计，也是这条决策的留痕。空理由不接受。"));

  const presets = ["此处已符合要求，规则误判", "本课不涉及该维度",
    "确实需要改，但本轮来不及", "与实际学情或课时限制冲突"];
  const row = el("div", "preset-row");
  presets.forEach((p) => {
    const b = el("button", "preset", p);
    b.onclick = () => {
      const ta = $("reject-text");
      ta.value = ta.value ? ta.value + " " + p : p;
      ta.focus();
    };
    row.appendChild(b);
  });
  sec.appendChild(row);

  const ta = el("textarea", "reject-text");
  ta.id = "reject-text";
  ta.placeholder = "为什么这条不用改？";
  sec.appendChild(ta);

  const btns = el("div", "cell-tools");
  const ok = el("button", "btn primary", "提交驳回");
  ok.onclick = async () => {
    const reason = ta.value.trim();
    if (reason.length < 4) { toast("至少写 4 个字", "bad"); return; }
    const loc = (f.locations || [])[0] || {};
    try {
      const j = await api(`/api/documents/${S.docId}/findings/reject`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          finding_key: f.key, rule_id: f.rule_id, severity: f.severity,
          reason, loc, elapsed_ms: 0,
        }),
      });
      S.data = j;
      S.findings = j.findings || [];
      S.rejectFor = null;
      renderAll();
      toast("已记录驳回理由", "good");
      renderTrajectory();
    } catch (e) { toast("驳回失败：" + e.message, "bad"); }
  };
  btns.appendChild(ok);
  sec.appendChild(btns);
  box.appendChild(sec);
}

/* ---- 建议 ---- */

async function loadAdvice() {
  if (!S.docId) return;
  try {
    const j = await api(`/api/documents/${S.docId}/advice`);
    const adv = j.advice || {};
    let changed = false;
    S.findings.forEach((f) => {
      const a = adv[f.key];
      if (a) {
        f.advice = a.suggestion;
        f.advice_evidence = a.evidence;
        f.advice_source = a.source;
        changed = true;
      }
    });
    if (changed) { renderFindings(); renderAnnotation(); }
  } catch (e) { console.warn(e); }
}

/* ---- 手写 ---- */

function onInkTool(mode) {
  if (mode === "clear") {
    S.strokes = [];
    if (window.Ink) Ink.clear();
    toast("已清空圈画");
    return;
  }
  if (S.inkMode === mode) {
    S.inkMode = null;
    if (window.Ink) Ink.setEnabled(false);
  } else {
    S.inkMode = mode;
    if (window.Ink) { Ink.setTool(mode); Ink.setEnabled(true); }
    if (!S.active) toast("先选一条问题，圈画才会绑到它");
  }
  document.querySelectorAll(".inkbar .tool").forEach((b) => {
    b.classList.toggle("on", b.dataset.ink === S.inkMode);
  });
}

function mountInk() {
  if (!window.Ink) return;
  const box = $("tables");
  try { Ink.unmount(); } catch (e) { /* 首次没有实例 */ }
  Ink.mount(box, { color: "#e5484d", width: 3, tool: S.inkMode || "pen" });
  if (S.strokes && S.strokes.length) Ink.setStrokes(S.strokes);
  Ink.onChange((st) => { S.strokes = st; });
  Ink.setEnabled(!!S.inkMode);
  if (S.inkMode) Ink.setTool(S.inkMode);
}

/* ================================================================ 学习轨迹 */

async function renderTrajectory() {
  if (!S.docId) return;
  let tr;
  try { tr = await api(`/api/documents/${S.docId}/trajectory`); }
  catch (e) { return; }
  const grid = $("traj-grid");
  grid.innerHTML = "";
  $("traj-empty").hidden = true;
  $("traj-body").hidden = false;

  const g = tr.gain || {};
  const c1 = el("div", "tcard");
  c1.appendChild(el("h3", null, "前后测增益"));
  const kpi = el("div", "kpi");
  const mk = (v, l) => {
    const k = el("div", "k");
    k.appendChild(el("div", "v", v));
    k.appendChild(el("div", "l", l));
    return k;
  };
  kpi.appendChild(mk((g.score_first ?? "—") + " → " + (g.score_now ?? "—"), "一致性得分"));
  kpi.appendChild(mk((g.delta ?? 0) >= 0 ? "+" + (g.delta ?? 0) : (g.delta ?? 0), "分差"));
  kpi.appendChild(mk(`${g.findings_first ?? 0} → ${g.findings_now ?? 0}`, "问题数"));
  kpi.appendChild(mk(g.resolved ?? 0, "已解决"));
  kpi.appendChild(mk(g.rejected ?? 0, "已驳回"));
  c1.appendChild(kpi);
  grid.appendChild(c1);

  const c2 = el("div", "tcard");
  c2.appendChild(el("h3", null, "得分走势"));
  const cur = tr.score_curve || [];
  if (cur.length) c2.appendChild(buildTrend(cur));
  else c2.appendChild(el("p", "hint", "还没有改动记录。去「设计质检」里亲手改一格试试。"));
  grid.appendChild(c2);

  const c3 = el("div", "tcard");
  c3.appendChild(el("h3", null, "人机分工实况"));
  const a = tr.advice || {};
  const e = tr.efficiency || {};
  const tbl = el("table", "mini-table");
  [["动手次数", a.edits ?? 0],
   ["用了 AI 参考文案", `${a.used_advice ?? 0} 次（采纳率 ${Math.round((a.adoption_rate || 0) * 100)}%）`],
   ["参考文案平均改动幅度", `${Math.round((a.avg_similarity || 0) * 100)}%（越低说明人改得越多）`],
   ["平均每条耗时", e.avg_seconds != null ? `${e.avg_seconds} 秒` : "—"],
   ["累计投入", `${e.total_minutes ?? 0} 分钟`]].forEach(([k, v]) => {
    const tr2 = el("tr");
    tr2.appendChild(el("td", null, k));
    tr2.appendChild(el("td", null, v));
    tbl.appendChild(tr2);
  });
  c3.appendChild(tbl);
  grid.appendChild(c3);

  const c4 = el("div", "tcard");
  c4.appendChild(el("h3", null, "驳回理由分析"));
  const rc = tr.reason_clusters || [];
  if (!rc.length) {
    c4.appendChild(el("p", "hint", "还没有驳回记录。"));
  } else {
    rc.forEach((r) => {
      const box = el("div", "reason");
      box.appendChild(el("div", "r", r.reason));
      box.appendChild(el("div", "m",
        `${r.count} 次 · 占 ${Math.round((r.share || 0) * 100)}% · 规则 ${(r.rule_ids || []).join("、")}`));
      c4.appendChild(box);
    });
    c4.appendChild(el("div", "hint",
      "被反复驳回的规则，说明标准可能不适用于这类方案 —— 这正是公开盲区的入口。"));
  }
  grid.appendChild(c4);

  const c5 = el("div", "tcard");
  c5.appendChild(el("h3", null, "规则健康度"));
  const br = tr.by_rule || [];
  if (!br.length) {
    c5.appendChild(el("p", "hint", "还没有针对具体规则的动作。"));
  } else {
    const t2 = el("table", "mini-table");
    const hd = el("tr");
    ["规则", "维度", "改过", "已解决", "已驳回"].forEach((h) => hd.appendChild(el("th", null, h)));
    t2.appendChild(hd);
    br.forEach((r) => {
      const tr2 = el("tr");
      tr2.appendChild(el("td", null, r.rule_id));
      tr2.appendChild(el("td", null, `${r.dimension || ""} ${r.name || ""}`));
      tr2.appendChild(el("td", null, r.edited));
      tr2.appendChild(el("td", null, r.resolved));
      tr2.appendChild(el("td", null, r.rejected));
      t2.appendChild(tr2);
    });
    c5.appendChild(t2);
  }
  grid.appendChild(c5);

  const c6 = el("div", "tcard");
  c6.appendChild(el("h3", null, "标准维度覆盖"));
  const t3 = el("table", "mini-table");
  (tr.dimensions || []).forEach((d) => {
    const tr2 = el("tr");
    tr2.appendChild(el("td", null, `${d.id} ${d.name}`));
    tr2.appendChild(el("td", null, d.score + " 分"));
    tr2.appendChild(el("td", null, d.issues ? d.issues + " 项待改" : "通过"));
    t3.appendChild(tr2);
  });
  c6.appendChild(t3);
  grid.appendChild(c6);
}

function buildTrend(cur) {
  const W = 420, H = 120, P = 22;
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("class", "trend");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const pts = [{ v: cur[0].score_before ?? cur[0].score_after }];
  cur.forEach((c) => pts.push({ v: c.score_after }));
  const vals = pts.map((p) => p.v).filter((v) => v != null);
  const lo = Math.min.apply(null, vals) - 3;
  const hi = Math.max.apply(null, vals) + 3;
  const sx = (i) => P + (i / Math.max(1, pts.length - 1)) * (W - P * 2);
  const sy = (v) => H - P - ((v - lo) / Math.max(1, hi - lo)) * (H - P * 2);
  const path = document.createElementNS(ns, "path");
  path.setAttribute("class", "line");
  let d = "";
  pts.forEach((p, i) => {
    if (p.v == null) return;
    d += (d ? " L " : "M ") + sx(i) + " " + sy(p.v);
  });
  path.setAttribute("d", d);
  svg.appendChild(path);
  pts.forEach((p, i) => {
    if (p.v == null) return;
    const c = document.createElementNS(ns, "circle");
    c.setAttribute("class", "pt");
    c.setAttribute("cx", sx(i));
    c.setAttribute("cy", sy(p.v));
    c.setAttribute("r", 3.5);
    svg.appendChild(c);
    const l = document.createElementNS(ns, "text");
    l.setAttribute("class", "lbl");
    l.setAttribute("x", sx(i) - 8);
    l.setAttribute("y", sy(p.v) - 8);
    l.textContent = p.v;
    svg.appendChild(l);
  });
  return svg;
}

/* ================================================================ 任务卡 */

async function loadTasks() {
  if (!S.docId) return;
  try {
    const j = await api(`/api/documents/${S.docId}/tasks`);
    S.tasks = j.cards || [];
    // 后端给的是 {order: [...], groups: {...}}，分组顺序要按 order 走
    const g = j.groups || {};
    S.groupOrder = g.order || Object.keys(g.groups || {});
    S.groups = g.groups || {};
    renderTasks();
    const sel = $("learner-task");
    sel.innerHTML = "";
    S.tasks.forEach((c) => {
      const o = el("option", null, `${c.module || ""} ${c.title}`);
      o.value = c.activity_id;
      sel.appendChild(o);
    });
  } catch (e) { console.warn(e); }
}

function renderTasks() {
  const list = $("task-list");
  list.innerHTML = "";
  (S.groupOrder || Object.keys(S.groups)).forEach((mod) => {
    list.appendChild(el("div", "hint", mod));
    (S.groups[mod] || []).forEach((c) => {
      const it = el("div", "task-item");
      it.appendChild(el("div", null, c.title));
      it.appendChild(el("div", "mod", `${c.activity_id} · ${(c.steps || []).length} 步`));
      it.onclick = () => { S.activeTask = c.activity_id; renderTaskCard(); };
      if (c.activity_id === S.activeTask) it.classList.add("sel");
      list.appendChild(it);
    });
  });
  if (!S.activeTask && S.tasks.length) { S.activeTask = S.tasks[0].activity_id; renderTasks(); }
  renderTaskCard();
}

function renderTaskCard() {
  const box = $("task-card");
  box.innerHTML = "";
  const c = S.tasks.find((x) => x.activity_id === S.activeTask);
  if (!c) { box.appendChild(el("p", "hint", "选一个活动")); return; }
  box.appendChild(el("h2", null, c.title));
  box.appendChild(el("div", "hint", `${c.module || ""} · 来源 ${c.source_activity || ""}`));

  const blk = (label, items) => {
    const b = el("div", "block");
    b.appendChild(el("div", "lbl", label));
    const ul = el("ul");
    (items || []).forEach((i) => ul.appendChild(el("li", null, typeof i === "string" ? i : (i.text || i.name || ""))));
    b.appendChild(ul);
    return b;
  };
  box.appendChild(blk("学员要做的步骤", c.steps));
  if (c.deliverable) {
    const b = el("div", "block");
    b.appendChild(el("div", "lbl", "要提交的产出"));
    b.appendChild(el("div", null, c.deliverable));
    box.appendChild(b);
  }
  if ((c.goals || []).length) {
    const b = el("div", "block");
    b.appendChild(el("div", "lbl", "对应目标"));
    (c.goals || []).forEach((g) => b.appendChild(el("div", null, `${g.id || ""} ${g.text || g.name || ""}`)));
    box.appendChild(b);
  }
  if ((c.tools || []).length || (c.blocked_tools || []).length) {
    const b = el("div", "block");
    b.appendChild(el("div", "lbl", "可用工具"));
    (c.tools || []).forEach((t) => b.appendChild(el("span", "tool-chip", t.name || t.id)));
    (c.blocked_tools || []).forEach((t) => {
      const s = el("span", "tool-chip blocked", `${t.name || t.id}（R5 未回灌，已拦下）`);
      s.title = t.reason || "";
      b.appendChild(s);
    });
    box.appendChild(b);
  }
  if ((c.rubric || []).length) {
    const b = el("div", "block");
    b.appendChild(el("div", "lbl", "自评量规"));
    (c.rubric || []).forEach((d) => {
      const it = el("div", "rubric-item");
      it.appendChild(el("b", null, d.name || ""));
      it.appendChild(el("div", null, d.description || ""));
      b.appendChild(it);
    });
    box.appendChild(b);
  }
  (c.warnings || []).forEach((w) => box.appendChild(el("div", "warn", w)));
}

/* ================================================================ 学员端 */

async function loadSubmissions() {
  if (!S.docId) return;
  try {
    const j = await api(`/api/documents/${S.docId}/submissions`);
    const box = $("submissions");
    box.innerHTML = "";
    if (!(j.items || []).length) { box.appendChild(el("p", "hint", "还没有提交记录。")); return; }
    j.items.forEach((s) => {
      const it = el("div", "sub");
      const h = el("div", "sub-head");
      h.appendChild(el("b", null, s.student || "匿名"));
      h.appendChild(el("span", "hint",
        `初评 ${(s.result || {}).score ?? "—"} 分` +
        (s.teacher_score != null ? ` · 教师 ${s.teacher_score} 分` : "")));
      it.appendChild(h);
      it.appendChild(el("div", "sub-text", s.text || ""));
      if ((s.result || {}).missing && s.result.missing.length) {
        it.appendChild(el("div", "hint", "未覆盖维度：" + s.result.missing.join("、")));
      }
      if (s.teacher_note) it.appendChild(el("div", "hint", "教师批注：" + s.teacher_note));
      const row = el("div", "cell-tools");
      const sc = el("input");
      sc.type = "number"; sc.placeholder = "教师评分"; sc.style.width = "110px";
      sc.value = s.teacher_score != null ? s.teacher_score : "";
      const nt = el("input");
      nt.placeholder = "教师批注"; nt.style.flex = "1"; nt.minWidth = "140px";
      nt.value = s.teacher_note || "";
      const ok = el("button", "btn small", "保存复核");
      ok.onclick = async () => {
        try {
          await api(`/api/submissions/${s.id}/review`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ score: sc.value === "" ? null : Number(sc.value), note: nt.value }),
          });
          toast("已保存教师复核", "good");
          loadSubmissions();
        } catch (e) { toast("保存失败：" + e.message, "bad"); }
      };
      row.appendChild(sc); row.appendChild(nt); row.appendChild(ok);
      it.appendChild(row);
      box.appendChild(it);
    });
  } catch (e) { console.warn(e); }
}

async function onSubmit() {
  const aid = $("learner-task").value;
  if (!aid) { toast("先选一个任务卡", "bad"); return; }
  const text = $("submission-text").value;
  if (!text.trim()) { toast("产出内容不能为空", "bad"); return; }
  try {
    const j = await api(`/api/documents/${S.docId}/activities/${aid}/submit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, student: $("student-name").value || "匿名学员", self_check: {} }),
    });
    const r = j.result || {};
    const box = $("learner-result");
    box.innerHTML = "";
    box.appendChild(el("div", "res-score", (r.score ?? 0) + " 分"));
    (r.dimensions || []).forEach((d) => {
      const row = el("div", "dim-row");
      row.appendChild(el("span", "st " + (d.state === "covered" ? "covered" : "missing"),
        d.state === "covered" ? "已覆盖" : "未覆盖"));
      row.appendChild(el("span", null, d.name || ""));
      row.appendChild(el("span", "hint", d.detail || ""));
      box.appendChild(row);
    });
    if ((r.missing || []).length) box.appendChild(el("div", "warn", "还缺：" + r.missing.join("、")));
    $("submission-text").value = "";
    loadSubmissions();
    toast("已提交，系统做了确定性初评", "good");
  } catch (e) { toast("提交失败：" + e.message, "bad"); }
}

/* ================================================================ 实验与规则 */

async function renderExperiment() {
  const box = $("exp-result");
  box.innerHTML = "";
  box.appendChild(el("p", "hint", "正在跑三状态对照……"));
  try {
    const j = await api(`/api/experiment/compare?doc_id=${S.docId}`);
    box.innerHTML = "";
    const t = el("table", "cmp-table");
    const hd = el("tr");
    ["状态", "得分", "严重", "中等", "提示"].forEach((h) => hd.appendChild(el("th", null, h)));
    t.appendChild(hd);
    [["原始方案", j.original], ["程序化降级（模拟 AI 裸生成）", j.degraded], ["按修复模板修复后", j.fixed]]
      .forEach((pair) => {
        const r = pair[1];
        const tr = el("tr");
        tr.appendChild(el("td", null, pair[0]));
        tr.appendChild(el("td", null, r.score));
        tr.appendChild(el("td", null, r.high));
        tr.appendChild(el("td", null, r.medium));
        tr.appendChild(el("td", null, r.low));
        t.appendChild(tr);
      });
    box.appendChild(t);
    box.appendChild(el("p", "hint", "降级脚本做了什么：" + (j.degrade_actions || []).join("；")));
  } catch (e) {
    box.innerHTML = "";
    box.appendChild(el("p", "hint", "对照实验失败：" + e.message));
  }
}

async function loadRules() {
  try {
    const [j, st] = await Promise.all([
      api("/api/rules"),
      api("/api/standards" + (S.docId ? "?doc_id=" + S.docId : "")),
    ]);
    const box = $("rules-body");
    box.innerHTML = "";

    const d = el("div", "rules-doc");
    d.appendChild(el("h3", null, "确定性判定层"));
    d.appendChild(el("div", "hint",
      "下面每一条规则都不调用模型。同一份设计永远得到同一份报告，判定可复现、可回归测试。"));
    (j.rules || []).forEach((r) => {
      const it = el("div", "rule-item");
      it.appendChild(el("span", "w", "权重 " + r.weight));
      it.appendChild(el("b", null, r.id + " " + r.name));
      it.appendChild(el("div", "hint", r.description));
      d.appendChild(it);
    });
    box.appendChild(d);

    const s = el("div", "rules-doc");
    s.style.marginTop = "14px";
    s.appendChild(el("h3", null, "标准框架（引用制 · 可扩展）"));
    s.appendChild(el("div", "hint",
      "每条检查项都注明来自哪个框架。标准不是我们拍脑袋定的，是引用来的。"));
    (st.dimensions || []).forEach((dim) => {
      const it = el("div", "rule-item");
      it.appendChild(el("b", null, dim.id + " " + dim.name));
      it.appendChild(el("div", "hint", dim.question));
      if (dim.score != null) {
        it.appendChild(el("div", "hint",
          `当前覆盖率 ${dim.score} 分 · ${dim.issues} 项待改 · 落到规则 ${(dim.rules || []).join("、")}`));
      }
      (dim.criteria || []).forEach((c) => {
        const c2 = el("div", "hint");
        c2.textContent = "· " + c.id + " " + c.statement + "　（" + c.source + "）";
        it.appendChild(c2);
      });
      s.appendChild(it);
    });
    box.appendChild(s);

    const b = el("div", "rules-doc");
    b.style.marginTop = "14px";
    b.appendChild(el("h3", null, "v1 明确不覆盖的部分"));
    b.appendChild(el("div", "hint",
      "承认不完整，比假装完整可信。这是本系统公开的盲区表，也可以作为社区提标准提案的入口。"));
    (st.blind_spots || []).forEach((x) => {
      const t = el("div", "hint");
      t.textContent = "· " + x;
      b.appendChild(t);
    });
    box.appendChild(b);
  } catch (e) { console.warn(e); }
}

document.addEventListener("DOMContentLoaded", init);
