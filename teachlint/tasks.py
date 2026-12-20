"""teachlint.tasks — 学习任务卡生成

质检的价值不在于"报告里写了一句话"，而在于**改变后续流程的产物**。

这里把设计阶段的审计结果真正接到实施阶段：
    DesignSpec（已审计） → 学员任务卡

具体做法：
    任务卡里"用的工具"一栏，只出现 R5 判定通过的��具。
    设计阶段判定"工具 T2 未回灌到评价设计"，那么 T2 就不会出现在任何一张
    任务卡的工具入口与自评标准里——问题在系统内部被阻断，
    而不是写在报告里等人自己去看。

整个过程是确定性的：同一份 DesignSpec 永远得到同一批任务卡。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .model import DesignSpec, RubricDimension

# 量规维度没有显式关键词时，从维度名/描述里切出可匹配的要点词
_STOP = {"的", "与", "和", "在", "对", "为", "是", "其", "该", "等", "有", "无",
         "及", "以", "并", "或", "中", "上", "下", "否", "是", "否", "并"}
_SPLIT = re.compile(r"[、，,。；;：:！!？?（）()\[\]【】/／\s]+|是否|能否|能够|达到|与|及")


def derive_keywords(name: str, description: str = "") -> list[str]:
    """从维度名与描述里切出候选要点词，用于学员产出的覆盖度判定。

    优先用维度名（短、学员产出里大概率会复述），
    维度名切不出东西时才退到描述。
    """
    for src in (name or "", description or ""):
        if not src:
            continue
        segs = [s for s in _SPLIT.split(src) if s and s not in _STOP and len(s) >= 2]
        segs = [s for s in segs if not any(s != t and s in t for t in segs)]
        if segs:
            return segs[:4]
    return []


@dataclass
class TaskCard:
    """一张学员任务卡"""
    activity_id: str
    title: str
    module: str = ""
    goals: list[dict[str, Any]] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    tools: list[dict[str, Any]] = field(default_factory=list)            # R5 通过的工具
    blocked_tools: list[dict[str, Any]] = field(default_factory=list)    # 被 R5 拦下的工具
    scaffold: str = ""
    deliverable: str = ""
    rubric: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    source_activity: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "activity_id": self.activity_id,
            "title": self.title,
            "module": self.module,
            "goals": self.goals,
            "steps": self.steps,
            "tools": self.tools,
            "blocked_tools": self.blocked_tools,
            "scaffold": self.scaffold,
            "deliverable": self.deliverable,
            "rubric": self.rubric,
            "warnings": self.warnings,
            "source_activity": self.source_activity,
        }


def _covering_assessments(spec: DesignSpec, goal_ids: list[str]) -> list[Any]:
    """覆盖该活动所承载目标的评价"""
    if not goal_ids:
        return []
    return [a for a in spec.assessments if any(g in a.goal_ids for g in goal_ids)]


def _rubric_for(spec: DesignSpec, activity, assessments) -> list[dict[str, Any]]:
    """从评价里取出量规维度；没有显式维度时用评价方式与证据兜底。"""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for a in assessments:
        for d in a.dimensions:
            key = d.name or d.description
            if not key or key in seen:
                continue
            seen.add(key)
            kws = list(d.keywords) or derive_keywords(d.name, d.description)
            out.append({
                "name": d.name,
                "description": d.description,
                "keywords": kws,
                "weight": d.weight,
                "from_assessment": a.id,
            })
    if out:
        return out
    # 兜底：把每条评价自身当作一个维度，保证学员有自评依据
    for a in assessments:
        name = (a.method or a.id).strip()
        if not name or name in seen:
            continue
        seen.add(name)
        out.append({
            "name": name,
            "description": a.evidence or "",
            "keywords": derive_keywords(name, a.evidence),
            "weight": 1.0,
            "from_assessment": a.id,
        })
    return out


def build_task_cards(spec: DesignSpec) -> list[TaskCard]:
    """从设计生成全部学员任务卡。"""
    cards: list[TaskCard] = []
    for act in spec.activities:
        goals = [g for g in spec.goals if g.id in act.goal_ids]
        assessments = _covering_assessments(spec, act.goal_ids)

        tools_ok: list[dict[str, Any]] = []
        blocked: list[dict[str, Any]] = []
        for tid in act.tool_ids:
            t = spec.tool(tid)
            if t is None:
                continue
            item = {"id": t.id, "name": t.name, "module": t.module}
            if t.used_in_content and t.used_in_assessment:
                tools_ok.append(item)
            else:
                if not t.used_in_content:
                    reason = "只登记在资源清单，未说明在哪个内容环节起作用"
                else:
                    reason = "已在内容环节使用，但未回灌到评价设计"
                blocked.append({**item, "reason": reason})

        steps = list(act.steps) or ([act.name] if act.name else [])
        deliverable = act.deliverable or ""
        if not deliverable:
            ev = [a.evidence for a in assessments if a.evidence]
            deliverable = ev[0] if ev else ""

        rubric = _rubric_for(spec, act, assessments)

        warnings: list[str] = []
        for b in blocked:
            warnings.append(
                f"工具「{b['name'] or b['id']}」{b['reason']}，"
                "按设计原样不提供工具入口，也不出现在自评标准里"
            )
        if not goals:
            warnings.append("该活动没有关联任何学习目标（R3 未通过），任务卡缺少目标栏")
        if not rubric:
            warnings.append("该活动没有对应的评价条目，任务卡没有自评标准")

        cards.append(TaskCard(
            activity_id=act.id,
            title=act.name or f"活动 {act.id}",
            module=act.module,
            goals=[{"id": g.id, "text": g.text, "category": g.category} for g in goals],
            steps=steps,
            tools=tools_ok,
            blocked_tools=blocked,
            scaffold=act.scaffold,
            deliverable=deliverable,
            rubric=rubric,
            warnings=warnings,
            source_activity=f"{act.src_table}.{act.src_row}" if act.src_table else "",
        ))
    return cards


def cards_to_dicts(cards: list[TaskCard]) -> list[dict[str, Any]]:
    return [c.to_dict() for c in cards]


def module_groups(cards: list[TaskCard]) -> list[dict[str, Any]]:
    """按模块分组，便于界面左栏导航。"""
    order: list[str] = []
    groups: dict[str, list[TaskCard]] = {}
    for c in cards:
        key = c.module or "未标注模块"
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(c)
    return [{"module": m, "cards": [c.to_dict() for c in groups[m]]} for m in order]
