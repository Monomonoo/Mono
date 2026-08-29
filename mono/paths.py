from __future__ import annotations

import sys
from pathlib import Path


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_path(name: str) -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "assets" / name
    return app_root() / "assets" / name


def data_dir() -> Path:
    path = app_root() / "MonoData"
    path.mkdir(parents=True, exist_ok=True)
    return path


def database_path() -> Path:
    return data_dir() / "mono.db"


def chrome_profile_dir() -> Path:
    path = data_dir() / "ChromeProfile"
    path.mkdir(parents=True, exist_ok=True)
    return path
