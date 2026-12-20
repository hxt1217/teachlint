"""teachlint.anchors — 锚点：把「问题」精确定位到原文的某一个单元格

人机协同的关键是"人能亲手改"。所以每条问题都必须落到三个坐标上：
    表序号 / 行号 / 列号
而不是只给一个条目 id。有了坐标，前端才能：

  · 在原文表格里高亮那个格子
  · 让用户直接在里面打字（改的是真文档，不是结构化字段）
  · 改完回写 docx，重新抽取并复审

行号口径与 docx_reader / patch 完全一致：表头行不算正文行。
"""
from __future__ import annotations

import difflib
from typing import Any

from .model import DesignSpec
from .patch import patch_docx


# ------------------------------------------------------------------ 条目索引

def item_index(spec: DesignSpec) -> dict[str, dict[str, Any]]:
    """条目 ID -> 条目（含来源表行列）。"""
    idx: dict[str, dict[str, Any]] = {}
    for g in spec.goals:
        idx[g.id] = {"kind": "goal", "id": g.id, "name": g.text, "table": g.src_table,
                     "row": g.src_row, "col": g.src_col, "module": g.module}
    for a in spec.activities:
        idx[a.id] = {"kind": "activity", "id": a.id, "name": a.name, "table": a.src_table,
                     "row": a.src_row, "col": a.src_col, "module": a.module}
    for e in spec.assessments:
        idx[e.id] = {"kind": "assessment", "id": e.id, "name": e.method, "table": e.src_table,
                     "row": e.src_row, "col": e.src_col, "module": e.module}
    for t in spec.tools:
        idx[t.id] = {"kind": "tool", "id": t.id, "name": t.name, "table": t.src_table,
                     "row": t.src_row, "col": t.src_col, "module": t.module}
    return idx


def locations(spec: DesignSpec, rule_id: str, targets: list[str]) -> list[dict[str, Any]]:
    """算出这条问题应该让人去看文档的哪些位置（精确到列）。"""
    idx = item_index(spec)
    locs: list[dict[str, Any]] = []
    seen: set[tuple[int, int, int]] = set()
    for tid in targets:
        it = idx.get(tid)
        if not it or not it["table"]:
            continue
        key = (it["table"], it["row"], it["col"])
        if key in seen:
            continue
        seen.add(key)
        locs.append({"table": it["table"], "row": it["row"], "col": it["col"],
                     "item": tid, "name": it["name"], "note": it["kind"]})
    # R5 是跨表问题：工具没进评价设计，光看工具那行看不出毛病，
    # 必须同时把评价表摆出来，让人看到那一列是空的。
    if rule_id == "R5":
        eval_tables = sorted({e.src_table for e in spec.assessments if e.src_table})
        for t in eval_tables:
            if (t, 0, 0) in seen:
                continue
            seen.add((t, 0, 0))
            locs.append({"table": t, "row": 0, "col": 0, "item": "", "name": "",
                         "note": "eval_table"})
    return locs


def finding_key(rule_id: str, targets: list[str], title: str) -> str:
    """问题的主键。全系统统一用这个串来跟踪一条问题的处理状态。"""
    return f"{rule_id}::{','.join(targets)}::{title}"


# ------------------------------------------------------------------ 单元格

def cell_snapshot(tables: list[dict[str, Any]], table: int, row: int,
                  col: int) -> dict[str, Any]:
    """取某个单元格的当前内容与它所在的表头信息。"""
    t = next((x for x in tables if x.get("index") == table), None)
    if not t:
        return {"table": table, "row": row, "col": col, "text": "", "header": [],
                "caption": "", "exists": False}
    header = t.get("header") or []
    rows = t.get("rows") or []
    r = rows[row - 1] if 0 < row <= len(rows) else []
    text = r[col - 1].strip() if 0 < col <= len(r) else ""
    col_name = header[col - 1] if 0 < col <= len(header) else ""
    return {
        "table": table, "row": row, "col": col,
        "text": text,
        "header": header,
        "col_name": col_name,
        "caption": t.get("caption") or "",
        "row_cells": r,
        "exists": bool(text),
    }


