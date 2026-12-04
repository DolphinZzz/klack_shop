from __future__ import annotations

from decimal import Decimal, InvalidOperation
import threading
from typing import Any

import httpx

from app.core.config import settings


class MallClientError(RuntimeError):
    """Java `/internal/agent/**` 接口返回业务错误或 HTTP 异常时抛出的结构化错误。"""

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
        payload: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.payload = payload


def _require_positive_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise MallClientError(
            f"非法的 {field_name}: 必须为正整数",
            code="INVALID_PARAM",
        )
    return value


def _format_price_param(value: Decimal | float | int | str, field_name: str) -> str:
    if isinstance(value, bool):
        raise MallClientError(f"非法的 {field_name}", code="INVALID_PARAM")
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise MallClientError(f"非法的 {field_name}", code="INVALID_PARAM") from exc
    if not dec.is_finite() or dec < Decimal("0"):
        raise MallClientError(f"非法的 {field_name}", code="INVALID_PARAM")
    return format(dec, "f")


class MallInternalClient:
    """访问 Java `/internal/agent/**` 商城数据与直购建单接口的异步 HTTP 客户端。"""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        internal_secret: str | None = None,
        timeout: float | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        resolved_base = (base_url if base_url is not None else settings.mall.base_url).rstrip("/")
        self._base_url = resolved_base
        self._internal_secret = (
            internal_secret if internal_secret is not None else settings.app.internal_secret
        )
        self._timeout = timeout if timeout is not None else settings.mall.timeout_seconds
        self._owns_client = client is None
        # trust_env=False 避免本机 127.0.0.1 内网调用被系统 HTTP 代理劫持
        self._client = client or httpx.AsyncClient(
            base_url=self._base_url,
            timeout=self._timeout,
            trust_env=False,
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        headers = {"X-Internal-Secret": self._internal_secret}
        try:
            response = await self._client.request(
                method,
                path,
                params=params,
                json=json_body,
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise MallClientError(f"内网商城接口请求失败: {exc}") from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise MallClientError(
                f"内网商城接口返回非 JSON 响应 (HTTP {response.status_code})",
                status_code=response.status_code,
            ) from exc

        if response.status_code >= 400:
            if isinstance(payload, dict):
                code = str(payload.get("code")) if payload.get("code") is not None else None
                message = str(payload.get("message") or f"内网商城接口返回 HTTP {response.status_code}")
                raise MallClientError(
                    message,
                    code=code,
                    status_code=response.status_code,
                    payload=payload,
                )
            raise MallClientError(
                f"内网商城接口返回 HTTP {response.status_code}",
                status_code=response.status_code,
                payload=payload,
            )

        if not isinstance(payload, dict) or "code" not in payload:
            raise MallClientError(
                "内网商城接口响应格式无效",
                status_code=response.status_code,
                payload=payload,
            )

        code = str(payload.get("code"))
        if code != "0000":
            message = str(payload.get("message") or f"内网商城接口返回错误码 {code}")
            raise MallClientError(
                message,
                code=code,
                status_code=response.status_code,
                payload=payload,
            )

        return payload.get("data")

    async def recommend_products(
        self,
        sort: str = "hot",
        category_id: int | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """按热销（hot）、销量（sales）或浏览量（browse）查询推荐商品。"""
        params: dict[str, Any] = {
            "sort": sort,
            "limit": _require_positive_int(limit, "limit"),
        }
        if category_id is not None:
            params["categoryId"] = _require_positive_int(category_id, "category_id")
        data = await self._request("GET", "/internal/agent/products/recommend", params=params)
        return list(data) if isinstance(data, list) else []

    async def search_products(
        self,
        keyword: str | None = None,
        category_id: int | None = None,
        min_price: Decimal | float | int | str | None = None,
        max_price: Decimal | float | int | str | None = None,
        limit: int = 6,
    ) -> list[dict[str, Any]]:
        """按关键词、分类及价格区间检索在售商品。"""
        params: dict[str, Any] = {"limit": _require_positive_int(limit, "limit")}
        if keyword is not None and keyword.strip():
            params["keyword"] = keyword.strip()
        if category_id is not None:
            params["categoryId"] = _require_positive_int(category_id, "category_id")
        if min_price is not None:
            params["minPrice"] = _format_price_param(min_price, "min_price")
        if max_price is not None:
            params["maxPrice"] = _format_price_param(max_price, "max_price")
        data = await self._request("GET", "/internal/agent/products/search", params=params)
        return list(data) if isinstance(data, list) else []

    async def list_customizable_products(
        self,
        keyword: str | None = None,
        limit: int = 6,
    ) -> list[dict[str, Any]]:
        """查询含支持键帽图案客制化 SKU 的在售商品列表。"""
        params: dict[str, Any] = {"limit": _require_positive_int(limit, "limit")}
        if keyword is not None and keyword.strip():
            params["keyword"] = keyword.strip()
        data = await self._request("GET", "/internal/agent/products/customizable", params=params)
        return list(data) if isinstance(data, list) else []

    async def get_product_detail(self, product_id: int) -> dict[str, Any]:
        """获取商品详情、秒杀状态及全量 SKU 列表。"""
        pid = _require_positive_int(product_id, "product_id")
        data = await self._request("GET", f"/internal/agent/products/{pid}")
        return dict(data) if isinstance(data, dict) else {}

    async def list_user_addresses(self, user_id: int) -> list[dict[str, Any]]:
        """获取指定用户的收货地址列表。"""
        uid = _require_positive_int(user_id, "user_id")
        data = await self._request("GET", f"/internal/agent/users/{uid}/addresses")
        return list(data) if isinstance(data, list) else []

    async def direct_create_order(
        self,
        user_id: int,
        product_id: int,
        sku_id: int,
        quantity: int,
        address_id: int,
        idempotency_key: str,
        custom_image_url: str | None = None,
        custom_remark: str | None = None,
    ) -> dict[str, Any]:
        """在人工确认后为指定用户幂等创建待支付订单（支持客制化图案与备注）。"""
        uid = _require_positive_int(user_id, "user_id")
        pid = _require_positive_int(product_id, "product_id")
        sid = _require_positive_int(sku_id, "sku_id")
        qty = _require_positive_int(quantity, "quantity")
        aid = _require_positive_int(address_id, "address_id")
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise MallClientError("幂等键不能为空", code="INVALID_PARAM")

        body: dict[str, Any] = {
            "productId": pid,
            "skuId": sid,
            "quantity": qty,
            "addressId": aid,
            "idempotencyKey": idempotency_key.strip(),
        }
        if custom_image_url is not None and custom_image_url.strip():
            body["customImageUrl"] = custom_image_url.strip()
        if custom_remark is not None and custom_remark.strip():
            body["customRemark"] = custom_remark.strip()

        data = await self._request(
            "POST",
            f"/internal/agent/users/{uid}/orders/direct-create",
            json_body=body,
        )
        return dict(data) if isinstance(data, dict) else {}


_mall_lock = threading.Lock()
_mall_client: MallInternalClient | None = None


def get_mall_client() -> MallInternalClient:
    """获取懒加载的 MallInternalClient 单例。"""
    global _mall_client
    if _mall_client is None:
        with _mall_lock:
            if _mall_client is None:
                _mall_client = MallInternalClient()
    return _mall_client


async def close_mall_client() -> None:
    """在应用停机时关闭 MallInternalClient 连接池。"""
    global _mall_client
    with _mall_lock:
        client = _mall_client
        _mall_client = None
    if client is not None:
        await client.aclose()
