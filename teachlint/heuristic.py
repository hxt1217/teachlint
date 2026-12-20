"""teachlint.heuristic — 规则化抽取器（不调用 LLM）

用途：
  1. 无 API Key 时的降级路径，保证「抽取→审计→报告」全流程可跑通；
  2. 演示审计器的判定是确定性的 —— 抽取不依赖模型，报告因此可复现。

识别原理：中文教学设计文档的表格范式高度稳定（表头关键词），
按表头关键词把表格映射为 目标 / 目标—评价映射 / 活动 / 评价 / 评价主体 / 工具 六类。
关键词表在 TABLE_SIGNATURES 里，可配置、可扩展。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .docx_reader import Doc, Table
from .model import (Activity, Assessment, DesignSpec, Goal, Tool,
                     normalize_category)


@dataclass
class Signature:
    kind: str
    required: list[str]        # 表头必须全部命中
    any_of: list[str] = None   # 或命中其一
    weight: float = 1.0


TABLE_SIGNATURES: list[Signature] = [
    Signature("goals", ["目标类型", "具体目标"], ["目标类型", "具体目标"], 3.0),
    Signature("goal_map", ["学习结果", "对应评价维度"], ["对应评价维度"], 3.0),
    Signature("activities", ["教学环节", "具体做法"], ["教学环节", "具体做法"], 3.0),
    Signature("activities", ["教学环节", "学员在做什么"], None, 2.0),
    Signature("assessments", ["模块", "评什么"], ["评什么", "不放行门槛"], 3.0),
    Signature("assessments", ["维度", "优秀", "合格"], None, 2.5),
    Signature("assessments", ["测量视角", "判定标准"], None, 2.0),
    Signature("assessor", ["主体", "关卡环节"], ["主体"], 3.0),
    Signature("tools", ["学习内容与资源名称", "资源列表"], ["学习内容与资源名称"], 3.0),
]

_CN_NUM = {"一": "一", "二": "二", "三": "三"}
# 过于泛化的词，不能单独作为工具匹配的核心词
_GENERIC = {"AI", "PPT", "软件", "平台", "系统", "工具", "课件", "助手", "视频", "网页"}
# 出现这些词，说明这段文字在谈"怎么评"，而不只是"有什么资源"
_ASSESS_WORDS = ("评价", "量规", "评分", "打分", "关卡", "反馈", "取证", "核验",
                 "互评", "师评", "终评", "证据", "达标", "不放行")


def _mentions_assessment(text: str) -> bool:
    """这段文字是不是在谈评价。"""
    return any(w in (text or "") for w in _ASSESS_WORDS)


def _module_set(text: str) -> set[str]:
    """取文本里出现的全部模块序号。

    「模块二、三及训后」→ {二, 三}   （顿号并列也算）
    「模块三迭代反馈40 min」→ {三}
    """
    out: set[str] = set()
    for m in re.finditer(r"模块\s*[一二三1-3][、,，和及]*[一二三1-3]*", text or ""):
        for n in re.findall(r"[一二三1-3]", m.group(0).replace("模块", "")):
            out.add(n)
    return out


def _core_token(name: str) -> str:
    """取工具名里最有辨识度的核心词，用于跨表述匹配。

    「openMAIC 平台」→ openMAIC
    「飞象老师 AI 助手」→ 飞象老师
    「AI 生成助手」→ 生成助手
    """
    parts = [p for p in re.split(r"[\s、,，/（）()]+", (name or "").strip()) if p]
    for p in parts:
        if len(p) >= 2 and p.upper() not in _GENERIC:
            return p
    return parts[0] if parts else (name or "").strip()


def _hdr(t: Table) -> str:
    return " ".join(t.header)


def _cell(t: Table, row: list[str], idx: int) -> str:
    return row[idx].strip() if 0 <= idx < len(row) else ""


def _find_col(header: list[str], *keys: str) -> int:
    for i, h in enumerate(header):
        for k in keys:
            if k in h:
                return i
    return -1


def classify(t: Table) -> str | None:
    h = _hdr(t)
    best, best_w = None, 0.0
    for sig in TABLE_SIGNATURES:
        if all(k in h for k in sig.required):
            w = sig.weight
        elif sig.any_of and any(k in h for k in sig.any_of):
            w = sig.weight - 0.5
        else:
            continue
        if w > best_w:
            best, best_w = sig.kind, w
    return best


def _module_of(text: str) -> str:
    """从文本里取模块名，如「模块一」。取第一个匹配。"""
    m = re.search(r"模块\s*([一二三1-3])", text or "")
    if not m:
        return ""
    ch = m.group(1)
    return "模块" + (_CN_NUM.get(ch, ch))


def _tool_names_from_row(row: list[str], hdr: list[str]) -> list[str]:
    """从资源规划表的一行里抽出工具名。

    优先看「学习指导设计」列里的「工具：xxx」声明；
    其次从「资源列表」列里切出可能的工具名。
    """
    names: list[str] = []
    gi = _find_col(hdr, "学习指导设计")
    if gi >= 0:
        cell = _cell(None, row, gi) if False else (row[gi].strip() if gi < len(row) else "")
        for m in re.finditer(r"工具[：:]\s*([^；;。\n]+)", cell):
            for part in re.split(r"[、,，]", m.group(1)):
                p = part.strip()
                if p and p not in names:
                    names.append(p)
    ri = _find_col(hdr, "资源列表")
    if ri >= 0 and not names:
        cell = row[ri].strip() if ri < len(row) else ""
        for part in re.split(r"[；;。\n]", cell):
            p = part.strip()
            if p and len(p) <= 40:
                names.append(p)
    return names


def extract_heuristic(doc: Doc) -> DesignSpec:
    spec = DesignSpec(title=doc.paragraphs[0] if doc.paragraphs else "")
    gi = ai = ei = ti = 0
    assessor_rows: list[tuple[str, str]] = []
    cat_dims: dict[str, list[str]] = {}      # 加涅分类 -> 评价维度名列表
    cat_evidence: dict[str, str] = {}       # 加涅分类 -> 主要证据
    module_of_cat: dict[str, str] = {}      # 加涅分类 -> 所属模块
    # 全文 = 段落 + 所有表格单元格（工具名常出现在表12的资源规划表里，只扫段落会漏）
    full_text = "\n".join(
        list(doc.paragraphs)
        + [c for t in doc.tables for r in t.rows for c in r]
    )
    tool_rows: list[tuple[str, str, str, int, int, int]] = []   # (模块, 工具名, 指导设计原文, 表序, 行号, 列号)

    for t in doc.tables:
        kind = classify(t)
        if kind is None:
            continue

        # ------------------------------------------------ 目标定义
        if kind == "goals":
            cat_col = _find_col(t.header, "目标类型", "类型")
            txt_col = _find_col(t.header, "具体目标")
            ev_col = _find_col(t.header, "证据")
            for ri, r in enumerate(t.rows, 1):
                cat_raw = _cell(t, r, cat_col)
                txt = _cell(t, r, txt_col)
                if not txt:
                    continue
                gi += 1
                spec.goals.append(Goal(
                    id=f"G{gi}", text=txt,
                    category=normalize_category(cat_raw) or "",
                    module=_module_of(cat_raw or txt),
                    evidence=_cell(t, r, ev_col),
                    src_table=t.index, src_row=ri,
                    src_col=(txt_col + 1) if txt_col >= 0 else 0,
                    src_kind="table",
                ))

        # ------------------------------------------------ 目标—评价映射表
        elif kind == "goal_map":
            cat_col = _find_col(t.header, "学习结果")
            dim_col = _find_col(t.header, "对应评价维度")
            ev_col = _find_col(t.header, "主要证据")
            mod_col = _find_col(t.header, "模块")
            for r in t.rows:
                cat = normalize_category(_cell(t, r, cat_col))
                dims = _cell(t, r, dim_col)
                if not cat or not dims:
                    continue
                cat_dims.setdefault(cat, []).extend(
                    [d.strip() for d in re.split(r"[；;、]", dims) if d.strip()])
                if ev_col >= 0:
                    cat_evidence[cat] = _cell(t, r, ev_col)
                if mod_col >= 0:
                    module_of_cat[cat] = _cell(t, r, mod_col)

        # ------------------------------------------------ 教学活动
        elif kind == "activities":
            name_col = _find_col(t.header, "教学环节")
            act_col = _find_col(t.header, "学员在做什么")
            prod_col = _find_col(t.header, "产出物")
            how_col = _find_col(t.header, "具体做法")
            for ri, r in enumerate(t.rows, 1):
                name = _cell(t, r, name_col)
                if not name:
                    continue
                ai += 1
                fb = _cell(t, r, prod_col) or _cell(t, r, act_col)
                spec.activities.append(Activity(
                    id=f"A{ai}", name=name,
                    module=_module_of(t.caption) or _module_of(name),
                    goal_ids=[], feedback=fb,
                    tool_ids=[], scaffold=_cell(t, r, how_col)[:120],
                    src_table=t.index, src_row=ri,
                    src_col=(name_col + 1) if name_col >= 0 else 0,
                    src_kind="table",
                ))

        # ------------------------------------------------ 评价设计
        elif kind == "assessments":
            dim_col = _find_col(t.header, "维度", "评价维度", "模块", "测量视角")
            for ri, r in enumerate(t.rows, 1):
                dim = _cell(t, r, dim_col)
                if not dim:
                    continue
                ei += 1
                evid = ""
                for i, h in enumerate(t.header):
                    if any(k in h for k in ("证据", "产出物", "评什么", "优秀", "测量工具", "判定标准")):
                        evid = _cell(t, r, i)
                        break
                spec.assessments.append(Assessment(
                    id=f"E{ei}", method=dim,
                    module=_module_of(t.caption) or _module_of(dim),
                    goal_ids=[], evidence=evid,
                    subject="", tool_ids=[],
                    src_table=t.index, src_row=ri,
                    src_col=(dim_col + 1) if dim_col >= 0 else 0,
                    src_kind="table",
                ))

        # ------------------------------------------------ 评价主体分工
        elif kind == "assessor":
            who_col = _find_col(t.header, "主体")
            for r in t.rows:
                who = _cell(t, r, who_col)
                if who:
                    assessor_rows.append((who, " ".join(x for x in r if x)))

        # ------------------------------------------------ 学习资源与工具
        elif kind == "tools":
            mod = _module_of(t.caption)
            guide_col = _find_col(t.header, "学习指导设计")
            list_col = _find_col(t.header, "资源列表")
            for ri, r in enumerate(t.rows, 1):
                guide = _cell(t, r, guide_col)
                for nm in _tool_names_from_row(r, t.header):
                    col = (guide_col if guide_col >= 0 else list_col)
                    tool_rows.append((mod, nm, guide, t.index, ri, col + 1 if col >= 0 else 0))

    # ================= 工具落地 =================
    # 工具所在行「学习指导设计」列的原文要单独记下来：
    # 人在工作台里亲手改的就是这一格，改完能不能过审，规则得认。
    tool_guide: dict[str, str] = {}
    for mod, nm, guide, src_t, src_r, src_c in tool_rows:
        ti += 1
        tid = f"T{ti}"
        core = _core_token(nm)
        # 工具名（或其核心词）在正文出现 = 进入了具体内容
        used_content = bool(core and (core in full_text or nm in full_text))
        # 核心词出现在评价相关文字里 = 进入了评价设计
        eval_zone = "\n".join(
            [a.method + a.evidence for a in spec.assessments]
            + [p for p in doc.paragraphs if any(k in p for k in ("评价", "量规", "关卡", "反馈", "追踪"))]
        )
        # 用户在「学习指导设计」列里写明这个工具服务于哪条评价，
        # 同样算回灌到评价设计 —— 否则工作台里改了字，规则却不认。
        own_zone = guide or ""
        used_assess = bool(core and (
            core in eval_zone or nm in eval_zone
            or (own_zone and core in own_zone and _mentions_assessment(own_zone))
        ))
        tool_guide[tid] = own_zone
        spec.tools.append(Tool(
            id=tid, name=nm, module=mod,
            in_resource_list=True,
            used_in_content=used_content,
            used_in_assessment=used_assess,
            role_note="",
            src_table=src_t, src_row=src_r,
            src_col=src_c,
            src_kind="table",
        ))

    # ================= 评价主体回填 =================
    ai_note = ""
    human_note = ""
    for who, row in assessor_rows:
        if any(k in who for k in ("AI", "工具", "智能")):
            if any(k in row for k in ("佐证", "不参与", "不替代", "辅助")):
                ai_note = row
        if any(k in who for k in ("师评", "教师", "互评", "自评")):
            human_note = row
    subject_note = (human_note + " " + ai_note).strip()
    for a in spec.assessments:
        a.subject = subject_note
    for t in spec.tools:
        # 工具角色说明 = 它自己那行的「学习指导设计」原文 + 人工评价分工。
        # 前者正是人在工作台里亲手改的那一格，改完必须留住；
        # 后者用来判定「工具只作辅助证据、不替代师评」的边界是否写明。
        own = tool_guide.get(t.id, "")
        t.role_note = " ｜ ".join(x for x in (own, human_note, ai_note) if x)

    # ================= 目标—评价映射 =================
    for g in spec.goals:
        cat = g.category
        if not cat or cat not in cat_dims:
            continue
        if module_of_cat.get(cat):
            g.module = module_of_cat[cat]
        if not g.evidence:
            g.evidence = cat_evidence.get(cat, "")
        for dim in cat_dims[cat]:
            for a in spec.assessments:
                if dim and dim in a.method and g.id not in a.goal_ids:
                    a.goal_ids.append(g.id)

    # ================= 活动—目标映射（按模块归属，含并列模块）=================
    for act in spec.activities:
        anums = _module_set(act.module or act.name)
        for g in spec.goals:
            gnums = _module_set(g.module or "")
            if anums and gnums and (anums & gnums):
                act.goal_ids.append(g.id)

    # ================= 工具—评价挂接 =================
    for t in spec.tools:
        for a in spec.assessments:
            if t.name and t.name in (a.method + a.evidence + a.subject) and t.id not in a.tool_ids:
                a.tool_ids.append(t.id)

    return spec
