from __future__ import annotations

import calendar
import ctypes
import logging
import threading
from datetime import date, datetime, time, timedelta
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Optional

from .browser_sync import BrowserWorker, LoginRequired, PageStructureChanged, SyncStopped
from .database import Database
from .parsers import normalize_name
from .paths import chrome_profile_dir, data_dir, database_path, resource_path
from .service import SyncService


COLORS = {
    "bg": "#F4F6F8",
    "surface": "#FFFFFF",
    "surface_alt": "#F8FAFC",
    "text": "#172033",
    "muted": "#667085",
    "border": "#DDE2E8",
    "accent": "#2563EB",
    "accent_hover": "#1D4ED8",
    "accent_soft": "#EAF1FF",
    "success": "#067647",
    "success_soft": "#ECFDF3",
    "warning": "#B54708",
    "warning_soft": "#FFF7E8",
    "danger": "#B42318",
}


def enable_high_dpi() -> None:
    """Enable crisp rendering on Windows before Tk creates its first window."""
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except (AttributeError, OSError, TypeError):
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except (AttributeError, OSError, TypeError):
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError, TypeError):
        pass


def _format_money(value: Optional[float]) -> str:
    return "—" if value is None else f"¥{value:.2f}"


def _format_ratio(value: Optional[float]) -> str:
    if value is None:
        return "—"
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _parse_date(value: str) -> Optional[int]:
    text = value.strip()
    if not text:
        return None
    return int(datetime.strptime(text, "%Y-%m-%d").timestamp())


def _format_time(value: Optional[int], sold: bool) -> str:
    if value is None:
        return "时间未知"
    pattern = "%Y-%m-%d" if sold else "%Y-%m-%d %H:%M"
    return datetime.fromtimestamp(value).strftime(pattern)


