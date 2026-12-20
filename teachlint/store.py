"""teachlint.store — 本地文档库与学员提交记录

用标准库 sqlite3，零额外依赖。数据默认落在 ~/.teachlint/workbench.db，
也可以用环境变量 TEACHLINT_DB 指定。
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

DEFAULT_DB = Path.home() / ".teachlint" / "workbench.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id          TEXT PRIMARY KEY,
    name        TEXT,
    source      TEXT,
    kind        TEXT,
    title       TEXT,
    spec_json   TEXT,
    report_json TEXT,
    tables_json TEXT,
    score       REAL,
    created_at  TEXT,
    updated_at  TEXT
);
CREATE TABLE IF NOT EXISTS submissions (
    id            TEXT PRIMARY KEY,
    doc_id        TEXT,
    activity_id   TEXT,
    student       TEXT,
    text          TEXT,
    self_json     TEXT,
    result_json   TEXT,
    teacher_score REAL,
    teacher_note  TEXT,
    created_at    TEXT,
    updated_at    TEXT
);
CREATE TABLE IF NOT EXISTS annotations (
    id           TEXT PRIMARY KEY,
    doc_id       TEXT,
    key          TEXT,
    rule_id      TEXT,
    title        TEXT,
    severity     TEXT,
    detail       TEXT,
    targets_json TEXT,
    loc_json     TEXT,
    suggestion   TEXT,
    evidence     TEXT,
    source       TEXT,
    status       TEXT,
    user_text    TEXT,
    reject_note  TEXT,
    created_at   TEXT,
    updated_at   TEXT
);
CREATE TABLE IF NOT EXISTS proposals (
    id         TEXT PRIMARY KEY,
    doc_id     TEXT,
    dimension  TEXT,
    statement  TEXT,
    source     TEXT,
    rationale  TEXT,
    status     TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS edits (
    id           TEXT PRIMARY KEY,
    doc_id       TEXT,
    kind         TEXT,          -- edit=改完并复审 / reject=驳回并写理由 / draft=存草稿
    finding_key  TEXT,
    rule_id      TEXT,
    severity     TEXT,
    table_no     INTEGER,
    row_no       INTEGER,
    col_no       INTEGER,
    before_text  TEXT,
    after_text   TEXT,
    draft_text   TEXT,
    advice_text  TEXT,
    advice_source TEXT,
    used_advice  INTEGER,
    similarity   REAL,
    reason       TEXT,
    elapsed_ms   INTEGER,
    score_before REAL,
    score_after  REAL,
    resolved     INTEGER,       -- 复审是否通过（1 通过 / 0 未通过 / NULL 未复审）
    findings_before INTEGER,
    findings_after  INTEGER,
    rev          INTEGER,
    created_at   TEXT
);
"""


def _migrate(con: sqlite3.Connection) -> None:
    """轻量迁移：给已存在的库补列。"""
    cols = {r[1] for r in con.execute("PRAGMA table_info(documents)").fetchall()}
    if "rev" not in cols:
        con.execute("ALTER TABLE documents ADD COLUMN rev INTEGER DEFAULT 0")
    if "current_source" not in cols:
        con.execute("ALTER TABLE documents ADD COLUMN current_source TEXT")
    ecols = {r[1] for r in con.execute("PRAGMA table_info(edits)").fetchall()}
    for name in ("findings_before", "findings_after"):
        if name not in ecols:
            con.execute(f"ALTER TABLE edits ADD COLUMN {name} INTEGER")


def db_path() -> Path:
    p = Path(os.environ.get("TEACHLINT_DB") or DEFAULT_DB)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(str(db_path()))
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    _migrate(con)
    con.commit()
    return con


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ------------------------------------------------------------------ 文档

def save_document(name: str, source: str, kind: str, title: str,
                  spec: dict[str, Any], report: dict[str, Any],
                  tables: list[dict[str, Any]], score: float,
                  doc_id: str | None = None) -> str:
    doc_id = doc_id or uuid.uuid4().hex[:12]
    ts = now()
    with connect() as con:
        con.execute(
            "INSERT INTO documents (id,name,source,kind,title,spec_json,report_json,"
            "tables_json,score,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (doc_id, name, source, kind, title,
             json.dumps(spec, ensure_ascii=False),
             json.dumps(report, ensure_ascii=False),
             json.dumps(tables, ensure_ascii=False),
             score, ts, ts),
        )
    return doc_id


