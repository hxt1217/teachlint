"""teachlint.repair — 规则级修复模板

这是本系统相对"生成一份报告"的关键升级：
    规则既然能判定"这里不对"，它就应该知道"这里该怎么改"。

所以每条规则自带修复模板，修复动作由代码生成而不是由模型生成：
  · 可复现：同一份设计 + 同一条问题 → 同一个修复动作
  · 零模型调用：不烧额度、不产生幻觉
  · 可验证：应用修复后重新审计，分数变化是确定性的

修复分两类：
  auto=True   直接改 DesignSpec 里某个字段（一键应用）
  auto=False  需要新增条目（给出可直接粘贴的模板文本）

上层应用把两种统一成 RepairHint，界面上一视同仁地呈现。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .model import DesignSpec
from .rules import AuditReport, Finding

# 加涅五类的目标引导句式（用于 R2 缺类时补目标的模板）
GAGNE_TEMPLATES: dict[str, dict[str, str]] = {
    "言语信息": {
        "text": "学员能够陈述并准确解释{主题}的基本概念、要素与适用条件。",
        "hint": "陈述性知识：说得出、认得准",
    },
    "智慧技能": {
        "text": "学员能够运用{方法或工具}完成{具体任务}，产出符合质量标准的结果。",
        "hint": "程序性知识：做得出、用得对",
    },
    "认知策略": {
        "text": "学员能够选择并调整{策略}，监控自己的学习过程并改进后续做法。",
        "hint": "策略性知识：想得出、调得动",
    },
    "动作技能": {
        "text": "学员能够按规范完成{操作}，达到既定的速度与质量标准。",
        "hint": "动作表现：做得出、做得稳",
    },
    "态度": {
        "text": "学员能够认同{价值取向}，并在真实学习与实践情境中坚持相应规范。",
        "hint": "情感态度：认得同、守得住",
    },
}

FEEDBACK_TEMPLATE = "学员提交产出后，由同伴互评先给一轮意见，教师结合互评结果给出总结性反馈"
SUBJECT_TEMPLATE = "教师评价为主，同伴互评补充；工具输出只作辅助证据，不替代教师评价"
TOOL_ROLE_TEMPLATE = "该工具的输出只作辅助证据，不替代教师评价与同伴互评"


@dataclass
class RepairHint:
    """一条可执行的修复动作"""
    rule_id: str
    action: str                  # 改哪里（人话）
    field: str                   # 受影响的字段路径（界面定位用）
    template: str = ""           # 建议内容（可直接应用或复制）
    target_id: str = ""          # 作用对象 id
    kind: str = "edit"           # edit=改字段 / create=新增条目
    note: str = ""               # 补充说明

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "action": self.action,
            "field": self.field,
            "template": self.template,
            "target_id": self.target_id,
            "kind": self.kind,
            "note": self.note,
        }


def finding_key(f: Finding) -> str:
    """问题在报告里的唯一键（与 LLM 建议的键口径一致）"""
    return f"{f.rule_id}::{','.join(f.targets)}::{f.title}"


# ------------------------------------------------------------------ 各规则的修复模板

def _r1(spec: DesignSpec, f: Finding) -> list[RepairHint]:
    """R1 目标—评价对齐"""
    out: list[RepairHint] = []
    goals = [g for g in spec.goals if g.id in f.targets]
    dangling = [t for t in f.targets if t not in {g.id for g in spec.goals}]

    # 情形一：评价指向了不存在的目标 → 删掉这条悬空引用，或改到存在的目标
    if dangling and not goals:
        for a in spec.assessments:
            if a.id in f.targets:
                real = [g.id for g in spec.goals if g.module == a.module] or [g.id for g in spec.goals]
                out.append(RepairHint(
                    "R1",
                    f"把评价「{a.id}」的悬空目标引用改为真实存在的目标",
                    f"assessments.{a.id}.goal_ids",
                    ",".join(real[:1]),
                    a.id,
                    "edit",
                    f"原引用 {'、'.join(dangling)} 在本设计中不存在；同模块下真实目标是 {real[0]}",
                ))
        return out

    for g in goals:
        # 优先推荐挂到同模块、且已经评价了别的目标的评价上
        same = [a for a in spec.assessments
                if a.module and a.module == g.module and g.id not in a.goal_ids]
        if same:
            a = same[0]
            out.append(RepairHint(
                "R1",
                f"把目标「{g.id}」挂到同模块的评价「{a.id}」上",
                f"assessments.{a.id}.goal_ids",
                g.id,
                a.id,
                "edit",
                f"该评价已覆盖同模块目标 {('、'.join(a.goal_ids) or '（无）')}，"
                f"评价方式为「{a.method or '未写明'}」",
            ))
        # 再给出新增评价的模板
        out.append(RepairHint(
            "R1",
            f"为目标「{g.id}」新增一条评价方式",
            f"assessments.new_for_{g.id}",
            (f"评价方式：______（如：任务产出评分表）\n"
             f"评价目标：{g.id}\n"
             f"证据/产出物：______\n"
             f"评价主体：教师评价为主，同伴互评补充"),
            g.id,
            "create",
            f"目标原文：{g.text or '（无描述）'}",
        ))
    return out


def _r2(spec: DesignSpec, f: Finding) -> list[RepairHint]:
    """R2 加涅五类覆盖"""
    out: list[RepairHint] = []
    cat = ""
    for c in ("言语信息", "智慧技能", "认知策略", "动作技能", "态度"):
        if c in f.title:
            cat = c
            break
    if not cat:
        return out
    tpl = GAGNE_TEMPLATES.get(cat, {})
    out.append(RepairHint(
        "R2",
        f"新增一条归入加涅「{cat}」类的学习目标",
        f"goals.new_category_{cat}",
        tpl.get("text", "学员能够______"),
        cat,
        "create",
        f"分类填「{cat}」。{tpl.get('hint', '')}",
    ))
    # 该类目标有了但没评价 → 补评价
    if f.targets:
        out.append(RepairHint(
            "R2",
            f"为「{cat}」类目标补一条评价方式",
            f"assessments.new_for_{'_'.join(f.targets)}",
            (f"评价方式：______\n评价目标：{','.join(f.targets)}\n"
             f"证据/产出物：______\n评价主体：教师评价为主"),
            f.targets[0],
            "create",
            "五类目标都要既有目标又有评价，才算覆盖完整",
        ))
    return out


def _r3(spec: DesignSpec, f: Finding) -> list[RepairHint]:
    """R3 活动—目标对齐"""
    out: list[RepairHint] = []
    acts = [a for a in spec.activities if a.id in f.targets]
    goals = [g for g in spec.goals if g.id in f.targets]

    # 目标没有活动承载 → 推荐挂到同模块的活动
    if goals and not acts:
        for g in goals:
            same = [a for a in spec.activities if a.module and a.module == g.module]
            if same:
                a = same[0]
                out.append(RepairHint(
                    "R3",
                    f"把目标「{g.id}」挂到同模块的活动「{a.id}」上",
                    f"activities.{a.id}.goal_ids",
                    g.id,
                    a.id,
                    "edit",
                    f"活动「{a.name or a.id}」目前承载 {('、'.join(a.goal_ids) or '（无）')}",
                ))
            out.append(RepairHint(
                "R3",
                f"为目标「{g.id}」新增一个承载它的教学活动",
                f"activities.new_for_{g.id}",
                (f"活动名称：______\n"
                 f"承载目标：{g.id}\n"
                 f"模块：{g.module or '（同目标所在模块）'}\n"
                 f"反馈环节：{FEEDBACK_TEMPLATE}\n"
                 f"使用的工具：（按 R5 口径，只填真正进入评价的工具）"),
                g.id,
                "create",
                "目标写了但没有活动承载，逆向设计链路在此断开",
            ))
    # 活动没挂目标 → 推荐挂同模块的目标
    if acts and not goals:
        for a in acts:
            same = [g.id for g in spec.goals if g.module and g.module == a.module]
            if same:
                out.append(RepairHint(
                    "R3",
                    f"给活动「{a.id}」关联同模块的目标",
                    f"activities.{a.id}.goal_ids",
                    ",".join(same[:2]),
                    a.id,
                    "edit",
                    f"同模块目标候选：{'、'.join(same[:5])}",
                ))
    return out


def _r4(spec: DesignSpec, f: Finding) -> list[RepairHint]:
    """R4 活动—反馈对齐"""
    out: list[RepairHint] = []
    for a in spec.activities:
        if a.id in f.targets:
            out.append(RepairHint(
                "R4",
                f"给活动「{a.id}」补上反馈环节",
                f"activities.{a.id}.feedback",
                FEEDBACK_TEMPLATE,
                a.id,
                "edit",
                f"活动：{a.name or '（无名称）'}｜模块：{a.module or '未标注'}",
            ))
    return out


def _r5(spec: DesignSpec, f: Finding) -> list[RepairHint]:
    """R5 工具—内容回灌"""
    out: list[RepairHint] = []
    for t in spec.tools:
        if t.id not in f.targets:
            continue
        # 补内容侧：说明它在哪个内容环节起作用
        if not t.used_in_content:
            out.append(RepairHint(
                "R5",
                f"把工具「{t.id}」标记为已在内容环节使用",
                f"tools.{t.id}.used_in_content",
                "true",
                t.id,
                "edit",
                f"工具：{t.name or '（无名称）'}。同时在角色说明里写清它在哪个环节起作用",
            ))
        # 补评价侧：把工具挂到一条评价上。
        # 落点必须落在原文里用户真的改得动的那一格，否则建议执行不了。
        if not t.used_in_assessment:
            cand = [a for a in spec.assessments if a.module and a.module == t.module] or spec.assessments
            if cand:
                a = cand[0]
                out.append(RepairHint(
                    "R5",
                    f"在评价「{a.id}」所在格子里点名工具「{t.id}」",
                    f"assessments.{a.id}.method",
                    f"{a.method}；{t.name} 辅助取证",
                    a.id,
                    "edit",
                    f"位置：表{a.src_table} 第{a.src_row} 行 第{a.src_col} 列。"
                    f"工具进入评价后才谈得上回灌",
                ))
            out.append(RepairHint(
                "R5",
                f"在评价设计中为工具「{t.id}」安排使用点",
                f"tools.{t.id}.role_note",
                f"{t.name} 用于______（写明在哪个评价环节、由谁使用、如何影响评分）",
                t.id,
                "edit",
                "只登记在资源清单里 = 资源与内容两张皮",
            ))
    return out


def _r6(spec: DesignSpec, f: Finding) -> list[RepairHint]:
    """R6 评价主体回灌"""
    out: list[RepairHint] = []
    for a in spec.assessments:
        if a.id in f.targets and not a.subject.strip():
            out.append(RepairHint(
                "R6",
                f"给评价「{a.id}」写明评价主体",
                f"assessments.{a.id}.subject",
                SUBJECT_TEMPLATE,
                a.id,
                "edit",
                f"评价方式：{a.method or '未写明'}",
            ))
    # 全局：未声明工具与师评的分工
    if "未声明" in f.title or (not any(a.id in f.targets for a in spec.assessments)):
        for t in spec.tools:
            out.append(RepairHint(
                "R6",
                f"为工具「{t.id}」补写角色边界声明",
                f"tools.{t.id}.role_note",
                TOOL_ROLE_TEMPLATE,
                t.id,
                "edit",
                "评价主体的权责边界不清时，AI 输出容易被当成结论",
            ))
    return out


def _r7(spec: DesignSpec, f: Finding) -> list[RepairHint]:
    """R7 活动—支架落地"""
    out: list[RepairHint] = []
    for a in spec.activities:
        if a.id in f.targets:
            out.append(RepairHint(
                "R7",
                f"给活动「{a.id}」补上承接支架的反馈环节",
                f"activities.{a.id}.feedback",
                FEEDBACK_TEMPLATE,
                a.id,
                "edit",
                f"支架声明：{(a.scaffold or '')[:60]}。支架承诺需要承接机制",
            ))
    return out


REPAIR_BY_RULE: dict[str, Callable[[DesignSpec, Finding], list[RepairHint]]] = {
    "R1": _r1, "R2": _r2, "R3": _r3, "R4": _r4,
    "R5": _r5, "R6": _r6, "R7": _r7,
}


def build_repairs(spec: DesignSpec, report: AuditReport) -> dict[str, list[RepairHint]]:
    """给报告里的每条问题配上修复动作。"""
    out: dict[str, list[RepairHint]] = {}
    for f in report.findings:
        fn = REPAIR_BY_RULE.get(f.rule_id)
        if not fn:
            continue
        hints = fn(spec, f)
        if hints:
            out[finding_key(f)] = hints
    return out


# ------------------------------------------------------------------ 应用修复

def apply_repair(spec: DesignSpec, hint: dict[str, Any]) -> tuple[DesignSpec, str]:
    """把一条修复动作应用到 DesignSpec 上，返回 (新 spec, 变更说明)。

    只做确定性的字段级修改；需要新增条目的动作（kind=create）不在这里自动做，
    交由界面把模板文本呈现出来。
    """
    field_path = str(hint.get("field", ""))
    template = str(hint.get("template", ""))
    target_id = str(hint.get("target_id", ""))
    kind = str(hint.get("kind", "edit"))

    if kind != "edit":
        return spec, "需要在文档中新增条目，模板已给出"

    parts = field_path.split(".")
    if len(parts) < 3:
        return spec, "无法识别的字段路径"

    coll_name, item_id, attr = parts[0], parts[1], parts[2]

    def _find(coll):
        if coll_name == "assessments":
            return next((x for x in spec.assessments if x.id == item_id), None)
        if coll_name == "activities":
            return next((x for x in spec.activities if x.id == item_id), None)
        if coll_name == "tools":
            return next((x for x in spec.tools if x.id == item_id), None)
        if coll_name == "goals":
            return next((x for x in spec.goals if x.id == item_id), None)
        return None

    obj = _find(coll)
    if obj is None:
        return spec, f"未找到条目 {item_id}"

    if attr == "goal_ids":
        cur = list(getattr(obj, attr))
        for v in [x.strip() for x in template.split(",") if x.strip()]:
            if v not in cur:
                cur.append(v)
        setattr(obj, attr, cur)
        return spec, f"{item_id}.{attr} → {'、'.join(cur)}"

    if attr == "tool_ids":
        cur = list(getattr(obj, attr))
        for v in [x.strip() for x in template.split(",") if x.strip()]:
            if v not in cur:
                cur.append(v)
        setattr(obj, attr, cur)
        return spec, f"{item_id}.{attr} → {'、'.join(cur)}"

    if attr in ("used_in_content", "used_in_assessment"):
        val = str(template).strip().lower() in ("true", "1", "yes", "是")
        setattr(obj, attr, val)
        return spec, f"{item_id}.{attr} → {val}"

    # 其余按字符串字段处理
    setattr(obj, attr, template)
    return spec, f"{item_id}.{attr} 已更新"