class DateRangeDialog:
    WEEKDAYS = ("一", "二", "三", "四", "五", "六", "日")

    def __init__(
        self,
        parent: tk.Misc,
        initial_range: tuple[Optional[int], Optional[int]],
        on_apply,
        on_cancel,
    ) -> None:
        self.parent = parent
        self.on_apply = on_apply
        self.on_cancel = on_cancel
        start_timestamp, end_timestamp = initial_range
        self.start = datetime.fromtimestamp(start_timestamp).date() if start_timestamp else None
        self.end = (
            datetime.fromtimestamp(end_timestamp - 1).date()
            if end_timestamp
            else None
        )
        anchor = self.start or date.today()
        self.visible_year = anchor.year
        self.visible_month = anchor.month

        self.window = tk.Toplevel(parent)
        self.window.title("选择时间范围")
        self.window.configure(bg=COLORS["surface"])
        self.window.resizable(False, False)
        self.window.transient(parent)
        self.window.protocol("WM_DELETE_WINDOW", self.cancel)

        shell = tk.Frame(self.window, bg=COLORS["surface"], padx=22, pady=20)
        shell.pack(fill="both", expand=True)
        tk.Label(
            shell,
            text="选择开始和结束日期",
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=("Microsoft YaHei UI", 14, "bold"),
        ).pack(anchor="w")
        tk.Label(
            shell,
            text="先点开始日期，再点结束日期；两端日期都会包含。",
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=("Microsoft YaHei UI", 9),
        ).pack(anchor="w", pady=(4, 16))

        nav = tk.Frame(shell, bg=COLORS["surface"])
        nav.pack(fill="x", pady=(0, 10))
        self._nav_button(nav, "‹", self.previous_month).pack(side="left")
        self.month_label = tk.Label(
            nav,
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=("Microsoft YaHei UI", 11, "bold"),
            width=18,
        )
        self.month_label.pack(side="left", expand=True)
        self._nav_button(nav, "›", self.next_month).pack(side="right")

        self.calendar_frame = tk.Frame(shell, bg=COLORS["surface"])
        self.calendar_frame.pack(fill="x")
        for column, label in enumerate(self.WEEKDAYS):
            tk.Label(
                self.calendar_frame,
                text=label,
                bg=COLORS["surface"],
                fg=COLORS["muted"],
                font=("Microsoft YaHei UI", 9),
                width=5,
                pady=5,
            ).grid(row=0, column=column)

        self.selection_label = tk.Label(
            shell,
            bg=COLORS["surface_alt"],
            fg=COLORS["text"],
            anchor="w",
            padx=12,
            pady=9,
            font=("Microsoft YaHei UI", 9),
        )
        self.selection_label.pack(fill="x", pady=(14, 14))

        actions = tk.Frame(shell, bg=COLORS["surface"])
        actions.pack(fill="x")
        ttk.Button(actions, text="取消", style="Secondary.TButton", command=self.cancel).pack(side="right")
        self.apply_button = ttk.Button(
            actions,
            text="使用此范围",
            style="Accent.TButton",
            command=self.apply,
        )
        self.apply_button.pack(side="right", padx=(0, 8))

        self.render()
        self.window.update_idletasks()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.window.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.window.winfo_height()) // 3)
        self.window.geometry(f"+{x}+{y}")
        self.window.grab_set()
        self.window.focus_force()

    def _nav_button(self, parent: tk.Misc, text: str, command) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            relief="flat",
            bd=0,
            bg=COLORS["surface_alt"],
            activebackground=COLORS["accent_soft"],
            fg=COLORS["text"],
            font=("Microsoft YaHei UI", 14, "bold"),
            width=3,
            cursor="hand2",
        )

    def render(self) -> None:
        for child in self.calendar_frame.grid_slaves():
            if int(child.grid_info()["row"]) > 0:
                child.destroy()
        self.month_label.configure(text=f"{self.visible_year} 年 {self.visible_month} 月")
        weeks = calendar.Calendar(firstweekday=0).monthdayscalendar(
            self.visible_year, self.visible_month
        )
        while len(weeks) < 6:
            weeks.append([0] * 7)
        today = date.today()
        for row_index, week in enumerate(weeks, start=1):
            for column, day_number in enumerate(week):
                if not day_number:
                    tk.Label(
                        self.calendar_frame,
                        text="",
                        bg=COLORS["surface"],
                        width=5,
                        pady=8,
                    ).grid(row=row_index, column=column, padx=2, pady=2)
                    continue
                value = date(self.visible_year, self.visible_month, day_number)
                bg = COLORS["surface"]
                fg = COLORS["text"]
                if self.start and self.end and self.start <= value <= self.end:
                    bg = COLORS["accent_soft"]
                if value in (self.start, self.end):
                    bg = COLORS["accent"]
                    fg = "#FFFFFF"
                relief = "solid" if value == today and value not in (self.start, self.end) else "flat"
                button = tk.Button(
                    self.calendar_frame,
                    text=str(day_number),
                    command=lambda chosen=value: self.choose(chosen),
                    relief=relief,
                    bd=1 if relief == "solid" else 0,
                    highlightthickness=0,
                    bg=bg,
                    activebackground=COLORS["accent_soft"],
                    fg=fg,
                    activeforeground=COLORS["text"],
                    font=("Microsoft YaHei UI", 9),
                    width=5,
                    pady=7,
                    cursor="hand2",
                )
                button.grid(row=row_index, column=column, padx=2, pady=2)
        if self.start and self.end:
            text_value = f"已选择：{self.start:%Y-%m-%d}  至  {self.end:%Y-%m-%d}"
            self.apply_button.configure(state="normal")
        elif self.start:
            text_value = f"开始：{self.start:%Y-%m-%d}　请再选择结束日期"
            self.apply_button.configure(state="disabled")
        else:
            text_value = "请选择开始日期"
            self.apply_button.configure(state="disabled")
        self.selection_label.configure(text=text_value)

    def choose(self, chosen: date) -> None:
        if self.start is None or self.end is not None:
            self.start = chosen
            self.end = None
        else:
            self.start, self.end = sorted((self.start, chosen))
        self.render()

    def previous_month(self) -> None:
        first = date(self.visible_year, self.visible_month, 1)
        previous = first - timedelta(days=1)
        self.visible_year, self.visible_month = previous.year, previous.month
        self.render()

    def next_month(self) -> None:
        first = date(self.visible_year, self.visible_month, 1)
        following = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
        self.visible_year, self.visible_month = following.year, following.month
        self.render()

    def apply(self) -> None:
        if self.start is None or self.end is None:
            return
        start_timestamp = int(datetime.combine(self.start, time.min).timestamp())
        end_timestamp = int(datetime.combine(self.end + timedelta(days=1), time.min).timestamp())
        self.window.destroy()
        self.on_apply((start_timestamp, end_timestamp))

    def cancel(self) -> None:
        self.window.destroy()
        self.on_cancel()


class MonoApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Mono")
        try:
            self.root.iconbitmap(default=str(resource_path("mono.ico")))
        except tk.TclError:
            pass
        self.root.geometry("1320x820")
        self.root.minsize(1040, 680)
        self.root.configure(bg=COLORS["bg"])
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        data_dir().mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            filename=data_dir() / "mono.log",
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(message)s",
            encoding="utf-8",
        )
        self.database = Database(database_path())
        repaired = self.database.repair_record_times()
        if repaired["purchases"] or repaired["sales"]:
            logging.info("Repaired record times: %s", repaired)
        self.browser = BrowserWorker(chrome_profile_dir())
        self.service = SyncService(self.database, self.browser)
        self.stop_event = threading.Event()
        self.busy = False
        self.custom_range: tuple[Optional[int], Optional[int]] = (None, None)
        self.previous_period = "全部时间"

        self._configure_style()
        self._build_ui()
        self.refresh()

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        self.root.option_add("*Font", ("Microsoft YaHei UI", 10))
        style.configure("App.TFrame", background=COLORS["bg"])
        style.configure("Surface.TFrame", background=COLORS["surface"])
        style.configure(
            "Title.TLabel",
            background=COLORS["bg"],
            foreground=COLORS["text"],
            font=("Microsoft YaHei UI", 22, "bold"),
        )
        style.configure(
            "Subtitle.TLabel",
            background=COLORS["bg"],
            foreground=COLORS["muted"],
            font=("Microsoft YaHei UI", 9),
        )
        style.configure(
            "CardLabel.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            font=("Microsoft YaHei UI", 9),
        )
        style.configure(
            "StatValue.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["text"],
            font=("Microsoft YaHei UI", 14, "bold"),
        )
        style.configure(
            "Accent.TButton",
            background=COLORS["accent"],
            foreground="#FFFFFF",
            bordercolor=COLORS["accent"],
            lightcolor=COLORS["accent"],
            darkcolor=COLORS["accent"],
            relief="flat",
            padding=(15, 9),
            font=("Microsoft YaHei UI", 9, "bold"),
        )
        style.map(
            "Accent.TButton",
            background=[("active", COLORS["accent_hover"]), ("disabled", "#A8BDE8")],
            foreground=[("disabled", "#F2F4F7")],
        )
        style.configure(
            "Secondary.TButton",
            background=COLORS["surface"],
            foreground=COLORS["text"],
            bordercolor=COLORS["border"],
            lightcolor=COLORS["surface"],
            darkcolor=COLORS["surface"],
            relief="solid",
            padding=(13, 8),
            font=("Microsoft YaHei UI", 9),
        )
        style.map(
            "Secondary.TButton",
            background=[("active", COLORS["surface_alt"]), ("disabled", "#F2F4F7")],
            foreground=[("disabled", "#98A2B3")],
        )
        style.configure(
            "Stop.TButton",
            background=COLORS["surface"],
            foreground=COLORS["danger"],
            bordercolor="#F4C7C3",
            relief="solid",
            padding=(13, 8),
        )
        style.map("Stop.TButton", background=[("active", "#FFF1F0")])
        style.configure(
            "Mono.TCombobox",
            fieldbackground=COLORS["surface"],
            background=COLORS["surface"],
            foreground=COLORS["text"],
            bordercolor=COLORS["border"],
            arrowcolor=COLORS["muted"],
            padding=(8, 7),
        )
        style.map("Mono.TCombobox", fieldbackground=[("readonly", COLORS["surface"])])
        style.configure(
            "Treeview",
            background=COLORS["surface"],
            fieldbackground=COLORS["surface"],
            foreground=COLORS["text"],
            borderwidth=0,
            rowheight=38,
            font=("Microsoft YaHei UI", 9),
        )
        style.map(
            "Treeview",
            background=[("selected", COLORS["accent_soft"])],
            foreground=[("selected", COLORS["text"])],
        )
        style.configure(
            "Treeview.Heading",
            background=COLORS["surface_alt"],
            foreground=COLORS["muted"],
            bordercolor=COLORS["border"],
            relief="flat",
            padding=(8, 10),
            font=("Microsoft YaHei UI", 9, "bold"),
        )
        style.map("Treeview.Heading", background=[("active", COLORS["surface_alt"])])

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, style="App.TFrame", padding=(26, 22, 26, 18))
        outer.pack(fill="both", expand=True)

        top = ttk.Frame(outer, style="App.TFrame")
        top.pack(fill="x")
        brand = ttk.Frame(top, style="App.TFrame")
        brand.pack(side="left")
        ttk.Label(brand, text="Mono", style="Title.TLabel").pack(anchor="w")
        ttk.Label(brand, text="BUFF 买入与 Steam 到账汇总", style="Subtitle.TLabel").pack(anchor="w", pady=(2, 0))

        actions = ttk.Frame(top, style="App.TFrame")
        actions.pack(side="right", pady=4)
        ttk.Button(
            actions,
            text="登录窗口",
            style="Secondary.TButton",
            command=self.open_login,
        ).pack(side="left", padx=(0, 8))
        self.sync_button = ttk.Button(
            actions,
            text="同步新增",
            style="Accent.TButton",
            command=lambda: self.start_sync(False),
        )
        self.sync_button.pack(side="left", padx=(0, 8))
        self.full_sync_button = ttk.Button(
            actions,
            text="完整同步",
            style="Secondary.TButton",
            command=lambda: self.start_sync(True),
        )
        self.full_sync_button.pack(side="left", padx=(0, 8))
        self.stop_button = ttk.Button(
            actions,
            text="停止",
            style="Stop.TButton",
            command=self.stop_sync,
            state="disabled",
        )
        self.stop_button.pack(side="left", padx=(0, 8))
        ttk.Button(
            actions,
            text="手动补录",
            style="Secondary.TButton",
            command=self.manual_entry,
        ).pack(side="left")

        filter_card = tk.Frame(
            outer,
            bg=COLORS["surface"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=14,
            pady=11,
        )
        filter_card.pack(fill="x", pady=(20, 14))
        tk.Label(
            filter_card,
            text="时间范围",
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=("Microsoft YaHei UI", 9, "bold"),
        ).pack(side="left", padx=(0, 10))
        self.period_var = tk.StringVar(value="全部时间")
        period = ttk.Combobox(
            filter_card,
            textvariable=self.period_var,
            values=("全部时间", "今天", "本周", "本月", "自定义"),
            state="readonly",
            width=10,
            style="Mono.TCombobox",
        )
        period.pack(side="left")
        period.bind("<<ComboboxSelected>>", lambda _event: self.period_changed())
        self.range_button = ttk.Button(
            filter_card,
            text="选择日期范围",
            style="Secondary.TButton",
            command=self.open_date_range,
        )
        self.range_button.pack(side="left", padx=(10, 0))
        self.range_text = tk.StringVar(value="显示全部记录 · 按时间从新到旧")
        tk.Label(
            filter_card,
            textvariable=self.range_text,
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=("Microsoft YaHei UI", 9),
        ).pack(side="right")

        self.stats_frame = ttk.Frame(outer, style="App.TFrame")
        self.stats_frame.pack(fill="x")
        self.stat_values: dict[str, ttk.Label] = {}
        labels = (
            ("total_cost", "总买入成本"),
            ("received", "Steam已到账"),
            ("pending_cost", "待售成本"),
            ("ratio", "总体比率"),
            ("item_count", "饰品数量"),
            ("unmatched_count", "未匹配数量"),
        )
        for column, (key, label) in enumerate(labels):
            self.stats_frame.columnconfigure(column, weight=1, uniform="stats")
            card = tk.Frame(
                self.stats_frame,
                bg=COLORS["surface"],
                highlightbackground=COLORS["border"],
                highlightthickness=1,
            )
            card.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 5, 5 if column < 5 else 0))
            box = ttk.Frame(card, style="Surface.TFrame", padding=(14, 12))
            box.pack(fill="both", expand=True)
            ttk.Label(box, text=label, style="CardLabel.TLabel").pack(anchor="w")
            value = ttk.Label(box, text="—", style="StatValue.TLabel")
            value.pack(anchor="w", pady=(5, 0))
            self.stat_values[key] = value

        table_card = tk.Frame(
            outer,
            bg=COLORS["surface"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        table_card.pack(fill="both", expand=True, pady=(14, 0))
        table_title = tk.Frame(table_card, bg=COLORS["surface"], padx=16, pady=12)
        table_title.pack(fill="x")
        tk.Label(
            table_title,
            text="交易记录",
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=("Microsoft YaHei UI", 11, "bold"),
        ).pack(side="left")
        self.count_text = tk.StringVar(value="0 条")
        tk.Label(
            table_title,
            textvariable=self.count_text,
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=("Microsoft YaHei UI", 9),
        ).pack(side="right")
        table = ttk.Frame(table_card, style="Surface.TFrame")
        table.pack(fill="both", expand=True)
        columns = ("status", "time", "name", "paid", "received", "ratio", "note")
        self.tree = ttk.Treeview(table, columns=columns, show="headings", selectmode="browse")
        headings = {
            "status": "状态",
            "time": "时间",
            "name": "名称",
            "paid": "实际支出",
            "received": "实际到账",
            "ratio": "比率",
            "note": "备注",
        }
        widths = {
            "status": 82,
            "time": 150,
            "name": 330,
            "paid": 105,
            "received": 105,
            "ratio": 82,
            "note": 230,
        }
        for key in columns:
            self.tree.heading(key, text=headings[key])
            anchor = "e" if key in ("paid", "received", "ratio") else "w"
            stretch = key in ("name", "note")
            self.tree.column(key, width=widths[key], minwidth=65, anchor=anchor, stretch=stretch)
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.tree.tag_configure("sold_even", background=COLORS["success_soft"], foreground=COLORS["text"])
        self.tree.tag_configure("sold_odd", background=COLORS["surface"], foreground=COLORS["text"])
        self.tree.tag_configure("stock_even", background=COLORS["warning_soft"], foreground=COLORS["text"])
        self.tree.tag_configure("stock_odd", background=COLORS["surface"], foreground=COLORS["text"])

        self.status_var = tk.StringVar(value="准备就绪。首次使用请先打开登录窗口。")
        tk.Label(
            outer,
            textvariable=self.status_var,
            anchor="w",
            bg=COLORS["bg"],
            fg=COLORS["muted"],
            font=("Microsoft YaHei UI", 9),
        ).pack(fill="x", pady=(10, 0))

    def _set_busy(self, value: bool) -> None:
        self.busy = value
        state = "disabled" if value else "normal"
        self.sync_button.configure(state=state)
        self.full_sync_button.configure(state=state)
        self.stop_button.configure(state="normal" if value else "disabled")

    def _background(self, work, success_message=None) -> None:
        if self.busy:
            return
        self._set_busy(True)
        self.stop_event.clear()

        def runner():
            try:
                result = work()
            except LoginRequired as error:
                self.root.after(0, lambda: messagebox.showwarning("需要重新登录", str(error)))
                self.root.after(0, lambda: self.status_var.set(str(error)))
            except SyncStopped as error:
                self.root.after(0, lambda: self.status_var.set(str(error)))
            except PageStructureChanged as error:
                self.root.after(0, lambda: messagebox.showerror("网页结构已变化", str(error)))
                self.root.after(0, lambda: self.status_var.set(str(error)))
            except Exception as error:
                logging.exception("Mono operation failed")
                message = f"操作失败：{error}"
                self.root.after(0, lambda: messagebox.showerror("Mono", message))
                self.root.after(0, lambda: self.status_var.set(message))
            else:
                self.root.after(0, self.refresh)
                if success_message:
                    self.root.after(0, lambda: self.status_var.set(success_message(result)))
            finally:
                self.root.after(0, lambda: self._set_busy(False))

        threading.Thread(target=runner, name="MonoOperation", daemon=True).start()

    def open_login(self) -> None:
        self.status_var.set("正在打开专用 Chrome 登录窗口…")
        self._background(
            self.service.open_login_pages,
            lambda _result: "登录页面已打开。完成两个网站登录后即可同步。",
        )

    def _progress(self, message: str) -> None:
        self.root.after(0, lambda: self.status_var.set(message))

    def start_sync(self, full: bool) -> None:
        mode = "完整同步" if full else "同步新增"
        self.status_var.set(f"正在开始{mode}…")

        def work():
            return self.service.sync(full=full, stop_event=self.stop_event, progress=self._progress)

        self._background(
            work,
            lambda result: (
                f"同步完成：BUFF {result['purchases']} 条，Steam {result['sales']} 条，"
                f"本次新匹配 {result['matched']} 条。"
            ),
        )

    def stop_sync(self) -> None:
        self.stop_event.set()
        self.status_var.set("正在停止，将在当前网页请求结束后退出同步…")

    def _period_range(self) -> tuple[Optional[int], Optional[int]]:
        now = datetime.now()
        period = self.period_var.get()
        if period == "今天":
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            return int(start.timestamp()), int((start + timedelta(days=1)).timestamp())
        if period == "本周":
            start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
            return int(start.timestamp()), int((start + timedelta(days=7)).timestamp())
        if period == "本月":
            start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            next_month = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
            return int(start.timestamp()), int(next_month.timestamp())
        if period == "自定义":
            return self.custom_range
        return None, None

    def period_changed(self) -> None:
        selected = self.period_var.get()
        if selected == "自定义":
            self.open_date_range()
            return
        self.previous_period = selected
        self.refresh()

    def open_date_range(self) -> None:
        old_period = self.previous_period

        def apply(selected_range: tuple[int, int]) -> None:
            self.custom_range = selected_range
            self.period_var.set("自定义")
            self.previous_period = "自定义"
            self.refresh()

        def cancel() -> None:
            if self.period_var.get() == "自定义" and self.custom_range == (None, None):
                self.period_var.set(old_period)

        DateRangeDialog(self.root, self.custom_range, apply, cancel)

    def _update_range_text(self, start: Optional[int], end: Optional[int]) -> None:
        if self.period_var.get() == "全部时间":
            self.range_text.set("显示全部记录 · 按时间从新到旧")
        elif start is not None and end is not None:
            start_date = datetime.fromtimestamp(start).strftime("%Y-%m-%d")
            end_date = datetime.fromtimestamp(end - 1).strftime("%Y-%m-%d")
            self.range_text.set(f"{start_date}  至  {end_date} · 按时间从新到旧")
        else:
            self.range_text.set("按时间从新到旧")

    def refresh(self) -> None:
        start, end = self._period_range()
        rows = self.database.summary_rows(start, end)
        stats = self.database.stats(start, end)
        self._update_range_text(start, end)
        for item in self.tree.get_children():
            self.tree.delete(item)
        for index, row in enumerate(rows):
            sold = row.received is not None
            tag = ("sold_" if sold else "stock_") + ("even" if index % 2 == 0 else "odd")
            self.tree.insert(
                "",
                "end",
                iid=str(row.purchase_id),
                values=(
                    row.status,
                    _format_time(row.record_time, sold),
                    row.name,
                    _format_money(row.paid),
                    _format_money(row.received),
                    _format_ratio(row.ratio),
                    row.note,
                ),
                tags=(tag,),
            )
        self.count_text.set(f"{len(rows)} 条")
        self.stat_values["total_cost"].configure(text=_format_money(stats["total_cost"]))
        self.stat_values["received"].configure(text=_format_money(stats["received"]))
        self.stat_values["pending_cost"].configure(text=_format_money(stats["pending_cost"]))
        self.stat_values["ratio"].configure(text=_format_ratio(stats["ratio"]))
        self.stat_values["item_count"].configure(text=str(stats["item_count"]))
        self.stat_values["unmatched_count"].configure(text=str(stats["unmatched_count"]))

    def manual_entry(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("手动补录")
        dialog.resizable(False, False)
        frame = ttk.Frame(dialog, padding=18)
        frame.pack()
        fields = [
            ("名称", "name"),
            ("BUFF实际支出", "paid"),
            ("Steam实际到账（未售出可留空）", "received"),
            ("买入日期 YYYY-MM-DD", "purchased_at"),
            ("卖出日期 YYYY-MM-DD", "sold_at"),
            ("磨损（可留空）", "wear"),
            ("BUFF订单号（可留空）", "order_id"),
            ("备注", "note"),
        ]
        variables: dict[str, tk.StringVar] = {}
        for row, (label, key) in enumerate(fields):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=4)
            variable = tk.StringVar()
            variables[key] = variable
            ttk.Entry(frame, textvariable=variable, width=38).grid(row=row, column=1, pady=4, padx=(12, 0))

        def save():
            try:
                name = variables["name"].get().strip()
                if not name:
                    raise ValueError("名称不能为空")
                paid = float(variables["paid"].get())
                received_text = variables["received"].get().strip()
                received = float(received_text) if received_text else None
                purchased_at = _parse_date(variables["purchased_at"].get())
                sold_at = _parse_date(variables["sold_at"].get())
                wear_text = variables["wear"].get().strip()
                wear = float(wear_text) if wear_text else None
                if paid < 0 or (received is not None and received < 0):
                    raise ValueError("金额不能为负数")
            except ValueError as error:
                messagebox.showwarning("无法保存", str(error), parent=dialog)
                return
            name_key = normalize_name(name)
            if self.database.possible_manual_duplicate(name_key, paid, purchased_at):
                keep = messagebox.askyesno(
                    "可能重复",
                    "发现名称、金额和日期相近的记录。是否仍然保留两条？",
                    parent=dialog,
                )
                if not keep:
                    return
            self.database.add_manual_record(
                name=name,
                name_key=name_key,
                paid=paid,
                received=received,
                purchased_at=purchased_at,
                sold_at=sold_at,
                wear=wear,
                order_id=variables["order_id"].get().strip(),
                note=variables["note"].get().strip(),
            )
            dialog.destroy()
            self.refresh()
            self.status_var.set("手动记录已保存。")

        ttk.Button(frame, text="保存", command=save).grid(row=len(fields), column=0, columnspan=2, pady=(14, 0))
        dialog.transient(self.root)
        dialog.grab_set()

    def close(self) -> None:
        self.stop_event.set()
        self.status_var.set("正在退出…")
        try:
            self.browser.close()
        finally:
            self.root.destroy()


def main() -> None:
    enable_high_dpi()
    root = tk.Tk()
    MonoApp(root)
    root.mainloop()
