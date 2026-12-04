from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Literal
import uuid

from langchain.tools import tool
from langchain_core.runnables import RunnableConfig

from app.infra.mall_client import MallClientError, get_mall_client
from app.modules.chat.schema import MAX_CUSTOM_REMARK_LENGTH


JS_SAFE_INTEGER_MAX = 9007199254740991


def pick_field(mapping: Mapping[str, Any], *keys: str, default: Any = None) -> Any:
    """按优先级从驼峰或下划线键名中取值。"""
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return default


def to_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def to_optional_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def to_js_safe_id(value: Any) -> int | str | None:
    """保留超出 JS 安全整数范围（> 2^53 - 1）的 64 位雪花 ID 为字符串，避免前端精度截断。"""
    parsed = to_optional_int(value)
    if parsed is None:
        return None
    if abs(parsed) > JS_SAFE_INTEGER_MAX:
        return str(parsed)
    return parsed


def parse_decimal(value: Any, default: str = "0.00") -> Decimal:
    if value is None or isinstance(value, bool):
        return Decimal(default)
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return Decimal(default)
    return dec if dec.is_finite() else Decimal(default)


def format_decimal(value: Any, default: str = "0.00") -> str:
    dec = parse_decimal(value, default=default).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return f"{dec:.2f}"


def format_optional_decimal(value: Any) -> str | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not dec.is_finite():
        return None
    return f"{dec.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"


def clamp_limit(limit: int, *, default: int = 5, maximum: int = 20) -> int:
    if limit <= 0:
        return default
    return min(limit, maximum)


def _extract_user_id(config: RunnableConfig | None) -> int | None:
    if not isinstance(config, Mapping):
        return None
    configurable = config.get("configurable")
    if not isinstance(configurable, Mapping):
        return None
    uid = to_optional_int(configurable.get("user_id"))
    return uid if uid is not None and uid > 0 else None


def _resolve_freight_decimal(product: Mapping[str, Any]) -> Decimal:
    is_postage = to_int(pick_field(product, "isPostage", "is_postage"), 0)
    if is_postage == 1:
        return Decimal("0.00")
    postage = parse_decimal(product.get("postage"))
    if postage <= Decimal("0"):
        return Decimal("0.00")
    return postage.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def normalize_product_summary(product: Mapping[str, Any]) -> dict[str, Any]:
    """将 Java ProductSummary 转为商城前端约定的 CsProductCardItem 结构。"""
    return {
        "id": to_js_safe_id(product.get("id")),
        "product_name": str(pick_field(product, "productName", "product_name", default="") or ""),
        "product_info": str(pick_field(product, "productInfo", "product_info", default="") or ""),
        "image": str(product.get("image") or ""),
        "cate_id": to_optional_int(pick_field(product, "cateId", "cate_id")),
        "price": format_optional_decimal(product.get("price")),
        "ot_price": format_optional_decimal(pick_field(product, "otPrice", "ot_price")),
        "stock": to_int(product.get("stock"), 0),
        "sales": to_int(product.get("sales"), 0),
        "browse": to_int(product.get("browse"), 0),
        "is_hot": to_int(pick_field(product, "isHot", "is_hot"), 0),
        "is_best": to_int(pick_field(product, "isBest", "is_best"), 0),
        "is_new": to_int(pick_field(product, "isNew", "is_new"), 0),
        "is_seckill": to_int(pick_field(product, "isSeckill", "is_seckill"), 0),
        "is_postage": to_int(pick_field(product, "isPostage", "is_postage"), 0),
        "postage": format_decimal(product.get("postage")),
        "unit_name": str(pick_field(product, "unitName", "unit_name", default="") or ""),
        "has_customizable_sku": 1
        if to_int(pick_field(product, "hasCustomizableSku", "has_customizable_sku"), 0) == 1
        else 0,
    }


def _normalize_sku(sku: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "sku_id": to_js_safe_id(pick_field(sku, "skuId", "sku_id", "id")),
        "sku": str(sku.get("sku") or ""),
        "price": format_optional_decimal(sku.get("price")),
        "ot_price": format_optional_decimal(pick_field(sku, "otPrice", "ot_price")),
        "flash_price": format_optional_decimal(pick_field(sku, "flashPrice", "flash_price")),
        "stock": to_int(sku.get("stock"), 0),
        "image": str(sku.get("image") or ""),
        "is_default": to_int(pick_field(sku, "isDefault", "is_default"), 0),
        "is_customizable": 1
        if to_int(pick_field(sku, "isCustomizable", "is_customizable"), 0) == 1
        else 0,
    }