def update_document(doc_id: str, spec: dict[str, Any], report: dict[str, Any],
                    score: float, title: str | None = None) -> None:
    with connect() as con:
        con.execute(
            "UPDATE documents SET spec_json=?, report_json=?, score=?, updated_at=?"
            + (", title=?" if title else "") + " WHERE id=?",
            ((json.dumps(spec, ensure_ascii=False),
              json.dumps(report, ensure_ascii=False), score, now(), title, doc_id)
             if title else
             (json.dumps(spec, ensure_ascii=False),
              json.dumps(report, ensure_ascii=False), score, now(), doc_id)),
        )


def list_documents() -> list[dict[str, Any]]:
    with connect() as con:
        rows = con.execute(
            "SELECT id,name,source,kind,title,score,created_at,updated_at FROM documents"
            " ORDER BY updated_at DESC").fetchall()
    return [dict(r) for r in rows]


def get_document(doc_id: str) -> dict[str, Any] | None:
    with connect() as con:
        row = con.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    if row is None:
        return None
    d = dict(row)
    d["spec"] = json.loads(d.pop("spec_json") or "{}")
    d["report"] = json.loads(d.pop("report_json") or "{}")
    d["tables"] = json.loads(d.pop("tables_json") or "[]")
    return d


def delete_document(doc_id: str) -> None:
    with connect() as con:
        con.execute("DELETE FROM submissions WHERE doc_id=?", (doc_id,))
        con.execute("DELETE FROM documents WHERE id=?", (doc_id,))


# ------------------------------------------------------------------ 学员提交

def save_submission(doc_id: str, activity_id: str, student: str,
                    text: str, self_check: dict[str, Any],
                    result: dict[str, Any]) -> str:
    sid = uuid.uuid4().hex[:12]
    ts = now()
    with connect() as con:
        con.execute(
            "INSERT INTO submissions (id,doc_id,activity_id,student,text,self_json,"
            "result_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (sid, doc_id, activity_id, student, text,
             json.dumps(self_check, ensure_ascii=False),
             json.dumps(result, ensure_ascii=False), ts, ts),
        )
    return sid


