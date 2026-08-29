from __future__ import annotations

import json
import queue
import threading
from concurrent.futures import Future
from pathlib import Path
from typing import Callable, Optional

from playwright.sync_api import BrowserContext, Page, sync_playwright


BUFF_HISTORY_PAGE = "https://buff.163.com/market/buy_order/history?game=csgo"
BUFF_HISTORY_API = "https://buff.163.com/api/market/buy_order/history"
STEAM_HISTORY_PAGE = "https://steamcommunity.com/market/#myhistory"
STEAM_HISTORY_API = "https://steamcommunity.com/market/myhistory/render/"


class LoginRequired(RuntimeError):
    pass


class SyncStopped(RuntimeError):
    pass


class PageStructureChanged(RuntimeError):
    pass


class BrowserWorker:
    def __init__(self, profile_dir: Path):
        self.profile_dir = Path(profile_dir)
        self._queue: queue.Queue = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._start_error: Optional[BaseException] = None
        self._context: Optional[BrowserContext] = None
        self._buff_page: Optional[Page] = None
        self._steam_page: Optional[Page] = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._ready.clear()
        self._start_error = None
        self._thread = threading.Thread(target=self._run, name="MonoBrowser", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=30)
        if self._start_error:
            raise RuntimeError(str(self._start_error)) from self._start_error
        if not self._ready.is_set():
            raise RuntimeError("Chrome 启动超时")

    def _run(self) -> None:
        try:
            with sync_playwright() as playwright:
                self._context = playwright.chromium.launch_persistent_context(
                    str(self.profile_dir),
                    channel="chrome",
                    headless=False,
                    no_viewport=True,
                    args=["--start-maximized"],
                )
                self._ready.set()
                while True:
                    task = self._queue.get()
                    if task is None:
                        break
                    future, method_name, args, kwargs = task
                    if future.cancelled():
                        continue
                    try:
                        result = getattr(self, method_name)(*args, **kwargs)
                    except BaseException as error:
                        future.set_exception(error)
                    else:
                        future.set_result(result)
                if self._context:
                    self._context.close()
        except BaseException as error:
            self._start_error = error
            self._ready.set()

    def submit(self, method_name: str, *args, **kwargs) -> Future:
        self.start()
        future: Future = Future()
        self._queue.put((future, method_name, args, kwargs))
        return future

    def close(self) -> None:
        if self._thread and self._thread.is_alive():
            self._queue.put(None)
            self._thread.join(timeout=8)

    def _page_for(self, platform: str) -> Page:
        assert self._context is not None
        current = self._buff_page if platform == "buff" else self._steam_page
        if current and not current.is_closed():
            return current
        page = self._context.new_page()
        if platform == "buff":
            self._buff_page = page
        else:
            self._steam_page = page
        return page

    def _open_login_pages(self) -> None:
        buff = self._page_for("buff")
        steam = self._page_for("steam")
        buff.goto(BUFF_HISTORY_PAGE, wait_until="domcontentloaded", timeout=45_000)
        steam.goto(STEAM_HISTORY_PAGE, wait_until="domcontentloaded", timeout=45_000)
        buff.bring_to_front()

    @staticmethod
    def _same_origin_json(page: Page, url: str, referer: str) -> dict:
        result = page.evaluate(
            """
            async ({url, referer}) => {
                const response = await fetch(url, {
                    method: 'GET',
                    credentials: 'include',
                    headers: {
                        'Accept': 'application/json, text/javascript, */*; q=0.01',
                        'X-Requested-With': 'XMLHttpRequest',
                        'Referer': referer
                    }
                });
                return {
                    status: response.status,
                    contentType: response.headers.get('content-type') || '',
                    text: await response.text()
                };
            }
            """,
            {"url": url, "referer": referer},
        )
        status = int(result.get("status") or 0)
        text = str(result.get("text") or "")
        content_type = str(result.get("contentType") or "")
        if status in (401, 403) or "text/html" in content_type.lower() or text.lstrip().lower().startswith("<!doctype"):
            raise LoginRequired("登录已失效，请在专用 Chrome 窗口重新登录")
        if status != 200:
            raise RuntimeError(f"网页后台请求失败：HTTP {status}")
        try:
            return json.loads(text)
        except json.JSONDecodeError as error:
            raise PageStructureChanged("网页返回的内容已经变化，需要更新 Mono") from error

    def _ensure_origin(self, platform: str) -> Page:
        page = self._page_for(platform)
        expected = "buff.163.com" if platform == "buff" else "steamcommunity.com"
        target = BUFF_HISTORY_PAGE if platform == "buff" else STEAM_HISTORY_PAGE
        if expected not in page.url:
            page.goto(target, wait_until="domcontentloaded", timeout=45_000)
        return page

    def _fetch_buff_pages(
        self,
        full: bool,
        known_ids: set[str],
        stop_event: threading.Event,
        progress: Optional[Callable[[str], None]],
    ) -> list[dict]:
        page = self._ensure_origin("buff")
        output: list[dict] = []
        page_num = 1
        page_size = 100
        while True:
            if stop_event.is_set():
                raise SyncStopped("同步已停止")
            if progress:
                progress(f"正在读取 BUFF 第 {page_num} 页…")
            url = f"{BUFF_HISTORY_API}?game=csgo&page_num={page_num}&page_size={page_size}"
            payload = self._same_origin_json(page, url, BUFF_HISTORY_PAGE)
            if payload.get("code") not in (None, "OK"):
                message = payload.get("error") or payload.get("msg") or payload.get("code")
                if any(word in str(message).lower() for word in ("login", "登录", "auth")):
                    raise LoginRequired("BUFF 登录已失效，请重新登录")
                raise RuntimeError(f"BUFF 返回错误：{message}")
            data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
            items = data.get("items") if isinstance(data.get("items"), list) else []
            output.append(payload)
            raw_ids = {
                f"buff:{item.get('id') or item.get('order_id') or item.get('bill_order_id')}"
                for item in items
                if isinstance(item, dict) and (item.get("id") or item.get("order_id") or item.get("bill_order_id"))
            }
            if not full and raw_ids & known_ids:
                break
            total_page = int(data.get("total_page") or 0)
            total_count = int(data.get("total_count") or 0)
            if not items or (total_page and page_num >= total_page) or (total_count and page_num * page_size >= total_count) or len(items) < page_size:
                break
            page_num += 1
        return output

    def _fetch_steam_pages(
        self,
        full: bool,
        known_ids: set[str],
        stop_event: threading.Event,
        progress: Optional[Callable[[str], None]],
    ) -> list[dict]:
        page = self._ensure_origin("steam")
        output: list[dict] = []
        start = 0
        count = 100
        while True:
            if stop_event.is_set():
                raise SyncStopped("同步已停止")
            if progress:
                progress(f"正在读取 Steam 第 {start // count + 1} 页…")
            url = f"{STEAM_HISTORY_API}?query=&start={start}&count={count}&appid=730&contextid=2"
            payload = self._same_origin_json(page, url, STEAM_HISTORY_PAGE)
            if not payload.get("success"):
                message = payload.get("message") or "Steam 未返回市场历史"
                if any(word in str(message).lower() for word in ("login", "sign", "登录")):
                    raise LoginRequired("Steam 登录已失效，请重新登录")
                raise RuntimeError(str(message))
            output.append(payload)
            html = str(payload.get("results_html") or "")
            raw_ids = {f"steam:{item}" for item in __import__("re").findall(r'id=["\'](history_row_\d+_\d+)["\']', html)}
            if not full and raw_ids & known_ids:
                break
            total_count = int(payload.get("total_count") or 0)
            if not html or (total_count and start + count >= total_count):
                break
            start += count
        return output

