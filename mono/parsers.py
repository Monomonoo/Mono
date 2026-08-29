from __future__ import annotations

import html as html_module
import re
import unicodedata
from datetime import date, datetime, time, timedelta
from typing import Any, Optional

from bs4 import BeautifulSoup


SUCCESS_STATES = {"SUCCESS", "SUCCEEDED", "FINISH", "FINISHED", "COMPLETE", "COMPLETED"}
SUCCESS_TEXT = ("购买成功", "交易成功", "已完成", "已收货", "purchase successful", "completed")
FAIL_TEXT = ("失败", "退款", "取消", "关闭", "failed", "refunded", "cancelled", "canceled")


def normalize_name(value: str) -> str:
    text = unicodedata.normalize("NFKC", html_module.unescape(str(value or "")))
    return " ".join(text.strip().lower().split())


def _first(mapping: Any, *keys: str) -> Any:
    if not isinstance(mapping, dict):
        return None
    for key in keys:
        value = mapping.get(key)
        if value not in (None, ""):
            return value
    return None


def _to_float(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _to_timestamp(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        number = int(value)
        return number // 1000 if number > 10_000_000_000 else number
    text = str(value).strip()
    if text.isdigit():
        return _to_timestamp(int(text))
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d"):
        try:
            return int(datetime.strptime(text, fmt).timestamp())
        except ValueError:
            pass
    return None


ENGLISH_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


def parse_steam_sold_timestamp(value: str, today: Optional[date] = None) -> Optional[int]:
    """Parse the day shown by Steam market history without depending on OS locale."""
    text = html_module.unescape(str(value or "")).strip()
    if not text:
        return None
    reference = today or date.today()

    chinese = re.search(
        r"(?:(?P<year>\d{4})\s*年\s*)?(?P<month>\d{1,2})\s*月\s*(?P<day>\d{1,2})\s*日?",
        text,
    )
    if chinese:
        year = int(chinese.group("year") or reference.year)
        month = int(chinese.group("month"))
        day = int(chinese.group("day"))
    else:
        day_first = re.search(
            r"(?P<day>\d{1,2})\s+(?P<month>[A-Za-z]{3,9})(?:[\s,]+(?P<year>\d{4}))?",
            text,
        )
        month_first = re.search(
            r"(?P<month>[A-Za-z]{3,9})\s+(?P<day>\d{1,2})(?:[\s,]+(?P<year>\d{4}))?",
            text,
        )
        matched = day_first or month_first
        if not matched:
            return None
        month = ENGLISH_MONTHS.get(matched.group("month").lower())
        if month is None:
            return None
        year = int(matched.group("year") or reference.year)
        day = int(matched.group("day"))

    try:
        parsed = date(year, month, day)
    except ValueError:
        return None
    # Steam normally omits the year. Around New Year, a future-looking date is
    # necessarily from the previous year.
    if not re.search(r"\d{4}", text) and parsed > reference + timedelta(days=7):
        parsed = parsed.replace(year=parsed.year - 1)
    return int(datetime.combine(parsed, time.min).timestamp())


def _is_successful_purchase(item: dict) -> bool:
    state = str(_first(item, "state", "order_state", "status") or "").upper()
    text = str(_first(item, "state_text", "status_text", "state_str", "status_name") or "").lower()
    if any(marker.lower() in text for marker in FAIL_TEXT):
        return False
    return state in SUCCESS_STATES or any(marker.lower() in text for marker in SUCCESS_TEXT)


def _goods_info(data: dict, item: dict) -> dict:
    for key in ("goods_info", "item_info", "goods", "commodity"):
        value = item.get(key)
        if isinstance(value, dict):
            return value
    goods_id = str(_first(item, "goods_id", "goodsid") or "")
    for container_key in ("goods_infos", "goods_info", "goods"):
        container = data.get(container_key)
        if isinstance(container, dict):
            candidate = container.get(goods_id) or container.get(int(goods_id)) if goods_id.isdigit() else container.get(goods_id)
            if isinstance(candidate, dict):
                return candidate
    return {}


def parse_buff_history_page(payload: dict) -> list[dict]:
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return []
    items = data.get("items")
    if not isinstance(items, list):
        return []
    parsed: list[dict] = []
    for item in items:
        if not isinstance(item, dict) or not _is_successful_purchase(item):
            continue
        asset = item.get("asset_info") if isinstance(item.get("asset_info"), dict) else {}
        goods = _goods_info(data, item)
        name = _first(
            item,
            "market_hash_name",
            "name",
            "goods_name",
        ) or _first(goods, "market_hash_name", "name", "goods_name") or _first(
            asset, "market_hash_name", "name"
        )
        source_id = _first(item, "id", "order_id", "bill_order_id", "sell_order_id")
        paid = _to_float(_first(item, "pay_amount", "actual_amount", "pay_price", "price", "amount"))
        buyer_fee = _to_float(_first(item, "buyer_fee", "pay_fee")) or 0.0
        if not name or not source_id or paid is None:
            continue
        parsed.append(
            {
                "source_id": f"buff:{source_id}",
                "name": str(name).strip(),
                "name_key": normalize_name(str(name)),
                "paid": round(paid + buyer_fee, 2),
                "purchased_at": _to_timestamp(
                    _first(
                        item,
                        "buyer_pay_time",
                        "pay_time",
                        "transact_time",
                        "created_at",
                        "create_time",
                        "created_time",
                    )
                ),
                "wear": _to_float(_first(asset, "paintwear", "wear") or _first(item, "paintwear", "wear")),
                "asset_id": str(_first(asset, "assetid", "asset_id") or _first(item, "assetid", "asset_id") or "") or None,
                "raw": item,
            }
        )
    return parsed


HOVER_PATTERN = re.compile(
    r"CreateItemHoverFromContainer\s*\(\s*g_rgAssets\s*,\s*'(history_row_\d+_\d+)_name'\s*,\s*(\d+)\s*,\s*'(\d+)'\s*,\s*'(\d+)'"
)


def _asset_descriptions(payload: dict) -> dict[str, dict]:
    result: dict[str, dict] = {}
    assets = payload.get("assets") or {}
    if not isinstance(assets, dict):
        return result
    for app_container in assets.values():
        if not isinstance(app_container, dict):
            continue
        for context_container in app_container.values():
            if not isinstance(context_container, dict):
                continue
            for asset_id, description in context_container.items():
                if isinstance(description, dict):
                    result[str(asset_id)] = description
    return result


def _money_from_text(value: str) -> Optional[float]:
    text = html_module.unescape(value or "").replace("\xa0", " ")
    matches = re.findall(r"\d[\d,]*(?:\.\d+)?", text)
    if not matches:
        return None
    try:
        return float(matches[-1].replace(",", ""))
    except ValueError:
        return None


def parse_steam_history_page(payload: dict) -> list[dict]:
    raw_html = payload.get("results_html") if isinstance(payload, dict) else ""
    if not raw_html:
        return []
    row_to_asset: dict[str, str] = {}
    for match in HOVER_PATTERN.finditer(str(payload.get("hovers") or "")):
        row_to_asset[match.group(1)] = match.group(4)
    descriptions = _asset_descriptions(payload)
    soup = BeautifulSoup(raw_html, "html.parser")
    records: list[dict] = []
    for row in soup.find_all("div", class_="market_listing_row"):
        row_id = str(row.get("id") or "")
        if not row_id.startswith("history_row_"):
            continue
        status_element = row.find("div", class_="market_listing_listed_date_combined")
        status_text = status_element.get_text(" ", strip=True) if status_element else ""
        if not any(marker in status_text.lower() for marker in ("sold", "已售出", "出售")):
            continue
        price_element = row.find("span", class_="market_listing_price")
        received = _money_from_text(price_element.get_text(" ", strip=True) if price_element else "")
        if received is None:
            continue
        asset_id = row_to_asset.get(row_id)
        description = descriptions.get(str(asset_id), {}) if asset_id else {}
        name_element = row.find(class_="market_listing_item_name") or row.find(id=f"{row_id}_name")
        name = _first(description, "market_hash_name", "name") or (
            name_element.get_text(" ", strip=True) if name_element else ""
        )
        if not name:
            continue
        records.append(
            {
                "source_id": f"steam:{row_id}",
                "name": str(name).strip(),
                "name_key": normalize_name(str(name)),
                "received": round(received, 2),
                "sold_at": parse_steam_sold_timestamp(status_text),
                "wear": None,
                "asset_id": str(asset_id) if asset_id else None,
                "raw": {"row_id": row_id, "status_text": status_text},
            }
        )
    return records
