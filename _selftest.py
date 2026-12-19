"""端到端自测：docx → 规则化抽取 → 确定性审计 → 报告
不依赖 API Key。输出写到文件，避免 PowerShell 中文乱码。
"""
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from teachlint.docx_reader import read_docx
from teachlint.heuristic import extract_heuristic, classify
from teachlint.rules import audit
from teachlint.report import to_markdown, to_text

DOC = r"C:\Users\13204\Desktop\张文梅\慕课教学设计能力培训课程设计方案（优化版·学习评价设计修订）.docx"
OUT = Path(__file__).parent / "out"
OUT.mkdir(exist_ok=True)

doc = read_docx(DOC)
print(f"文档：{len(doc.paragraphs)} 段 / {len(doc.tables)} 表")

print("\n--- 表格分类 ---")
for t in doc.tables:
    print(f"  T{t.index:>2} {str(classify(t)):<12} | {t.caption[:34]}")

spec = extract_heuristic(doc)
print(f"\n抽取：目标 {len(spec.goals)} / 活动 {len(spec.activities)} / "
      f"评价 {len(spec.assessments)} / 工具 {len(spec.tools)}")

for g in spec.goals:
    print(f"  {g.id} [{g.category or '未分类'}] {g.module:<6} {g.text[:40]}")
print("  --- 评价 ---")
for a in spec.assessments:
    print(f"  {a.id} {a.module:<6} goals={a.goal_ids} | {a.method[:34]}")
print("  --- 工具 ---")
for t in spec.tools:
    print(f"  {t.id} content={t.used_in_content} assess={t.used_in_assessment} | {t.name[:36]}")
print("  --- 活动 ---")
for a in spec.activities:
    print(f"  {a.id} {a.module:<6} goals={a.goal_ids} fb={bool(a.feedback)} | {a.name[:26]}")

rep = audit(spec)
print("\n" + to_text(rep))

(OUT / "spec_heuristic.json").write_text(spec.to_json(), encoding="utf-8")
(OUT / "report_heuristic.md").write_text(to_markdown(rep), encoding="utf-8")
print(f"\n已写出：{OUT/'spec_heuristic.json'}")
print(f"已写出：{OUT/'report_heuristic.md'}")
