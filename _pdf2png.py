"""把 PDF 渲染成 PNG 以检查版式。用法：python _pdf2png.py <pdf> [页码...]"""
import sys
from pathlib import Path

pdf_path = sys.argv[1]
pages = [int(x) for x in sys.argv[2:]] or [0]
outdir = Path(pdf_path).parent / "_png"
outdir.mkdir(exist_ok=True)

try:
    import pypdfium2 as pdfium
except ImportError:
    print("NO_PYPDFIUM2")
    sys.exit(2)

pdf = pdfium.PdfDocument(pdf_path)
print(f"总页数 {len(pdf)}")
for p in pages:
    if p >= len(pdf):
        continue
    page = pdf[p]
    img = page.render(scale=2.0).to_pil()
    out = outdir / f"{Path(pdf_path).stem}_p{p+1}.png"
    img.save(out)
    print(f"  → {out}  {img.size}")
