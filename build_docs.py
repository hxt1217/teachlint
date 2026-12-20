"""把项目里的 Markdown 交付稿转成 docx（零依赖）。

用法：
    python build_docs.py
生成：
    out/01_teachlint_8分钟Pre汇报稿.docx
    out/02_教学设计一致性审计报告_原始精修稿.docx
    out/03_教学设计一致性审计报告_AI裸生成版.docx
    out/04_教学设计一致性审计报告_修复后.docx
"""
import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from teachlint.docx_reader import read_docx
from teachlint.docx_writer import Doc, md_to_doc

ROOT = Path(__file__).parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)
AUTHOR = "何昔彤"


def build(md_path: Path, docx_path: Path, title: str) -> None:
    md = md_path.read_text(encoding="utf-8")
    d = md_to_doc(md)
    d.save(str(docx_path), title=title, author=AUTHOR)
    print(f"  {docx_path.name}")


def main() -> None:
    print("生成 docx：")

    pre = OUT / "01_teachlint_8分钟Pre汇报稿.md"
    if pre.exists():
        build(pre, OUT / "01_teachlint_8分钟Pre汇报稿.docx", "teachlint 8分钟Pre汇报稿")

    for md_name, docx_name, title in [
        ("demo_report_original.md", "02_教学设计一致性审计报告_原始精修稿.docx", "教学设计一致性审计报告·原始精修稿"),
        ("demo_report_degraded.md", "03_教学设计一致性审计报告_AI裸生成版.docx", "教学设计一致性审计报告·AI裸生成版"),
        ("demo_report_fixed.md", "04_教学设计一致性审计报告_修复后.docx", "教学设计一致性审计报告·修复后"),
        ("demo_comparison.md", "05_before_after对照实验.docx", "教学设计一致性审计 before/after 对照实验"),
        ("DESIGN.md", "06_teachlint系统设计文档.docx", "teachlint 教学设计质量工作台 · 系统设计文档"),
    ]:
        p = OUT / md_name
        if not p.exists():
            p = ROOT / md_name          # 设计文档的正本是仓库根目录的 DESIGN.md
        if p.exists():
            build(p, OUT / docx_name, title)

    print("\n完成。")


if __name__ == "__main__":
    main()
