"""teachlint.md_extract — 从 Markdown 形态的教学设计材料抽取 DesignSpec

为什么单独一个模块：
    teachlint 原来的抽取器是按 docx 表格的表头关键词装配的。
    而 Instructional Agents 的 ADDIE 流水线产出的是 6 份 Markdown 文档
    （result_instructional_goals.md 等），每份由不同 agent 独立生成，
    文档骨架是「二级标题 + 无序列表」，且列表项有缩进层级：
        - **活动名**：说明
          - Covers LO1.          ← 子项：承载了哪个目标
          - Feedback is ...       ← 子项：反馈环节

    规则化抽取就按这个骨架来装配：
        顶层列表项 = 一个条目；缩进子项 = 该条目的属性（目标覆盖 / 反馈 / 支架 / 工具）

两条路径：
    规则化（默认，零 API）：按章节标题语义归类，按编号做目标—活动—评价的交叉引用
    LLM（可选）：走 extract.extract_design，Markdown 正是模型擅长的形态

设计原则与 docx 路径一致：**只搬运不修复**。文档里指向不存在目标的引用照原样保留，
否则规则引擎就查不出问题，审计也就失去了意义。
"""
from __future__ import annotations

import re

from .model import Activity, Assessment, DesignSpec, Goal, Tool, normalize_category

# ADDIE 六份文档 → DesignSpec 的哪一类（与 HEAD_KIND 的类别名保持一致，单数）
DOC_ROLES: dict[str, str] = {
    "instructional_goals": "goal",
    "resource_assessment": "tool",
    "learner_analysis": "",
    "syllabus_design": "activity",
    "assessment_planning": "assessment",
    "final_exam": "assessment",
}

# 标题里出现这些词，这一节的内容就归到对应类别
HEAD_KIND = [
    ("goal", r"目标|objective|goal|学习目标|教学目标|能力目标"),
    ("activity", r"活动|activity|chapter|week|unit|schedule|module|教学安排|大纲|章节|进度"),
    ("assessment", r"评价|评估|考核|assessment|evaluation|exam|quiz|测试|评分|作业|要求|提交"),
    ("tool", r"资源|工具|resource|tool|technolog|platform|software|设备|平台|软件"),
]

# 目标编号在正文里的写法：LO1 / O2 / Goal 3 / 目标1 / Objective 2
GOAL_REF = re.compile(r"(?:\bLO\s*|\bO\s*|\bgoal\s*|\bobjective\s*|目标\s*)(\d{1,2})", re.I)

# 「有缩进的列表项」才算子项
LIST_RE = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+(.*)$")


def _sections(md: str) -> list[tuple[str, list[str]]]:
    """把 markdown 切成 (标题, 该节正文行) 序列。

    标题判定只认 markdown 标题（# / ##）和短的加粗小标题，
    避免把「By the end of this course, students will be able to:」这种
    正文引导句误当成标题——那会把下面的列表项切到错误的小节里。
    """
    out: list[tuple[str, list[str]]] = []
    head, buf = "", []
    for raw in md.split("\n"):
        line = raw.rstrip()
        is_head = bool(re.match(r"^\s{0,3}#{1,6}\s+\S", line))
        if not is_head:
            # 短加粗行当小标题：**Resources** / **软件与平台**：
            m = re.match(r"^\s*\*\*(.{1,30}?)\*\*\s*[:：]?\s*$", line)
            is_head = bool(m)
            if m:
                line = m.group(1).strip()
        if is_head:
            if head or buf:
                out.append((head, buf))
            head = re.sub(r"^\s*#{1,6}\s+", "", line).strip()
            buf = []
        else:
            buf.append(line)
    if head or buf:
        out.append((head, buf))
    return out


def _items(lines: list[str]) -> list[tuple[int, str]]:
    """取出 (缩进层级, 条目文本)。缩进用于区分「条目」与「条目的子项」。"""
    items: list[tuple[int, str]] = []
    for raw in lines:
        if not raw.strip():
            continue
        m = LIST_RE.match(raw)
        if m:
            indent = len(m.group(1)) // 2
            s = m.group(2).strip()
        else:
            indent = 0
            s = raw.strip()
        s = re.sub(r"^\*\*(.+?)\*\*\s*[:：]\s*", r"\1：", s)
        s = re.sub(r"^\*\*(.+?)\*\*\s*$", r"\1", s)
        s = s.replace("**", "").strip()
        # 以冒号结尾的是引导句（如 "By the end of this course, students will be able to:"），
        # 不是条目本身，跳过，否则会凭空多出一条目标
        if s.endswith((":", "：")):
            continue
        if s and len(s) > 2:
            items.append((indent, s))
    return items


