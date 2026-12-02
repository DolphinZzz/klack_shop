from __future__ import annotations

import asyncio
from pathlib import Path
import re
import tempfile
from uuid import UUID

from mineru import DEFAULT_BASE_URL, DEFAULT_FLASH_BASE_URL, MinerU
from pypdf import PdfReader, PdfWriter

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_DEFAULT_FLASH_MAX_PAGES = 20
_NORMALIZE_STRIP_RE = re.compile(r"[\s\W_]+", re.UNICODE)
_PAGE_MARKER_RE = re.compile(r"<!--\s*page\s*:\s*(\d+)\s*-->", re.IGNORECASE)
_HEADING_PREFIX_RE = re.compile(r"^#{1,6}\s+")


def _normalize_for_match(text: str) -> str:
    return _NORMALIZE_STRIP_RE.sub("", text or "").lower()


def _split_pdf_pages(pdf_path: Path, max_pages: int, out_dir: Path) -> list[Path]:
    reader = PdfReader(str(pdf_path))
    total_pages = len(reader.pages)
    if total_pages == 0:
        raise ValueError(f"PDF 无任何页面: {pdf_path}")
    if total_pages <= max_pages:
        return [pdf_path]

    part_paths: list[Path] = []
    for part_idx, start in enumerate(range(0, total_pages, max_pages), start=1):
        writer = PdfWriter()
        for page_idx in range(start, min(start + max_pages, total_pages)):
            writer.add_page(reader.pages[page_idx])
        part_path = out_dir / f"{pdf_path.stem}_part_{part_idx:03d}.pdf"
        with part_path.open("wb") as handle:
            writer.write(handle)
        part_paths.append(part_path)
    return part_paths


class PdfPageMapper:
    """基于 pypdf 提取每页规范化文本，为切片精确反查 1-based PDF 页码。"""

    def __init__(self, page_texts: list[str]) -> None:
        self._pages = [_normalize_for_match(t) for t in page_texts]
        self.total_pages = max(len(self._pages), 1)

    @classmethod
    def from_pdf(cls, pdf_path: Path | str) -> "PdfPageMapper":
        path = Path(pdf_path)
        if not path.exists():
            return cls([""])
        try:
            reader = PdfReader(str(path))
            texts = [(page.extract_text() or "") for page in reader.pages]
            return cls(texts or [""])
        except Exception as exc:
            logger.warning("读取 PDF 页码映射失败 (%s)，回退默认页码 1: %s", path.name, exc)
            return cls([""])

    def resolve_page(
        self,
        text: str,
        *,
        hint_page: int = 1,
        char_ratio: float = 0.0,
    ) -> int:
        marker = _PAGE_MARKER_RE.search(text or "")
        if marker:
            page_no = int(marker.group(1))
            return max(1, min(page_no, self.total_pages))

        probes = self._build_probes(text)
        start_idx = max(0, min(hint_page - 1, len(self._pages) - 1))
        search_order = list(range(start_idx, len(self._pages))) + list(range(0, start_idx))

        for probe in probes:
            for idx in search_order:
                if probe and probe in self._pages[idx]:
                    return idx + 1

        estimated = int(round(max(0.0, min(1.0, char_ratio)) * (self.total_pages - 1))) + 1
        return max(1, min(estimated, self.total_pages))

    @staticmethod
    def _build_probes(text: str) -> list[str]:
        lines = [
            _HEADING_PREFIX_RE.sub("", line).strip()
            for line in (text or "").splitlines()
            if line.strip()
        ]
        probes: list[str] = []
        for line in lines[:4]:
            norm = _normalize_for_match(line)
            if len(norm) >= 12:
                probes.append(norm[:36])
                if len(norm) > 24:
                    probes.append(norm[6:30])
        joined = _normalize_for_match(" ".join(lines[:3]))
        if len(joined) >= 14:
            probes.append(joined[:40])
            if len(joined) > 40:
                probes.append(joined[12:48])
        return list(dict.fromkeys(p for p in probes if len(p) >= 8))


class MinerUDocumentParser:
    """MinerU PDF 解析器封装，支持 token 精确模式、免 token flash 模式及 Markdown 缓存。"""

    def __init__(
        self,
        *,
        api_token: str | None = None,
        base_url: str | None = None,
        storage_dir: str | Path | None = None,
        language: str = "ch",
        timeout: int = 300,
    ) -> None:
        self.api_token = (
            api_token if api_token is not None else settings.rag.mineru_api_token
        ).strip()
        self.base_url = (
            base_url if base_url is not None else settings.rag.mineru_base_url
        ).strip()
        self.storage_dir = Path(storage_dir or settings.rag.kb_storage_dir)
        self.language = language
        self.timeout = timeout
        self._client: MinerU | None = None

    def _get_client(self) -> MinerU:
        if self._client is None:
            if self.api_token:
                self._client = MinerU(
                    token=self.api_token,
                    base_url=self.base_url or DEFAULT_BASE_URL,
                )
            else:
                self._client = MinerU(
                    flash_base_url=self.base_url or DEFAULT_FLASH_BASE_URL,
                )
        return self._client

    def raw_cache_path(self, doc_id: UUID | str) -> Path:
        return self.storage_dir / "markdown" / f"{doc_id}.md"

    def optimized_cache_path(self, doc_id: UUID | str) -> Path:
        return self.storage_dir / "markdown" / f"{doc_id}.optimized.md"

    def _extract_sync(self, pdf_path: Path) -> str:
        client = self._get_client()
        if self.api_token:
            result = client.extract(str(pdf_path), timeout=self.timeout)
            if result.state != "done" or not result.markdown:
                raise RuntimeError(
                    f"MinerU extract 失败: state={result.state}, code={result.err_code}, error={result.error}"
                )
            return result.markdown

        with tempfile.TemporaryDirectory(prefix="mineru_flash_") as tmp_dir:
            parts = _split_pdf_pages(pdf_path, _DEFAULT_FLASH_MAX_PAGES, Path(tmp_dir))
            markdown_parts: list[str] = []
            for part in parts:
                result = client.flash_extract(
                    str(part),
                    language=self.language,
                    timeout=self.timeout,
                )
                if result.state != "done" or not result.markdown:
                    raise RuntimeError(
                        f"MinerU flash_extract 失败: state={result.state}, code={result.err_code}, error={result.error}"
                    )
                markdown_parts.append(result.markdown.strip())
            return "\n\n".join(markdown_parts)

    async def parse_pdf(
        self,
        pdf_path: Path | str,
        *,
        doc_id: UUID | str | None = None,
    ) -> str:
        path = Path(pdf_path)
        if not path.exists():
            raise FileNotFoundError(f"PDF 文件不存在: {path}")

        markdown = await asyncio.to_thread(self._extract_sync, path)
        if doc_id is not None:
            cache_path = self.raw_cache_path(doc_id)
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(markdown, encoding="utf-8")
        return markdown

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None
