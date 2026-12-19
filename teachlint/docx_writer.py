"""teachlint.docx_writer — 零依赖 docx 生成（标准库 zipfile + XML）

只支持汇报稿真正用到的排版能力：
  标题（Heading1/2/3）、正文段落、无序/有序列表、表格（表头加粗、底纹）、代码块、
  段落内加粗与行内代码。

不追求 Word 全功能，目标是「零依赖可运行」与「打印出来能看」。
"""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field

CT = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""

RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>"""

DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""


def _styles_xml() -> str:
    def st(sid, name, sz, bold, outline, color="000000", before=240, after=120,
           line=360, indent=0):
        return f"""<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{name}"/>
<w:basedOn w:val="Normal"/><w:qFormat/>
<w:pPr><w:spacing w:before="{before}" w:after="{after}" w:line="{line}" w:lineRule="auto"/>
{'<w:ind w:firstLine="%d"/>' % indent if indent else ''}
{'<w:outlineLvl w:val="%d"/>' % outline if outline is not None else ''}</w:pPr>
<w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="宋体"/>
<w:sz w:val="{sz}"/>{'<w:b/>' if bold else ''}{'<w:color w:val="%s"/>' % color if color != "000000" else ''}</w:rPr></w:style>"""

    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="宋体"/>
<w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="360" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/>
<w:pPr><w:spacing w:after="120" w:line="360" w:lineRule="auto"/></w:pPr>
<w:rPr><w:rFonts w:ascii="Times Begin Roman" w:hAnsi="Times New Roman" w:eastAsia="宋体"/><w:sz w:val="24"/></w:rPr></w:style>
{st("Title", "Title", 36, True, None, "000000", 0, 240, 360)}
{st("Heading1", "heading 1", 32, True, 0, "000000", 360, 160, 360)}
{st("Heading2", "heading 2", 28, True, 1, "000000", 280, 140, 360)}
{st("Heading3", "heading 3", 24, True, 2, "000000", 220, 120, 360)}
{st("Code", "Code", 20, False, None, "333333", 60, 60, 240)}
{st("Quote", "Quote", 22, False, None, "444444", 120, 120, 320)}
</w:styles>"""


def _esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _runs(text: str, base_bold: bool = False, extra_rpr: str = "") -> str:
    """把 **加粗** 与 `行内代码` 拆成 run。extra_rpr 用于继承字号等属性。"""
    out = []
    token = re.compile(r"(\*\*.+?\*\*|`[^`]+`)", re.S)
    pos = 0
    for m in token.finditer(text):
        if m.start() > pos:
            out.append(_run(text[pos:m.start()], bold=base_bold, extra_rpr=extra_rpr))
        t = m.group(0)
        if t.startswith("**"):
            out.append(_run(t[2:-2], bold=True, extra_rpr=extra_rpr))
        else:
            out.append(f'<w:r><w:rPr>{extra_rpr}'
                       f'<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" '
                       f'w:eastAsia="宋体"/><w:sz w:val="20"/><w:color w:val="7A2E2E"/></w:rPr>'
                       f'<w:t xml:space="preserve">{_esc(t[1:-1])}</w:t></w:r>')
        pos = m.end()
    if pos < len(text):
        out.append(_run(text[pos:], bold=base_bold, extra_rpr=extra_rpr))
    return "".join(out) or '<w:r><w:t xml:space="preserve"></w:t></w:r>'


def _run(t: str, bold: bool = False, extra_rpr: str = "") -> str:
    if not t:
        return ""
    rpr = extra_rpr + ("<w:b/>" if bold else "")
    rpr = f"<w:rPr>{rpr}</w:rPr>" if rpr else ""
    return f'<w:r>{rpr}<w:t xml:space="preserve">{_esc(t)}</w:t></w:r>'


