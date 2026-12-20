"""teachlint.model — 教学设计中间表示（DesignSpec）

审计器的输入不是原始文档，而是一份结构化的教学设计。
这样规则引擎是纯确定性的（可复现、可单元测试），LLM 只负责两件事：
  1) 把原始文档抽取成 DesignSpec
  2) 为确定性问题生成修复建议
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from typing import Any

# 加涅学习结果分类（Learning Result Types）
GAGNE_CATEGORIES = [
    "言语信息",      # Verbal Information
    "智慧技能",      # Intellectual Skills
    "认知策略",      # Cognitive Strategies
    "动作技能",      # Psychomotor Skills
    "态度",          # Attitudes
]

# 各分类的别名，供抽取环节做归一化
# 英文动词来自 Bloom 认知层次分类表：ADDIE 流水线产出的英文目标通常不标注加涅类别，
# 只能用起始动词推断认知层级（Explain→言语信息，Implement→智慧技能，Analyse→认知策略……）
CATEGORY_ALIASES = {
    "言语信息": ["言语信息", "陈述性知识", "事实性知识", "概念性知识", "verbal information", "陈述性",
                  "explain", "describe", "define", "state", "recall", "summarize", "summarise"],
    "智慧技能": ["智慧技能", "程序性知识", "智力技能", "概念与程序", "intellectual skills", "程序性",
                 "implement", "apply", "calculate", "construct", "solve", "program"],
    "认知策略": ["认知策略", "策略性知识", "元认知", "认知过程", "cognitive strategies", "策略性",
                 "analyse", "analyze", "compare", "evaluate", "justify", "critique",
                 "design", "diagnose", "interpret"],
    "动作技能": ["动作技能", "程序性操作", "动作表现", "psychomotor skills", "动作表现技能",
                 "perform", "operate", "execute"],
    "态度": ["态度", "情感态度", "价值观", "affect", "attitudes", "态度价值",
             "appreciate", "advocate", "commit"],
}


def normalize_category(raw: str | None) -> str | None:
    """把自由书写的分类名归一化到加涅五类；无法归类返回 None。"""
    if not raw:
        return None
    s = str(raw).strip()
    for canon, aliases in CATEGORY_ALIASES.items():
        for a in aliases:
            if a in s:
                return canon
    return None


@dataclass
class RubricDimension:
    """量规的一个维度（用于任务卡自评与学员产出初评）"""
    name: str = ""
    description: str = ""
    keywords: list[str] = field(default_factory=list)   # 产出里命中即视为覆盖该维度
    weight: float = 1.0

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "RubricDimension":
        return RubricDimension(
            name=d.get("name", ""),
            description=d.get("description", ""),
            keywords=[str(k) for k in (d.get("keywords") or [])],
            weight=float(d.get("weight", 1.0) or 1.0),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "keywords": list(self.keywords),
            "weight": self.weight,
        }


@dataclass
class Goal:
    """一条具体学习目标"""
    id: str
    text: str = ""
    category: str | None = None      # 归一化后的加涅分类
    module: str = ""                 # 所属模块
    evidence: str = ""               # 可观察证据（若有）
    src_table: int = 0               # 来源表序号（docx_reader 的 Table.index）
    src_row: int = 0                 # 来源表内行号（1 起，表头行不算）
    src_col: int = 0                 # 来源表内列号（1 起，用于回写单元格）
    src_kind: str = "table"          # table=表格单元��� / para=正文段落


@dataclass
class Activity:
    """一个教学活动"""
    id: str
    name: str = ""
    module: str = ""
    goal_ids: list[str] = field(default_factory=list)   # 承载了哪些目标
    feedback: str = ""               # 活动反馈环节描述（空 = 无反馈）
    tool_ids: list[str] = field(default_factory=list)   # 用了哪些工具
    scaffold: str = ""               # 支架与技术支持声明
    steps: list[str] = field(default_factory=list)       # 学员要做的步骤（任务卡用）
    deliverable: str = ""            # 学员要提交的产出物（任务卡用）
    src_table: int = 0
    src_row: int = 0
    src_col: int = 0
    src_kind: str = "table"


@dataclass
class Assessment:
    """一条评价设计"""
    id: str
    method: str = ""                 # 评价方式
    module: str = ""
    goal_ids: list[str] = field(default_factory=list)   # 评价了哪些目标
    evidence: str = ""               # 证据
    subject: str = ""                # 评价主体
    tool_ids: list[str] = field(default_factory=list)
    is_formative: bool = True
    is_summative: bool = False
    dimensions: list[RubricDimension] = field(default_factory=list)  # 评价维度/量规
    src_table: int = 0
    src_row: int = 0
    src_col: int = 0
    src_kind: str = "table"


@dataclass
class Tool:
    """一个学习资源 / 智能化工具"""
    id: str
    name: str = ""
    module: str = ""
    in_resource_list: bool = False   # 是否只出现在资源清单里
    used_in_content: bool = False    # 是否回灌到具体内容
    used_in_assessment: bool = False # 是否回灌到评价
    role_note: str = ""              # 角色说明（如"只作辅助证据，不替代师评"）
    src_table: int = 0
    src_row: int = 0
    src_col: int = 0
    src_kind: str = "table"


@dataclass
class DesignSpec:
    """一份完整的教学设计"""
    title: str = ""
    goals: list[Goal] = field(default_factory=list)
    activities: list[Activity] = field(default_factory=list)
    assessments: list[Assessment] = field(default_factory=list)
    tools: list[Tool] = field(default_factory=list)
    notes: str = ""
    provenance: dict[str, Any] = field(default_factory=dict)   # 来源文档、抽取路径、时间

    # ---- 索引辅助 ----
    def goal(self, gid: str) -> Goal | None:
        return next((g for g in self.goals if g.id == gid), None)

    def tool(self, tid: str) -> Tool | None:
        return next((t for t in self.tools if t.id == tid), None)

    def assessments_for(self, gid: str) -> list[Assessment]:
        return [a for a in self.assessments if gid in a.goal_ids]

    def activities_for(self, gid: str) -> list[Activity]:
        return [a for a in self.activities if gid in a.goal_ids]

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "goals": [asdict(g) for g in self.goals],
            "activities": [asdict(a) for a in self.activities],
            "assessments": [_assessment_to_dict(a) for a in self.assessments],
            "tools": [asdict(t) for t in self.tools],
            "notes": self.notes,
            "provenance": dict(self.provenance),
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "DesignSpec":
        return DesignSpec(
            title=d.get("title", ""),
            goals=[Goal(**g) for g in d.get("goals", [])],
            activities=[Activity(**a) for a in d.get("activities", [])],
            assessments=[_assessment_from_dict(a) for a in d.get("assessments", [])],
            tools=[Tool(**t) for t in d.get("tools", [])],
            notes=d.get("notes", ""),
            provenance=dict(d.get("provenance", {}) or {}),
        )

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @staticmethod
    def from_json(s: str) -> "DesignSpec":
        return DesignSpec.from_dict(json.loads(s))


def _assessment_to_dict(a: Assessment) -> dict[str, Any]:
    d = asdict(a)
    d["dimensions"] = [x.to_dict() for x in a.dimensions]
    return d


def _assessment_from_dict(d: dict[str, Any]) -> Assessment:
    dims = [RubricDimension.from_dict(x) for x in (d.get("dimensions") or [])]
    d = {k: v for k, v in d.items() if k != "dimensions"}
    a = Assessment(**d)
    a.dimensions = dims
    return a
