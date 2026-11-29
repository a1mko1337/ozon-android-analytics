# -*- coding: utf-8 -*-
"""Единый источник API-ключей Ozon. Все скрипты и сервер читают keys.json."""
import json
import os

_ROOT = r"C:\Ozon_Analytics"
if not os.path.isdir(_ROOT):
    _ROOT = os.path.dirname(os.path.abspath(__file__))
KEYS_PATH = os.path.join(_ROOT, "keys.json")

DEFAULT_KEYS = {
    "cab_1": {
        "name": "Кабинет_1_Основной",
        "client_id": "0",
        "api_key": "PLACEHOLDER"
    },
    "cab_2": {
        "name": "Кабинет_2",
        "client_id": "0",
        "api_key": "PLACEHOLDER"
    }
}


def load_keys():
    """Читает keys.json; при любой ошибке — возвращает значения по умолчанию."""
    try:
        with open(KEYS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        result = {}
        for cid in ("cab_1", "cab_2"):
            entry = data.get(cid) or {}
            result[cid] = {
                "name": entry.get("name") or DEFAULT_KEYS[cid]["name"],
                "client_id": str(entry.get("client_id") or DEFAULT_KEYS[cid]["client_id"]),
                "api_key": str(entry.get("api_key") or DEFAULT_KEYS[cid]["api_key"]),
            }
        return result
    except Exception:
        return json.loads(json.dumps(DEFAULT_KEYS))


def save_keys(data):
    """Сохраняет ключи в keys.json (перезаписывает файл целиком)."""
    current = load_keys()
    for cid in ("cab_1", "cab_2"):
        if cid in data and isinstance(data[cid], dict):
            if data[cid].get("client_id"):
                current[cid]["client_id"] = str(data[cid]["client_id"]).strip()
            if data[cid].get("api_key"):
                current[cid]["api_key"] = str(data[cid]["api_key"]).strip()
    # Автобэкап предыдущей версии
    try:
        if os.path.exists(KEYS_PATH):
            with open(KEYS_PATH, "r", encoding="utf-8") as f_old:
                prev = f_old.read()
            with open(KEYS_PATH + ".bak", "w", encoding="utf-8") as f_bak:
                f_bak.write(prev)
    except Exception:
        pass
    with open(KEYS_PATH, "w", encoding="utf-8") as f:
        json.dump(current, f, ensure_ascii=False, indent=2)
    return current


def get_cabinet(cid):
    """Возвращает {client_id, api_key} для кабинета cab_1/cab_2."""
    k = load_keys()[cid]
    return {"client_id": k["client_id"], "api_key": k["api_key"]}
