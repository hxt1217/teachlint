"""teachlint.docx_reader — 零依赖 docx 读取（仅用标准库 zipfile + xml）

只做三件事：按文档顺序输出段落、输出表格单元格、保留标题层级。
不处理图片、批注、修订标记 —— 教学设计审计用不到。
"""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@dataclass
class Table:
    index: int
    caption: str          # 表格前最近的非空段落，通常是表题
    header: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)

    @property
    def n_cols(self) -> int:
        n = len(self.header)
        for r in self.rows:
            n = max(n, len(r))
        return n


@dataclass
class Doc:
    blocks: list[tuple[str, object]] = field(default_factory=list)  # ('p', str) | ('tbl', Table)

    @property
    def paragraphs(self) -> list[str]:
        return [b for k, b in self.blocks if k == "p"]

    @property
    def tables(self) -> list[Table]:
        return [b for k, b in self.blocks if k == "tbl"]

    def to_markdown(self) -> str:
        """转成保留表题与表格结构的 markdown，作为 LLM 抽取的输入。"""
        out: list[str] = []
        for kind, blk in self.blocks:
            if kind == "p":
                out.append(blk if isinstance(blk, str) else "")
            else:
                t: Table = blk
                if t.caption:
                    out.append(f"\n### {t.caption}\n")
                out.append(_table_to_md(t))
        return "\n".join(out)


def _cell_text(tc: ET.Element) -> str:
    parts = []
    for p in tc.findall(f".//{W}p"):
        txt = "".join(n.text or "" for n in p.iter(f"{W}t"))
        if txt.strip():
            parts.append(txt.strip())
    return "\n".join(parts)


def _table_to_md(t: Table) -> str:
    lines = ["| " + " | ".join(t.header) + " |",
             "| " + " | ".join("---" for _ in t.header) + " |"]
    for r in t.rows:
        cells = list(r) + [""] * (len(t.header) - len(r))
        lines.append("| " + " | ".join(c.replace("\n", "<br>") for c in cells[:len(t.header)]) + " |")
    return "\n".join(lines)


def _heading_level(p: ET.Element, text: str) -> str:
    """根据 pStyle 判定标题级别，非标题返回 ''。"""
    style = p.find(f"{W}pPr/{W}pStyle")
    val = style.get(f"{W}val") if style is not None else ""
    if val and re.match(r"(?i)^heading\s*([1-9])$", val.strip()):
        return "#" * int(re.match(r"^(?i)heading\s*([1-9])$", val.strip()).group(1))
    if val and re.match(r"(?i)^[1-9]$", val.strip()):   # 少数模板用 "1".. "9"
        return "#" * int(val)
    if text.strip() and text.strip().startswith(("一、", "二、", "三、", "四、", "五、", "六、",
                                                  "七、", "八、", "九、", "十、")):
        return "## "
    return ""


def read_docx(path: str) -> Doc:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml")
    root = ET.fromstring(xml)
    body = root.find(f"{W}body")
    if body is None:
        return Doc()

    doc = Doc()
    tbl_i = 0
    last_para = ""

    # 先扫出所有块，再回填表题：中文报告里表题常排在表格「之后」（表5 xxx 紧跟表5）
    # 因此 caption 优先取表格后面第一个以「表N」开头的段落，取不到再退回前面那段。
    blocks: list[tuple[str, object]] = []
    for el in body:
        tag = el.tag.replace(W, "")
        if tag == "p":
            txt = "".join(n.text or "" for n in el.iter(f"{W}t")).strip()
            if not txt:
                continue
            lvl = _heading_level(el, txt)
            blocks.append(("p", f"{lvl} {txt}".strip() if lvl else txt))
            last_para = txt
        elif tag == "tbl":
            tbl_i += 1
            trs = el.findall(f"{W}tr")
            rows: list[list[str]] = []
            for tr in trs:
                rows.append([_cell_text(tc) for tc in tr.findall(f"{W}tc")])
            header = rows[0] if rows else []
            body_rows = rows[1:]
            if header and body_rows and body_rows[0] == header:
                body_rows = body_rows[1:]
            blocks.append(("tbl", Table(index=tbl_i, caption="",
                                        header=header, rows=body_rows)))

    # 回填 caption
    for i, (kind, blk) in enumerate(blocks):
        if kind != "tbl":
            continue
        caption = ""
        for j in range(i + 1, len(blocks)):
            if blocks[j][0] != "p":
                break
            nxt = blocks[j][1]
            if re.match(r"^表\s*\d+", nxt):
                caption = nxt
                break
        if not caption:
            for j in range(i - 1, -1, -1):
                if blocks[j][0] == "p":
                    caption = blocks[j][1]
                    break
        blk.caption = caption

    doc.blocks = blocks
    return doc


def read_text(path: str) -> str:
    if path.lower().endswith(".docx"):
        return read_docx(path).to_markdown()
    for enc in ("utf-8", "utf-8-sig", "gbk"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
    raise ValueError(f"无法识别文件编码: {path}")


if __name__ == "__main__":
    import sys
    d = read_docx(sys.argv[1])
    print(f"段落 {len(d.paragraphs)} 段 / 表格 {len(d.tables)} 个")
    for t in d.tables:
        print(f"  表{t.index}: {t.caption[:40]} | {t.n_cols}列 x {len(t.rows)}行")
