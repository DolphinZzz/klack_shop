from __future__ import annotations

import hashlib
import logging
import math
import re
from collections import Counter

import jieba

jieba.setLogLevel(logging.WARNING)

_TOKEN_CLEAN_RE = re.compile(r"^[\s\W_]+$", re.UNICODE)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

_STOPWORDS = frozenset(
    {
        "的",
        "了",
        "和",
        "是",
        "在",
        "等",
        "及",
        "与",
        "对",
        "或",
        "为",
        "之",
        "有",
        "中",
        "将",
        "可",
        "并",
        "其",
        "以",
        "由",
        "按",
        "于",
        "而",
        "但",
        "如果",
        "应当",
        "可以",
        "the",
        "a",
        "an",
        "of",
        "to",
        "in",
        "and",
        "or",
        "is",
        "are",
        "for",
        "on",
        "with",
        "by",
    }
)


class ChineseBM25SparseEncoder:
    """面向 Milvus SPARSE_FLOAT_VECTOR 的中文 jieba + BM25 稀疏向量编码器。"""

    def __init__(
        self,
        *,
        k1: float = 1.5,
        b: float = 0.75,
        avgdl: float = 180.0,
        vocab_size: int = 2**24,
    ) -> None:
        self.k1 = k1
        self.b = b
        self.avgdl = avgdl
        self.vocab_size = vocab_size

    def tokenize(self, text: str) -> list[str]:
        """使用 jieba 搜索引擎模式切分中文与英文词元并过滤停用词与标点。"""
        if not text or not text.strip():
            return []
        tokens: list[str] = []
        for raw in jieba.cut_for_search(text):
            token = raw.strip().lower()
            if not token or _TOKEN_CLEAN_RE.match(token):
                continue
            if token in _STOPWORDS:
                continue
            tokens.append(token)
        return tokens

    def _token_id(self, token: str) -> int:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=4).digest()
        return int.from_bytes(digest, "big") % self.vocab_size

    def encode_document(self, text: str) -> dict[int, float]:
        """将文档文本编码为 BM25 TF 长度归一化稀疏向量。"""
        tokens = self.tokenize(text)
        if not tokens:
            # Milvus v2.4.15 不接受空稀疏向量，保留极小占位维度
            return {0: 1e-6}

        dl = len(tokens)
        counts = Counter(tokens)
        norm_len = 1.0 - self.b + self.b * (dl / max(self.avgdl, 1.0))
        vec: dict[int, float] = {}
        for token, tf in counts.items():
            weight = (tf * (self.k1 + 1.0)) / (tf + self.k1 * norm_len)
            idx = self._token_id(token)
            vec[idx] = vec.get(idx, 0.0) + float(weight)
        return vec or {0: 1e-6}

    def encode_query(self, text: str) -> dict[int, float]:
        """将查询文本编码为带中文长词加权的稀疏向量。"""
        tokens = self.tokenize(text)
        if not tokens:
            return {0: 1e-6}

        counts = Counter(tokens)
        vec: dict[int, float] = {}
        for token, tf in counts.items():
            base = 1.0 + math.log(1.0 + tf)
            length_boost = 1.25 if len(token) >= 2 and _CJK_RE.search(token) else 1.0
            idx = self._token_id(token)
            vec[idx] = vec.get(idx, 0.0) + float(base * length_boost)
        return vec or {0: 1e-6}
