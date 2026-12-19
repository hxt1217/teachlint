"""demo_experiment.py — before / after 对照实验

演示 teachlint 的完整闭环：
  原始精修文档（已审计）  →  程序化降级，模拟「AI 裸生成的教学设计」  →  审计发现问题
                          →  按修复建议回填  →  复审  →  得分对比

降级是程序化、可复现的，不依赖 LLM 随机性，保证每次演示数据一致。
"""
import argparse
import io
import os
import sys
from copy import deepcopy
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from teachlint.docx_reader import read_docx
from teachlint.heuristic import extract_heuristic
from teachlint.model import DesignSpec
from teachlint.report import to_markdown, to_text
from teachlint.rules import audit

# 样本文档路径：命令行 --doc > 环境变量 TEACHLINT_SAMPLE_DOC > 下面的默认值
DEFAULT_DOC = (r"C:\Users\13204\Desktop\张文梅"
               r"\慕课教学设计能力培训课程设计方案（优化版·学习评价设计修订）.docx")
OUT = Path(__file__).parent / "out"
OUT.mkdir(exist_ok=True)


# ------------------------------------------------------------------ 降级
def degrade(spec: DesignSpec) -> tuple[DesignSpec, list[str]]:
    """把精修过的设计降级成「AI 裸生成」的典型形态。返回 (降级spec, 降级动作清单)"""
    s = deepcopy(spec)
    acts: list[str] = []

    # 1) 评价主体分工整体丢失 —— AI 裸生成很少写清工具与师评互评的边界
    for a in s.assessments:
        a.subject = ""
    for t in s.tools:
        t.role_note = ""
    acts.append("抹去全部评价主体声明（AI 裸生成最常见的省略）")

    # 2) 三个活动的反馈环节缺失
    for a in s.activities[:3]:
        a.feedback = ""
    acts.append("抽掉 3 个教学活动的反馈环节")

    # 3) 两个活动与目标断链
    for a in s.activities[4:6]:
        a.goal_ids = []
    acts.append("断开 2 个活动与学习目标的关联")

    # 4) 两条评价指向了不存在的目标编号（典型的编号漂移）
    for a in s.assessments[:2]:
        a.goal_ids = ["G97"]
    acts.append("让 2 条评价指向不存在的目标编号 G97")

    # 5) 态度类目标失去全部评价覆盖
    att = [g for g in s.goals if g.category == "态度"]
    for g in att:
        for a in s.assessments:
            if g.id in a.goal_ids:
                a.goal_ids.remove(g.id)
    acts.append("使「态度」类目标失去全部评价覆盖")

    # 6) 所有工具退回「只挂资源清单」状态
    for t in s.tools:
        t.used_in_assessment = False
        t.role_note = ""
    acts.append("让全部工具退回「只登记在资源清单」的状态")

    return s, acts


# ------------------------------------------------------------------ 修复
def repair(spec: DesignSpec, before) -> DesignSpec:
    """按审计发现逐条回填，模拟「按修复建议改稿」后的状态。"""
    s = deepcopy(spec)

    # R6：补回评价主体分工
    subject_note = ("自评：提交五维度打分表与反思日志；互评：模块三交叉互评，反馈须定位时间点；"
                    "师评：三个关卡巡场抽样复核与终稿综合评定；"
                    "AI 工具：飞象老师、openMAIC 留痕仅作佐证，不参与等级判定")
    for a in s.assessments:
        a.subject = subject_note
    for t in s.tools:
        t.role_note = subject_note

    # R4：补回活动的反馈环节
    for i, a in enumerate(s.activities):
        if not a.feedback:
            a.feedback = (f"学员提交「{a.name}」产出物，"
                          f"由同伴按核对单逐条核对并给出结论，培训师抽样复核后即时反馈。")

    # R3：补回活动与目标的关联（按模块归属）
    for a in s.activities:
        if not a.goal_ids:
            for g in s.goals:
                if g.module and a.module and g.module[:3] in a.module:
                    a.goal_ids.append(g.id)
                    break

    # R1：修正指向不存在目标的编号
    known = {g.id for g in s.goals}
    for a in s.assessments:
        bad = [gid for gid in a.goal_ids if gid not in known]
        if bad:
            a.goal_ids = [gid for gid in a.goal_ids if gid in known]
            if not a.goal_ids:
                a.goal_ids = [s.goals[0].id]

    # R2：补回态度类目标的评价覆盖
    att = [g for g in s.goals if g.category == "态度"]
    if att:
        for a in s.assessments:
            if "依据" in a.method or "修改" in a.method:
                for g in att:
                    if g.id not in a.goal_ids:
                        a.goal_ids.append(g.id)

    # R5：让工具进入评价设计
    for t in s.tools:
        t.used_in_assessment = True
        for a in s.assessments:
            if t.id not in a.tool_ids:
                a.tool_ids.append(t.id)

    return s


