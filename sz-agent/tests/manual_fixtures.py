from __future__ import annotations

from pathlib import Path

from reportlab.pdfgen import canvas


def make_folded_pdf(path: Path, *, panels: int = 4, pages: int = 1) -> Path:
    """生成用于单测的横版多栏折页假 PDF（842x400pt，每栏居中写入 PANEL-{page}-{panel}）。"""
    width, height = 842.0, 400.0
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(str(path), pagesize=(width, height))
    strip_w = width / panels
    for page_no in range(1, pages + 1):
        pdf.setFont("Helvetica", 12)
        for panel_no in range(1, panels + 1):
            center_x = strip_w * (panel_no - 0.5)
            pdf.drawCentredString(center_x, height / 2.0, f"PANEL-{page_no}-{panel_no}")
        pdf.showPage()
    pdf.save()
    return path
