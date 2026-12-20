"""teachlint.trajectory — 学习轨迹（模块④）

一个质检工具只能证明"方案更好了"。要证明它是**教学系统**，得证明
"人会因为用了它而变好"。所以这一层把改学闭环里的每一次动作聚合成轨迹：

  得分走势      动手前 → 动手后的一致性得分曲线
  驳回理由分析  哪些规则老被驳回 → 规则本身或教学提示要改
  前后测增益    第一次接触这份方案 vs 现在的分差
  建议采纳率    AI 草稿被用掉多少、改动幅度多大
  效率          每条问题平均花多少时间

驳回理由是这一层最值钱的数据：它同时是
  · 用户"为什么这么判断"的决策留痕（人在回路的证据）
  · 规则健康度体检（被反复驳回的规则说明标准可能不适用）
"""
from __future__ import annotations

import difflib
import re
from typing import Any

from .report import AuditReport
from .standards import DIMENSIONS, rule_standard

# 驳回理由的快捷起点（前端点一下就能填，用户再改成自己的话）
REJECT_PRESETS = [
    "此处已符合要求，规则误判",
    "本课不涉及该维度",
    "确实需要改，但本轮来不及",
    "与实际学情或课时限制冲突",
]


def _norm_reason(text: str) -> str:
    """把理由压成可比对的短串：去标点、空白、编号。"""
    s = re.sub(r"[\s，。、；：,.;:!?！？\"'“”‘’（）()\[\]【】…—-]+", "", text or "")
    return s


def _cluster_reasons(items: list[dict[str, Any]], threshold: float = 0.55) -> list[dict[str, Any]]:
    """把相似理由归成一类。完全一致的合并，近似的按相似度合并。"""
    clusters: list[dict[str, Any]] = []
    for it in items:
        n = _norm_reason(it.get("reason", ""))
        if not n:
            continue
        hit = None
        for c in clusters:
            if difflib.SequenceMatcher(None, n, c["_key"]).ratio() >= threshold:
                hit = c
                break
        if hit is None:
            clusters.append({"_key": n, "reason": it.get("reason", ""), "count": 1,
                             "rule_ids": [it.get("rule_id", "")], "items": [it]})
        else:
            hit["count"] += 1
            if it.get("rule_id") and it.get("rule_id") not in hit["rule_ids"]:
                hit["rule_ids"].append(it.get("rule_id", ""))
            hit["items"].append(it)
    for c in clusters:
        c.pop("_key", None)
        c["share"] = round(c["count"] / max(1, sum(x["count"] for x in clusters)), 3)
    clusters.sort(key=lambda c: -c["count"])
    return clusters


