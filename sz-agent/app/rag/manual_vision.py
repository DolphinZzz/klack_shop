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

_FUNCTIONAL_FIGURE_RE = re.compile(
    r"(俯视图|侧视图|背视图|正视图|底视图|结构图|示意图|开关|档位|接口|插口|USB|Type-?C|"
    r"指示灯|背光|灯效|灯光|组合键|按键|键位|键帽|轴体|拔键|拔轴|接收器|电池|电量|充电|"
    r"蓝牙|无线|有线|驱动|配对|休眠|唤醒|"
    r"(?<![A-Za-z])(?:FN|Ctrl|Alt|Win|Mac|PgUp|PgDn|Esc|Del|Tab|Shift|Caps|Num)(?![A-Za-z]))",
    re.IGNORECASE,
)
_DECORATIVE_FIGURE_RE = re.compile(
    r"(艺术字|手写风格|口号|标语|装饰|花纹|底纹|背景图|水印|分割线|分隔线|"
    r"页眉|页脚|封面|封底|品牌\s*logo|商标|\blogo\b|\bslogan\b|"
    r"\binstructions\b|\bpower\s*on\b|\bgame\s*on\b)",
    re.IGNORECASE,
)
_DECORATIVE_BODY_STANDALONE_RE = re.compile(
    r"^\s*(?:[-—_=•·*\s]*)(?:instructions|power\s*on(?:\s+game\s*on)?|game\s*on)(?:[-—_=•·*\s]*)\s*$",
    re.IGNORECASE,
)
_INLINE_FIGURE_LINE_RE = re.compile(r"^\s*(?:>\s*)?【图示】\s*(.+?)\s*$")
_TABLE_SEP_LINE_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")
_TABLE_LEAD_IN_RE = re.compile(r"(表格如下|如下表|见下表|下表如下|对照表如下|功能如下)\s*[:：]?\s*$")
_ALNUM_TERM_RE = re.compile(r"[a-zA-Z]+(?:[-+./]?[a-zA-Z0-9]+)*|[0-9]+(?:\.[0-9]+)?[a-zA-Z]+")
_CJK_TERM_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_FIGURE_STOP_TERMS = frozenset(
    {
        "键盘",
        "图示",
        "位置",
        "标注",
        "图标",
        "产品",
        "说明",
        "功能",
        "区域",
        "俯视",
        "视图",
        "侧视",
        "背视",
        "正视",
        "示意",
        "左侧",
        "右侧",
        "上方",
        "下方",
        "顶部",
        "底部",
        "用于",
        "显示",
        "两个",
        "一个",
        "如下",
        "表格",
    }
)

