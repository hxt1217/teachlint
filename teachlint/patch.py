"""teachlint.patch — 把修改回写到 docx（另存新文件，原文件不动）

教学设计方案的关键内容几乎都在表格里，所以"在系统里改"最终要落到
"改某个表的某一行某一列的单元格"。这一步用标准库 zipfile + xml 实现：

  1. 解开 docx（它就是个 zip）
  2. 找到第 N 个 w:tbl 里的第 R 行第 C 个 w:tc
  3. 把该单元格里的文字替换掉
  4. 重新打包成新的 docx

行号口径必须和 docx_reader 完全一致（表头行不算正文行），
所以这里复刻了 reader 的"表头/重复表头"处理逻辑，保证行列号对得上。
"""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ET.register_namespace("w", W[1:-1])


def _cell_text(tc: ET.Element) -> str:
    parts = []
    for p in tc.findall(f".//{W}p"):
        txt = "".join(n.text or "" for n in p.iter(f"{W}t"))
        if txt.strip():
            parts.append(txt.strip())
    return "\n".join(parts)


def _rows_of(tbl: ET.Element) -> list[list[str]]:
    """和 docx_reader 一样的行口径：表头行不算正文行；重复表头也剔掉。"""
    rows = [[_cell_text(tc) for tc in tr.findall(f"{W}tc")]
            for tr in tbl.findall(f"{W}tr")]
    if not rows:
        return []
    header = rows[0]
    body = rows[1:]
    if header and body and body[0] == header:
        body = body[1:]
    return body


def _set_cell_text(tc: ET.Element, text: str) -> None:
    """把单元格内容替换成 text（保留第一个段落的格式，其余段落删掉）。"""
    paras = tc.findall(f".//{W}p")
    if not paras:
        p = ET.SubElement(tc, f"{W}p")
        paras = [p]
    first = paras[0]
    ts = list(first.iter(f"{W}t"))
    if ts:
        ts[0].text = text
        ts[0].set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        for extra in ts[1:]:
            extra.text = ""
    else:
        r = ET.SubElement(first, f"{W}r")
        t = ET.SubElement(r, f"{W}t")
        t.text = text
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    for extra_p in paras[1:]:
        parent = None
        for cand in tc.iter():
            if extra_p in list(cand):
                parent = cand
                break
        if parent is not None:
            parent.remove(extra_p)


def patch_docx(src: str | Path, edits: list[dict], out: str | Path) -> str:
    """按 edits 回写单元格并另存。

    edits 每项：{"table": 表序号(1起), "row": 正文行号(1起), "col": 列号(1起),
                 "text": 新内容}
    返回输出路径。
    """
    src = Path(src)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(src) as z:
        names = z.namelist()
        blobs = {n: z.read(n) for n in names}

    root = ET.fromstring(blobs["word/document.xml"])
    body = root.find(f"{W}body")
    if body is None:
        raise ValueError("文档结构异常：找不到 body")

    tbls = [el for el in body if el.tag == f"{W}tbl"]
    # 建索引：表序号 -> (tbl 元素, 正文行号 -> tr 元素)
    tr_map: dict[int, dict[int, ET.Element]] = {}
    for i, tbl in enumerate(tbls, 1):
        trs = tbl.findall(f"{W}tr")
        rows = [[_cell_text(tc) for tc in tr.findall(f"{W}tc")] for tr in trs]
        header = rows[0] if rows else []
        body_rows = rows[1:]
        dup = bool(header and body_rows and body_rows[0] == header)
        offset = 2 if dup else 1
        m: dict[int, ET.Element] = {}
        for ri in range(len(body_rows)):
            xml_idx = ri + offset
            if xml_idx < len(trs):
                m[ri + 1] = trs[xml_idx]
        tr_map[i] = m

    applied = 0
    for e in edits:
        ti = int(e.get("table") or 0)
        ri = int(e.get("row") or 0)
        ci = int(e.get("col") or 0)
        text = str(e.get("text") or "")
        if ti not in tr_map or ri not in tr_map[ti] or ci <= 0:
            continue
        tr = tr_map[ti][ri]
        cells = tr.findall(f"{W}tc")
        if ci > len(cells):
            continue
        _set_cell_text(cells[ci - 1], text)
        applied += 1

    blobs["word/document.xml"] = ET.tostring(root, encoding="UTF-8", xml_declaration=True)

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n in names:
            z.writestr(n, blobs[n])
    return str(out)


def edits_from_spec(spec, field_map: dict[str, str]) -> list[dict]:
    """把 DesignSpec 的字段改动转成回写指令。

    field_map: {"assessments.subject": "assessments"} 这种映射，
               key 是 "集合名.字段名"，value 是该字段该写到哪个列。
               列号由条目的 src_col 决定；不同集合列号不同时，
               这里用 "集合名.字段名:列号" 覆盖。
    """
    edits: list[dict] = []
    for coll in ("goals", "activities", "assessments", "tools"):
        for item in getattr(spec, coll):
            for fld, target in field_map.items():
                c, attr = fld.split(".", 1)
                if c != coll:
                    continue
                col = item.src_col
                if isinstance(target, int):
                    col = target
                if not item.src_table or not col:
                    continue
                edits.append({
                    "table": item.src_table, "row": item.src_row, "col": col,
                    "text": str(getattr(item, attr, "") or ""),
                })
    return edits
