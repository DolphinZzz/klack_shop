from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pymupdf

from app.core.logging import get_logger

logger = get_logger(__name__)

MIN_PANELS_PER_PAGE = 1
MAX_PANELS_PER_PAGE = 6
_BBOX_SCALE = 1000
_MIN_FIGURE_AREA_UNITS = (_BBOX_SCALE * _BBOX_SCALE) // 100  # 1% 栏面积 = 10_000


@dataclass(slots=True, frozen=True)
class PanelImage:
    """说明书单栏渲染结果及对应的 PDF 参考原文。"""

    page: int  # 1-based
    panel: int  # 1-based，从左到右
    rect: tuple[float, float, float, float]  # PDF 坐标 (x0, y0, x1, y1)
    jpeg: bytes  # 发给 VLM 的截图（jpg_quality=90）
    reference_text: str  # 该栏矩形内的 PDF 文本层文字


def render_panels(
    pdf_path: Path | str,
    panels_per_page: int,
    *,
    dpi: int = 300,
) -> list[PanelImage]:
    """按等宽竖条切分 PDF 每一页，渲染单栏 JPEG 截图并提取该栏 PDF 文本层参考原文。"""
    if (
        isinstance(panels_per_page, bool)
        or not isinstance(panels_per_page, int)
        or not (MIN_PANELS_PER_PAGE <= panels_per_page <= MAX_PANELS_PER_PAGE)
    ):
        raise ValueError(
            f"panels_per_page 必须在 {MIN_PANELS_PER_PAGE}–{MAX_PANELS_PER_PAGE} 之间，当前值: {panels_per_page}"
        )
    if dpi <= 0:
        raise ValueError(f"dpi 必须为正整数，当前值: {dpi}")

    path = Path(pdf_path)
    if not path.is_file():
        raise FileNotFoundError(f"PDF 文件不存在: {path}")

    panels: list[PanelImage] = []
    with pymupdf.open(str(path)) as doc:
        for page_idx in range(len(doc)):
            page = doc[page_idx]
            page_rect = page.rect
            width = float(page_rect.width)
            y0 = float(page_rect.y0)
            y1 = float(page_rect.y1)
            for panel_idx in range(1, panels_per_page + 1):
                x0 = float(page_rect.x0) + width * (panel_idx - 1) / panels_per_page
                x1 = float(page_rect.x0) + width * panel_idx / panels_per_page
                clip = pymupdf.Rect(x0, y0, x1, y1)
                pixmap = page.get_pixmap(clip=clip, dpi=dpi)
                jpeg_bytes = pixmap.tobytes("jpeg", jpg_quality=90)
                ref_text = (page.get_text("text", clip=clip) or "").strip()
                panels.append(
                    PanelImage(
                        page=page_idx + 1,
                        panel=panel_idx,
                        rect=(x0, y0, x1, y1),
                        jpeg=jpeg_bytes,
                        reference_text=ref_text,
                    )
                )

    logger.info(
        "说明书页面分栏渲染完成: file=%s panels_per_page=%d total_panels=%d dpi=%d",
        path.name,
        panels_per_page,
        len(panels),
        dpi,
    )
    return panels


def crop_figure(
    pdf_path: Path | str,
    panel: PanelImage,
    bbox: tuple[int, int, int, int],
    *,
    dpi: int = 300,
) -> bytes | None:
    """根据单栏 0-1000 相对坐标裁剪插图为 PNG；坐标非法或面积小于栏面积 1% 时返回 None。"""
    if dpi <= 0 or len(bbox) != 4:
        return None

    x1 = max(0, min(_BBOX_SCALE, int(bbox[0])))
    y1 = max(0, min(_BBOX_SCALE, int(bbox[1])))
    x2 = max(0, min(_BBOX_SCALE, int(bbox[2])))
    y2 = max(0, min(_BBOX_SCALE, int(bbox[3])))

    if x2 <= x1 or y2 <= y1:
        return None
    if (x2 - x1) * (y2 - y1) < _MIN_FIGURE_AREA_UNITS:
        return None

    px0, py0, px1, py1 = panel.rect
    panel_w = px1 - px0
    panel_h = py1 - py0
    if panel_w <= 0 or panel_h <= 0:
        return None

    cx0 = px0 + panel_w * (x1 / _BBOX_SCALE)
    cy0 = py0 + panel_h * (y1 / _BBOX_SCALE)
    cx1 = px0 + panel_w * (x2 / _BBOX_SCALE)
    cy1 = py0 + panel_h * (y2 / _BBOX_SCALE)
    clip = pymupdf.Rect(cx0, cy0, cx1, cy1)

    path = Path(pdf_path)
    if not path.is_file():
        return None

    with pymupdf.open(str(path)) as doc:
        page_index = panel.page - 1
        if page_index < 0 or page_index >= len(doc):
            return None
        page = doc[page_index]
        pixmap = page.get_pixmap(clip=clip, dpi=dpi)
        if pixmap.width <= 0 or pixmap.height <= 0:
            return None
        return pixmap.tobytes("png")
