"""teachlint.app — 教学设计质量工作台（独立系统）

三个模块：
    ① 设计质检 Design Audit     方案 → 抽取 → 确定性审计 → 可复核报告 → 修复闭环
    ② 实施落地 Task Materialize  审计后的设计 → 学员任务卡（工具入口受 R5 约束）
    ③ 学习反馈 Learner Loop      学员提交 → 量规覆盖度确定性初评 → 教师复核

判定层零模型调用；只有可选的"抽取"与"反馈润色"会用 LLM。
"""
from __future__ import annotations

import io
import json
import os
import shutil
import sys
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import anchors, store
from .advice import generate_advice
from .learner import evaluate_submission
from .model import DesignSpec
from .repair import apply_repair, build_repairs, finding_key
from .report import to_markdown
from .rules import DEFAULT_RULES, audit, load_config
from .standards import rule_standard, standards_payload
from .tasks import build_task_cards, cards_to_dicts, module_groups
from .trajectory import build_trajectory
from .web import build_payload, render_html

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"
WORK_DIR = Path(os.environ.get("TEACHLINT_WORK") or (Path.home() / ".teachlint" / "files"))
WORK_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="teachlint 教学设计质量工作台", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ------------------------------------------------------------------ 抽取

def extract_from_file(path: Path, use_llm: bool = False) -> tuple[DesignSpec, list[dict[str, Any]], list[str]]:
    """从上传的文件抽取 DesignSpec。默认走零依赖路径。"""
    notes: list[str] = []
    tables: list[dict[str, Any]] = []
    suffix = path.suffix.lower()

    if suffix == ".docx":
        from .docx_reader import read_docx
        from .heuristic import extract_heuristic
        doc = read_docx(str(path))
        tables = [{"index": t.index, "caption": t.caption,
                   "header": t.header, "rows": t.rows} for t in doc.tables]
        notes.append(f"文档：{len(doc.paragraphs)} 段 / {len(tables)} 张表")
        spec = extract_heuristic(doc)
        notes.append("抽取路径：规则化（零依赖）")
        return spec, tables, notes

    # 纯文本 / Markdown
    text = path.read_text(encoding="utf-8", errors="replace")
    from .md_extract import extract_from_markdown
    spec, notes2, pseudo = extract_from_markdown({"syllabus_design": text})
    tables = pseudo
    notes.append(f"文档：{len(text)} 字符")
    notes.append("抽取路径：Markdown 结构化（零依赖）")
    notes.extend(notes2)
    return spec, tables, notes


def _spec_and_report(doc_id: str) -> tuple[DesignSpec, Any, list[dict[str, Any]], dict[str, Any]]:
    row = store.get_document(doc_id)
    if row is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    spec = DesignSpec.from_dict(row["spec"])
    rep = audit(spec, load_config(None))
    repairs = build_repairs(spec, rep)
    row["_rep"] = rep
    row["_repairs"] = repairs
    return spec, rep, row["tables"], row


def _hint_payload(spec: DesignSpec, hint: Any) -> dict[str, Any]:
    """修复动作 + 它在原文里的落点。落点必须给，否则建议没法执行。"""
    d = hint.to_dict()
    d["loc"] = anchors.locate_field(spec, hint.field)
    return d