def build_trajectory(doc_id: str, edits: list[dict[str, Any]], rep: AuditReport,
                     findings_total: int, findings_now: int,
                     score_now: float, submissions: list[dict[str, Any]] | None = None
                     ) -> dict[str, Any]:
    """把一次工作台会话聚合成学习轨迹。"""
    submissions = submissions or []

    # ---------- 得分走势 ----------
    curve: list[dict[str, Any]] = []
    for e in edits:
        if e.get("kind") != "edit":
            continue
        curve.append({
            "at": e.get("created_at", ""),
            "score": e.get("score_after"),
            "score_after": e.get("score_after"),
            "score_before": e.get("score_before"),
            "findings_before": e.get("findings_before"),
            "findings_after": e.get("findings_after"),
            "delta": (round(float(e["score_after"]) - float(e["score_before"]), 1)
                      if e.get("score_after") is not None and e.get("score_before") is not None
                      else None),
            "rule_id": e.get("rule_id", ""),
            "finding_key": e.get("finding_key", ""),
            "resolved": e.get("resolved"),
        })

    edits_only = [e for e in edits if e.get("kind") == "edit"]
    rejects_only = [e for e in edits if e.get("kind") == "reject"]
    drafts_only = [e for e in edits if e.get("kind") == "draft"]

    score_first = None
    if edits_only:
        first = edits_only[0]
        score_first = first.get("score_before")
    if score_first is None:
        score_first = score_now

    # ---------- 规则健康度 ----------
    rule_map: dict[str, dict[str, Any]] = {}
    for e in edits:
        rid = e.get("rule_id") or ""
        if not rid:
            continue
        r = rule_map.setdefault(rid, {
            "rule_id": rid, "name": rule_standard(rid).get("dimension_name", ""),
            "dimension": rule_standard(rid).get("dimension", ""),
            "source": rule_standard(rid).get("source", ""),
            "edited": 0, "resolved": 0, "rejected": 0, "pending": 0, "reasons": [],
        })
        if e.get("kind") == "edit":
            r["edited"] += 1
            if e.get("resolved"):
                r["resolved"] += 1
            else:
                r["pending"] += 1
        elif e.get("kind") == "reject":
            r["rejected"] += 1
            if e.get("reason"):
                r["reasons"].append(e["reason"])
    by_rule = sorted(rule_map.values(), key=lambda r: -(r["rejected"] + r["edited"]))

    # ---------- 驳回理由聚类 ----------
    reason_clusters = _cluster_reasons(rejects_only)

    # ---------- 建议采纳情况 ----------
    used = [e for e in edits_only if e.get("used_advice")]
    sims = [float(e.get("similarity") or 0) for e in used]
    advice = {
        "edits": len(edits_only),
        "used_advice": len(used),
        "adoption_rate": round(len(used) / len(edits_only), 3) if edits_only else 0.0,
        "avg_similarity": round(sum(sims) / len(sims), 3) if sims else 0.0,
        "handwritten_rate": round(1 - len(used) / len(edits_only), 3) if edits_only else 0.0,
    }

    # ---------- 效率 ----------
    times = [int(e.get("elapsed_ms") or 0) for e in edits_only + rejects_only]
    times = [t for t in times if t > 0]
    efficiency = {
        "actions": len(edits_only) + len(rejects_only),
        "avg_seconds": round(sum(times) / len(times) / 1000, 1) if times else None,
        "total_minutes": round(sum(times) / 60000, 2) if times else 0.0,
    }

    # ---------- 前后测增益 ----------
    gain = {
        "score_first": score_first,
        "score_now": score_now,
        "delta": round(float(score_now) - float(score_first), 1) if score_first is not None else None,
        "findings_first": findings_total,
        "findings_now": findings_now,
        "resolved": sum(1 for e in edits_only if e.get("resolved")),
        "rejected": len(rejects_only),
        "drafts": len(drafts_only),
        "pending": findings_now,
    }

    # ---------- 维度视图 ----------
    dim_scores = []
    for d in DIMENSIONS:
        rs = [r for r in rep.results if r.rule_id in {c for c in _rules_of(d.id)}]
        if not rs:
            continue
        cov = sum(r.coverage for r in rs) / len(rs)
        dim_scores.append({"id": d.id, "name": d.name, "score": round(cov * 100, 1),
                           "issues": sum(len(r.findings) for r in rs)})

    # ---------- 学员端 ----------
    learner = {
        "submissions": len(submissions),
        "avg_initial": round(
            sum(float((s.get("result") or {}).get("score") or 0) for s in submissions)
            / len(submissions), 1) if submissions else None,
        "teacher_scored": sum(1 for s in submissions if s.get("teacher_score") is not None),
    }

    return {
        "doc_id": doc_id,
        "score_curve": curve,
        "gain": gain,
        "by_rule": by_rule,
        "reason_clusters": reason_clusters,
        "rejections": [{"rule_id": e.get("rule_id", ""), "reason": e.get("reason", ""),
                        "at": e.get("created_at", ""),
                        "finding_key": e.get("finding_key", "")} for e in rejects_only],
        "advice": advice,
        "efficiency": efficiency,
        "dimensions": dim_scores,
        "learner": learner,
        "reject_presets": REJECT_PRESETS,
    }


def _rules_of(dim_id: str) -> list[str]:
    from .standards import CRITERIA
    out: list[str] = []
    for c in CRITERIA:
        if c.dimension == dim_id:
            out.extend(c.rules)
    return sorted(set(out))