def list_submissions(doc_id: str, activity_id: str | None = None) -> list[dict[str, Any]]:
    with connect() as con:
        if activity_id:
            rows = con.execute(
                "SELECT * FROM submissions WHERE doc_id=? AND activity_id=?"
                " ORDER BY created_at DESC", (doc_id, activity_id)).fetchall()
        else:
            rows = con.execute(
                "SELECT * FROM submissions WHERE doc_id=? ORDER BY created_at DESC",
                (doc_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["self_check"] = json.loads(d.pop("self_json") or "{}")
        d["result"] = json.loads(d.pop("result_json") or "{}")
        out.append(d)
    return out


def review_submission(sub_id: str, score: float | None, note: str) -> None:
    with connect() as con:
        con.execute(
            "UPDATE submissions SET teacher_score=?, teacher_note=?, updated_at=?"
            " WHERE id=?", (score, note, now(), sub_id))


# ------------------------------------------------------------------ 批注状态

def save_annotation(doc_id: str, key: str, rule_id: str, title: str, severity: str,
                    detail: str, targets: list[str], loc: dict[str, Any],
                    suggestion: str, evidence: str, source: str) -> str:
    """记录一条问题的当前状态（未处理 / 已解决 / 已驳回）。"""
    aid = uuid.uuid4().hex[:12]
    ts = now()
    with connect() as con:
        row = con.execute(
            "SELECT id FROM annotations WHERE doc_id=? AND key=? LIMIT 1",
            (doc_id, key)).fetchone()
        if row:
            con.execute(
                "UPDATE annotations SET rule_id=?, title=?, severity=?, detail=?,"
                " targets_json=?, loc_json=?, suggestion=?, evidence=?, source=?,"
                " updated_at=? WHERE id=?",
                (rule_id, title, severity, detail,
                 json.dumps(targets, ensure_ascii=False),
                 json.dumps(loc, ensure_ascii=False),
                 suggestion, evidence, source, ts, row["id"]),
            )
            return str(row["id"])
        con.execute(
            "INSERT INTO annotations (id,doc_id,key,rule_id,title,severity,detail,"
            "targets_json,loc_json,suggestion,evidence,source,status,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (aid, doc_id, key, rule_id, title, severity, detail,
             json.dumps(targets, ensure_ascii=False),
             json.dumps(loc, ensure_ascii=False),
             suggestion, evidence, source, "未处理", ts, ts),
        )
    return aid


def list_annotations(doc_id: str) -> list[dict[str, Any]]:
    with connect() as con:
        rows = con.execute(
            "SELECT * FROM annotations WHERE doc_id=? ORDER BY created_at", (doc_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["targets"] = json.loads(d.pop("targets_json") or "[]")
        d["loc"] = json.loads(d.pop("loc_json") or "{}")
        out.append(d)
    return out


def set_annotation_status(doc_id: str, key: str, status: str,
                          user_text: str | None = None,
                          reject_note: str | None = None) -> None:
    """把一条问题标成 已解决 / 已驳回 / 未处理。"""
    with connect() as con:
        row = con.execute(
            "SELECT id FROM annotations WHERE doc_id=? AND key=? ORDER BY updated_at DESC LIMIT 1",
            (doc_id, key)).fetchone()
        if not row:
            return
        con.execute(
            "UPDATE annotations SET status=?, user_text=COALESCE(?, user_text),"
            " reject_note=COALESCE(?, reject_note), updated_at=? WHERE id=?",
            (status, user_text, reject_note, now(), row["id"]))


# ------------------------------------------------------------------ 改学证据

def add_edit(doc_id: str, kind: str, finding_key: str, rule_id: str = "",
             severity: str = "", table_no: int = 0, row_no: int = 0, col_no: int = 0,
             before_text: str = "", after_text: str = "", draft_text: str = "",
             advice_text: str = "", advice_source: str = "", used_advice: bool = False,
             similarity: float = 0.0, reason: str = "", elapsed_ms: int = 0,
             score_before: float | None = None, score_after: float | None = None,
             resolved: bool | None = None, rev: int = 0,
             findings_before: int | None = None, findings_after: int | None = None) -> str:
    """落一条"改学一体"证据：改了 / 驳回了 / 存草稿。"""
    eid = uuid.uuid4().hex[:12]
    with connect() as con:
        con.execute(
            "INSERT INTO edits (id,doc_id,kind,finding_key,rule_id,severity,table_no,"
            "row_no,col_no,before_text,after_text,draft_text,advice_text,advice_source,"
            "used_advice,similarity,reason,elapsed_ms,score_before,score_after,resolved,"
            "findings_before,findings_after,rev,created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (eid, doc_id, kind, finding_key, rule_id, severity, table_no,
             row_no, col_no, before_text, after_text, draft_text, advice_text, advice_source,
             1 if used_advice else 0, similarity, reason, elapsed_ms,
             score_before, score_after,
             None if resolved is None else (1 if resolved else 0),
             findings_before, findings_after,
             rev, now()),
        )
    return eid


def list_edits(doc_id: str) -> list[dict[str, Any]]:
    with connect() as con:
        rows = con.execute(
            "SELECT * FROM edits WHERE doc_id=? ORDER BY created_at, rowid", (doc_id,)).fetchall()
    return [dict(r) for r in rows]


def commit_revision(doc_id: str, source: str, rev: int, spec: dict[str, Any],
                    report: dict[str, Any], score: float,
                    tables: list[dict[str, Any]] | None = None) -> None:
    """提交一个新版本：更新工作副本、版本号、抽取结果与分数。"""
    with connect() as con:
        if tables is None:
            con.execute(
                "UPDATE documents SET source=?, current_source=?, rev=?, spec_json=?,"
                " report_json=?, score=?, updated_at=? WHERE id=?",
                (source, source, rev,
                 json.dumps(spec, ensure_ascii=False),
                 json.dumps(report, ensure_ascii=False),
                 score, now(), doc_id),
            )
        else:
            con.execute(
                "UPDATE documents SET source=?, current_source=?, rev=?, spec_json=?,"
                " report_json=?, tables_json=?, score=?, updated_at=? WHERE id=?",
                (source, source, rev,
                 json.dumps(spec, ensure_ascii=False),
                 json.dumps(report, ensure_ascii=False),
                 json.dumps(tables, ensure_ascii=False),
                 score, now(), doc_id),
            )


def document_rev(doc_id: str) -> int:
    with connect() as con:
        row = con.execute("SELECT rev, current_source, source FROM documents WHERE id=?",
                           (doc_id,)).fetchone()
    if not row:
        return 0
    return int(row["rev"] or 0)


def current_source(doc_id: str) -> tuple[str, int]:
    """当前工作副本路径与版本号。"""
    with connect() as con:
        row = con.execute("SELECT source, current_source, rev FROM documents WHERE id=?",
                           (doc_id,)).fetchone()
    if not row:
        return "", 0
    src = row["current_source"] or row["source"] or ""
    return src, int(row["rev"] or 0)