def _payload(spec: DesignSpec, rep: Any, tables: list[dict[str, Any]],
             doc_id: str = "") -> dict[str, Any]:
    # 复用网页报告的载荷：它已经算好了每条问题该回跳到原文的哪张表哪一行哪列
    wp = build_payload(spec, rep, {}, tables)
    repairs = build_repairs(spec, rep)
    anno = {a["key"]: a for a in store.list_annotations(doc_id)} if doc_id else {}
    findings = []
    for f in wp["findings"]:
        key = anchors.finding_key(f["rule_id"], f.get("targets") or [], f["title"])
        a = anno.get(key, {})
        findings.append({
            **f,
            "key": key,
            "repairs": [_hint_payload(spec, h) for h in repairs.get(key, [])],
            "status": a.get("status", "未处理"),
            "reject_note": a.get("reject_note", "") or "",
            "advice": a.get("suggestion", "") or "",
            "advice_evidence": a.get("evidence", "") or "",
            "advice_source": a.get("source", "") or "",
            "standard": rule_standard(f["rule_id"]),
        })
    cards = build_task_cards(spec)
    return {
        "id": spec.title,
        "doc_id": doc_id,
        "score": rep.score,
        "meta": rep.meta,
        "rules": wp["rules"],
        "findings": findings,
        "spec": spec.to_dict(),
        "tables": tables,
        "task_cards": cards_to_dicts(cards),
        "task_groups": module_groups(cards),
    }


# ------------------------------------------------------------------ 页面

@app.get("/")
def index():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/learner/{doc_id}/{activity_id}")
def learner_page(doc_id: str, activity_id: str):
    html = (STATIC_DIR / "learner.html").read_text(encoding="utf-8")
    html = html.replace("__DOC_ID__", doc_id).replace("__ACTIVITY_ID__", activity_id)
    return HTMLResponse(html)


# ------------------------------------------------------------------ 文档

@app.get("/api/documents")
def api_list_documents():
    return {"items": store.list_documents()}


@app.post("/api/documents")
async def api_upload(file: UploadFile = File(...), use_llm: str = Form("false")):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in (".docx", ".md", ".markdown", ".txt"):
        raise HTTPException(status_code=400, detail="只支持 .docx / .md / .txt")
    doc_id = uuid.uuid4().hex[:12]
    dest = WORK_DIR / f"{doc_id}{suffix}"
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    try:
        spec, tables, notes = extract_from_file(dest, use_llm == "true")
    except Exception as e:      # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"抽取失败：{e}") from e

    rep = audit(spec, load_config(None))
    spec.provenance = {"source": file.filename, "kind": suffix.lstrip("."),
                        "notes": notes, "created": store.now()}
    store.save_document(name=file.filename or dest.name, source=str(dest), kind=suffix.lstrip("."),
                        title=spec.title or (file.filename or ""), spec=spec.to_dict(),
                        report=rep.to_dict(), tables=tables, score=rep.score, doc_id=doc_id)
    row = store.get_document(doc_id)
    data = _payload(spec, rep, tables, doc_id)
    data["document"] = {k: row[k] for k in ("id", "name", "title", "score", "created_at", "updated_at")}
    return data


@app.get("/api/documents/{doc_id}")
def api_get_document(doc_id: str):
    spec, rep, tables, row = _spec_and_report(doc_id)
    data = _payload(spec, rep, tables, doc_id)
    data["document"] = {k: row[k] for k in ("id", "name", "title", "score", "created_at", "updated_at")}
    return data


@app.delete("/api/documents/{doc_id}")
def api_delete_document(doc_id: str):
    store.delete_document(doc_id)
    return {"ok": True}


@app.get("/api/documents/{doc_id}/report.html")
def api_report_html(doc_id: str):
    spec, rep, tables, _ = _spec_and_report(doc_id)
    payload = build_payload(spec, rep, {}, tables)
    return HTMLResponse(render_html(payload))


@app.get("/api/documents/{doc_id}/report.md")
def api_report_md(doc_id: str):
    spec, rep, _, _ = _spec_and_report(doc_id)
    return {"markdown": to_markdown(rep)}


# ------------------------------------------------------------------ 人在回路闭环
#
# 这一段是本系统的核心，不是附属功能。
# 判定层只负责"核对"（确定性、零模型调用），"改什么、怎么改"由人决定。
# 所以这里没有"一键采纳"：只有改完之后由人点保存，系统才回写并复审。


