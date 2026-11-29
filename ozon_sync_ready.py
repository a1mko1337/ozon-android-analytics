import os
import time
import logging
import re
import io
import urllib.parse
from datetime import datetime, timedelta
from typing import Dict, List, Any, Tuple

import requests
import pandas as pd


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler()]
)

BASE_OUTPUT_DIR = os.getenv("OUTPUT_DIR", "./ozon_data")
os.makedirs(BASE_OUTPUT_DIR, exist_ok=True)

YANDEX_DISK_URL_CAB1 = "https://disk.yandex.ru/d/SqMNkVoqa_C44A"
YANDEX_DISK_URL_CAB2 = "https://disk.yandex.ru/i/66RdfBfIRGwgrw"

ACCOUNTS = [
    {
        "name": "Кабинет_1_Основной",
        "client_id": os.getenv("OZON_CLIENT_ID_2", "1008530"),
        "api_key": os.getenv("OZON_API_KEY_2", "af318acc-44e6-45dd-8900-c3e1a6dff68a"),
        "yandex_disk_url": YANDEX_DISK_URL_CAB1,
        "unit_filename": "ЮЭ_1кабинет.csv"
    },
    {
        "name": "Кабинет_2",
        "client_id": os.getenv("OZON_CLIENT_ID_1", "4567325"),
        "api_key": os.getenv("OZON_API_KEY_1", "1d21dfd6-1be1-485f-97db-1e79e5ec4c60"),
        "yandex_disk_url": YANDEX_DISK_URL_CAB2,
        "unit_filename": "ЮЭ_2кабинет.csv"
    }
]

BASE_URL = "https://api-seller.ozon.ru"


def get_month_dates() -> Tuple[str, str]:
    now_dt = datetime.now()
    yesterday = now_dt - timedelta(days=1)
    since_dt = yesterday - timedelta(days=30)
    return since_dt.strftime("%Y-%m-%d"), yesterday.strftime("%Y-%m-%d")


def safe_folder_name(name: str) -> str:
    return re.sub(r'[\\/*?:"<>| ]', '_', name)


def to_float(v: Any) -> float:
    try:
        if isinstance(v, dict):
            v = v.get("amount") or v.get("price") or 0
        return float(str(v).replace(",", ".").replace(" ", ""))
    except Exception:
        return 0.0


def fetch_yandex_disk_unit_economics(public_url: str, output_path: str):
    logging.info(f"Загрузка Юнит-экономики с Яндекс Диска ({public_url})...")
    try:
        info_api = f"https://cloud-api.yandex.net/v1/disk/public/resources?public_key={urllib.parse.quote(public_url)}"
        res_info = requests.get(info_api, timeout=25)
        file_download_url = None

        if res_info.status_code == 200:
            file_download_url = res_info.json().get("file")

        if not file_download_url:
            dl_api = f"https://cloud-api.yandex.net/v1/disk/public/resources/download?public_key={urllib.parse.quote(public_url)}"
            res_dl = requests.get(dl_api, timeout=25)
            if res_dl.status_code == 200:
                file_download_url = res_dl.json().get("href")

        if not file_download_url:
            logging.error(f"Не удалось получить ссылку на скачивание для: {public_url}")
            return

        file_bytes = requests.get(file_download_url, timeout=50).content
        excel_book = pd.ExcelFile(io.BytesIO(file_bytes))

        sheet_target = next((s for s in excel_book.sheet_names if "юнит" in s.lower()), None)
        if not sheet_target:
            sheet_target = excel_book.sheet_names[0]
            logging.warning(f"Лист 'Юнит-экономика' не найден, взят первый лист: '{sheet_target}'")

        df_sheet = pd.read_excel(excel_book, sheet_name=sheet_target, header=1)
        target_cols = ["Поставщик", "Артикул", "Наименование товара", "Себестоимость товара, руб"]
        found_cols = [c for c in target_cols if c in df_sheet.columns]

        if len(found_cols) < 4:
            df_sheet = pd.read_excel(excel_book, sheet_name=sheet_target, header=0)
            found_cols = [c for c in target_cols if c in df_sheet.columns]

        if len(found_cols) == 4:
            df_unit = df_sheet[target_cols].dropna(subset=["Артикул"]).copy()
            df_unit["Артикул"] = df_unit["Артикул"].astype(str).str.strip()
            df_unit = df_unit[df_unit["Артикул"] != ""]
            df_unit.to_csv(output_path, index=False, encoding="utf-8-sig")
            logging.info(f"Успешно сохранен файл '{output_path}' ({len(df_unit)} товаров)")
        else:
            logging.warning(f"Не все столбцы найдены на листе '{sheet_target}'. Найдено: {found_cols}")

    except Exception as e:
        logging.error(f"Сбой загрузки с Яндекс Диска ({public_url}): {e}")