# ------------------------------------------------------------------ 主流程
def main() -> None:
    ap = argparse.ArgumentParser(description="teachlint before/after 对照实验")
    ap.add_argument("--doc", default=None,
                    help="样本文档 .docx 路径（默认取环境变量 TEACHLINT_SAMPLE_DOC）")
    args = ap.parse_args()
    doc_path = Path(args.doc or os.environ.get("TEACHLINT_SAMPLE_DOC") or DEFAULT_DOC)
    if not doc_path.exists():
        print(f"找不到样本文档：{doc_path}")
        print("请用 --doc <路径> 或环境变量 TEACHLINT_SAMPLE_DOC 指定一份 .docx 教学设计文档。")
        sys.exit(1)

    doc = read_docx(str(doc_path))
    base = extract_heuristic(doc)

    rep_base = audit(base)
    deg, acts = degrade(base)
    rep_deg = audit(deg)
    fixed = repair(deg, rep_deg)
    rep_fix = audit(fixed)

    print("=" * 74)
    print("teachlint 一致性审计 before / after 对照")
    print("=" * 74)
    print(f"\n样本：{base.title}")
    print(f"规模：目标 {len(base.goals)} / 活动 {len(base.activities)} / "
          f"评价 {len(base.assessments)} / 工具 {len(base.tools)}\n")

    print("── 降级动作（模拟 AI 裸生成方案的典型形态）──")
    for i, a in enumerate(acts, 1):
        print(f"  {i}. {a}")

    print("\n" + "=" * 74)
    print("状态 A：AI 裸生成（降级后）")
    print("=" * 74)
    print(to_text(rep_deg))

    print("\n" + "=" * 74)
    print("状态 B：按审计建议修复后")
    print("=" * 74)
    print(to_text(rep_fix))

    print("\n" + "=" * 74)
    print("对照：原始精修稿 / 降级版 / 修复版")
    print("=" * 74)
    print(f"{'状态':<22}{'得分':>8}{'严重':>7}{'中等':>7}{'提示':>7}")
    for label, rep in (("原始精修稿", rep_base), ("AI 裸生成（降级）", rep_deg),
                       ("按建议修复后", rep_fix)):
        print(f"{label:<22}{rep.score:>8.1f}"
              f"{len(rep.by_severity('high')):>7}"
              f"{len(rep.by_severity('medium')):>7}"
              f"{len(rep.by_severity('low')):>7}")

    print("\n规则级覆盖率对照：")
    print(f"  {'规则':<6}{'降级版':>10}{'修复后':>10}   名称")
    for rb, rf in zip(rep_deg.results, rep_fix.results):
        print(f"  {rb.rule_id:<6}{rb.coverage*100:>9.0f}%{rf.coverage*100:>9.0f}%   {rb.name}")

    # 写文件
    (OUT / "demo_degraded_spec.json").write_text(deg.to_json(), encoding="utf-8")
    (OUT / "demo_fixed_spec.json").write_text(fixed.to_json(), encoding="utf-8")
    (OUT / "demo_report_degraded.md").write_text(to_markdown(rep_deg), encoding="utf-8")
    (OUT / "demo_report_fixed.md").write_text(to_markdown(rep_fix), encoding="utf-8")
    (OUT / "demo_report_original.md").write_text(to_markdown(rep_base), encoding="utf-8")

    # 汇总成一份对照结论，供 Pre 直接引用
    lines = [
        "# teachlint 一致性审计 before / after 对照实验",
        "",
        f"**样本**：{base.title}",
        f"**规模**：目标 {len(base.goals)} 条 / 活动 {len(base.activities)} 个 / "
        f"评价 {len(base.assessments)} 条 / 工具 {len(base.tools)} 项",
        "",
        "## 一、三状态总览",
        "",
        "| 状态 | 一致性得分 | 严重 | 中等 | 提示 |",
        "|---|---|---|---|---|",
    ]
    for label, rep in (("原始精修稿", rep_base), ("AI 裸生成（降级）", rep_deg),
                       ("按审计建议修复后", rep_fix)):
        lines.append(f"| {label} | {rep.score} | {len(rep.by_severity('high'))} | "
                     f"{len(rep.by_severity('medium'))} | {len(rep.by_severity('low'))} |")
    lines += ["", "## 二、规则级覆盖率对照", "",
              "| 规则 | 名称 | 降级版 | 修复后 |", "|---|---|---|---|"]
    for rb, rf in zip(rep_deg.results, rep_fix.results):
        lines.append(f"| {rb.rule_id} | {rb.name} | {rb.coverage*100:.0f}% | {rf.coverage*100:.0f}% |")
    lines += ["", "## 三、降级动作清单", ""]
    for i, a in enumerate(acts, 1):
        lines.append(f"{i}. {a}")
    lines += ["", "## 四、审计器在「原始精修稿」上仍查出的问题", ""]
    fs = rep_base.findings
    if not fs:
        lines.append("无。")
    else:
        for f in fs:
            lines.append(f"- [{f.rule_id}·{'严重' if f.severity=='high' else ('中等' if f.severity=='medium' else '提示')}] "
                         f"{f.title} —— {f.detail}")
    lines += ["", "> 说明：降级为程序化操作，每次运行结果一致，可复现。", ""]
    (OUT / "demo_comparison.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"\n已写出：{OUT/'demo_comparison.md'}")
    print(f"已写出：{OUT/'demo_report_degraded.md'}")
    print(f"已写出：{OUT/'demo_report_fixed.md'}")


if __name__ == "__main__":
    main()
