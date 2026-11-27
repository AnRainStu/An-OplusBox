"""本机设置（JSON）。"""

from __future__ import annotations

import json

from .tools import data_dir

_PATH = data_dir() / "config.json"
_data: dict = {}


def load() -> dict:
    global _data
    if _data:
        return _data
    try:
        _data = json.loads(_PATH.read_text())
    except (OSError, ValueError):
        _data = {}
    return _data


def get(key: str, default=None):
    return load().get(key, default)


def set(key: str, value) -> None:
    data = load()
    data[key] = value
    _PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False))