@app.get("/api/documents/{doc_id}/cells")
def api_cells(doc_id: str):
    """原文表格 + 版本号。前端据此渲染可编辑的原文。"""
    spec, rep, tables, row = _spec_and_report(doc_id)
    src, rev = store.current_source(doc_id)
    return {"doc_id": doc_id, "rev": rev, "source": src,
            "score": rep.score, "tables": tables}


@app.get("/api/documents/{doc_id}/advice")
def api_advice(doc_id: str, use_llm: str = "false"):
    """给每条问题配一份"参考文案"。

    默认走规则模板（零模型调用）；只有显式传 use_llm=true 且本机配了 key 才调模型。
    演示时保持 false：一条模型请求都不发。
    """
    spec, rep, tables, row = _spec_and_report(doc_id)
    wp = build_payload(spec, rep, {}, tables)
    raw: list[dict[str, Any]] = []
    for f in wp["findings"]:
        key = anchors.finding_key(f["rule_id"], f.get("targets") or [], f["title"])
        raw.append({
            "key": key,
            "rule_id": f["rule_id"],
            "severity": f.get("severity", "medium"),
            "title": f["title"],
            "detail": f["detail"],
            "targets": f.get("targets") or [],
            "locations": f.get("locations") or [],
            "standard": rule_standard(f["rule_id"]),
        })

    llm = None
    if (use_llm or "").lower() == "true":
        try:
            from .llm import LLM
            from .rules import load_config as _llm_cfg
            llm = LLM(_llm_cfg(None))
        except Exception:      # noqa: BLE001
            llm = None
    adv = generate_advice(llm, spec, tables, raw)

    # 落库缓存：同一份文档的同一处问题只生成一次
    for f in raw:
        a = adv.get(f["key"], {})
        store.save_annotation(doc_id, f["key"], f["rule_id"], f["title"],
                              f.get("severity", "medium"), f["detail"], f["targets"],
                              (f["locations"] or [{}])[0],
                              a.get("suggestion", ""), a.get("evidence", ""),
                              a.get("source", "template"))
    return {"advice": adv, "payload": _payload(spec, rep, tables, doc_id)}


