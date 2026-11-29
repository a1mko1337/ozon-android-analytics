import os, time, logging, re, io, urllib.parse, requests, pandas as pd
from datetime import datetime, timedelta

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
BASE_OUTPUT_DIR = os.getenv("OUTPUT_DIR", "./ozon_data")
os.makedirs(BASE_OUTPUT_DIR, exist_ok=True)

ACCOUNTS = [
    {"name": "Кабинет_1_Основной", "client_id": "1008530", "api_key": "af318acc-44e6-45dd-8900-c3e1a6dff68a", "yandex_url": "https://disk.yandex.ru/d/SqMNkVoqa_C44A", "unit_file": "ЮЭ_1кабинет.csv"},
    {"name": "Кабинет_2", "client_id": "4567325", "api_key": "1d21dfd6-1be1-485f-97db-1e79e5ec4c60", "yandex_url": "https://disk.yandex.ru/i/66RdfBfIRGwgrw", "unit_file": "ЮЭ_2кабинет.csv"}
]

BASE_URL = "https://api-seller.ozon.ru"

def safe_name(name): return re.sub(r'[\\/*?:"<>| ]', '_', name)

# Логика кластеризации
def get_cluster(wh_name):
    w = wh_name.lower()
    if any(x in w for x in ["петербург", "спб", "шушары", "колпино"]): return "Северо-Запад"
    if any(x in w for x in ["екб", "екатеринбург", "пермь", "тюмень", "челябинск"]): return "Урал"
    if any(x in w for x in ["новосибирск", "омск", "красноярск"]): return "Сибирь"
    if any(x in w for x in ["казань", "самара", "уфа", "нижний"]): return "Поволжье"
    if any(x in w for x in ["ростов", "краснодар", "адыгейск", "волгоград", "невинномысск"]): return "Юг"
    return "Центральный кластер"

class OzonEngine:
    def __init__(self, cid, key): self.headers = {"Client-Id": cid, "Api-Key": key, "Content-Type": "application/json"}
    def post(self, ep, payload):
        r = requests.post(f"{BASE_URL}{ep}", headers=self.headers, json=payload, timeout=30)
        return r.json() if r.status_code == 200 else {}
    def get_stocks(self): return self.post("/v2/analytics/stock_on_warehouses", {"limit": 1000}).get("result", {}).get("rows", [])

def run_sync():
    for acc in ACCOUNTS:
        folder = os.path.join(BASE_OUTPUT_DIR, safe_name(acc["name"]))
        os.makedirs(folder, exist_ok=True)
        
        eng = OzonEngine(acc["client_id"], acc["api_key"])
        wh_rows = eng.get_stocks()
        
        # 1. Извлекаем все уникальные склады и их кластеры
        unique_warehouses = []
        seen_wh = set()
        for r in wh_rows:
            wh = str(r.get("warehouse_name", "Склад Ozon FBO"))
            if wh not in seen_wh:
                unique_warehouses.append({"Склад": wh, "Кластер": get_cluster(wh)})
                seen_wh.add(wh)
        
        # 2. Сохраняем справочник
        pd.DataFrame(unique_warehouses).to_csv(os.path.join(folder, "Справочник_Складов.csv"), index=False, encoding="utf-8-sig")
        logging.info(f"[{acc['name']}] Справочник_Складов.csv создан. Складов: {len(unique_warehouses)}")

if __name__ == "__main__": run_sync()