class OzonMasterEngine:
    def __init__(self, name: str, client_id: str, api_key: str):
        self.name = name
        self.headers = {
            "Client-Id": str(client_id).strip(),
            "Api-Key": str(api_key).strip(),
            "Content-Type": "application/json"
        }

    def _post(self, endpoint: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{BASE_URL}{endpoint}"

        for attempt in range(5):
            try:
                resp = requests.post(url, headers=self.headers, json=payload, timeout=45)

                if resp.status_code == 200:
                    return resp.json()

                if resp.status_code == 429:
                    wait_sec = 2 + attempt * 2
                    logging.warning(
                        f"[{self.name}] Rate limit Ozon API {endpoint}. Пауза {wait_sec} сек..."
                    )
                    time.sleep(wait_sec)
                    continue

                logging.error(
                    f"[{self.name}] Ошибка Ozon API {endpoint}: "
                    f"HTTP {resp.status_code}; ответ: {resp.text[:1000]}"
                )
                return {}

            except Exception as e:
                logging.error(f"[{self.name}] Исключение при запросе {endpoint}: {e}")
                time.sleep(2)

        return {}

    def fetch_fbo_postings_sales(self, date_from: str, date_to: str) -> List[Dict[str, Any]]:
        """
        Рабочая загрузка FBO-постингов:
        - endpoint /v3/posting/fbo/list
        - postings читаются из корня ответа
        - пагинация через cursor
        - limit максимум 100
        """
        all_postings: List[Dict[str, Any]] = []
        limit = 100

        since = f"{date_from}T00:00:00.000Z"
        to = f"{date_to}T23:59:59.999Z"

        statuses = [
            "",
            "delivered",
            "awaiting_packaging",
            "awaiting_deliver",
            "delivering",
            "cancelled"
        ]

        seen_posting_numbers = set()

        for status in statuses:
            cursor = ""

            while True:
                filter_block = {
                    "since": since,
                    "to": to
                }

                if status:
                    filter_block["status"] = status

                payload = {
                    "dir": "ASC",
                    "filter": filter_block,
                    "limit": limit,
                    "with": {
                        "analytics_data": True,
                        "financial_data": True
                    }
                }

                if cursor:
                    payload["cursor"] = cursor

                res = self._post("/v3/posting/fbo/list", payload)

                result = res.get("result") or {}

                postings = (
                    res.get("postings")
                    or result.get("postings")
                    or []
                )

                has_next = bool(res.get("has_next") or result.get("has_next"))
                next_cursor = str(res.get("cursor") or result.get("cursor") or "")

                if not postings:
                    break

                for p in postings:
                    posting_number = str(p.get("posting_number") or p.get("order_number") or "")
                    if posting_number and posting_number in seen_posting_numbers:
                        continue

                    if posting_number:
                        seen_posting_numbers.add(posting_number)

                    all_postings.append(p)

                if not has_next or not next_cursor:
                    break

                cursor = next_cursor
                time.sleep(0.25)

            if all_postings and status == "":
                break

        logging.info(f"[{self.name}] FBO-постингов продаж получено: {len(all_postings)}")

        if all_postings:
            sample = all_postings[0]
            logging.info(f"[{self.name}] Пример posting FBO keys: {list(sample.keys())}")
            logging.info(f"[{self.name}] Пример analytics_data FBO: {sample.get('analytics_data')}")
            logging.info(f"[{self.name}] Пример первого товара FBO: {(sample.get('products') or [{}])[0]}")

        return all_postings

    def fetch_returns_and_cancels(self) -> List[Dict[str, Any]]:
        all_returns = []
        last_id = 0
        limit = 100

        for _ in range(30):
            payload: Dict[str, Any] = {"limit": limit}
            if last_id:
                payload["last_id"] = last_id

            res = self._post("/v1/returns/list", payload)
            items = res.get("returns") or []

            if not items:
                break

            all_returns.extend(items)
            last_id = items[-1].get("id", 0)

            if len(items) < limit:
                break

            time.sleep(0.2)

        logging.info(f"[{self.name}] Записей отмен/возвратов получено: {len(all_returns)}")
        return all_returns

    def fetch_product_catalog_map(self) -> Tuple[Dict[str, str], Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
        logging.info(f"[{self.name}] Запрос каталога всех товаров на Ozon...")
        sku_to_article: Dict[str, str] = {}
        fbo_report_map: Dict[str, Dict[str, Any]] = {}
        all_products_raw: List[Dict[str, Any]] = []

        rep_res = self._post("/v1/report/products/create", {"language": "DEFAULT"})
        code = (rep_res.get("result") or {}).get("code")

        if not code:
            return sku_to_article, fbo_report_map, all_products_raw

        file_url = None

        for _ in range(15):
            time.sleep(2)
            info = self._post("/v1/report/info", {"code": code})

            if (info.get("result") or {}).get("status") == "success":
                file_url = (info.get("result") or {}).get("file")
                break

        if file_url:
            try:
                content = requests.get(file_url, timeout=30).content
                df = None

                for sep in [";", ",", "\t"]:
                    try:
                        temp = pd.read_csv(io.BytesIO(content), sep=sep)
                        if len(temp.columns) > 3:
                            df = temp
                            break
                    except Exception:
                        continue

                if df is not None:
                    art_col = next((c for c in df.columns if "артикул" in str(c).lower() or "offer_id" in str(c).lower()), None)
                    sku_col = next((c for c in df.columns if "sku" in str(c).lower()), None)
                    p_id_col = next((c for c in df.columns if "product id" in str(c).lower() or "product_id" in str(c).lower()), None)
                    fbo_col = next((c for c in df.columns if "fbo" in str(c).lower() and "доступно" in str(c).lower()), None)
                    res_col = next((c for c in df.columns if "зарезерв" in str(c).lower()), None)
                    name_col = next((c for c in df.columns if "название" in str(c).lower() or "наименование" in str(c).lower()), None)

                    if art_col:
                        for _, row in df.iterrows():
                            art = str(row[art_col]).strip()
                            name_val = str(row[name_col]) if name_col else ""
                            fbo_qty = int(to_float(row[fbo_col])) if fbo_col else 0
                            res_qty = int(to_float(row[res_col])) if res_col else 0

                            sku_val = ""

                            if sku_col and pd.notna(row[sku_col]):
                                sku_val = str(int(to_float(row[sku_col])))
                                sku_to_article[sku_val] = art

                            if p_id_col and pd.notna(row[p_id_col]):
                                pid_val = str(int(to_float(row[p_id_col])))
                                sku_to_article[pid_val] = art
                                if not sku_val:
                                    sku_val = pid_val

                            sku_to_article[art] = art

                            fbo_report_map[art] = {
                                "sku": sku_val or art,
                                "name": name_val,
                                "fbo_available": fbo_qty,
                                "reserved": res_qty
                            }

                            all_products_raw.append({
                                "SKU": sku_val or art,
                                "Артикул": art,
                                "Наименование": name_val,
                                "Количество": fbo_qty + res_qty
                            })

                logging.info(f"[{self.name}] Всего товаров на Ozon получено: {len(all_products_raw)}")

            except Exception as e:
                logging.error(f"[{self.name}] Ошибка разбора каталога товаров: {e}")

        return sku_to_article, fbo_report_map, all_products_raw

    def fetch_warehouse_stocks(self) -> List[Dict[str, Any]]:
        res = self._post("/v2/analytics/stock_on_warehouses", {"limit": 1000})
        rows = (res.get("result") or {}).get("rows") or []
        logging.info(f"[{self.name}] Строк складских остатков: {len(rows)}")
        return rows


def define_cluster_by_warehouse(warehouse_name: str) -> str:
    w = (warehouse_name or "").lower()

    if any(x in w for x in ["санкт", "петербург", "спб", "shushary", "бугры", "северо"]):
        return "Северо-Западный кластер"

    if any(x in w for x in ["екатерин", "свердлов", "берез", "урал"]):
        return "Уральский кластер"

    if any(x in w for x in ["казан", "самар", "нижн", "поволж"]):
        return "Поволжский кластер"

    if any(x in w for x in ["новосибир", "краснояр", "сибир"]):
        return "Сибирский кластер"

    if any(x in w for x in ["ростов", "краснодар", "южн"]):
        return "Южный кластер"

    if any(x in w for x in ["моск", "пушкино", "хоругвино", "домодед", "централ", "твер"]):
        return "Центральный кластер"

    return "Кластер не определён"


def extract_warehouse_from_any(obj: Any) -> str:
    if isinstance(obj, dict):
        preferred_keys = [
            "warehouse_name",
            "warehouse",
            "delivery_warehouse_name",
            "fulfillment_warehouse",
            "storage_warehouse_name",
            "warehouse_from",
            "place_name"
        ]

        for k in preferred_keys:
            v = obj.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()

        for k, v in obj.items():
            kl = str(k).lower()
            if "warehouse" in kl or "склад" in kl:
                if isinstance(v, str) and v.strip():
                    return v.strip()
                if isinstance(v, dict):
                    name = v.get("name") or v.get("warehouse_name")
                    if isinstance(name, str) and name.strip():
                        return name.strip()

        for v in obj.values():
            found = extract_warehouse_from_any(v)
            if found:
                return found

    elif isinstance(obj, list):
        for item in obj:
            found = extract_warehouse_from_any(item)
            if found:
                return found

    return ""


def extract_cluster_from_any(obj: Any) -> str:
    if isinstance(obj, dict):
        preferred_keys = [
            "cluster_from",
            "cluster_to",
            "warehouse_cluster",
            "delivery_region",
            "region",
            "city"
        ]

        for k in preferred_keys:
            v = obj.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()

        for k, v in obj.items():
            kl = str(k).lower()
            if "cluster" in kl or "region" in kl:
                if isinstance(v, str) and v.strip():
                    return v.strip()
                if isinstance(v, dict):
                    name = v.get("name")
                    if isinstance(name, str) and name.strip():
                        return name.strip()

        for v in obj.values():
            found = extract_cluster_from_any(v)
            if found:
                return found

    elif isinstance(obj, list):
        for item in obj:
            found = extract_cluster_from_any(item)
            if found:
                return found

    return ""


def parse_fbo_postings_sales(postings: List[Dict[str, Any]], sku_to_article: Dict[str, str]):
    sales = []

    for posting in postings:
        status = posting.get("status") or ""

        if status == "cancelled":
            continue

        posting_number = str(posting.get("posting_number") or "")
        order_number = str(posting.get("order_number") or "")
        order_id = str(posting.get("order_id") or "")

        date_raw = (
            posting.get("in_process_at")
            or posting.get("shipment_date")
            or posting.get("created_at")
            or posting.get("delivering_date")
            or ""
        )[:10]

        warehouse_name = extract_warehouse_from_any(posting)
        if not warehouse_name:
            warehouse_name = "Склад не передан API Ozon"

        cluster_name = extract_cluster_from_any(posting)
        if not cluster_name:
            cluster_name = define_cluster_by_warehouse(warehouse_name)
            if cluster_name == "Кластер не определён":
                cluster_name = "Кластер не передан API Ozon"

        products = posting.get("products") or []
        financial = posting.get("financial_data") or {}
        financial_products = financial.get("products") or []

        price_by_sku = {}
        for fp in financial_products:
            fp_sku = str(fp.get("product_id") or fp.get("sku") or "").strip()
            price_by_sku[fp_sku] = to_float(fp.get("price") or fp.get("old_price") or 0)

        for prod in products:
            raw_sku = str(prod.get("sku") or "").strip()
            offer_id = str(prod.get("offer_id") or "").strip()
            article_vendor = offer_id or sku_to_article.get(raw_sku, raw_sku)

            qty = int(prod.get("quantity") or 1)

            price = to_float(prod.get("price") or 0)
            if price <= 0:
                price = price_by_sku.get(raw_sku, 0.0)

            revenue = round(price * qty, 2)

            sales.append({
                "Дата_заказа": date_raw,
                "Номер отправления": posting_number,
                "Номер_отправления": posting_number,
                "Номер_заказа": order_number,
                "ID_заказа": order_id,
                "Артикул": article_vendor,
                "SKU": raw_sku,
                "Наименование": prod.get("name") or "",
                "Кластер": cluster_name,
                "Склад": warehouse_name,
                "Склад_отгрузки": warehouse_name,
                "Регион_доставки": cluster_name,
                "Кластер_доставки": cluster_name,
                "Статус": status or "delivered",
                "Статус_текст": "Доставлен",
                "Количество": qty,
                "Цена_за_шт": round(price, 2),
                "Выручка": revenue
            })

    return sales


def parse_cancels(raw_returns: List[Dict[str, Any]], sku_to_article: Dict[str, str]):
    cancels = []

    for r in raw_returns:
        prod = r.get("product") or {}
        place = r.get("place") or r.get("target_place") or {}
        logistic = r.get("logistic") or {}
        posting = r.get("posting") or {}
        order = r.get("order") or {}
        related_posting = r.get("related_posting") or {}

        posting_number = (
            r.get("posting_number")
            or r.get("posting_number_fbo")
            or r.get("posting_number_fbs")
            or r.get("order_number")
            or posting.get("posting_number")
            or posting.get("number")
            or posting.get("posting_number_fbo")
            or logistic.get("posting_number")
            or logistic.get("order_number")
            or logistic.get("posting_number_fbo")
            or order.get("posting_number")
            or order.get("order_number")
            or related_posting.get("posting_number")
            or related_posting.get("number")
            or ""
        )

        posting_number = str(posting_number)

        wh_name = place.get("name") or "Склад Ozon"

        addr = place.get("address") or ""
        cluster = "Центральный"

        if "Свердловск" in addr or "Березов" in wh_name:
            cluster = "Урал"
        elif "Петербург" in addr or "СПБ" in wh_name:
            cluster = "Северо-Запад"

        raw_sku = str(prod.get("sku") or prod.get("product_id") or "").strip()
        raw_offer = str(prod.get("offer_id") or "").strip()

        article_vendor = raw_offer or sku_to_article.get(raw_sku, raw_sku)

        reason = r.get("return_reason_name") or "Покупатель отменил заказ"
        date_raw = (
            logistic.get("return_date")
            or logistic.get("created_at")
            or r.get("created_at")
            or r.get("returned_at")
            or datetime.now().strftime("%Y-%m-%d")
        )[:10]

        price_val = to_float(prod.get("price", {}).get("price", 0.0))
        qty = int(prod.get("quantity", 1) or 1)

        cancels.append({
            "Дата_отмены": date_raw,
            "Номер отправления": posting_number,
            "Номер_отправления": posting_number,
            "Артикул": article_vendor,
            "SKU": raw_sku,
            "Наименование": str(prod.get("name") or ""),
            "Кластер": cluster,
            "Склад": wh_name,
            "Тип_события": str(r.get("type") or "Отмена"),
            "Статус": "cancelled",
            "Статус_текст": "Отменён",
            "Причина_отмены": reason,
            "Количество_отмен": qty,
            "Упущенная_выручка": round(price_val * qty, 2)
        })

    return cancels


def normalize_sales_columns(sales: List[Dict[str, Any]]) -> pd.DataFrame:
    columns = [
        "Дата_заказа",
        "Номер отправления",
        "Номер_отправления",
        "Номер_заказа",
        "ID_заказа",
        "Артикул",
        "SKU",
        "Наименование",
        "Кластер",
        "Склад",
        "Склад_отгрузки",
        "Регион_доставки",
        "Кластер_доставки",
        "Статус",
        "Статус_текст",
        "Количество",
        "Цена_за_шт",
        "Выручка"
    ]

    df = pd.DataFrame(sales)

    for col in columns:
        if col not in df.columns:
            if col == "Количество":
                df[col] = 0
            elif col in ["Цена_за_шт", "Выручка"]:
                df[col] = 0.0
            else:
                df[col] = ""

    return df[columns]


def normalize_cancels_columns(cancels: List[Dict[str, Any]]) -> pd.DataFrame:
    columns = [
        "Дата_отмены",
        "Номер отправления",
        "Номер_отправления",
        "Артикул",
        "SKU",
        "Наименование",
        "Кластер",
        "Склад",
        "Тип_события",
        "Статус",
        "Статус_текст",
        "Причина_отмены",
        "Количество_отмен",
        "Упущенная_выручка"
    ]

    df = pd.DataFrame(cancels)

    for col in columns:
        if col not in df.columns:
            if col == "Количество_отмен":
                df[col] = 0
            elif col == "Упущенная_выручка":
                df[col] = 0.0
            else:
                df[col] = ""

    return df[columns]


def build_stocks(wh_rows: List[Dict[str, Any]], fbo_report_map: Dict[str, Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    stocks = []
    today = datetime.now().strftime("%Y-%m-%d")

    placed_on_warehouses = {}

    for r in wh_rows:
        art = str(r.get("item_code") or "").strip()
        free = int(r.get("free_to_sell_amount", 0) or 0)
        placed_on_warehouses[art] = placed_on_warehouses.get(art, 0) + free

    assigned_transit = set()
    art_to_total_transit: Dict[str, int] = {}

    for r in wh_rows:
        art = str(r.get("item_code") or "").strip()
        wh = str(r.get("warehouse_name") or "Склад Ozon FBO")
        free = int(r.get("free_to_sell_amount", 0) or 0)
        promised = int(r.get("promised_amount", 0) or 0)

        transit_qty = 0

        if art in fbo_report_map and art not in assigned_transit:
            total_fbo = fbo_report_map[art].get("fbo_available", 0)
            already_placed = placed_on_warehouses.get(art, 0)

            if total_fbo > already_placed:
                transit_qty = total_fbo - already_placed

            assigned_transit.add(art)
            art_to_total_transit[art] = transit_qty

        name_val = r.get("item_name") or (fbo_report_map.get(art, {}).get("name") if art in fbo_report_map else "")
        total_stock = free + transit_qty + promised

        stocks.append({
            "Дата_среза": today,
            "Артикул": art,
            "Наименование": name_val,
            "Склад_Кластер": wh,
            "Доступно_к_продаже_шт": free,
            "В_пути_на_склад_шт": transit_qty,
            "В_резерве_шт": promised,
            "Всего_на_складе_шт": total_stock
        })

    return stocks, art_to_total_transit


def build_all_products_catalog(all_products_raw: List[Dict[str, Any]], art_to_total_transit: Dict[str, int]) -> List[Dict[str, Any]]:
    catalog = []

    for item in all_products_raw:
        art = item.get("Артикул", "")
        transit_qty = art_to_total_transit.get(art, 0)
        total_qty = int(item.get("Количество", 0)) + transit_qty

        catalog.append({
            "SKU": item.get("SKU", ""),
            "Артикул": art,
            "Наименование": item.get("Наименование", ""),
            "Количество": total_qty
        })

    return catalog


def safe_save(df: pd.DataFrame, path: str):
    try:
        df.to_csv(path, index=False, encoding="utf-8-sig")
    except PermissionError:
        logging.error(f"Файл {path} открыт в Excel! Закройте его и повторите запуск.")


def run_sync():
    date_from, date_to = get_month_dates()

    for acc in ACCOUNTS:
        cab_name = acc["name"]

        logging.info("=" * 60)
        logging.info(f"  ВЫГРУЗКА: {cab_name}")
        logging.info(f"  Период (по закрытый вчерашний день): с {date_from} по {date_to}")
        logging.info("=" * 60)

        cab_folder = os.path.join(BASE_OUTPUT_DIR, safe_folder_name(cab_name))
        os.makedirs(cab_folder, exist_ok=True)

        if acc.get("yandex_disk_url"):
            unit_csv_path = os.path.join(cab_folder, acc.get("unit_filename", "ЮЭ.csv"))
            fetch_yandex_disk_unit_economics(acc["yandex_disk_url"], unit_csv_path)

        engine = OzonMasterEngine(cab_name, acc["client_id"], acc["api_key"])

        sku_to_article, fbo_report_map, all_products_raw = engine.fetch_product_catalog_map()

        fbo_postings_raw = engine.fetch_fbo_postings_sales(date_from, date_to)
        sales = parse_fbo_postings_sales(fbo_postings_raw, sku_to_article)

        if not sales:
            logging.error(
                f"[{cab_name}] FBO-постинги не дали продаж. "
                f"Факты_Продажи.csv будет сохранён пустым, без fallback на /v1/analytics/data."
            )

        cancels_raw = engine.fetch_returns_and_cancels()
        cancels = parse_cancels(cancels_raw, sku_to_article)

        wh_rows = engine.fetch_warehouse_stocks()
        stocks, art_to_total_transit = build_stocks(wh_rows, fbo_report_map)

        all_catalog = build_all_products_catalog(all_products_raw, art_to_total_transit)

        safe_save(normalize_sales_columns(sales), os.path.join(cab_folder, "Факты_Продажи.csv"))
        safe_save(normalize_cancels_columns(cancels), os.path.join(cab_folder, "Факты_Отмены.csv"))
        safe_save(pd.DataFrame(stocks), os.path.join(cab_folder, "Факты_Остатки.csv"))
        safe_save(pd.DataFrame(all_catalog), os.path.join(cab_folder, "Все товары на ОЗОН.csv"))

        total_transit = sum(s["В_пути_на_склад_шт"] for s in stocks)
        total_stock = sum(s["Всего_на_складе_шт"] for s in stocks)

        logging.info(
            f"ИТОГ [{cab_name}]: Продаж={len(sales)}, Отмен/Возвратов={len(cancels)}, "
            f"Остатков={len(stocks)}, В пути={total_transit} шт., Каталог 'Все товары'={len(all_catalog)} строк.\n"
        )

    logging.info("Синхронизация полностью завершена!")


if __name__ == "__main__":
    run_sync()