@app.post("/api/documents/{doc_id}/cells/edit")
def api_edit_cell(doc_id: str, payload: dict[str, Any]):
    """用户亲手改了一个单元格 → 回写 docx → 重新抽取 → 复审 → 记下改学证据。"""
    spec, rep, tables, row = _spec_and_report(doc_id)
    try:
        t_no = int(payload.get("table") or 0)
        r_no = int(payload.get("row") or 0)
        c_no = int(payload.get("col") or 0)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="单元格坐标不合法")
    if not (t_no and r_no and c_no):
        raise HTTPException(status_code=400, detail="缺少单元格坐标")

    text = str(payload.get("text") or "")
    key = str(payload.get("finding_key") or "")
    rule_id = str(payload.get("rule_id") or "")
    severity = str(payload.get("severity") or "")
    advice_text = str(payload.get("advice") or "")
    advice_source = str(payload.get("advice_source") or "")
    used_advice = bool(payload.get("used_advice"))
    try:
        elapsed_ms = int(payload.get("elapsed_ms") or 0)
    except (TypeError, ValueError):
        elapsed_ms = 0

    before = anchors.cell_snapshot(tables, t_no, r_no, c_no)
    src, rev = store.current_source(doc_id)
    is_docx = src.lower().endswith(".docx")
    out = ""

    if is_docx:
        # 回写真文档并另存为新版本（原文件不动）
        out = str(WORK_DIR / f"{doc_id}_r{rev + 1}.docx")
        anchors.apply_docx_edits(src, [{"table": t_no, "row": r_no, "col": c_no,
                                        "text": text}], out)
        new_spec, new_tables, _notes = extract_from_file(Path(out), use_llm=False)
        new_spec.provenance = dict(spec.provenance)
        new_spec.provenance["rev"] = rev + 1
    else:
        # 非 docx 就在结构化表示上就地更新
        new_spec = DesignSpec.from_dict(spec.to_dict())
        hit, _item_id, _field = anchors.update_item_text(new_spec, tables,
                                                          t_no, r_no, c_no, text)
        if not hit:
            raise HTTPException(status_code=400,
                                detail="这个格子不承载可编辑条目，请改在表格正文里")
        new_tables = tables

    new_rep = audit(new_spec, load_config(None))

    # 复审判定：这条问题的 key 还在不在新报告里
    old_keys = {anchors.finding_key(f.rule_id, f.targets, f.title) for f in rep.findings}
    new_keys = {anchors.finding_key(f.rule_id, f.targets, f.title) for f in new_rep.findings}
    resolved = bool(key) and (key in old_keys) and (key not in new_keys)

    if is_docx:
        store.commit_revision(doc_id, out, rev + 1, new_spec.to_dict(),
                              new_rep.to_dict(), new_rep.score, new_tables)
    else:
        store.update_document(doc_id, new_spec.to_dict(), new_rep.to_dict(), new_rep.score)

    store.add_edit(doc_id, "edit", key, rule_id, severity, t_no, r_no, c_no,
                   before_text=before.get("text", ""), after_text=text,
                   advice_text=advice_text, advice_source=advice_source,
                   used_advice=used_advice,
                   similarity=anchors.similarity(before.get("text", ""), text),
                   elapsed_ms=elapsed_ms,
                   score_before=rep.score, score_after=new_rep.score,
                   resolved=resolved, rev=rev + 1,
                   findings_before=len(rep.findings), findings_after=len(new_rep.findings))
    if key:
        store.set_annotation_status(doc_id, key, "已解决" if resolved else "仍待改",
                                    user_text=text)

    data = _payload(new_spec, new_rep, new_tables, doc_id)
    data["change"] = {
        "note": f"表{t_no} 第{r_no} 行 第{c_no} 列",
        "before": before.get("text", ""),
        "after": text,
        "diff": anchors.diff_text(before.get("text", ""), text),
        "score_before": rep.score,
        "score_after": new_rep.score,
        "delta": round(new_rep.score - rep.score, 1),
        "findings_before": len(rep.findings),
        "findings_after": len(new_rep.findings),
        "resolved": resolved,
        "rev": rev + 1,
        "export": out,
    }
    return data


@app.post("/api/documents/{doc_id}/findings/reject")
def api_reject_finding(doc_id: str, payload: dict[str, Any]):
    """用户判定这条不该改 —— 必须写理由。

    空理由一律拒绝：驳回也要留下决策痕迹，
    否则"看漏了"和"有意不标"就分不清了（这正是文献里教师沉默的主因）。
    """
    reason = str(payload.get("reason") or "").strip()
    if len(reason) < 4:
        raise HTTPException(status_code=400, detail="驳回必须写一句理由（至少 4 个字）")
    key = str(payload.get("finding_key") or "")
    rule_id = str(payload.get("rule_id") or "")
    severity = str(payload.get("severity") or "")
    loc = payload.get("loc") or {}
    try:
        elapsed_ms = int(payload.get("elapsed_ms") or 0)
    except (TypeError, ValueError):
        elapsed_ms = 0

    spec, rep, tables, row = _spec_and_report(doc_id)
    if key:
        store.set_annotation_status(doc_id, key, "已驳回", reject_note=reason)
    store.add_edit(doc_id, "reject", key, rule_id, severity,
                   int(loc.get("table") or 0), int(loc.get("row") or 0),
                   int(loc.get("col") or 0),
                   reason=reason, elapsed_ms=elapsed_ms,
                   score_before=rep.score, score_after=rep.score,
                   rev=store.document_rev(doc_id),
                   findings_before=len(rep.findings), findings_after=len(rep.findings))
    return _payload(spec, rep, tables, doc_id)


