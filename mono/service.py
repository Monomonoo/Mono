from __future__ import annotations

import threading
from typing import Callable, Optional

from .browser_sync import BrowserWorker
from .database import Database
from .matcher import match_unmatched
from .parsers import parse_buff_history_page, parse_steam_history_page


class SyncService:
    def __init__(self, database: Database, browser: BrowserWorker):
        self.database = database
        self.browser = browser

    def open_login_pages(self) -> None:
        self.browser.submit("_open_login_pages").result()

    def sync(
        self,
        *,
        full: bool,
        stop_event: threading.Event,
        progress: Optional[Callable[[str], None]] = None,
    ) -> dict:
        known_purchases = self.database.known_purchase_source_ids()
        known_sales = self.database.known_sale_source_ids()
        buff_pages = self.browser.submit(
            "_fetch_buff_pages", full, known_purchases, stop_event, progress
        ).result()
        purchases = [record for page in buff_pages for record in parse_buff_history_page(page)]
        if progress:
            progress(f"BUFF读取完成：{len(purchases)} 条成功购买记录")
        steam_pages = self.browser.submit(
            "_fetch_steam_pages", full, known_sales, stop_event, progress
        ).result()
        sales = [record for page in steam_pages for record in parse_steam_history_page(page)]
        if progress:
            progress(f"Steam读取完成：{len(sales)} 条出售记录")
        self.database.upsert_purchases(purchases)
        self.database.upsert_sales(sales)
        matched = match_unmatched(self.database)
        return {
            "purchases": len(purchases),
            "sales": len(sales),
            "matched": matched,
        }