MANUAL_VISION_PROMPT = """你是键盘产品说明书的结构化整理员。输入是说明书某一栏的高清截图，以及这一栏 PDF 文本层的「参考原文」（可能缺图标、行顺序与版面不同，但文字准确）。
请严格按照截图从上到下的视觉版面顺序输出这一栏的内容，要求：
1. 完整保留截图中的全部正文、列表、框内提示文字与表格内容，不得遗漏，也不得编造原文和图片里没有的参数、组合键或数值；章节先后与图文归属必须以截图的视觉位置为准（切勿被参考原文的乱序误导）。
2. 句子中的图标必须改写为文字并保留图标含义，例如「拨动到【USB有线档（⊇图标）】档位」「【2.4G档（WiFi图标）】」「【蓝牙档（BT）】」。
3. 按键组合图写成「FN + 右Ctrl」这类文字；截图中的所有表格必须按真实行列完整转为标准 Markdown 表格写入 body（含表头、分隔线与每一行，例如 `| 组合键 | 功能说明 |\\n|---|---|\\n| FN + ESC | ... |`），严禁留空 body、严禁省略行、严禁只写“表格如下”“见下表”。
4. 带功能信息的插图（俯视图/侧视图结构标注、开关/指示灯/接口/按键位置图、组合键示意图等）在 figures 中给出：bbox 为 [x1,y1,x2,y2]（相对本截图的 0-1000 坐标，需完整框住插图及紧邻的局部标注）；caption 用一两句话写清图里的全部功能信息；show_to_user 表示是否值得发给用户看（结构位置图、组合键示意图为 true；极小的单个行内符号/按键图标为 false）。每张插图必须归属到截图上同一章节区域内、且其标注/引线所对应说明文字所在的 section，严禁错挂到上方紧邻的清单章节。
5. 严禁输出任何纯装饰性内容：封面、封底、品牌 logo、页眉页脚（如 INSTRUCTIONS 横条）、艺术字标语/口号（如 POWER ON、GAME ON 等无功能意义的装饰文字或图案）既不要写入 body，也绝对不要写入 figures（切勿以 show_to_user=false 放入 figures）。
6. 按说明书的章节编号切分 sections：title 为章节标题（含编号，如「03 连接模式」）；章节内有小标题（如「USB有线模式」「2.4G无线模式」）时，每个小标题单独一个 section，title 相同，subsection 填小标题。
7. 跨栏续接规则：仅当截图最顶部在第一个新编号章节标题之前，视觉上确实出现了无标题的续接正文、列表或跨栏续接表格时，才先将其单独输出为本栏第一个 section（"continues_previous": true, "title": "", "subsection": ""），再为下方新编号章节输出新的 section（"continues_previous": false）。若截图最顶部本身就是带编号的新章节标题，切勿输出 continues_previous=true；严禁把位于新章节标题上方的跨栏续接表格并入下方的新章节。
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


def is_decorative_caption(caption: str) -> bool:
    """判断图注是否描述纯装饰性元素（logo/标语/艺术字/页脚条等），含功能硬件标注时返回 False。"""
    text = (caption or "").strip()
    if not text:
        return False
    if _FUNCTIONAL_FIGURE_RE.search(text):
        return False
    return bool(_DECORATIVE_FIGURE_RE.search(text))


def _clean_decorative_body(body: str) -> str:
    """清理正文中残留的纯装饰口号/页脚行及纯装饰【图示】行。"""
    if not body:
        return ""
    kept_lines: list[str] = []
    for line in body.splitlines():
        if _DECORATIVE_BODY_STANDALONE_RE.match(line):
            continue
        fig_match = _INLINE_FIGURE_LINE_RE.match(line)
        if fig_match and is_decorative_caption(fig_match.group(1)):
            continue
        kept_lines.append(line)
    cleaned = "\n".join(kept_lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _extract_feature_terms(text: str) -> set[str]:
    """提取文本中的英数技术词与非停用双字中文词，用于通用化的图文/表格归属校验。"""
    terms: set[str] = set()
    if not text:
        return terms
    for token in _ALNUM_TERM_RE.findall(text):
        low = token.lower()
        if len(low) >= 2:
            terms.add(low)
    for run in _CJK_TERM_RE.findall(text):
        for i in range(len(run) - 1):
            bigram = run[i : i + 2]
            if bigram not in _FIGURE_STOP_TERMS:
                terms.add(bigram)
    # 捕获“USB-C接口”“WiFi图标”这类英数+中文复合词，提高接口/图标匹配区分度
    for combo in re.findall(r"[a-zA-Z0-9]+(?:-[a-zA-Z0-9]+)*[\u4e00-\u9fff]{2}", text):
        terms.add(combo.lower())
    return terms


def _realign_panel_figures(sections: list[ManualSection]) -> list[ManualSection]:
    """在同一栏内校验插图归属：当插图图注与同栏另一章节正文高度匹配而与当前章节几乎无关时重新归位。"""
    if len(sections) < 2:
        return sections

    rebuilt = [
        ManualSection(
            title=sec.title,
            subsection=sec.subsection,
            body=sec.body,
            questions=list(sec.questions),
            keys=list(sec.keys),
            figures=[],
            continues_previous=sec.continues_previous,
            page=sec.page,
            panel=sec.panel,
        )
        for sec in sections
    ]
    section_texts = [
        f"{sec.title} {sec.subsection} {sec.body}".lower()
        for sec in sections
    ]

    for src_idx, sec in enumerate(sections):
        for fig in sec.figures:
            fig_terms = _extract_feature_terms(fig.caption)
            if not fig_terms:
                rebuilt[src_idx].figures.append(fig)
                continue

            scores = [
                sum(1 for term in fig_terms if term in sec_text)
                for sec_text in section_texts
            ]
            current_score = scores[src_idx]
            best_idx = src_idx
            best_score = current_score
            for cand_idx, score in enumerate(scores):
                if cand_idx == src_idx or sections[cand_idx].continues_previous:
                    continue
                if score > best_score:
                    best_score = score
                    best_idx = cand_idx

            if (
                best_idx != src_idx
                and best_score >= 2
                and best_score >= current_score * 2 + 1
            ):
                logger.info(
                    "同栏插图重归属: page=%d panel=%d '%s' -> '%s' (score %d -> %d)",
                    sec.page,
                    sec.panel,
                    sec.title,
                    sections[best_idx].title,
                    current_score,
                    best_score,
                )
                rebuilt[best_idx].figures.append(fig)
            else:
                rebuilt[src_idx].figures.append(fig)

    return rebuilt


def _split_markdown_blocks(body: str) -> list[tuple[str, str]]:
    """将 Markdown 正文拆分为有序的 ('text' | 'table', content) 块列表。"""
    lines = body.splitlines()
    blocks: list[tuple[str, str]] = []
    text_buf: list[str] = []
    idx = 0
    total = len(lines)

    while idx < total:
        if (
            idx + 1 < total
            and "|" in lines[idx]
            and _TABLE_SEP_LINE_RE.match(lines[idx + 1])
        ):
            if text_buf:
                text_chunk = "\n".join(text_buf).strip()
                if text_chunk:
                    blocks.append(("text", text_chunk))
                text_buf = []
            table_lines = [lines[idx], lines[idx + 1]]
            idx += 2
            while idx < total and lines[idx].strip() and "|" in lines[idx]:
                table_lines.append(lines[idx])
                idx += 1
            blocks.append(("table", "\n".join(table_lines).strip()))
        else:
            text_buf.append(lines[idx])
            idx += 1

    if text_buf:
        text_chunk = "\n".join(text_buf).strip()
        if text_chunk:
            blocks.append(("text", text_chunk))
    return blocks


def _section_expects_continuation_table(sec: ManualSection) -> bool:
    """判断前一个章节是否在末尾期待跨栏续接表格（如仅写“表格如下：”或末尾本身为表格）。"""
    body = (sec.body or "").strip()
    if not body:
        return False
    if _TABLE_LEAD_IN_RE.search(body):
        return True
    blocks = _split_markdown_blocks(body)
    return bool(blocks and blocks[-1][0] == "table")


def _try_detach_cross_panel_table(
    prev: ManualSection,
    curr: ManualSection,
) -> tuple[ManualSection, ManualSection] | None:
    """跨栏防御：若新栏首章节误吞了上一栏章节的续接表格，将其剥离并归还至上一章节。"""
    if (curr.page, curr.panel) == (prev.page, prev.panel):
        return None
    if not _section_expects_continuation_table(prev):
        return None

    blocks = _split_markdown_blocks(curr.body)
    table_indices = [i for i, (kind, _) in enumerate(blocks) if kind == "table"]
    if not table_indices:
        return None

    prev_terms = _extract_feature_terms(f"{prev.title} {prev.subsection} {prev.body}")
    non_table_text = "\n\n".join(content for kind, content in blocks if kind != "table").strip()
    curr_terms = _extract_feature_terms(f"{curr.title} {curr.subsection} {non_table_text}")

    detached_indices: list[int] = []
    for tbl_idx in table_indices:
        tbl_text = blocks[tbl_idx][1]
        if tbl_idx == 0:
            detached_indices.append(tbl_idx)
            continue
        tbl_terms = _extract_feature_terms(tbl_text)
        prev_overlap = len(tbl_terms & prev_terms)
        curr_overlap = len(tbl_terms & curr_terms)
        if prev_overlap >= 1 and (curr_overlap == 0 or prev_overlap >= curr_overlap * 2 + 1):
            detached_indices.append(tbl_idx)

    if not detached_indices:
        return None

    detached_tables = [blocks[i][1] for i in detached_indices]
    detached_text = "\n\n".join(detached_tables)
    remaining_blocks = [
        content for i, (_, content) in enumerate(blocks) if i not in detached_indices
    ]
    remaining_body = "\n\n".join(remaining_blocks).strip()

    # 将仅属于被剥离表格的组合键与常见问法一并归还给上一章节
    norm_detached = re.sub(r"\s+", "", detached_text).lower()
    norm_remaining = re.sub(r"\s+", "", remaining_body).lower()
    moved_keys: list[str] = []
    kept_keys: list[str] = []
    for key in curr.keys:
        norm_key = re.sub(r"\s+", "", key).lower()
        if norm_key and norm_key in norm_detached and norm_key not in norm_remaining:
            moved_keys.append(key)
        else:
            kept_keys.append(key)

    detached_terms = _extract_feature_terms(detached_text)
    moved_questions: list[str] = []
    kept_questions: list[str] = []
    for q in curr.questions:
        q_terms = _extract_feature_terms(q)
        if (
            q_terms
            and len(q_terms & detached_terms) > 0
            and len(q_terms & curr_terms) == 0
        ):
            moved_questions.append(q)
        else:
            kept_questions.append(q)

    updated_prev = ManualSection(
        title=prev.title,
        subsection=prev.subsection,
        body="\n\n".join(part for part in (prev.body, detached_text) if part),
        questions=list(dict.fromkeys([*prev.questions, *moved_questions])),
        keys=list(dict.fromkeys([*prev.keys, *moved_keys])),
        figures=list(prev.figures),
        continues_previous=prev.continues_previous,
        page=prev.page,
        panel=prev.panel,
    )
    updated_curr = ManualSection(
        title=curr.title,
        subsection=curr.subsection,
        body=remaining_body,
        questions=kept_questions,
        keys=kept_keys,
        figures=list(curr.figures),
        continues_previous=curr.continues_previous,
        page=curr.page,
        panel=curr.panel,
    )
    logger.info(
        "跨栏续接表格归位: '%s' -> '%s' (page=%d panel=%d)",
        curr.title,
        prev.title,
        curr.page,
        curr.panel,
    )
    return updated_prev, updated_curr


def _reorder_panel_continuations_first(
    sections: list[ManualSection],
) -> list[ManualSection]:
    """同一栏内，continues_previous=True 代表续接上一栏末尾章节，必须排在本栏新起始章节之前。"""
    if len(sections) < 2:
        return sections
    if not any(s.continues_previous for s in sections[1:]):
        return sections
    conts = [s for s in sections if s.continues_previous]
    others = [s for s in sections if not s.continues_previous]
    return [*conts, *others]


def _drop_spurious_duplicate_continuations(
    sections: list[ManualSection],
) -> list[ManualSection]:
    """清理单栏中因参考原文乱序导致的误判续接段：若首段 continues_previous=True 的正文已在同栏后续章节重复出现，则剔除。"""
    if len(sections) < 2 or not sections[0].continues_previous:
        return sections
    first = sections[0]
    if first.figures:
        return sections
    rest_text = "\n".join(
        f"{s.title}\n{s.subsection}\n{s.body}"
        for s in sections[1:]
        if not s.continues_previous
    )
    norm_rest = re.sub(r"\s+", "", rest_text)
    if not norm_rest:
        return sections

    lines = [ln.strip() for ln in first.body.splitlines() if len(ln.strip()) >= 6]
    if not lines:
        return sections
    dup_count = sum(1 for ln in lines if re.sub(r"\s+", "", ln) in norm_rest)
    if dup_count / len(lines) >= 0.7:
        logger.info(
            "剔除同栏重复误判续接段: page=%d panel=%d dup=%d/%d",
            first.page,
            first.panel,
            dup_count,
            len(lines),
        )
        return sections[1:]
    return sections


def _has_incomplete_section_body(
    sections: list[ManualSection],
    reference_text: str,
) -> bool:
    """检测视觉模型是否偷懒留空了含表格/组合键章节的 body 或仅输出“表格如下”占位语。"""
    if len((reference_text or "").strip()) < 80:
        return False
    for sec in sections:
        body = (sec.body or "").strip()
        if not body and sec.title and (sec.keys or sec.questions):
            return True
        if body and len(body) <= 20 and _TABLE_LEAD_IN_RE.search(body):
            return True
    return False


def _sanitize_section(sec: ManualSection) -> ManualSection | None:
    """清理单节中的纯装饰性正文与纯装饰性插图；若清理后无有效内容则返回 None。"""
    cleaned_body = _clean_decorative_body(sec.body)
    kept_figures = [fig for fig in sec.figures if not is_decorative_caption(fig.caption)]
    if not cleaned_body and not kept_figures and (not sec.title or is_decorative_caption(sec.title)):
        return None
    if not sec.title and not cleaned_body and not kept_figures:
        return None
    return ManualSection(
        title=sec.title,
        subsection=sec.subsection,
        body=cleaned_body,
        questions=list(sec.questions),
        keys=list(sec.keys),
        figures=kept_figures,
        continues_previous=sec.continues_previous,
        page=sec.page,
        panel=sec.panel,
    )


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
        body = _clean_decorative_body(_as_str(item.get("body")))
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
                if is_decorative_caption(caption):
                    continue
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
        if not body and not figures and is_decorative_caption(title):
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

    ordered = _reorder_panel_continuations_first(sections)
    return _realign_panel_figures(_drop_spurious_duplicate_continuations(ordered))


def merge_continuations(sections: list[ManualSection]) -> list[ManualSection]:
    """清理装饰噪音、修正同栏插图归属，并将跨栏续写章节/续接表格并入前一个章节。"""
    sanitized: list[ManualSection] = []
    for sec in sections:
        cleaned = _sanitize_section(sec)
        if cleaned is not None:
            sanitized.append(cleaned)

    # 按 (page, panel) 连续分组执行续接段前置与同栏插图归属校验（兼容从缓存反序列化的章节）
    aligned: list[ManualSection] = []
    idx = 0
    while idx < len(sanitized):
        key = (sanitized[idx].page, sanitized[idx].panel)
        end = idx + 1
        while end < len(sanitized) and (sanitized[end].page, sanitized[end].panel) == key:
            end += 1
        group = _reorder_panel_continuations_first(sanitized[idx:end])
        group = _drop_spurious_duplicate_continuations(group)
        aligned.extend(_realign_panel_figures(group))
        idx = end

    merged: list[ManualSection] = []
    for sec in aligned:
        is_continuation = sec.continues_previous or (not sec.title and bool(merged))
        if is_continuation and merged:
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
            continue

        current_sec = ManualSection(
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
        if merged:
            repaired = _try_detach_cross_panel_table(merged[-1], current_sec)
            if repaired is not None:
                merged[-1], current_sec = repaired
                if not current_sec.body and not current_sec.figures and not current_sec.title:
                    continue
        merged.append(current_sec)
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
        previous_section_title: str | None = None,
    ) -> list[ManualSection]:
        """解析说明书单栏截图；JSON 无效时重试 1 次，仍失败则用参考原文兜底。"""
        client = self._get_client()
        b64_jpeg = base64.b64encode(panel.jpeg).decode("ascii")
        header_lines = [
            f"文档：{doc_title}",
            f"位置：第{panel.page}页第{panel.panel}栏",
        ]
        if previous_section_title and previous_section_title.strip():
            header_lines.append(
                f"上一栏末尾章节：{previous_section_title.strip()}"
                "（仅当本栏截图最顶部视觉上确实没有新编号标题、直接出现上一栏未完的续接正文或跨栏续接表格时，才输出为 continues_previous=true 且 title 为空的独立段；若截图顶部本身就是新编号章节，切勿输出 continues_previous=true）"
            )
        header_lines.append(f"参考原文：\n{panel.reference_text}")
        user_text = "\n".join(header_lines)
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
        last_incomplete: list[ManualSection] | None = None
        for attempt in range(1, 3):
            response = await client.chat.completions.create(**request_kwargs)
            raw_content = self._extract_content(response)
            try:
                parsed = parse_vision_response(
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
                continue

            if attempt == 1 and _has_incomplete_section_body(parsed, panel.reference_text):
                last_incomplete = parsed
                logger.warning(
                    "Qwen-VL 第%d页第%d栏第1次解析存在留空/占位表格正文，自动重试补全",
                    panel.page,
                    panel.panel,
                )
                retry_user_text = (
                    user_text
                    + "\n\n【重要提醒】上一轮输出中存在章节 body 留空或仅写占位语的问题。"
                    "请务必将截图中的全部正文与表格逐行完整转为标准 Markdown 表格写入对应章节的 body，切勿留空或省略任何表格行。"
                )
                request_kwargs = {
                    **request_kwargs,
                    "messages": [
                        {"role": "system", "content": MANUAL_VISION_PROMPT},
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": retry_user_text},
                                {
                                    "type": "image_url",
                                    "image_url": {"url": f"data:image/jpeg;base64,{b64_jpeg}"},
                                },
                            ],
                        },
                    ],
                }
                continue

            return parsed

        if last_incomplete is not None:
            return last_incomplete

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