def normalize_product_detail(detail: Mapping[str, Any]) -> dict[str, Any]:
    active_flash = bool(pick_field(detail, "activeFlashSale", "active_flash_sale", default=False))
    freight = _resolve_freight_decimal(detail)
    raw_skus = detail.get("skus")
    skus = [_normalize_sku(s) for s in raw_skus] if isinstance(raw_skus, list) else []
    summary = normalize_product_summary(detail)
    has_custom_sku = (
        1
        if summary.get("has_customizable_sku") == 1
        or any(s.get("is_customizable") == 1 for s in skus)
        else 0
    )
    summary.update(
        {
            "keyword": str(detail.get("keyword") or ""),
            "slider_image": str(pick_field(detail, "sliderImage", "slider_image", default="") or ""),
            "is_show": to_int(pick_field(detail, "isShow", "is_show"), 1),
            "is_del": to_int(pick_field(detail, "isDel", "is_del"), 0),
            "active_flash_sale": active_flash,
            "flash_sale_id": to_optional_int(pick_field(detail, "flashSaleId", "flash_sale_id")),
            "freight_price": f"{freight:.2f}",
            "desc": str(detail.get("desc") or ""),
            "has_customizable_sku": has_custom_sku,
            "skus": skus,
            "can_direct_order": not active_flash
            and to_int(pick_field(detail, "isShow", "is_show"), 1) == 1
            and to_int(pick_field(detail, "isDel", "is_del"), 0) != 1,
        }
    )
    return summary


def normalize_user_address(addr: Mapping[str, Any]) -> dict[str, Any]:
    """将 Java UserAddress 转为商城前端约定的 CsAddressOption 结构。"""
    return {
        "id": to_js_safe_id(addr.get("id")),
        "real_name": str(pick_field(addr, "realName", "real_name", default="") or ""),
        "phone": str(addr.get("phone") or ""),
        "province": str(addr.get("province") or ""),
        "city": str(addr.get("city") or ""),
        "district": str(addr.get("district") or ""),
        "detail": str(addr.get("detail") or ""),
        "full_address": str(pick_field(addr, "fullAddress", "full_address", default="") or ""),
        "post_code": str(pick_field(addr, "postCode", "post_code", default="") or ""),
        "is_default": to_int(pick_field(addr, "isDefault", "is_default"), 0),
    }


