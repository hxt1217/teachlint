"""teachlint.advice — AI 建议生成（人在回路的核心）

系统在文档上标出问题，用户逐条审核 AI 给的改法。这是"人在回路"，
所以建议必须满足三条：

  1. 具体：说清改哪张表哪一行、填什么内容，而不是"建议加强对齐"；
  2. 有依据：引用标准出处，让用户知道凭什么这么改；
  3. 可否决：用户可以驳回并写理由，理由会进入规则健康度统计。

成本控制（额度有限，必须做）：
  · 批量：一次请求处理多条问题，而不是一条一次；
  · 缓存：同一份文档的同一处问题只生成一次，结果存库；
  · 降级：没有 key 或调用失败时，退回规则模板建议（repair.py），功能不中断。
"""
from __future__ import annotations

import json
from typing import Any

from .llm import LLM
from .model import DesignSpec
from .repair import build_repairs, finding_key

ADVICE_SYSTEM = """你是教学设计评审专家，为一份教学设计方案给出**可直接照做的**修改建议。

硬性要求：
1. 建议必须落到具体位置：写明改哪张表的哪一行、填什么内容、用什么文字。
2. 必须说明依据：引用检查项来自哪个标准框架，以及为什么这样改能解决该问题。
3. 不要重写整份方案，不要泛泛而谈（"建议加强目标与评价的对应"这种不算）。
4. 如果原文档里已有合适的维度/量规/表格，要指出来让设计者复用，而不是新造一个。
5. 用中文，2—4 句。

输出严格 JSON：
{"advice": [{"key": "<问题key>", "suggestion": "<具体改法>", "evidence": "<依据>"}]}
key 必须原样回填输入里给出的 key。"""


def _row_context(tables: list[dict[str, Any]], table: int, row: int,
                  col: int = 0) -> str:
    """取出问题所在表格的表头与那一行的内容，作为建议的上下文。"""
    t = next((x for x in tables if x.get("index") == table), None)
    if not t:
        return ""
    header = t.get("header") or []
    rows = t.get("rows") or []
    r = rows[row - 1] if 0 < row <= len(rows) else []
    cells = []
    for i, c in enumerate(r):
        name = header[i] if i < len(header) else f"列{i+1}"
        mark = " ←" if (col and i + 1 == col) else ""
        cells.append(f"{name}：{c}{mark}")
    caption = t.get("caption") or ""
    return f"【{caption or f'表{table}'}】表头：{' | '.join(header)}\n" + \
           f"第{row}行：" + "；".join(cells)


def build_prompt(spec: DesignSpec, tables: list[dict[str, Any]],
                 findings: list[dict[str, Any]]) -> str:
    items = []
    for f in findings:
        loc = (f.get("locations") or [{}])[0]
        ctx = _row_context(tables, loc.get("table", 0), loc.get("row", 0), loc.get("col", 0))
        items.append({
            "key": f.get("key", ""),
            "rule": f.get("rule_id", ""),
            "standard": f.get("standard", ""),
            "problem": f.get("title", ""),
            "detail": f.get("detail", ""),
            "location": ctx,
        })
    return ("下面是这份教学设计方案里发现的一致性问题。"
            "请为每条给出具体可执行的修改建议（key 原样回填）。\n\n"
            + json.dumps(items, ensure_ascii=False, indent=2))


def generate_advice(llm: LLM | None, spec: DesignSpec, tables: list[dict[str, Any]],
                    findings: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    """给每条问题生成 AI 建议。返回 {key: {"suggestion": ..., "evidence": ..., "source": ...}}

    llm 为 None 或调用失败时，全部退回规则模板建议。
    """
    if not findings:
        return {}

    # 降级路径：规则模板
    template_hints = build_repairs(spec, _FakeReport(findings))
    fallback: dict[str, dict[str, str]] = {}
    for f in findings:
        k = f.get("key", "")
        hints = template_hints.get(k, [])
        if hints:
            h = hints[0]
            fallback[k] = {
                "suggestion": (h.action + ("：" + h.template if h.template else "")
                               + ("　" + h.note if h.note else "")),
                "evidence": f"规则 {f.get('rule_id','')} 的标准修复模板",
                "source": "template",
            }
        else:
            fallback[k] = {
                "suggestion": "这一条需要人工判断：系统未给出自动修复动作。",
                "evidence": f"规则 {f.get('rule_id','')}",
                "source": "template",
            }

    if llm is None:
        return fallback

    try:
        user = build_prompt(spec, tables, findings)
        data = llm.chat_json(ADVICE_SYSTEM, user)
    except Exception:      # noqa: BLE001
        return fallback

    out = dict(fallback)
    for a in (data.get("advice") or []):
        k = str(a.get("key", ""))
        if not k:
            continue
        sug = str(a.get("suggestion", "")).strip()
        if not sug:
            continue
        out[k] = {
            "suggestion": sug,
            "evidence": str(a.get("evidence", "")).strip(),
            "source": "llm",
        }
    return out


class _FakeReport:
    """把 findings 列表包成 rules.audit 需要的形状，好复用 repair.build_repairs。"""

    def __init__(self, findings: list[dict[str, Any]]):
        from .rules import Finding
        self.findings = [
            Finding(rule_id=f.get("rule_id", ""), severity=f.get("severity", "medium"),
                    title=f.get("title", ""), detail=f.get("detail", ""),
                    targets=list(f.get("targets") or []))
            for f in findings
        ]
