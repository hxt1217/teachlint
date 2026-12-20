"""teachlint.standards — 质检标准框架（引用制 · 可扩展 · 公开盲区）

为什么要有这一层：
    七条规则只是「我们目前看得见的失配类型」，不等于一份完整的教学设计质量标准。
    所以标准不能靠我们拍脑袋，而要靠三条机制：
      1. 引用制  —— 每条检查项注明来自哪个权威框架，标准有据可查；
      2. 可扩展  —— 社区/使用者可以提交新检查项，进入待审列表；
      3. 公开盲区—— 明写 v1 没覆盖什么，承认不完整比假装完整可信。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Criterion:
    """一个标准项：权威框架里的原始表述 + 出处 + 落到哪条规则"""
    id: str
    dimension: str
    statement: str          # 标准项的表述
    source: str             # 出处（可追溯）
    rules: list[str] = field(default_factory=list)   # 落到哪些规则


@dataclass
class Dimension:
    id: str
    name: str
    question: str           # 这个维度回答什么问题
    criteria: list[str] = field(default_factory=list)


# ── 标准维度 ──────────────────────────────────────────────
DIMENSIONS: list[Dimension] = [
    Dimension("D1", "目标与评价对齐",
              "评价是否决定了教什么、教什么是否决定了学什么？三者闭合吗？",
              ["C1", "C2"]),
    Dimension("D2", "学习活动可实施性",
              "每个活动有步骤、有产出、有承接机制，落地得了吗？",
              ["C3", "C4"]),
    Dimension("D3", "形成性反馈",
              "每个学习经历都有即时反馈回路吗？",
              ["C5"]),
    Dimension("D4", "资源与工具真实回灌",
              "工具真正进入了内容与评价，还是只挂在清单上？",
              ["C6"]),
    Dimension("D5", "评价主体与责任边界",
              "谁评、谁复核？工具是否被误当成结论？",
              ["C7"]),
    Dimension("D6", "支架与认知负荷",
              "声明的支架有落地载体吗？支架是否过度？",
              ["C8"]),
]

# ── 标准项（含出处）──────────────────────────────────────
CRITERIA: list[Criterion] = [
    Criterion("C1", "D1",
              "评价方式必须与学习结果对齐；每个具体目标都要有对应的评价证据",
              "Biggs 建构性对齐 (1996)；ISTE 教师标准 (2017) 维度2a",
              ["R1"]),
    Criterion("C2", "D1",
              "教学设计应覆盖多种学习结果类型，避免只训练记忆",
              "Gagné 学习结果分类 (1985)；Bloom 认知层次分类 (1956)",
              ["R2"]),
    Criterion("C3", "D1",
              "每个学习目标都要被教学活动承载，学习经历与目标可追溯",
              "Merrill 首原则 (2002)；CDT 能力本位教学设计",
              ["R3"]),
    Criterion("C4", "D2",
              "教学活动应写明学员具体做什么、产出什么，而不是只写活动名称",
              "ADDIE 实施阶段；师范生教学能力标准「会设计教学活动」",
              ["R3", "R4"]),
    Criterion("C5", "D3",
              "学习过程中应有即时反馈，且反馈要落到可观察的产出物上",
              "Black & Wiliam 形成性评价 (1998)；Hattie 反馈研究综述 (2009)",
              ["R4", "R7"]),
    Criterion("C6", "D4",
              "教学资源与工具应真正进入教学内容与评价设计，而非只出现在资源清单",
              "ADDIE 资源与约束评估；UNESCO《教师人工智能能力框架》(2024)",
              ["R5"]),
    Criterion("C7", "D5",
              "应写明评价主体与权责边界；AI 工具只作辅助证据，不替代师评与互评",
              "Messick 效度理论 (1995)；UNESCO 教师人工智能能力框架 (2024)",
              ["R6"]),
    Criterion("C8", "D6",
              "声明了支架与技术支持的活动必须有承接机制，避免支架悬空",
              "Wood-Bruner-Ross 支架理论 (1976)；Sweller 认知负荷理论 (1988)",
              ["R7"]),
]

# ── v1 明确不覆盖的部分（公开盲区）──────────────────────
BLIND_SPOTS: list[str] = [
    "学情分析与前置诊断：是否有前测、学员画像是否有数据支撑",
    "伦理与隐私：学员产出数据、学习过程数据的使用与留存边界",
    "教师专业发展：设计方案本身对教师能力的反哺路径",
    "跨学科与真实情境：任务是否贴近真实工作场景的复杂度",
    "学习动机设计：是否有意义建构、成就反馈之外的动机机制",
    "课程整体一致性：单次教学设计之外的课程级目标—模块—课时对齐",
]

# ── 待审标准提案（可扩展机制的落点）──────────────────────
PROPOSAL_SCHEMA = {
    "dimension": "维度 id（D1—D6）或新维度",
    "statement": "检查项的表述",
    "source": "依据出处",
    "rationale": "为什么需要这一项",
}


def dimension_report(rule_coverage: dict[str, float],
                     rule_issues: dict[str, int] | None = None) -> list[dict[str, Any]]:
    """按维度汇总覆盖率（rule_coverage: {R1: 1.0, ...}）"""
    issues = rule_issues or {}
    out = []
    for d in DIMENSIONS:
        crits = [c for c in CRITERIA if c.id in d.criteria]
        rules = sorted({r for c in crits for r in c.rules})
        covs = [rule_coverage.get(r, 0.0) for r in rules]
        score = round(sum(covs) / len(covs) * 100, 1) if covs else 0.0
        out.append({
            "id": d.id, "name": d.name, "question": d.question,
            "rules": rules,
            "score": score,
            "issues": sum(issues.get(r, 0) for r in rules),
            "criteria": [{
                "id": c.id, "statement": c.statement, "source": c.source,
                "rules": c.rules,
            } for c in crits],
        })
    return out


def rule_standard(rule_id: str) -> dict[str, str]:
    """某条规则挂在哪个维度、依据哪个标准项。"""
    for c in CRITERIA:
        if rule_id in c.rules:
            dim = next((d for d in DIMENSIONS if d.id == c.dimension), None)
            return {
                "dimension": c.dimension,
                "dimension_name": dim.name if dim else "",
                "criterion": c.statement,
                "source": c.source,
            }
    return {"dimension": "", "dimension_name": "", "criterion": "", "source": ""}


def standards_payload(rule_coverage: dict[str, float],
                      rule_issues: dict[str, int] | None = None) -> dict[str, Any]:
    return {
        "dimensions": dimension_report(rule_coverage, rule_issues),
        "criteria": [{"id": c.id, "dimension": c.dimension, "statement": c.statement,
                      "source": c.source, "rules": c.rules} for c in CRITERIA],
        "blind_spots": BLIND_SPOTS,
        "proposal_schema": PROPOSAL_SCHEMA,
    }
