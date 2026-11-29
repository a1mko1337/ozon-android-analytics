# -*- coding: utf-8 -*-
"""Общие настройки системы (settings.json). Читают сервер и все скрипты."""
import json
import os

_ROOT = os.environ.get("OZON_ROOT", os.path.dirname(os.path.abspath(__file__)))
if not os.path.isdir(_ROOT):
    _ROOT = os.path.dirname(os.path.abspath(__file__))
SETTINGS_PATH = os.path.join(_ROOT, "settings.json")

DEFAULTS = {
    "sync_days": 30,          # период выгрузки продаж (дней)
    "default_threshold": 5,   # мин. порог по умолчанию (шт)
    "label_workers": 3,       # потоки скачивания этикеток
    "rotation_days": 30       # ротация: хранить отчёты/этикетки N дней
}


def load_settings():
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        result = dict(DEFAULTS)
        for k in DEFAULTS:
            try:
                result[k] = int(data.get(k, DEFAULTS[k]))
            except (TypeError, ValueError):
                result[k] = DEFAULTS[k]
        return result
    except Exception:
        return dict(DEFAULTS)


def save_settings(patch):
    current = load_settings()
    for k in DEFAULTS:
        if k in patch:
            try:
                current[k] = int(patch[k])
            except (TypeError, ValueError):
                pass
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(current, f, ensure_ascii=False, indent=2)
    return current


def get(key):
    return load_settings().get(key, DEFAULTS.get(key))