@tool
async def list_hot_and_popular_products(
    sort_by: Literal["hot", "sales", "browse"] = "hot",
    category_id: int | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    """查询咔嗒造物商城当前在售的热销、高销量或高浏览量推荐商品列表。

    Args:
        sort_by: 排序维度，支持 hot（热销）、sales（销量）、browse（浏览量）。
        category_id: 可选商品分类 ID。
        limit: 返回商品数量，默认 5。
    """
    normalized_sort = sort_by if sort_by in ("hot", "sales", "browse") else "hot"
    bounded_limit = clamp_limit(limit, default=5, maximum=20)
    effective_category_id = category_id if (category_id is not None and category_id > 0) else None
    try:
        raw_items = await get_mall_client().recommend_products(
            sort=normalized_sort,
            category_id=effective_category_id,
            limit=bounded_limit,
        )
    except MallClientError as exc:
        return {"ok": False, "message": exc.message, "products": [], "count": 0}

    products = [normalize_product_summary(item) for item in raw_items]
    return {
        "ok": True,
        "sort_by": normalized_sort,
        "products": products,
        "count": len(products),
    }


@tool
async def search_products(
    keyword: str | None = None,
    category_id: int | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    limit: int = 6,
) -> dict[str, Any]:
    """按关键词、分类 ID 与价格区间检索商城上架商品。

    Args:
        keyword: 商品名称或卖点关键词（如 键盘、机械键盘、静音红轴、鼠标、键帽）。
        category_id: 可选商品分类 ID。
        min_price: 可选最低价。
        max_price: 可选最高价（预算上限）。
        limit: 最多返回数量，默认 6。
    """
    bounded_limit = clamp_limit(limit, default=6, maximum=20)
    effective_category_id = category_id if (category_id is not None and category_id > 0) else None
    min_dec = parse_decimal(min_price, default="-1") if min_price is not None else None
    max_dec = parse_decimal(max_price, default="-1") if max_price is not None else None
    if (min_dec is not None and min_dec < Decimal("0")) or (
        max_dec is not None and max_dec < Decimal("0")
    ):
        return {"ok": False, "message": "价格区间必须为非负数字。", "products": [], "count": 0}
    try:
        raw_items = await get_mall_client().search_products(
            keyword=keyword,
            category_id=effective_category_id,
            min_price=min_dec,
            max_price=max_dec,
            limit=bounded_limit,
        )
    except MallClientError as exc:
        return {"ok": False, "message": exc.message, "products": [], "count": 0}

    products = [normalize_product_summary(item) for item in raw_items]
    return {
        "ok": True,
        "products": products,
        "count": len(products),
    }


@tool
async def list_customizable_products(
    keyword: str | None = None,
    limit: int = 6,
) -> dict[str, Any]:
    """查询当前在售且支持键帽图案客制化的商品列表。

    Args:
        keyword: 可选商品关键词（如 K80、机械键盘、键帽）。
        limit: 最多返回数量，默认 6。
    """
    bounded_limit = clamp_limit(limit, default=6, maximum=20)
    try:
        raw_items = await get_mall_client().list_customizable_products(
            keyword=keyword,
            limit=bounded_limit,
        )
    except MallClientError as exc:
        return {"ok": False, "message": exc.message, "products": [], "count": 0}

    products = []
    for item in raw_items:
        normalized = normalize_product_summary(item)
        if pick_field(item, "hasCustomizableSku", "has_customizable_sku") is None:
            normalized["has_customizable_sku"] = 1
        products.append(normalized)
    return {
        "ok": True,
        "products": products,
        "count": len(products),
    }


@tool
async def get_product_detail_and_skus(product_id: int) -> dict[str, Any]:
    """查询指定商品的详情、实时库存、全部 SKU 规格价格及是否处于限时秒杀活动。

    Args:
        product_id: 商品 ID（正整数）。
    """
    if product_id <= 0:
        return {"ok": False, "message": "商品 ID 必须为正整数。"}
    try:
        raw_detail = await get_mall_client().get_product_detail(product_id)
    except MallClientError as exc:
        return {"ok": False, "message": exc.message}

    product = normalize_product_detail(raw_detail)
    result: dict[str, Any] = {"ok": True, "product": product}
    if product["active_flash_sale"]:
        result["flash_sale_notice"] = (
            "该商品当前正在参与限时秒杀活动，暂不支持客服直接下单，请引导用户前往商品秒杀页面参与抢购。"
        )
    return result


@tool
async def list_user_addresses(config: RunnableConfig) -> dict[str, Any]:
    """读取当前已登录用户的收货地址列表（默认地址排在最前）。"""
    user_id = _extract_user_id(config)
    if user_id is None:
        return {"ok": False, "message": "当前登录用户信息缺失，请重新登录后重试。", "addresses": [], "has_address": False}
    try:
        raw_addresses = await get_mall_client().list_user_addresses(user_id)
    except MallClientError as exc:
        return {"ok": False, "message": exc.message, "addresses": [], "has_address": False}

    addresses = [normalize_user_address(addr) for addr in raw_addresses]
    if not addresses:
        return {
            "ok": True,
            "addresses": [],
            "has_address": False,
            "redirect_url": "/user/account/address",
            "message": "您当前暂无收货地址，请前往「个人中心 - 地址管理」新增收货地址后再下单。",
        }
    return {"ok": True, "addresses": addresses, "has_address": True}


async def _prepare_order_draft_impl(
    *,
    product_id: int | str,
    sku_id: int | str,
    quantity: int,
    address_id: int | str | None,
    config: RunnableConfig,
    require_customizable: bool,
    custom_remark: str = "",
) -> dict[str, Any]:
    """共享的下单草稿核验与装配实现，支持常规下单与键帽客制化下单互斥校验。"""
    product_id_int = to_optional_int(product_id)
    sku_id_int = to_optional_int(sku_id)
    if product_id_int is None or product_id_int <= 0 or sku_id_int is None or sku_id_int <= 0:
        return {"ok": False, "reason": "invalid_param", "message": "商品 ID 与规格 ID 必须为正整数。"}
    if quantity <= 0 or quantity > 99:
        return {"ok": False, "reason": "invalid_quantity", "message": "购买数量需在 1 到 99 件之间。"}

    target_address_id: int | None = None
    if address_id is not None:
        target_address_id = to_optional_int(address_id)
        if target_address_id is None or target_address_id <= 0:
            return {
                "ok": False,
                "reason": "address_not_found",
                "message": "未找到所选收货地址，请从当前账户的收货地址列表中重新选择。",
            }

    user_id = _extract_user_id(config)
    if user_id is None:
        return {"ok": False, "reason": "unauthorized", "message": "当前登录用户信息缺失，请重新登录后下单。"}

    mall = get_mall_client()
    try:
        detail = await mall.get_product_detail(product_id_int)
    except MallClientError as exc:
        return {"ok": False, "reason": "mall_error", "message": exc.message}

    is_show = to_int(pick_field(detail, "isShow", "is_show"), 1)
    is_del = to_int(pick_field(detail, "isDel", "is_del"), 0)
    if is_show != 1 or is_del == 1:
        return {"ok": False, "reason": "product_unavailable", "message": "该商品已下架或不存在，暂不支持下单。"}

    if bool(pick_field(detail, "activeFlashSale", "active_flash_sale", default=False)):
        return {
            "ok": False,
            "reason": "active_flash_sale",
            "message": "该商品当前正在参与限时秒杀活动，暂不支持客服直接下单，请前往商品秒杀页面参与抢购。",
        }

    raw_skus = detail.get("skus")
    skus = raw_skus if isinstance(raw_skus, list) else []
    matched_sku = next(
        (s for s in skus if to_optional_int(pick_field(s, "skuId", "sku_id", "id")) == sku_id_int),
        None,
    )
    if matched_sku is None:
        return {
            "ok": False,
            "reason": "sku_not_found",
            "message": f"未找到该商品的有效规格（SKU {sku_id_int}），请重新确认规格。",
        }

    sku_customizable = (
        to_int(pick_field(matched_sku, "isCustomizable", "is_customizable"), 0) == 1
    )
    if require_customizable and not sku_customizable:
        customizable_skus = [
            {
                "sku_id": to_js_safe_id(pick_field(s, "skuId", "sku_id", "id")),
                "sku": str(s.get("sku") or ""),
                "price": format_optional_decimal(s.get("price")),
                "stock": to_int(s.get("stock"), 0),
            }
            for s in skus
            if to_int(pick_field(s, "isCustomizable", "is_customizable"), 0) == 1
        ]
        if customizable_skus:
            sku_hints = "、".join(
                f"{item['sku']}（SKU {item['sku_id']}）" for item in customizable_skus
            )
            msg = (
                f"当前所选规格（{matched_sku.get('sku') or sku_id_int}）不支持键帽图案定制；"
                f"该商品支持客制化的规格有：{sku_hints}，请选择其中支持定制的规格。"
            )
        else:
            msg = f"当前所选规格（{matched_sku.get('sku') or sku_id_int}）及该商品暂不支持键帽图案定制，请重新挑选支持客制化的商品。"
        return {
            "ok": False,
            "reason": "sku_not_customizable",
            "customizable_skus": customizable_skus,
            "message": msg,
        }

    if not require_customizable and sku_customizable:
        return {
            "ok": False,
            "reason": "customizable_sku_requires_image",
            "message": "该规格为键帽客制化款，请先上传您的定制图案（或告知定制需求），我为您按定制流程创建订单。",
        }

    sku_stock = to_int(matched_sku.get("stock"), 0)
    product_stock = to_optional_int(detail.get("stock"))
    if sku_stock < quantity or (product_stock is not None and product_stock < quantity):
        return {
            "ok": False,
            "reason": "insufficient_stock",
            "message": f"当前所选规格库存不足（剩余 {sku_stock} 件），暂无法下单，建议更换规格或浏览同类热销商品。",
        }

    raw_unit_price = matched_sku.get("price")
    if raw_unit_price in (None, ""):
        raw_unit_price = detail.get("price")
    unit_price = parse_decimal(raw_unit_price, default="0.00").quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if unit_price <= Decimal("0"):
        return {"ok": False, "reason": "invalid_price", "message": "商品价格异常，暂无法下单。"}

    goods_total = (unit_price * quantity).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    freight_price = _resolve_freight_decimal(detail)
    total_pay_price = (goods_total + freight_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    try:
        raw_addresses = await mall.list_user_addresses(user_id)
    except MallClientError as exc:
        return {"ok": False, "reason": "mall_error", "message": exc.message}

    addresses = [normalize_user_address(addr) for addr in raw_addresses]
    if not addresses:
        return {
            "ok": False,
            "reason": "no_address",
            "redirect_url": "/user/account/address",
            "message": "您当前还没有收货地址，请先前往个人中心地址管理新增收货地址后再下单。",
        }

    if target_address_id is not None:
        selected_address = next(
            (addr for addr in addresses if to_optional_int(addr["id"]) == target_address_id),
            None,
        )
        if selected_address is None:
            return {
                "ok": False,
                "reason": "address_not_found",
                "available_addresses": addresses,
                "message": "未找到所选收货地址，请从当前账户的收货地址列表中重新选择。",
            }
    else:
        selected_address = next((addr for addr in addresses if addr["is_default"] == 1), addresses[0])

    resolved_product_id = to_js_safe_id(detail.get("id"))
    if resolved_product_id is None:
        resolved_product_id = to_js_safe_id(product_id_int)
    resolved_sku_id = to_js_safe_id(pick_field(matched_sku, "skuId", "sku_id", "id"))
    if resolved_sku_id is None:
        resolved_sku_id = to_js_safe_id(sku_id_int)

    draft: dict[str, Any] = {
        "draft_id": uuid.uuid4().hex,
        "product_id": resolved_product_id,
        "product_name": str(pick_field(detail, "productName", "product_name", default="") or ""),
        "product_image": str(matched_sku.get("image") or detail.get("image") or ""),
        "sku_id": resolved_sku_id,
        "sku_name": str(matched_sku.get("sku") or ""),
        "unit_price": f"{unit_price:.2f}",
        "quantity": int(quantity),
        "freight_price": f"{freight_price:.2f}",
        "total_pay_price": f"{total_pay_price:.2f}",
        "address_id": selected_address["id"],
        "receiver_name": selected_address["real_name"],
        "receiver_phone": selected_address["phone"],
        "receiver_address": selected_address["full_address"],
        "available_addresses": addresses,
    }
    if require_customizable:
        cleaned_remark = str(custom_remark or "").strip()[:MAX_CUSTOM_REMARK_LENGTH]
        draft["is_customizable"] = True
        draft["custom_image_url"] = None
        draft["custom_remark"] = cleaned_remark
        return {
            "ok": True,
            "draft": draft,
            "message": "已生成待确认客制化下单草稿（尚未创建订单，也不会扣款），请提示用户在下方确认卡片中核对商品规格、定制图案、备注、金额与收货地址后点击确认创建待支付订单；严禁声称已下单或点击即可完成支付。",
        }

    return {
        "ok": True,
        "draft": draft,
        "message": "已生成待确认下单草稿（尚未创建订单，也不会扣款），请提示用户在下方确认卡片中核对商品规格、金额与收货地址后点击确认创建待支付订单；严禁声称已下单或点击即可完成支付。",
    }


@tool
async def prepare_order_draft(
    product_id: int | str,
    sku_id: int | str,
    quantity: int = 1,
    address_id: int | str | None = None,
    *,
    config: RunnableConfig,
) -> dict[str, Any]:
    """核验库存、运费、秒杀限制与收货地址后生成待确认下单草稿，触发前端下单确认卡片。

    Args:
        product_id: 商品 ID。
        sku_id: 用户已选定的具体 SKU 规格 ID。
        quantity: 购买数量，默认 1。
        address_id: 可选收货地址 ID，不传时默认使用用户的默认收货地址。
    """
    return await _prepare_order_draft_impl(
        product_id=product_id,
        sku_id=sku_id,
        quantity=quantity,
        address_id=address_id,
        config=config,
        require_customizable=False,
    )


@tool
async def prepare_custom_order_draft(
    product_id: int | str,
    sku_id: int | str,
    quantity: int = 1,
    address_id: int | str | None = None,
    custom_remark: str = "",
    *,
    config: RunnableConfig,
) -> dict[str, Any]:
    """核验可客制化规格、库存、运费、秒杀限制与收货地址后生成待确认客制化下单草稿。

    Args:
        product_id: 商品 ID。
        sku_id: 用户已选定的支持客制化的具体 SKU 规格 ID。
        quantity: 购买数量，默认 1。
        address_id: 可选收货地址 ID，不传时默认使用用户的默认收货地址。
        custom_remark: 可选定制需求备注（最多 500 字）。
    """
    return await _prepare_order_draft_impl(
        product_id=product_id,
        sku_id=sku_id,
        quantity=quantity,
        address_id=address_id,
        config=config,
        require_customizable=True,
        custom_remark=custom_remark,
    )


# 访客仅可使用公开商品查询工具，物理屏蔽地址读取与代下单工具
GUEST_SHOPPING_TOOLS = [
    list_hot_and_popular_products,
    search_products,
    get_product_detail_and_skus,
]

SHOPPING_TOOLS = [
    list_hot_and_popular_products,
    search_products,
    get_product_detail_and_skus,
    list_user_addresses,
    prepare_order_draft,
]

# 访客在定制子图仅可浏览可定制商品与规格，禁止读取地址或生成定制订单草稿
GUEST_CUSTOM_ORDER_TOOLS = [
    list_customizable_products,
    get_product_detail_and_skus,
]

CUSTOM_ORDER_TOOLS = [
    list_customizable_products,
    get_product_detail_and_skus,
    list_user_addresses,
    prepare_custom_order_draft,
]