def _kind_of(head: str, body: str) -> str:
    """判断这一节属于哪一类。标题优先；标题认不出就不归类，不靠正文猜。"""
    if head:
        for kind, pat in HEAD_KIND:
            if re.search(pat, head, re.I):
                return kind
        return ""
    for kind, pat in HEAD_KIND:
        if re.search(pat, body[:400], re.I):
            return kind
    return ""


def _goal_ids_in(text: str, alias: dict[int, str]) -> list[str]:
    """从文本里找出引用到的目标编号，映射成 DesignSpec 里的 G 编号。"""
    found: list[str] = []
    for m in GOAL_REF.finditer(text or ""):
        n = int(m.group(1))
        if n in alias and alias[n] not in found:
            found.append(alias[n])
    return found


def _name_of(text: str) -> str:
    """条目名：取第一个冒号前的那段，没有冒号就取整句的前若干字。"""
    for sep in ("：", ": "):
        if sep in text:
            head = text.split(sep)[0].strip()
            if 1 < len(head) <= 40:
                return head
    return text[:40]


# ADDIE 六份文档的中文名，用于报告里显示「到原文里看」的位置
DOC_NAMES = {
    "instructional_goals": "教学目标定义",
    "resource_assessment": "资源与约束评估",
    "learner_analysis": "学习者分析",
    "syllabus_design": "教学大纲设计",
    "assessment_planning": "评价与考核规划",
    "final_exam": "期末考核设计",
}


def _strip_think(text: str) -> str:
    """去掉推理模型留在正文里的思考块。

    MiniMax / DeepSeek reasoning 模型会把 <think>…</think> 直接写进正文，
    这些内容不是教学设计的一部分，留着会污染条目抽取。
    """
    if not text:
        return text
    out = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I)
    # 有些模型不闭合标签，只把开头到文末去掉
    out = re.sub(r"<think>.*$", "", out, flags=re.S | re.I)
    return out


