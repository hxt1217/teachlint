"""teachlint.rules — 确定性一致性规则引擎

设计原则：
  1. 规则不调用 LLM。同一份 DesignSpec 永远得到同一份审计报告（可复现、可回归测试）。
  2. LLM 只做"抽取"和"给确定性问题写修复建议"两件事，不参与判定。
  3. 每条规则独立可插拔，权重与开关写在 rules_config.json，社区可提案修改。

七条规则来自真实教学设计评审中反复出现的失配类型：
  R1 目标—评价对齐     每个具体目标是否都有评价方式覆盖
  R2 加涅五类覆盖     五类学习结果是否都有目标且都有评价
  R3 活动—目标对齐     每个目标是否被至少一个教学活动承载
  R4 活动—反馈对齐     每个活动是否有反馈环节
  R5 工具—内容回灌     工具是否回灌到具体内容与评价，而非只挂资源清单
  R6 评价主体回灌     是否写明工具只作辅助证据、不替代师评与互评
  R7 活动—支架落地     声明了支架技术支持的活动是否有落地载体
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from typing import Any, Callable

from .model import GAGNE_CATEGORIES, DesignSpec

SEV_HIGH, SEV_MEDIUM, SEV_LOW = "high", "medium", "low"
SEV_ORDER = {SEV_HIGH: 0, SEV_MEDIUM: 1, SEV_LOW: 2}
SEV_LABEL = {SEV_HIGH: "严重", SEV_MEDIUM: "中等", SEV_LOW: "提示"}


@dataclass
class Finding:
    """一条具体的不一致"""
    rule_id: str
    severity: str
    title: str
    detail: str
    targets: list[str] = field(default_factory=list)   # 涉及的条目 id
    suggestion: str = ""                                # 修复建议（LLM 可填充）


@dataclass
class RuleResult:
    rule_id: str
    name: str
    description: str
    weight: float
    coverage: float                 # 0..1，通过比例
    findings: list[Finding] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.findings


@dataclass
class AuditReport:
    title: str
    results: list[RuleResult] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def score(self) -> float:
        w = sum(r.weight for r in self.results) or 1.0
        return round(sum(r.weight * r.coverage for r in self.results) / w * 100, 1)

    @property
    def findings(self) -> list[Finding]:
        out: list[Finding] = []
        for r in self.results:
            out.extend(r.findings)
        return sorted(out, key=lambda f: (SEV_ORDER.get(f.severity, 9), f.rule_id))

    def by_severity(self, sev: str) -> list[Finding]:
        return [f for f in self.findings if f.severity == sev]

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "score": self.score,
            "meta": self.meta,
            "rules": [
                {"rule_id": r.rule_id, "name": r.name, "weight": r.weight,
                 "coverage": round(r.coverage, 4), "passed": r.passed,
                 "findings": [asdict(f) for f in r.findings]}
                for r in self.results
            ],
        }


class Rule:
    """规则基类"""
    id: str = ""
    name: str = ""
    description: str = ""
    weight: float = 1.0

    def check(self, spec: DesignSpec) -> RuleResult:  # pragma: no cover
        raise NotImplementedError


def _ratio(ok: int, total: int) -> float:
    return 1.0 if total == 0 else round(ok / total, 4)


# ---------------------------------------------------------------- R1
class R1GoalAssessmentAlignment(Rule):
    id = "R1"
    name = "目标—评价对齐"
    description = "每个具体学习目标都必须至少被一种评价方式覆盖；评价不得指向不存在的目标。"
    weight = 1.5

    def check(self, spec: DesignSpec) -> RuleResult:
        f: list[Finding] = []
        known = {g.id for g in spec.goals}
        covered = 0
        for g in spec.goals:
            hit = spec.assessments_for(g.id)
            if hit:
                covered += 1
            else:
                f.append(Finding(self.id, SEV_HIGH,
                                 f"目标「{g.id}」无对应评价方式",
                                 f"目标：{g.text or '（无描述）'}"
                                 + (f"｜分类：{g.category}" if g.category else "")
                                 + f"｜模块：{g.module or '未标注'}"
                                 + "。该目标没有出现在任何评价设计中，学习结果无法被检验。",
                                 [g.id]))
        for a in spec.assessments:
            dangling = [gid for gid in a.goal_ids if gid not in known]
            if dangling:
                f.append(Finding(self.id, SEV_MEDIUM,
                                 f"评价「{a.id}」指向不存在的目标 {', '.join(dangling)}",
                                 f"评价方式：{a.method or '（未写明）'}。目标 id 在设计文档中不存在，"
                                 "属于目标与评价之间的悬空引用。",
                                 [a.id] + dangling))
        return RuleResult(self.id, self.name, self.description, self.weight,
                          _ratio(covered, len(spec.goals)), f)


# ---------------------------------------------------------------- R2
class R2GagneCoverage(Rule):
    id = "R2"
    name = "加涅五类目标覆盖"
    description = "言语信息/智慧技能/认知策略/动作技能/态度五类学习结果，各类须有目标且有评价方式。"
    weight = 1.0

    def check(self, spec: DesignSpec) -> RuleResult:
        f: list[Finding] = []
        ok = 0
        for cat in GAGNE_CATEGORIES:
            goals = [g for g in spec.goals if g.category == cat]
            if not goals:
                f.append(Finding(self.id, SEV_LOW,
                                 f"「{cat}」类目标缺失",
                                 f"设计文档中没有归入加涅「{cat}」类的学习目标。"
                                 "五类目标覆盖不全时，内容筛选与评价设计会偏向单一认知层次。",
                                 []))
                continue
            covered = [g for g in goals if spec.assessments_for(g.id)]
            if covered:
                ok += 1
            else:
                f.append(Finding(self.id, SEV_MEDIUM,
                                 f"「{cat}」类目标全部缺评价",
                                 "该类共 " + str(len(goals)) + " 条目标（如 "
                                 + "、".join(g.id for g in goals[:3])
                                 + "），均无对应评价方式。",
                                 [g.id for g in goals]))
        return RuleResult(self.id, self.name, self.description, self.weight,
                          _ratio(ok, len(GAGNE_CATEGORIES)), f)


# ---------------------------------------------------------------- R3
class R3ActivityGoalAlignment(Rule):
    id = "R3"
    name = "活动—目标对齐"
    description = "每个学习目标都应被至少一个教学活动承载；活动须能追溯到目标。"
    weight = 1.2

    def check(self, spec: DesignSpec) -> RuleResult:
        f: list[Finding] = []
        covered = 0
        for g in spec.goals:
            hits = spec.activities_for(g.id)
            if hits:
                covered += 1
            else:
                f.append(Finding(self.id, SEV_HIGH,
                                 f"目标「{g.id}」无教学活动承载",
                                 f"目标：{g.text or '（无描述）'}"
                                 + (f"｜分类：{g.category}" if g.category else "")
                                 + "。目标写了但没有对应活动，逆向设计链路在此断开。",
                                 [g.id]))
        for a in spec.activities:
            if not a.goal_ids:
                f.append(Finding(self.id, SEV_MEDIUM,
                                 f"活动「{a.id}」未关联任何目标",
                                 f"活动：{a.name or '（无名称）'}｜模块：{a.module or '未标注'}。"
                                 "该活动无法追溯到学习目标，教学活动与目标之间缺少显式关联。",
                                 [a.id]))
        return RuleResult(self.id, self.name, self.description, self.weight,
                          _ratio(covered, len(spec.goals)), f)


# ---------------------------------------------------------------- R4
class R4ActivityFeedback(Rule):
    id = "R4"
    name = "活动—反馈对齐"
    description = "每个教学活动都应有反馈环节，否则活动不构成可验证的学习经历。"
    weight = 1.0

    def check(self, spec: DesignSpec) -> RuleResult:
        f: list[Finding] = []
        ok = 0
        for a in spec.activities:
            if a.feedback.strip():
                ok += 1
            else:
                f.append(Finding(self.id, SEV_MEDIUM,
                                 f"活动「{a.id}」缺少反馈环节",
                                 f"活动：{a.name or '（无名称）'}｜模块：{a.module or '未标注'}。"
                                 "该活动没有说明学员产出物如何被反馈，学习结果无法在活动层面闭环。",
                                 [a.id]))
        return RuleResult(self.id, self.name, self.description, self.weight,
                          _ratio(ok, len(spec.activities)), f)


# ---------------------------------------------------------------- R5
class R5ToolBackflow(Rule):
    id = "R5"
    name = "工具—内容回灌"
    description = "工具须回灌到具体内容与评价设计，不能只出现在资源清单里。"
    weight = 1.2

    def check(self, spec: DesignSpec) -> RuleResult:
        f: list[Finding] = []
        ok = 0
        for t in spec.tools:
            # 覆盖口径：既进入内容、又进入评价，才算真正回灌（与 finding 口径保持一致）
            if t.used_in_content and t.used_in_assessment:
                ok += 1
            elif t.used_in_content:
                f.append(Finding(self.id, SEV_MEDIUM,
                                 f"工具「{t.id}」未回灌到评价设计",
                                 f"工具：{t.name}。该工具已在内容环节落地，"
                                 "但评价设计中没有对应的使用点，工具的价值未被纳入学习结果检验。",
                                 [t.id]))
            else:
                f.append(Finding(self.id, SEV_HIGH,
                                 f"工具「{t.id}」只出现在资源清单",
                                 f"工具：{t.name or '（无名称）'}｜模块：{t.module or '未标注'}。"
                                 "该工具仅被登记为学习资源，既未说明在哪个具体内容环节起作用，"
                                 "也未进入评价设计，属于典型的资源与内容两张皮问题。",
                                 [t.id]))
        return RuleResult(self.id, self.name, self.description, self.weight,
                          _ratio(ok, len(spec.tools)), f)


# ---------------------------------------------------------------- R6
class R6AssessorRole(Rule):
    id = "R6"
    name = "评价主体回灌"
    description = "每条评价须写明评价主体；工具须声明只作辅助证据、不替代师评与互评。"
    weight = 1.0

    AUX = ("辅助", "不替代", "不取代", "不作最终", "不作为最终", "仅作参考",
           "佐证", "只作", "仅作", "不参与")
    HUMAN = ("师评", "教师评", "人工评", "互评", "同伴评", "专家评", "督导")

    def check(self, spec: DesignSpec) -> RuleResult:
        f: list[Finding] = []
        ok = 0
        for a in spec.assessments:
            s = a.subject.strip()
            if s:
                ok += 1
            else:
                f.append(Finding(self.id, SEV_MEDIUM,
                                 f"评价「{a.id}」未写明评价主体",
                                 f"评价方式：{a.method or '（未写明）'}。"
                                 "评价主体未写明时，无法判断该结论由谁作出、能否被复核。",
                                 [a.id]))
        # 工具角色声明
        declared = False
        for t in spec.tools:
            note = (t.role_note or "") + " " + " ".join(
                a.subject or "" for a in spec.assessments if t.id in a.tool_ids)
            if any(k in note for k in self.AUX) and any(k in note for k in self.HUMAN):
                declared = True
                break
        if not declared and spec.tools:
            f.append(Finding(self.id, SEV_HIGH,
                             "未声明工具与师评／互评的分工边界",
                             "设计中使用了智能化工具，但没有任何一处写明工具只作辅助证据、"
                             "不替代教师评价与同伴互评。评价主体的权责边界不清。",
                             [t.id for t in spec.tools]))
        return RuleResult(self.id, self.name, self.description, self.weight,
                          _ratio(ok, len(spec.assessments)), f)


# ---------------------------------------------------------------- R7
class R7ScaffoldLanding(Rule):
    id = "R7"
    name = "活动—支架落地"
    description = "声明了支架与技术支持的活动，必须有反馈环节作为落地载体。"
    weight = 0.8

    def check(self, spec: DesignSpec) -> RuleResult:
        f: list[Finding] = []
        ok = 0
        for a in spec.activities:
            has_scaffold = bool(a.scaffold.strip())
            has_feedback = bool(a.feedback.strip())
            if not has_scaffold:
                ok += 1                      # 未声明支架，不构成不一致
            elif has_feedback:
                ok += 1
            else:
                f.append(Finding(self.id, SEV_MEDIUM,
                                 f"活动「{a.id}」声明了支架但无落地载体",
                                 f"活动：{a.name or '（无名称）'}｜支架声明：{a.scaffold[:60]}"
                                 "。该活动没有反馈环节，支架承诺没有承接机制。",
                                 [a.id]))
        return RuleResult(self.id, self.name, self.description, self.weight,
                          _ratio(ok, len(spec.activities)), f)


# ---------------------------------------------------------------- 引擎
DEFAULT_RULES: list[Rule] = [
    R1GoalAssessmentAlignment(),
    R2GagneCoverage(),
    R3ActivityGoalAlignment(),
    R4ActivityFeedback(),
    R5ToolBackflow(),
    R6AssessorRole(),
    R7ScaffoldLanding(),
]

DEFAULT_CONFIG: dict[str, Any] = {
    "disabled_rules": [],
    "weights": {r.id: r.weight for r in DEFAULT_RULES},
}


def load_config(path: str | None = None) -> dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if path and os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            user = json.load(f)
        cfg["disabled_rules"] = user.get("disabled_rules", [])
        cfg["weights"].update(user.get("weights", {}))
    return cfg


def audit(spec: DesignSpec, config: dict[str, Any] | None = None) -> AuditReport:
    """跑一遍全部规则，产出审计报告。"""
    cfg = config or DEFAULT_CONFIG
    disabled = set(cfg.get("disabled_rules", []))
    weights = cfg.get("weights", {})
    results: list[RuleResult] = []
    for rule in DEFAULT_RULES:
        if rule.id in disabled:
            continue
        rule.weight = float(weights.get(rule.id, rule.weight))
        results.append(rule.check(spec))
    return AuditReport(
        title=spec.title,
        results=results,
        meta={
            "goals": len(spec.goals),
            "activities": len(spec.activities),
            "assessments": len(spec.assessments),
            "tools": len(spec.tools),
            "rules_run": len(results),
        },
    )