@app.get("/api/documents/{doc_id}/edits")
def api_edits(doc_id: str):
    """改学一体的证据流：每次改了什么、驳回了什么、用了多少 AI 草稿。"""
    return {"items": store.list_edits(doc_id)}


@app.get("/api/documents/{doc_id}/trajectory")
def api_trajectory(doc_id: str):
    """学习轨迹：得分走势 + 驳回理由分析 + 前后测增益。"""
    spec, rep, tables, row = _spec_and_report(doc_id)
    edits = store.list_edits(doc_id)
    subs = store.list_submissions(doc_id)
    findings_first = len(rep.findings)
    for e in edits:
        if e.get("findings_before") is not None:
            findings_first = max(findings_first, int(e["findings_before"]))
    return build_trajectory(doc_id, edits, rep,
                            findings_total=findings_first,
                            findings_now=len(rep.findings),
                            score_now=rep.score, submissions=subs)


@app.get("/api/documents/{doc_id}/export")
def api_export(doc_id: str):
    """导出当前工作副本（带版本号的新 docx）。原文件不动。"""
    spec, rep, tables, row = _spec_and_report(doc_id)
    src, rev = store.current_source(doc_id)
    if not src or not Path(src).exists():
        raise HTTPException(status_code=404, detail="没有可导出的工作副本")
    base = Path(row.get("name") or "方案").stem
    return FileResponse(src, filename=f"{base}_teachlint_v{rev}{Path(src).suffix}")


# ------------------------------------------------------------------ 修复闭环

@app.post("/api/documents/{doc_id}/repair")
def api_apply_repair(doc_id: str, payload: dict[str, Any]):
    """应用一条修复动作 → 重新审计 → 返回分数变化。"""
    spec, rep, tables, row = _spec_and_report(doc_id)
    hint = payload.get("hint") or {}
    new_spec, note = apply_repair(spec, hint)
    new_rep = audit(new_spec, load_config(None))
    store.update_document(doc_id, new_spec.to_dict(), new_rep.to_dict(), new_rep.score)
    data = _payload(new_spec, new_rep, tables, doc_id)
    data["change"] = {
        "note": note,
        "score_before": rep.score,
        "score_after": new_rep.score,
        "delta": round(new_rep.score - rep.score, 1),
        "findings_before": len(rep.findings),
        "findings_after": len(new_rep.findings),
    }
    return data


@app.patch("/api/documents/{doc_id}/spec")
def api_edit_entry(doc_id: str, payload: dict[str, Any]):
    """直接改 DesignSpec 里某条目的某个字段 → 重新审计。"""
    spec, rep, tables, _ = _spec_and_report(doc_id)
    coll = payload.get("collection") or ""
    item_id = payload.get("id") or ""
    attr = payload.get("field") or ""
    value = payload.get("value")
    if coll not in ("goals", "activities", "assessments", "tools"):
        raise HTTPException(status_code=400, detail="collection 必须是 goals/activities/assessments/tools")
    obj = next((x for x in getattr(spec, coll) if x.id == item_id), None)
    if obj is None:
        raise HTTPException(status_code=404, detail=f"未找到条目 {item_id}")
    if not hasattr(obj, attr):
        raise HTTPException(status_code=400, detail=f"条目没有字段 {attr}")
    old = getattr(obj, attr)
    setattr(obj, attr, value)
    new_rep = audit(spec, load_config(None))
    store.update_document(doc_id, spec.to_dict(), new_rep.to_dict(), new_rep.score)
    data = _payload(spec, new_rep, tables, doc_id)
    data["change"] = {
        "note": f"{item_id}.{attr}：{old!r} → {value!r}",
        "score_before": rep.score,
        "score_after": new_rep.score,
        "delta": round(new_rep.score - rep.score, 1),
        "findings_before": len(rep.findings),
        "findings_after": len(new_rep.findings),
    }
    return data


