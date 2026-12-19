"""teachlint.report — 审计报告渲染（Markdown / JSON）"""
from __future__ import annotations

import json
from typing import Any

from .rules import AuditReport, SEV_LABEL, SEV_ORDER, Finding


def to_markdown(rep: AuditReport, suggestions: dict[str, str] | None = None) -> str:
    suggestions = suggestions or {}
    L: list[str] = []
    L.append(f"# 教学设计一致性审计报告：{rep.title or '（未命名）'}\n")
    m = rep.meta
    L.append(f"**一致性得分：{rep.score} / 100**\n")
    L.append(f"> 覆盖 {m.get('goals',0)} 条目标 · {m.get('activities',0)} 个活动 · "
             f"{m.get('assessments',0)} 条评价 · {m.get('tools',0)} 项工具 · "
             f"运行 {m.get('rules_run',0)} 条规则\n")

    # 规则总览
    L.append("## 一、规则总览\n")
    L.append("| 规则 | 名称 | 权重 | 覆盖率 | 问题数 | 结论 |")
    L.append("|---|---|---|---|---|---|")
    for r in rep.results:
        n = len(r.findings)
        L.append(f"| {r.rule_id} | {r.name} | {r.weight} | {r.coverage*100:.0f}% | {n} | "
                 f"{'通过' if r.passed else '未通过'} |")
    L.append("")

    # 问题清单
    L.append("## 二、问题清单\n")
    fs = rep.findings
    if not fs:
        L.append("未发现一致性问题。\n")
    else:
        counts = {s: len(rep.by_severity(s)) for s in (SEV_ORDER)}
        L.append(f"共 {len(fs)} 项：严重 {counts.get('high',0)} · "
                 f"中等 {counts.get('medium',0)} · 提示 {counts.get('low',0)}\n")
        for sev in ("high", "medium", "low"):
            group = [f for f in fs if f.severity == sev]
            if not group:
                continue
            L.append(f"### {SEV_LABEL[sev]}（{len(group)} 项）\n")
            for i, f in enumerate(group, 1):
                L.append(f"**{i}. [{f.rule_id}] {f.title}**\n")
                L.append(f"- 涉及条目：{', '.join(f.targets) if f.targets else '全局'}")
                L.append(f"- 问题：{f.detail}")
                sug = suggestions.get(f"{f.rule_id}::{','.join(f.targets)}::{f.title}")
                if sug:
                    L.append(f"- 修复建议：{sug}")
                L.append("")

    # 规则说明
    L.append("## 三、本次运行的规则定义\n")
    for r in rep.results:
        L.append(f"- **{r.rule_id} {r.name}**（权重 {r.weight}）：{r.description}")
    L.append("")
    return "\n".join(L)


def to_json(rep: AuditReport) -> str:
    return json.dumps(rep.to_dict(), ensure_ascii=False, indent=2)


def to_text(rep: AuditReport) -> str:
    """终端摘要（纯 ASCII 友好 + 中文，宽度可控）。"""
    L = [f"得分 {rep.score}/100   目标 {rep.meta.get('goals',0)} / 活动 {rep.meta.get('activities',0)}"
         f" / 评价 {rep.meta.get('assessments',0)} / 工具 {rep.meta.get('tools',0)}",
         "-" * 60]
    for r in rep.results:
        flag = "OK " if r.passed else "!! "
        L.append(f"{flag}{r.rule_id} {r.name:<16} 覆盖 {r.coverage*100:5.1f}%  问题 {len(r.findings)}")
        for f in r.findings:
            L.append(f"     [{SEV_LABEL[f.severity]}] {f.title}")
    return "\n".join(L)
