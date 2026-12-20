"""teachlint.learner — 学习者提交的确定性初评

学员提交产出后，系统按任务卡里的量规逐维度检查覆盖情况。

为什么是规则不是模型：
  1. 判定层零模型调用 —— 不烧额度、不产生幻觉、可复现；
  2. 同一份产出永远同一个初评结果，便于和专家评审做对照；
  3. 和质检层是同一套思路：判定归规则，表达归模型。

覆盖度怎么算：
  一个维度有一组关键词（来自设计里的量规），产出文本命中其中任意一个
  即视为该维度被覆盖。若某维度没有配关键词，则退化为"人工判定"，
  计入待人工复核，而不是算成未覆盖 —— 不把没把握的情况算成失败。
"""
from __future__ import annotations

import re
from typing import Any


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", (text or "")).lower()


def _match_dimension(dimension: dict[str, Any], text_norm: str) -> tuple[bool, list[str]]:
    """返回 (是否覆盖, 命中的关键词)

    命中判定放宽到"关键词本身出现"或"关键词的二元片段出现"，
    因为学员产出很少逐字复述量规术语；但这只是初评，最终由教师复核。
    """
    kws = [str(k) for k in (dimension.get("keywords") or []) if str(k).strip()]
    if kws:
        hit = []
        for k in kws:
            kn = _normalize(k)
            if not kn:
                continue
            if kn in text_norm:
                hit.append(k)
                continue
            # 二元片段兜底（中文按 2 字切）
            grams = [kn[i:i + 2] for i in range(len(kn) - 1)] or [kn]
            if any(g in text_norm for g in grams):
                hit.append(k)
        return (bool(hit), hit)
    # 没有关键词：尝试用维度名本身做一次宽松匹配
    name = str(dimension.get("name") or "")
    if name and len(name) >= 2 and _normalize(name) in text_norm:
        return (True, [name])
    return (False, [])


def evaluate_submission(text: str, rubric: list[dict[str, Any]]) -> dict[str, Any]:
    """按量规对一份学员产出做确定性初评。"""
    text_norm = _normalize(text)
    dimensions: list[dict[str, Any]] = []
    total_w = 0.0
    got_w = 0.0
    manual: list[str] = []
    auto_count = 0

    for d in rubric:
        w = float(d.get("weight", 1.0) or 1.0)
        has_kw = bool([k for k in (d.get("keywords") or []) if str(k).strip()])
        covered, hit = _match_dimension(d, text_norm)
        if not has_kw and not covered:
            state = "manual"
            manual.append(str(d.get("name") or ""))
        else:
            state = "covered" if covered else "missing"
            auto_count += 1
        total_w += w
        if state == "covered":
            got_w += w
        dimensions.append({
            "name": d.get("name", ""),
            "description": d.get("description", ""),
            "from_assessment": d.get("from_assessment", ""),
            "state": state,
            "matched": hit,
            "weight": w,
        })

    score = round(got_w / total_w * 100, 1) if total_w else 0.0
    missing = [d["name"] for d in dimensions if d["state"] == "missing"]
    covered = [d["name"] for d in dimensions if d["state"] == "covered"]

    if not rubric:
        summary = "该任务卡没有自评标准，无法自动初评，请教师人工判定"
        score = None
    elif auto_count == 0:
        summary = ("该任务卡的量规没有可自动判定的要点（" + str(len(rubric))
                   + " 个维度全部需要人工判定），请教师复核")
        score = None
    elif missing:
        summary = ("已覆盖 " + str(len(covered)) + "/" + str(len(rubric))
                   + " 个维度，还缺：" + "、".join(missing))
    else:
        summary = "量规各维度均已覆盖"

    return {
        "score": score,
        "dimensions": dimensions,
        "covered": covered,
        "missing": missing,
        "needs_manual": manual,
        "summary": summary,
        "auto_checked": auto_count,
        "total_dimensions": len(rubric),
    }


def compare_with_llm(rule_result: dict[str, Any],
                     llm_result: dict[str, Any]) -> dict[str, Any]:
    """规则初评 vs LLM 评审的逐维度对照（用于人机对照实验）。"""
    llm_dims = {str(d.get("name", "")).strip(): d for d in (llm_result.get("dimensions") or [])}
    rows: list[dict[str, Any]] = []
    agree = 0
    for d in rule_result.get("dimensions", []):
        name = str(d.get("name", "")).strip()
        other = llm_dims.get(name)
        if other is None:
            continue
        llm_state = other.get("state") or other.get("covered")
        llm_hit = bool(llm_state) if isinstance(llm_state, bool) else str(llm_state) in ("covered", "1", "true")
        rule_hit = d.get("state") == "covered"
        same = rule_hit == llm_hit
        agree += 1 if same else 0
        rows.append({
            "dimension": name,
            "rule": rule_hit,
            "llm": llm_hit,
            "agree": same,
        })
    n = len(rows)
    return {
        "rows": rows,
        "agreement": round(agree / n * 100, 1) if n else None,
        "compared": n,
    }