def cells_of_row(tables: list[dict[str, Any]], table: int, row: int) -> list[dict[str, Any]]:
    """取一整行的单元格，供前端渲染带锚点的表格。"""
    t = next((x for x in tables if x.get("index") == table), None)
    if not t:
        return []
    header = t.get("header") or []
    rows = t.get("rows") or []
    r = rows[row - 1] if 0 < row <= len(rows) else []
    out = []
    for i, txt in enumerate(r):
        out.append({
            "col": i + 1,
            "text": txt,
            "name": header[i] if i < len(header) else "",
        })
    return out


# ------------------------------------------------------------------ 差异

def diff_text(old: str, new: str) -> list[dict[str, str]]:
    """字符级差异，给"改了什么"留证据。"""
    a = (old or "").splitlines()
    b = (new or "").splitlines()
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out: list[dict[str, str]] = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            out.append({"op": "equal", "text": "\n".join(a[i1:i2])})
        elif op == "delete":
            out.append({"op": "del", "text": "\n".join(a[i1:i2])})
        elif op == "insert":
            out.append({"op": "add", "text": "\n".join(b[j1:j2])})
        elif op == "replace":
            out.append({"op": "del", "text": "\n".join(a[i1:i2])})
            out.append({"op": "add", "text": "\n".join(b[j1:j2])})
    return [x for x in out if x["text"]]


def similarity(old: str, new: str) -> float:
    """新旧文本的相似度，用来判断"AI 草稿被采纳了多少"。"""
    if not old and not new:
        return 1.0
    if not old or not new:
        return 0.0
    return round(difflib.SequenceMatcher(None, old or "", new or "").ratio(), 4)


# ------------------------------------------------------------------ 回写

def apply_docx_edits(src: str, edits: list[dict[str, Any]], out: str) -> str:
    """按 edits 回写 docx 并另存（原文件不动）。"""
    patch_docx(src, edits, out)
    return out


def locate_field(spec: DesignSpec, field: str) -> dict[str, int]:
    """把修复动作的字段路径翻译成原文坐标。

    "assessments.E3.method" → {"table": 13, "row": 1, "col": 1}
    字段路径是结构化的，坐标是文档位置的 —— 这一步是"建议能落地"的前提。
    """
    if not field or "." not in field:
        return {}
    coll, rest = field.split(".", 1)
    item_id = rest.split(".", 1)[0]
    idx = item_index(spec)
    it = idx.get(item_id)
    if not it:
        return {}
    if not it.get("table"):
        return {}
    return {"table": it["table"], "row": it["row"], "col": it["col"]}


def update_item_text(spec: DesignSpec, tables: list[dict[str, Any]],
                     table: int, row: int, col: int, text: str
                     ) -> tuple[bool, str, str]:
    """把单元格的新内容写回 DesignSpec 里对应的条目。

    返回 (是否命中, 条目 id, 字段名)。
    命中不了就说明这个格子不承载任何条目 —— 那只能靠重新抽取来更新。
    """
    from .model import Activity, Assessment, Goal, Tool

    def col_name(t_no: int, c_no: int) -> str:
        t = next((x for x in tables if x.get("index") == t_no), None)
        hdr = (t or {}).get("header") or []
        return hdr[c_no - 1] if 0 < c_no <= len(hdr) else ""

    for g in spec.goals:
        if (g.src_table, g.src_row, g.src_col) == (table, row, col):
            g.text = text
            return True, g.id, "text"
    for a in spec.activities:
        if (a.src_table, a.src_row, a.src_col) == (table, row, col):
            a.name = text
            return True, a.id, "name"
    for e in spec.assessments:
        if (e.src_table, e.src_row, e.src_col) == (table, row, col):
            e.method = text
            return True, e.id, "method"
    for t in spec.tools:
        if (t.src_table, t.src_row, t.src_col) == (table, row, col):
            # 工具的来源列可能是「学习指导设计」（写的是角色说明），
            # 也可能是「资源列表」（写的是工具名），按列名区分。
            if "指导" in col_name(table, col):
                t.role_note = text
                return True, t.id, "role_note"
            t.name = text
            return True, t.id, "name"
    return False, "", ""