@dataclass
class Doc:
    body: list[str] = field(default_factory=list)

    # ---------- 段落 ----------
    def para(self, text: str, style: str = "Normal", align: str | None = None,
             indent: int = 0, spacing_before: int | None = None) -> "Doc":
        ppr = [f'<w:pStyle w:val="{style}"/>']
        if indent:
            ppr.append(f'<w:ind w:firstLine="{indent}"/>')
        if spacing_before is not None:
            ppr.append(f'<w:spacing w:before="{spacing_before}"/>')
        if align:
            ppr.append(f'<w:jc w:val="{align}"/>')
        self.body.append(f'<w:p><w:pPr>{"".join(ppr)}</w:pPr>{_runs(text)}</w:p>')
        return self

    def title(self, text: str) -> "Doc":
        return self.para(text, style="Title", align="center")

    def h1(self, text: str) -> "Doc":
        return self.para(text, style="Heading1")

    def h2(self, text: str) -> "Doc":
        return self.para(text, style="Heading2")

    def h3(self, text: str) -> "Doc":
        return self.para(text, style="Heading3")

    def body_p(self, text: str) -> "Doc":
        return self.para(text, indent=480)

    def quote(self, text: str) -> "Doc":
        return self.para(text, style="Quote")

    def code(self, text: str) -> "Doc":
        for line in text.split("\n"):
            self.body.append(
                '<w:p><w:pPr><w:pStyle w:val="Code"/><w:ind w:left="360"/></w:pPr>'
                f'<w:r><w:t xml:space="preserve">{_esc(line)}</w:t></w:r></w:p>')
        return self

    def bullet(self, text: str, level: int = 0) -> "Doc":
        self.body.append(
            f'<w:p><w:pPr><w:ind w:left="{360 + level*360}" w:hanging="360"/></w:pPr>'
            f'{_runs("• " + text)}</w:p>')
        return self

    def numbered(self, idx: int, text: str) -> "Doc":
        self.body.append(
            '<w:p><w:pPr><w:ind w:left="480" w:hanging="480"/></w:pPr>'
            f'{_runs(f"{idx}. " + text)}</w:p>')
        return self

    def hr(self) -> "Doc":
        self.body.append(
            '<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" '
            'w:color="BFBFBF"/></w:pBdr><w:spacing w:after="160"/></w:pPr></w:p>')
        return self

    # ---------- 表格 ----------
    def table(self, rows: list[list[str]], widths: list[int] | None = None,
              header_fill: str = "D5E8F0", font_sz: int = 21) -> "Doc":
        ncol = max(len(r) for r in rows) if rows else 1
        if not widths:
            widths = [int(9360 / ncol)] * ncol
        borders = ('<w:tblBorders>' + "".join(
            f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
            for s in ("top", "left", "bottom", "right", "insideH", "insideV")) +
            '</w:tblBorders>')
        xml = [f'<w:tbl><w:tblPr><w:tblW w:w="9360" w:type="dxa"/>'
               f'<w:tblLayout w:type="fixed"/>{borders}</w:tblPr><w:tblGrid>']
        xml += [f'<w:gridCol w:w="{w}"/>' for w in widths]
        xml.append('</w:tblGrid>')
        for ri, row in enumerate(rows):
            head = ri == 0
            trpr = '<w:trPr><w:tblHeader/></w:trPr>' if head else ""
            xml.append(f'<w:tr>{trpr}')
            for ci in range(ncol):
                cell = row[ci] if ci < len(row) else ""
                shd = (f'<w:shd w:val="clear" w:color="auto" w:fill="{header_fill}"/>'
                       if head else "")
                paras = []
                for line in str(cell).split("\n"):
                    paras.append(
                        '<w:p><w:pPr><w:spacing w:after="0" w:line="300" '
                        'w:lineRule="auto"/></w:pPr>'
                        f'{_runs(line, base_bold=head, extra_rpr=f"<w:sz w:val=\'{font_sz}\'/>")}'
                        '</w:p>')
                xml.append(
                    f'<w:tc><w:tcPr><w:tcW w:w="{widths[ci]}" w:type="dxa"/>{shd}'
                    f'<w:vAlign w:val="center"/></w:tcPr>{"".join(paras)}</w:tc>')
            xml.append('</w:tr>')
        xml.append('</w:tbl>')
        self.body.append("".join(xml))
        # 表后留一个空段，避免表格紧贴下一段
        self.body.append('<w:p><w:pPr><w:spacing w:after="60"/></w:pPr></w:p>')
        return self

    # ---------- 输出 ----------
    def save(self, path: str, title: str = "", author: str = "") -> None:
        sect = ('<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
                '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
                'w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>')
        doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
               f'<w:body>{"".join(self.body)}{sect}</w:body></w:document>')
        core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<cp:coreProperties '
                'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/">'
                f'<dc:title>{_esc(title)}</dc:title>'
                f'<dc:creator>{_esc(author)}</dc:creator>'
                '</cp:coreProperties>')
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", CT)
            z.writestr("_rels/.rels", RELS)
            z.writestr("docProps/core.xml", core)
            z.writestr("word/_rels/document.xml.rels", DOC_RELS)
            z.writestr("word/styles.xml", _styles_xml())
            z.writestr("word/document.xml", doc)