# ------------------------------------------------------------------ 任务卡

@app.get("/api/documents/{doc_id}/tasks")
def api_tasks(doc_id: str):
    spec, _, _, _ = _spec_and_report(doc_id)
    cards = build_task_cards(spec)
    return {"cards": cards_to_dicts(cards), "groups": module_groups(cards)}


# ------------------------------------------------------------------ 学员提交

@app.post("/api/documents/{doc_id}/activities/{activity_id}/submit")
def api_submit(doc_id: str, activity_id: str, payload: dict[str, Any]):
    spec, _, _, _ = _spec_and_report(doc_id)
    cards = {c.activity_id: c for c in build_task_cards(spec)}
    card = cards.get(activity_id)
    if card is None:
        raise HTTPException(status_code=404, detail="活动不存在")
    text = str(payload.get("text") or "")
    self_check = payload.get("self_check") or {}
    student = str(payload.get("student") or "匿名学员")
    result = evaluate_submission(text, card.rubric)
    sid = store.save_submission(doc_id, activity_id, student, text, self_check, result)
    return {"submission_id": sid, "result": result}


@app.get("/api/documents/{doc_id}/submissions")
def api_submissions(doc_id: str, activity_id: str | None = None):
    return {"items": store.list_submissions(doc_id, activity_id)}


@app.post("/api/submissions/{sub_id}/review")
def api_review(sub_id: str, payload: dict[str, Any]):
    score = payload.get("score")
    note = str(payload.get("note") or "")
    store.review_submission(sub_id, float(score) if score is not None else None, note)
    return {"ok": True}


# ------------------------------------------------------------------ 规则与实验

@app.get("/api/rules")
def api_rules():
    out = []
    for r in DEFAULT_RULES:
        out.append({
            "id": r.id, "name": r.name, "description": r.description, "weight": r.weight,
        })
    return {"rules": out}


@app.get("/api/standards")
def api_standards(doc_id: str = ""):
    """标准框架：维度、标准项与出处，以及 v1 明确不覆盖的部分。

    标准是引用制、可扩展、公开盲区 —— 这一层是"我们凭什么这么判"的答案。
    """
    cov: dict[str, float] = {}
    issues: dict[str, int] = {}
    if doc_id:
        try:
            _spec, rep, _tables, _row = _spec_and_report(doc_id)
            cov = {r.rule_id: r.coverage for r in rep.results}
            issues = {r.rule_id: len(r.findings) for r in rep.results}
        except HTTPException:
            cov = {}
    payload = standards_payload(cov, issues)
    payload["rules"] = [{"id": r.id, "name": r.name, "description": r.description,
                         "weight": r.weight} for r in DEFAULT_RULES]
    return payload


@app.get("/api/experiment/compare")
def api_compare(doc_id: str):
    """三状态对照：原始 / 程序化降级（模拟 AI 裸生成）/ 按修复模板修复后。"""
    import sys as _sys
    _sys.path.insert(0, str(BASE_DIR.parent))
    from demo_experiment import degrade, repair   # type: ignore

    spec, rep_base, _, _ = _spec_and_report(doc_id)
    deg, acts = degrade(spec)
    rep_deg = audit(deg, load_config(None))
    fixed = repair(deg, rep_deg)
    rep_fix = audit(fixed, load_config(None))

    def brief(rep):
        return {
            "score": rep.score,
            "high": len(rep.by_severity("high")),
            "medium": len(rep.by_severity("medium")),
            "low": len(rep.by_severity("low")),
            "rules": [{"id": r.rule_id, "name": r.name, "coverage": round(r.coverage * 100, 1)}
                      for r in rep.results],
        }

    return {
        "degrade_actions": acts,
        "original": brief(rep_base),
        "degraded": brief(rep_deg),
        "fixed": brief(rep_fix),
    }


@app.get("/api/health")
def health():
    return {"status": "ok", "version": app.version}