def extract_from_markdown(docs: dict[str, str]) -> tuple[DesignSpec, list[str], list[dict]]:
    """从 ADDIE 六份 Markdown 抽取 DesignSpec。

    返回 (DesignSpec, 过程说明列表, 伪表格列表)。
    伪表格把每个小节包装成「一张表」，这样网页报告里的「到原文里看」
    能照样跳到 ADDIE 文档的具体章节，与 docx 路径的体验一致。
    """
    spec = DesignSpec()
    notes: list[str] = []
    pseudo: list[dict] = []

    # ---------- 第一遍：按小节归类，保留缩进层级 ----------
    buckets: dict[str, list[tuple[str, str, int, str, int, int]]] = {
        "goal": [], "activity": [], "assessment": [], "tool": []}
    for doc_id, md in (docs or {}).items():
        if not md:
            continue
        md = _strip_think(md)
        role = DOC_ROLES.get(doc_id, "")
        for head, lines in _sections(md):
            body = "\n".join(lines)
            kind = _kind_of(head, body)
            if not kind and not head:
                kind = role                      # 无标题的正文才用文档角色兜底
            if kind not in buckets:
                continue
            got = _items(lines)
            if not got:
                continue
            # 每个小节包装成一张伪表格，编号从 1 开始
            pseudo.append({
                "index": len(pseudo) + 1,
                "caption": f"{DOC_NAMES.get(doc_id, doc_id)} · {head or '正文'}",
                "header": [],
                "rows": [[t] for _i, t in got],
            })
            pt = pseudo[-1]["index"]
            for row_no, (indent, text) in enumerate(got, 1):
                buckets[kind].append((doc_id, head, indent, text, pt, row_no))

    # ---------- 目标 ----------
    goal_alias: dict[int, str] = {}
    for doc_id, head, indent, text, pt, rn in buckets["goal"]:
        if indent > 0:
            continue
        gid = f"G{len(spec.goals) + 1}"
        m = GOAL_REF.search(text)
        if m:
            goal_alias.setdefault(int(m.group(1)), gid)
        spec.goals.append(Goal(
            id=gid, text=text[:300],
            category=normalize_category(text) or "",
            module=head or doc_id,
            evidence="",
            src_table=pt, src_row=rn,
        ))
    notes.append(f"目标 {len(spec.goals)} 条")

    # ---------- 活动（缩进子项 = 该活动的目标覆盖 / 反馈 / 支架）----------
    for doc_id, head, indent, text, pt, rn in buckets["activity"]:
        if indent == 0:
            spec.activities.append(Activity(
                id=f"A{len(spec.activities) + 1}", name=_name_of(text),
                module=head or doc_id, goal_ids=[], feedback="",
                tool_ids=[], scaffold="",
                src_table=pt, src_row=rn,
            ))
            continue
        if not spec.activities:
            continue
        act = spec.activities[-1]
        low = text.lower()
        if re.search(r"feedback|反馈|互评|peer", low):
            act.feedback = (act.feedback + " " + text).strip()
        elif re.search(r"scaffold|支架|support|辅导|助教", low):
            act.scaffold = (act.scaffold + " " + text).strip()
        else:
            for gid in _goal_ids_in(text, goal_alias):
                if gid not in act.goal_ids:
                    act.goal_ids.append(gid)
    # 顶层活动条目自身也可能写了 LO（如「Covers LO1」出现在同一行）
    for act, (_d, _h, indent, text, _pt, _rn) in zip(spec.activities, buckets["activity"]):
        if indent == 0:
            for gid in _goal_ids_in(text, goal_alias):
                if gid not in act.goal_ids:
                    act.goal_ids.append(gid)
    notes.append(f"活动 {len(spec.activities)} 个")

    # ---------- 评价 ----------
    for doc_id, head, indent, text, pt, rn in buckets["assessment"]:
        if indent > 0:
            continue
        spec.assessments.append(Assessment(
            id=f"E{len(spec.assessments) + 1}", method=_name_of(text),
            module=head or doc_id,
            goal_ids=_goal_ids_in(text, goal_alias),
            evidence="", subject="", tool_ids=[],
            src_table=pt, src_row=rn,
        ))
    # 评价的子项：证据、主体、目标覆盖
    idx = 0
    for doc_id, head, indent, text, pt, rn in buckets["assessment"]:
        if indent == 0:
            idx += 1
            continue
        if idx == 0 or idx > len(spec.assessments):
            continue
        a = spec.assessments[idx - 1]
        low = text.lower()
        if re.search(r"subject|marked|assessed by|graded by|teacher|staff|主体|评分人", low):
            a.subject = (a.subject + " " + text).strip()
        elif re.search(r"submit|提交|deliver|产出|evidence|证据|appendix", low):
            a.evidence = (a.evidence + " " + text).strip()
        else:
            for gid in _goal_ids_in(text, goal_alias):
                if gid not in a.goal_ids:
                    a.goal_ids.append(gid)
    notes.append(f"评价 {len(spec.assessments)} 条")

    # ---------- 工具 ----------
    for doc_id, head, indent, text, pt, rn in buckets["tool"]:
        if indent > 0:
            continue
        spec.tools.append(Tool(
            id=f"T{len(spec.tools) + 1}", name=_name_of(text), module=head or doc_id,
            in_resource_list=True,
            used_in_content=False, used_in_assessment=False,
            role_note="",
            src_table=pt, src_row=rn,
        ))
    notes.append(f"工具 {len(spec.tools)} 项")

    # ---------- 回灌：工具是否真的用在内容与评价里 ----------
    all_text = "\n".join(docs.values())
    eval_zone = "\n".join(f"{a.method} {a.evidence} {a.subject}" for a in spec.assessments)
    content_zone = "\n".join(f"{a.name} {a.feedback} {a.scaffold}" for a in spec.activities)
    for t in spec.tools:
        core = t.name.strip()
        if len(core) < 2:
            core = t.name
        t.used_in_content = bool(core and (core in all_text or core in content_zone))
        t.used_in_assessment = bool(core and core in eval_zone)

    return spec, notes, pseudo


def split_addie_markdown(blocks: list[tuple[str, str]]) -> dict[str, str]:
    """把 (deliberation_id, markdown) 列表整理成 {id: md}。"""
    return {k: v for k, v in blocks if v}
