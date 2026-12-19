"""Markdown → HTML（够用的子集），供无头浏览器打印 PDF 用。"""
from __future__ import annotations

import html
import re


def _inline(s: str) -> str:
    s = html.escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return s


def md_to_html(md: str, title: str = "") -> str:
    lines = md.split("\n")
    out: list[str] = []
    i = 0
    list_kind: str | None = None      # 'ul' | 'ol'
    list_buf: list[str] = []

    def flush_list() -> None:
        """把攒下的列表项包进 <ul>/<ol>，否则浏览器不给编号和项目符号。"""
        nonlocal list_kind, list_buf
        if list_buf:
            out.append(f"<{list_kind}>" + "".join(list_buf) + f"</{list_kind}>")
        list_buf = []
        list_kind = None

    while i < len(lines):
        s = lines[i].strip()
        if not s:
            i += 1
            continue
        # 不是列表项就先收尾上一个列表
        if not re.match(r"^([-*]|\d+\.)\s+", s):
            flush_list()
        if s.startswith("```"):
            i += 1
            buf = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append("<pre>" + html.escape("\n".join(buf)) + "</pre>")
            continue
        if s.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$",
                                                                lines[i + 1].strip()):
            def cells(l: str) -> list[str]:
                t = l.strip()
                t = t[1:] if t.startswith("|") else t
                t = t[:-1] if t.endswith("|") else t
                return [c.strip() for c in t.split("|")]
            out.append("<table><thead><tr>"
                       + "".join(f"<th>{_inline(c)}</th>" for c in cells(lines[i]))
                       + "</tr></thead><tbody>")
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                out.append("<tr>" + "".join(f"<td>{_inline(c)}</td>"
                                            for c in cells(lines[i])) + "</tr>")
                i += 1
            out.append("</tbody></table>")
            continue
        if re.match(r"^-{3,}$", s):
            out.append("<hr>")
            i += 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            lvl = min(len(m.group(1)), 4)
            out.append(f"<h{lvl}>{_inline(m.group(2))}</h{lvl}>")
            i += 1
            continue
        if s.startswith(">"):
            # 连续的 > 行合成一块引用；单独的 > 是块内空行，不是字面 ">"
            buf = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                buf.append(lines[i].strip()[1:].strip())
                i += 1
            inner = "".join(f"<p>{_inline(b)}</p>" if b else '<p class="sp"></p>'
                            for b in buf)
            out.append(f"<blockquote>{inner}</blockquote>")
            continue
        m = re.match(r"^[-*]\s+(.*)$", s)
        if m:
            if list_kind != "ul":
                flush_list()
                list_kind = "ul"
            list_buf.append(f"<li>{_inline(m.group(1))}</li>")
            i += 1
            continue
        m = re.match(r"^(\d+)\.\s+(.*)$", s)
        if m:
            if list_kind != "ol":
                flush_list()
                list_kind = "ol"
            list_buf.append(f"<li>{_inline(m.group(2))}</li>")
            i += 1
            continue
        buf = [s]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(
                r"^\s*(#{1,6}\s|[-*]\s|\d+\.\s|>|\||```)", lines[i]):
            buf.append(lines[i].strip())
            i += 1
        out.append(f"<p>{_inline(' '.join(buf))}</p>")

    flush_list()

    css = """
    @page { size: A4; margin: 20mm 18mm; }
    body { font-family: "Microsoft YaHei","SimSun",serif; font-size: 11pt;
           line-height: 1.75; color:#1a1a1a; }
    h1 { font-size:17pt; text-align:center; margin:0 0 18px; }
    h2 { font-size:14pt; margin:20px 0 8px; border-bottom:1px solid #ccc;
         padding-bottom:4px; }
    h3 { font-size:12.5pt; margin:16px 0 6px; }
    h4 { font-size:11.5pt; margin:14px 0 6px; }
    p { margin:6px 0; text-indent:2em; }
    h1,h2,h3,h4,li,blockquote,table,pre { text-indent:0; }
    table { border-collapse:collapse; width:100%; margin:10px 0; font-size:9.5pt; }
    th { background:#D5E8F0; font-weight:bold; border:0.5px solid #999; padding:4px 6px; }
    td { border:0.5px solid #999; padding:4px 6px; vertical-align:top; }
    code { background:#f4f0f0; color:#7A2E2E; padding:1px 4px;
           font-family:Consolas,monospace; font-size:9.5pt; }
    pre { background:#f7f7f7; border:0.5px solid #ddd; padding:8px 10px;
          white-space:pre-wrap; font-size:9pt; }
    blockquote { border-left:3px solid #ccc; padding-left:10px; color:#555; margin:8px 0; }
    blockquote p { text-indent:0; margin:3px 0; }
    blockquote p.sp { margin:9px 0; }
    hr { border:0; border-top:1px solid #ccc; margin:16px 0; }
    ul, ol { margin:6px 0; padding-left:2.4em; }
    li { margin:3px 0; }
    """
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            f'<title>{html.escape(title)}</title><style>{css}</style></head>'
            f'<body>{"".join(out)}</body></html>')


if __name__ == "__main__":
    import sys
    from pathlib import Path
    src = Path(sys.argv[1])
    dst = Path(sys.argv[2])
    dst.write_text(md_to_html(src.read_text(encoding="utf-8"), src.stem),
                   encoding="utf-8")
    print(f"HTML → {dst}")