# ------------------------------------------------------------------ md 转换
def _split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def md_to_doc(md: str, doc: Doc | None = None) -> Doc:
    """把本项目约定的 Markdown 子集转成 Doc。"""
    d = doc or Doc()
    lines = md.split("\n")
    i = 0
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()

        if not s:
            i += 1
            continue

        # 代码块
        if s.startswith("```"):
            i += 1
            buf = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            d.code("\n".join(buf))
            continue

        # 表格
        if s.startswith("|") and i + 1 < len(lines) and re.match(
                r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            rows = [_split_row(lines[i])]
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_split_row(lines[i]))
                i += 1
            # 按内容估算列宽：中文按 2 个字符宽
            ncol = len(rows[0])
            widths = []
            for c in range(ncol):
                mx = 0
                for r in rows:
                    if c < len(r):
                        mx = max(mx, sum(2 if ord(ch) > 127 else 1 for ch in r[c]))
                widths.append(max(700, min(4600, mx * 190 + 216)))
            total = sum(widths)
            if total != 9360:
                widths = [int(w * 9360 / total) for w in widths]
            d.table(rows, widths)
            continue

        # 分隔线
        if re.match(r"^-{3,}$", s):
            d.hr()
            i += 1
            continue

        # 标题
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            lvl, txt = len(m.group(1)), m.group(2)
            if lvl == 1:
                d.title(txt)
            elif lvl == 2:
                d.h1(txt)
            elif lvl == 3:
                d.h2(txt)
            else:
                d.h3(txt)
            i += 1
            continue

        # 引用（连续的 > 行合成一块；单独的 > 是块内空行，不是字面 ">"）
        if s.startswith(">"):
            while i < len(lines) and lines[i].strip().startswith(">"):
                d.quote(lines[i].strip()[1:].strip())
                i += 1
            continue

        # 列表
        m = re.match(r"^[-*]\s+(.*)$", s)
        if m:
            d.bullet(m.group(1))
            i += 1
            continue
        m = re.match(r"^(\d+)\.\s+(.*)$", s)
        if m:
            d.numbered(int(m.group(1)), m.group(2))
            i += 1
            continue

        # 复选框
        m = re.match(r"^-\s+\[([ xX])\]\s+(.*)$", s)
        if m:
            d.bullet(("☑ " if m.group(1).lower() == "x" else "☐ ") + m.group(2))
            i += 1
            continue

        # 普通段落（合并续行）
        buf = [s]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(
                r"^\s*(#{1,6}\s|[-*]\s|\d+\.\s|>|\||```)", lines[i]):
            buf.append(lines[i].strip())
            i += 1
        d.body_p(" ".join(buf))
    return d
