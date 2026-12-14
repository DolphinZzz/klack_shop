from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import re
from typing import Any

from openai import AsyncOpenAI

from app.core.config import settings
from app.core.logging import get_logger
from app.rag.manual_pages import PanelImage

logger = get_logger(__name__)

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*\n?|\n?\s*```", re.IGNORECASE)
_BBOX_MIN = 0
_BBOX_MAX = 1000

MANUAL_VISION_PROMPT = """你是键盘产品说明书的结构化整理员。输入是说明书某一栏的高清截图，以及这一栏 PDF 文本层的「参考原文」（可能缺图标、顺序错乱，但文字准确）。
请输出这一栏的内容，要求：
1. 文字以参考原文为准，不得编造原文和图片里都没有的参数、组合键、数值。
2. 句子中的图标必须改写为文字并保留图标含义，例如「拨动到【USB有线档（⊇图标）】档位」「【2.4G档（WiFi图标）】」「【蓝牙档（BT）】」。
3. 按键组合图写成「FN + 右Ctrl」这类文字；表格写成 Markdown 表格。
4. 带信息的插图（键盘俯视图标注、按键位置、接口位置、配件图等）在 figures 中给出：bbox 为 [x1,y1,x2,y2]，相对本截图的 0-1000 坐标，需包含图中的标注文字；caption 用一两句话写清图里的全部信息；show_to_user 表示这张图是否值得直接发给用户看（单个按键图标、装饰图为 false）。
5. 封面、品牌 logo、页脚 INSTRUCTIONS 条、口号等纯装饰内容不要输出。
6. 按说明书的章节编号切分 sections：title 为章节标题（含编号，如「03 连接模式」）；章节内有小标题（如「USB有线模式」「2.4G无线模式」）时，每个小标题单独一个 section，title 相同，subsection 填小标题。
7. 如果这一栏开头的内容是上一栏章节的延续（没有新章节标题），该 section 的 continues_previous 为 true，title 填你判断的所属章节。
8. questions 给出 3-5 条用户可能的口语化问法；keys 列出该段出现的组合键（如「FN+4」「FN+右Ctrl」）。
只输出 JSON，不要任何解释，格式：
{"sections":[{"title":"","subsection":"","body":"","questions":[],"keys":[],"continues_previous":false,"figures":[{"bbox":[0,0,0,0],"caption":"","show_to_user":true}]}]}
这一栏若只有装饰内容，输出 {"sections":[]}。"""


@dataclass(slots=True)
class ManualFigure:
    """说明书章节中的单张插图描述与相对坐标框。"""

    bbox: tuple[int, int, int, int]
    caption: str
    show_to_user: bool
    page: int
    panel: int


@dataclass(slots=True)
class ManualSection:
    """Qwen-VL 视觉解析产出的单栏结构化章节。"""

    title: str
    subsection: str
    body: str
    questions: list[str]
    keys: list[str]
    figures: list[ManualFigure]
    continues_previous: bool
    page: int
    panel: int


def _clamp_bbox(raw_bbox: Any) -> tuple[int, int, int, int] | None:
    """将模型返回的 bbox 钳制到 0–1000；类型非法或坐标颠倒/零面积时返回 None。"""
    if not isinstance(raw_bbox, (list, tuple)) or len(raw_bbox) != 4:
        return None
    coords: list[int] = []
    for val in raw_bbox:
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return None
        coords.append(max(_BBOX_MIN, min(_BBOX_MAX, int(round(val)))))
    x1, y1, x2, y2 = coords
    if x2 <= x1 or y2 <= y1:
        return None
    return (x1, y1, x2, y2)


def _as_str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _as_str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    items: list[str] = []
    for entry in value:
        if isinstance(entry, str):
            cleaned = entry.strip()
            if cleaned:
                items.append(cleaned)
    return list(dict.fromkeys(items))


def parse_vision_response(
    raw: str,
    *,
    page: int,
    panel: int,
) -> list[ManualSection]:
    """解析 Qwen-VL 返回的 JSON 字符串为 ManualSection 列表；无效 JSON 时抛出 ValueError。"""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("视觉模型返回为空")

    cleaned = _JSON_FENCE_RE.sub("", raw).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("视觉模型返回中未找到 JSON 对象")

    try:
        payload = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"视觉模型返回 JSON 解析失败: {exc}") from exc

    if not isinstance(payload, dict) or not isinstance(payload.get("sections"), list):
        raise ValueError("视觉模型返回 JSON 缺少有效的 sections 列表")

    sections: list[ManualSection] = []
    for item in payload["sections"]:
        if not isinstance(item, dict):
            continue

        title = _as_str(item.get("title"))
        subsection = _as_str(item.get("subsection"))
        body = _as_str(item.get("body"))
        questions = _as_str_list(item.get("questions"))
        keys = _as_str_list(item.get("keys"))
        raw_continues = item.get("continues_previous")
        continues_previous = raw_continues if isinstance(raw_continues, bool) else False

        figures: list[ManualFigure] = []
        raw_figures = item.get("figures")
        if isinstance(raw_figures, list):
            for fig in raw_figures:
                if not isinstance(fig, dict):
                    continue
                bbox = _clamp_bbox(fig.get("bbox"))
                if bbox is None:
                    continue
                caption = _as_str(fig.get("caption"))
                raw_show = fig.get("show_to_user")
                show_to_user = raw_show if isinstance(raw_show, bool) else False
                figures.append(
                    ManualFigure(
                        bbox=bbox,
                        caption=caption,
                        show_to_user=show_to_user,
                        page=page,
                        panel=panel,
                    )
                )

        if not title and not body and not figures:
            continue

        sections.append(
            ManualSection(
                title=title,
                subsection=subsection,
                body=body,
                questions=questions,
                keys=keys,
                figures=figures,
                continues_previous=continues_previous,
                page=page,
                panel=panel,
            )
        )

    return sections


def merge_continuations(sections: list[ManualSection]) -> list[ManualSection]:
    """将标记 continues_previous=True 的跨栏续写章节并入前一个章节。"""
    merged: list[ManualSection] = []
    for sec in sections:
        if sec.continues_previous and merged:
            prev = merged[-1]
            combined_body = "\n\n".join(part for part in (prev.body, sec.body) if part)
            combined_questions = list(dict.fromkeys([*prev.questions, *sec.questions]))
            combined_keys = list(dict.fromkeys([*prev.keys, *sec.keys]))
            combined_figures = [*prev.figures, *sec.figures]
            merged[-1] = ManualSection(
                title=prev.title,
                subsection=prev.subsection,
                body=combined_body,
                questions=combined_questions,
                keys=combined_keys,
                figures=combined_figures,
                continues_previous=prev.continues_previous,
                page=prev.page,
                panel=prev.panel,
            )
        else:
            merged.append(
                ManualSection(
                    title=sec.title,
                    subsection=sec.subsection,
                    body=sec.body,
                    questions=list(sec.questions),
                    keys=list(sec.keys),
                    figures=list(sec.figures),
                    continues_previous=sec.continues_previous,
                    page=sec.page,
                    panel=sec.panel,
                )
            )
    return merged


class QwenVLManualReader:
    """调用阿里云百炼 OpenAI 兼容接口（Qwen-VL）逐栏解析说明书截图与参考原文。"""

    def __init__(
        self,
        *,
        client: Any | None = None,
        model: str | None = None,
    ) -> None:
        self._client = client
        self._model = model or settings.rag.vl_model

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not settings.rag.dashscope_api_key:
            raise ValueError("DASHSCOPE_API_KEY 未配置，无法创建 Qwen-VL 视觉解析客户端")
        self._client = AsyncOpenAI(
            api_key=settings.rag.dashscope_api_key,
            base_url=settings.rag.dashscope_base_url,
            timeout=settings.rag.vl_timeout_seconds,
        )
        return self._client

    @staticmethod
    def _extract_content(response: Any) -> str:
        choices = getattr(response, "choices", None)
        if not choices:
            return ""
        message = getattr(choices[0], "message", None)
        content = getattr(message, "content", None)
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = [
                part.get("text", "")
                for part in content
                if isinstance(part, dict) and isinstance(part.get("text"), str)
            ]
            return "\n".join(parts)
        return ""

    async def read_panel(
        self,
        panel: PanelImage,
        *,
        doc_title: str,
    ) -> list[ManualSection]:
        """解析说明书单栏截图；JSON 无效时重试 1 次，仍失败则用参考原文兜底。"""
        client = self._get_client()
        b64_jpeg = base64.b64encode(panel.jpeg).decode("ascii")
        user_text = (
            f"文档：{doc_title}\n"
            f"位置：第{panel.page}页第{panel.panel}栏\n"
            f"参考原文：\n{panel.reference_text}"
        )
        messages = [
            {"role": "system", "content": MANUAL_VISION_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_text},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{b64_jpeg}"},
                    },
                ],
            },
        ]
        request_kwargs: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": 0,
        }
        if settings.rag.vl_high_resolution:
            request_kwargs["extra_body"] = {"vl_high_resolution_images": True}

        last_err: Exception | None = None
        for attempt in range(1, 3):
            response = await client.chat.completions.create(**request_kwargs)
            raw_content = self._extract_content(response)
            try:
                return parse_vision_response(
                    raw_content,
                    page=panel.page,
                    panel=panel.panel,
                )
            except ValueError as exc:
                last_err = exc
                logger.warning(
                    "Qwen-VL 第%d页第%d栏第%d次解析 JSON 失败: %s",
                    panel.page,
                    panel.panel,
                    attempt,
                    exc,
                )

        fallback_text = panel.reference_text.strip()
        logger.warning(
            "Qwen-VL 第%d页第%d栏重试后仍解析失败 (%s)，回退参考原文兜底 (has_text=%s)",
            panel.page,
            panel.panel,
            last_err,
            bool(fallback_text),
        )
        if not fallback_text:
            return []
        return [
            ManualSection(
                title=f"第{panel.page}页第{panel.panel}栏",
                subsection="",
                body=fallback_text,
                questions=[],
                keys=[],
                figures=[],
                continues_previous=False,
                page=panel.page,
                panel=panel.panel,
            )
        ]
