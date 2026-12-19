"""teachlint.extract — 从原始文档抽取 DesignSpec

关键设计原则（决定了审计是否有意义）：
    抽取器只做"搬运"，不做"修复"。
    文档里写错的引用、漏写的反馈环节、只挂在清单里的工具，都必须被如实抽出来，
    否则确定性规则引擎就永远查不出问题，审计也就失去了价值。

因此抽取提示词里明确禁止模型"顺手补全"。
"""
from __future__ import annotations

from .llm import LLM
from .model import DesignSpec

EXTRACT_SYSTEM = """你是教学设计文档的结构化抽取器。你的唯一任务是把教学设计文档转成结构化 JSON。

铁律：
1. 只搬运文档里真实存在的内容，禁止补全、修正、推断、润色。
2. 文档中评价/活动指向的目标编号若在文档中不存在，照原样填写，不要自行纠正。
3. 文档没写的字段一律留空字符串或空数组，不要根据常识猜测。
4. 编号规范：目标 G1,G2...（按出现顺序）；活动 A1,A2...；评价 E1,E2...；工具 T1,T2...。
5. goal_ids 必须填字符串数组，填该条活动/评价实际指向的目标编号。

输出严格的 JSON，结构如下：
{
  "title": "文档标题",
  "goals": [{"id":"G1","text":"目标原文","category":"加涅五类之一","module":"所属模块","evidence":"证据描述"}],
  "activities": [{"id":"A1","name":"活动名称","module":"所属模块","goal_ids":["G1"],"feedback":"反馈环节原文，无则空","tool_ids":["T1"],"scaffold":"支架与技术支持声明，无则空"}],
  "assessments": [{"id":"E1","method":"评价方式","module":"所属模块","goal_ids":["G1"],"evidence":"证据/产出物","subject":"评价主体，无则空","tool_ids":["T1"],"is_formative":true,"is_summative":false}],
  "tools": [{"id":"T1","name":"工具名称","module":"所属模块","in_resource_list":true,"used_in_content":false,"used_in_assessment":false,"role_note":"工具角色说明，无则空"}],
  "notes": ""
}

字段判定说明：
- category 只能取这五个之一：言语信息 / 智慧技能 / 认知策略 / 动作技能 / 态度。若文档未标明分类，填 ""。
- goal_ids：只填文档中该条活动/评价明确指向的目标编号。不要因为某个目标"看起来相关"就加进去。
- used_in_content：工具在具体教学内容环节中被实际使用则为 true，仅登记在资源清单里则为 false。
- used_in_assessment：工具在评价设计中被实际使用则为 true。
- in_resource_list：工具出现在学习资源清单中则为 true。
- feedback：活动中的即时反馈、学员产出物、评价环节等原文。没有就留空。
- subject：写明"评价主体"的原文，如"教师评价""同伴互评""AI 辅助评价"。没有就留空。"""

REPAIR_SYSTEM = """你是教学设计评审专家。针对给定的一致性问题，输出可执行的修复建议。

要求：
1. 每条建议要落到具体条目（引用问题中给出的 id），说清楚"改哪里、改成什么"。
2. 不要泛泛而谈（如"建议加强目标与评价的对应"），要给出具体动作。
3. 不要重写整份设计，只给该条问题的最小修复。
4. 输出 JSON：{"suggestions": [{"rule_id":"R1","targets":["G3"],"title":"简短标题","suggestion":"具体修复动作，2-4句"}]}"""


def extract_design(markdown: str, llm: LLM, max_chars: int = 60000) -> DesignSpec:
    """把 markdown 形态的教学设计文档抽取成 DesignSpec。"""
    body = markdown[:max_chars]
    if len(markdown) > max_chars:
        body += f"\n\n[文档过长，仅抽取前 {max_chars} 字符]"
    user = f"以下是教学设计文档。请抽取为规定的 JSON 结构。\n\n---\n{body}\n---\n\n只输出 JSON。"
    data = llm.chat_json(EXTRACT_SYSTEM, user)
    return DesignSpec.from_dict(data)


def generate_suggestions(findings: list, llm: LLM, max_findings: int = 25) -> dict[str, str]:
    """为确定性问题生成修复建议，返回 {finding_key: suggestion}。

    finding_key = f"{rule_id}::{targets逗号连接}::{title}"
    """
    if not findings:
        return {}
    items = []
    for f in findings[:max_findings]:
        items.append({
            "rule_id": f.rule_id,
            "targets": f.targets,
            "title": f.title,
            "detail": f.detail,
        })
    user = ("以下是审计发现的一致性问题清单：\n\n"
            + "\n".join(f"- [{i['rule_id']}] {i['title']}（涉及 {', '.join(i['targets']) or '全局'}）：{i['detail']}"
                        for i in items)
            + "\n\n请为每条给出具体修复建议。只输出 JSON。")
    data = llm.chat_json(REPAIR_SYSTEM, user)
    out: dict[str, str] = {}
    for s in data.get("suggestions", []):
        key = f"{s.get('rule_id','')}::{','.join(s.get('targets',[]))}::{s.get('title','')}"
        out[key] = s.get("suggestion", "")
    return out
