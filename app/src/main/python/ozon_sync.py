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

YANDEX_DISK_URL_CAB1 = "https://disk.yandex.ru/i/rkuvpe97oLS8uA"
YANDEX_DISK_URL_CAB2 = "https://disk.yandex.ru/i/66RdfBfIRGwgrw"

from ozon_keys import get_cabinet

# Ключи хранятся в keys.json (смена через интерфейс, вкладка «Смена ключей»)
ACCOUNTS = [
    {
        "name": "Кабинет_1_Основной",
        **get_cabinet("cab_1"),
        "yandex_disk_url": YANDEX_DISK_URL_CAB1,
        "unit_filename": "ЮЭ_1кабинет.csv"
    },
    {
        "name": "Кабинет_2",
        **get_cabinet("cab_2"),
        "yandex_disk_url": YANDEX_DISK_URL_CAB2,
        "unit_filename": "ЮЭ_2кабинет.csv"
    }
]

BASE_URL = "https://api-seller.ozon.ru"


def get_month_dates() -> Tuple[str, str]:
    # Период выгрузки берём из settings.json (вкладка «Настройки системы»).
    # Период включает СЕГОДНЯ — иначе «Продажи сегодня» на дашборде всегда будут 0.
    try:
        from ozon_settings import get as _get_setting
        sync_days = int(_get_setting("sync_days"))
    except Exception:
        sync_days = 30
    now_dt = datetime.now()
    since_dt = now_dt - timedelta(days=sync_days)
    return since_dt.strftime("%Y-%m-%d"), now_dt.strftime("%Y-%m-%d")


def safe_folder_name(name: str) -> str:
    return re.sub(r'[\\/*?:"<>| ]', '_', name)


def to_float(v: Any) -> float:
    try:
        if isinstance(v, dict):
            v = v.get("amount") or v.get("price") or 0
        return float(str(v).replace(",", ".").replace(" ", ""))
    except Exception:
        return 0.0


# =========================================================================
# ОФИЦИАЛЬНАЯ ЛОГИСТИЧЕСКАЯ МАТРИЦА КЛАСТЕРОВ И СКЛАДОВ OZON (ИЗ ORDERS)
# =========================================================================
EXACT_WAREHOUSE_MAP = {
    # 1. Москва, МО и Дальние регионы
    "ХОРУГВИНО_РФЦ": "Москва, МО и Дальние регионы",
    "ПУШКИНО_1_РФЦ": "Москва, МО и Дальние регионы",
    "ПУШКИНО_2_РФЦ": "Москва, МО и Дальние регионы",
    "ВАТУТИНКИ_РФЦ": "Москва, МО и Дальние регионы",
    "ГРИВНО_РФЦ": "Москва, МО и Дальние регионы",
    "ЖУКОВСКИЙ_РФЦ": "Москва, МО и Дальние регионы",
    "СОФЬИНО_РФЦ": "Москва, МО и Дальние регионы",
    "ДОМОДЕДОВО_РФЦ": "Москва, МО и Дальние регионы",
    "ПЕТРОВСКОЕ_РФЦ": "Москва, МО и Дальние регионы",
    "НОГИНСК_РФЦ": "Москва, МО и Дальние регионы",
    "ВЕШКИ_РФЦ_НОНСОРТ": "Москва, МО и Дальние регионы",

    # 2. Санкт-Петербург и СЗО
    "СПБ_КОЛПИНО_РФЦ": "Санкт-Петербург и СЗО",
    "СПБ_ШУШАРЫ_РФЦ": "Санкт-Петербург и СЗО",
    "СПБ_БУГРЫ_РФЦ": "Санкт-Петербург и СЗО",
    "САНКТ-ПЕТЕРБУРГ_РФЦ": "Санкт-Петербург и СЗО",

    # 3. Казань (включая Нижегородские склады)
    "КАЗАНЬ_РФЦ_НОВЫЙ": "Казань",
    "НИЖНИЙ_НОВГОРОД_РФЦ": "Казань",
    "НИЖНИЙ_НОВГОРОД_2_РФЦ": "Казань",

    # 4. Саратов (включая Волгоград)
    "ВОЛГОГРАД_РФЦ": "Саратов",

    # 5. Краснодар (включая Новороссийск и Адыгейск)
    "НОВОРОССИЙСК_РФЦ": "Краснодар",
    "АДЫГЕЙСК_РФЦ": "Краснодар",

    # 6. Ростов
    "РОСТОВ_НА_ДОНУ_2_РФЦ": "Ростов",
    "РОСТОВ-НА-ДОНУ_РФЦ": "Ростов",

    # 7. Воронеж
    "ВОРОНЕЖ_РФЦ": "Воронеж",
    "ВОРОНЕЖ_2_РФЦ": "Воронеж",

    # 8. Невинномысск и Махачкала
    "НЕВИННОМЫССК_РФЦ": "Невинномысск",
    "МАХАЧКАЛА_РФЦ": "Махачкала",

    # 9. Урал
    "ЕКАТЕРИНБУРГ_РФЦ_НОВЫЙ": "Екатеринбург",
    "ТЮМЕНЬ_РФЦ": "Тюмень",
    "ПЕРМЬ_РФЦ": "Пермь",

    # 10. Поволжье
    "ОРЕНБУРГ_РФЦ": "Оренбург",
    "УФА_РФЦ": "Уфа",

    # 11. Тверь и Ярославль
    "ТВЕРЬ_РФЦ": "Тверь",
    "ЯРОСЛАВЛЬ_РФЦ": "Ярославль",

    # 12. Сибирь
    "НОВОСИБИРСК_РФЦ_НОВЫЙ": "Новосибирск",
    "НОВОСИБИРСК_3_РФЦ": "Новосибирск",
    "КЕМЕРОВО_РФЦ": "Новосибирск",
    "ОМСК_РФЦ": "Омск",
    "КРАСНОЯРСК_СТАРЦЕВО_РФЦ": "Красноярск",
    "КРАСНОЯРСК_МРФЦ": "Красноярск",

    # 13. Дальний Восток
    "ХАБАРОВСК_2_РФЦ": "Дальний Восток",
    "АРТЕМ_МРФЦ": "Дальний Восток",

    # 14. Калининград
    "КАЛИНИНГРАД_МРФЦ": "Калининград",

    # 15. СНГ
    "МИНСК_МПСЦ": "Беларусь",
    "АСТАНА_РФЦ": "Астана"
}


def define_cluster_by_warehouse(warehouse_name: str) -> str:
    if not warehouse_name:
        return "Москва, МО и Дальние регионы"

    wh_clean = str(warehouse_name).strip()
    if wh_clean in EXACT_WAREHOUSE_MAP:
        return EXACT_WAREHOUSE_MAP[wh_clean]

    w = wh_clean.lower()
    if "невинномысск" in w:
        return "Невинномысск"
    if "махачкал" in w or "астрахан" in w or "буйнакск" in w:
        return "Махачкала"
    if any(x in w for x in ["санкт", "петербург", "спб", "шушары", "колпино", "бугры", "волосово", "янино"]):
        return "Санкт-Петербург и СЗО"
    if "твер" in w:
        return "Тверь"
    if "яросл" in w or "иванов" in w or "рыбинск" in w or "сыктывкар" in w:
        return "Ярославль"
    if "воронеж" in w or "орёл" in w or "богучар" in w:
        return "Воронеж"
    if "нижн" in w or "казан" in w or "чебоксар" in w or "кстов" in w:
        return "Казань"
    if "волгоград" in w or "саратов" in w or "пенз" in w or "энгельс" in w:
        return "Саратов"
    if "самар" in w or "тольятти" in w or "кинель" in w or "димитровград" in w:
        return "Самара"
    if "уфа" in w or "альметьевск" in w or "магнитогорск" in w:
        return "Уфа"
    if "оренбург" in w or "орск" in w:
        return "Оренбург"
    if "екатерин" in w or "челябинск" in w or "первоуральск" in w or "алапаевск" in w:
        return "Екатеринбург"
    if "перм" in w or "губах" in w:
        return "Пермь"
    if "тюмен" in w or "сургут" in w:
        return "Тюмень"
    if "омск" in w:
        return "Омск"
    if any(x in w for x in ["новосибир", "кемеров", "томск", "бийск", "белово"]):
        return "Новосибирск"
    if "краснояр" in w or "ачинск" in w or "канск" in w:
        return "Красноярск"
    if any(x in w for x in ["хабаровск", "артем", "владивосток", "зея", "дальн"]):
        return "Дальний Восток"
    if "ростов" in w or "батайск" in w or "таганрог" in w:
        return "Ростов"
    if any(x in w for x in ["краснодар", "новороссийск", "сочи", "геленджик", "тимашевск", "адыгейск"]):
        return "Краснодар"
    if "калининград" in w:
        return "Калининград"
    if "минск" in w or "беларусь" in w:
        return "Беларусь"
    if "астан" in w or "алмат" in w:
        return "Астана"

    return "Москва, МО и Дальние регионы"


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
            logging.error(f"Не удалось получить ссылку на скачивание: {public_url}")
            return

        file_bytes = requests.get(file_download_url, timeout=50).content
        excel_book = pd.ExcelFile(io.BytesIO(file_bytes))

        sheet_target = next((s for s in excel_book.sheet_names if "юнит" in s.lower()), None)
        if not sheet_target:
            sheet_target = excel_book.sheet_names[0]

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
    except Exception as e:
        logging.error(f"Сбой загрузки с Яндекс Диска: {e}")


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
                    time.sleep(wait_sec)
                    continue

                # Логируем ЛЮБОЙ отказ API (включая 400), иначе ошибка молча
                # выглядит как «данные закончились» и выгрузка тихо урезается
                try:
                    body_snippet = (resp.text or "")[:300]
                except Exception:
                    body_snippet = ""
                logging.error(f"[{self.name}] Ошибка API {endpoint}: HTTP {resp.status_code} {body_snippet}")
                return {}

            except Exception:
                time.sleep(2)

        return {}

    def fetch_sales_postings_v3(self, date_from: str, date_to: str) -> List[Dict[str, Any]]:
        logging.info(f"[{self.name}] Запрос FBO отправлений через /v3/posting/fbo/list...")
        all_sales = []
        cursor = ""
        since = f"{date_from}T00:00:00.000Z"
        to = f"{date_to}T23:59:59.999Z"

        page = 0
        while True:
            page += 1
            payload = {
                "dir": "ASC",
                "filter": {"since": since, "to": to},
                "limit": 100,
                "with": {"analytics_data": True}
            }
            if cursor:
                payload["cursor"] = cursor

            res = self._post("/v3/posting/fbo/list", payload)
            postings = res.get("postings") or res.get("result", {}).get("postings") or []

            if not postings:
                break

            for p in postings:
                status = str(p.get("status") or "").lower()
                if "cancel" in status:
                    continue

                date_raw = str(p.get("created_at") or p.get("in_process_at") or "")[:10]
                analytics = p.get("analytics_data") or {}

                wh_name = str(analytics.get("warehouse_name") or "ХОРУГВИНО_РФЦ").strip()
                cluster_name = define_cluster_by_warehouse(wh_name)

                for pr in p.get("products", []):
                    art_val = str(pr.get("offer_id") or "").strip()
                    sku_val = str(pr.get("sku") or pr.get("product_id") or "")
                    name_val = str(pr.get("name") or "")
                    qty_val = int(pr.get("quantity") or 1)
                    price_val = to_float(pr.get("price"))
                    rev_val = round(price_val * qty_val, 2)

                    if qty_val > 0 and (art_val or sku_val):
                        all_sales.append({
                            "Дата_заказа": date_raw,
                            "Артикул": art_val or sku_val,
                            "SKU": sku_val or art_val,
                            "Наименование": name_val,
                            "Кластер": cluster_name,
                            "Склад": wh_name,
                            "Статус": "delivered",
                            "Статус_текст": "Доставлен",
                            "Количество": qty_val,
                            "Цена_за_шт": price_val,
                            "Выручка": rev_val
                        })

            has_next = res.get("has_next")
            next_cursor = res.get("cursor") or ""
            if not has_next or not next_cursor or next_cursor == cursor:
                break

            cursor = next_cursor
            if page % 15 == 0:
                logging.info(f"[{self.name}] Загружено страниц: {page} (продаж: {len(all_sales)})...")
            time.sleep(0.04)

        logging.info(f"[{self.name}] ИТОГО продаж со складами и точными кластерами Ozon: {len(all_sales)} строк!")
        return all_sales

    def fetch_returns_and_cancels(self, date_from: str, date_to: str) -> List[Dict[str, Any]]:
        # Отмены/возвраты за период выгрузки — фильтр по дате на стороне Ozon
        all_returns = []
        last_id = 0
        limit = 100
        max_pages = 500  # страховка от бесконечного цикла: 500 × 100 = 50 000 записей
        time_from = f"{date_from}T00:00:00.000Z"
        time_to = f"{date_to}T23:59:59.999Z"
        logging.info(f"[{self.name}] Запрос отмен/возвратов за период: с {date_from} по {date_to}...")

        page = 0
        while page < max_pages:
            page += 1
            payload: Dict[str, Any] = {
                "filter": {"logistic_return_date": {"time_from": time_from, "time_to": time_to}},
                "limit": limit,
            }
            if last_id:
                payload["last_id"] = last_id

            res = self._post("/v1/returns/list", payload)
            items = res.get("returns") or []

            if not items:
                break

            all_returns.extend(items)

            new_last_id = items[-1].get("id", 0)
            if not new_last_id or new_last_id == last_id:
                logging.warning(f"[{self.name}] Пагинация возвратов остановлена: last_id не продвигается ({last_id}) — защита от дублей.")
                break
            last_id = new_last_id

            # У ответа есть честный признак продолжения — has_next
            has_next = res.get("has_next")
            if has_next is False or (has_next is None and len(items) < limit):
                break

            if page % 10 == 0:
                logging.info(f"[{self.name}] Возвраты/отмены: страниц {page}, записей {len(all_returns)}...")
            time.sleep(0.08)

        if page >= max_pages:
            logging.warning(f"[{self.name}] ВНИМАНИЕ! Достигнут предел {max_pages} страниц — отмены/возвраты выгружены НЕ полностью, данных больше 50 000!")

        logging.info(f"[{self.name}] Записей отмен/возвратов получено: {len(all_returns)}")
        return all_returns

    def fetch_product_catalog_map(self) -> Tuple[Dict[str, str], Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
        sku_to_article: Dict[str, str] = {}
        fbo_report_map: Dict[str, Dict[str, Any]] = {}
        all_products_raw: List[Dict[str, Any]] = []

        rep_res = self._post("/v1/report/products/create", {"language": "DEFAULT"})
        code = (rep_res.get("result") or {}).get("code")
        if not code:
            logging.error(f"[{self.name}] НЕ УДАЛОСЬ создать отчёт по товарам (/v1/report/products/create). "
                          f"Транзит и нулевые позиции будут пропущены — рекомендуется перезапустить выгрузку!")
            return sku_to_article, fbo_report_map, all_products_raw

        file_url = None
        for _ in range(30):  # ждём до ~60 секунд — Ozon иногда собирает отчёт долго
            time.sleep(2)
            info = self._post("/v1/report/info", {"code": code})
            if (info.get("result") or {}).get("status") == "success":
                file_url = (info.get("result") or {}).get("file")
                break

        if not file_url:
            logging.error(f"[{self.name}] Отчёт по товарам НЕ ГОТОВ за 60 секунд ожидания. "
                          f"Транзит и нулевые позиции будут пропущены — рекомендуется перезапустить выгрузку!")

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

            except Exception as e:
                logging.error(f"[{self.name}] Ошибка каталога: {e}")

        return sku_to_article, fbo_report_map, all_products_raw

    def fetch_warehouse_stocks(self) -> List[Dict[str, Any]]:
        all_rows = []
        offset = 0
        limit = 1000

        while True:
            payload = {"limit": limit, "offset": offset}
            res = self._post("/v2/analytics/stock_on_warehouses", payload)
            rows = (res.get("result") or {}).get("rows") or []

            if not rows:
                break

            all_rows.extend(rows)
            if len(rows) < limit:
                break

            offset += limit
            time.sleep(0.08)

        logging.info(f"[{self.name}] ПОЛНЫХ строк складских остатков: {len(all_rows)}")
        return all_rows


def parse_cancels(raw_returns: List[Dict[str, Any]], sku_to_article: Dict[str, str]):
    cancels = []

    for r in raw_returns:
        prod = r.get("product") or {}
        place = r.get("place") or r.get("target_place") or {}
        wh_name = str(place.get("name") or "Склад Ozon FBO").strip()
        cluster = define_cluster_by_warehouse(wh_name)

        raw_sku = str(prod.get("sku") or prod.get("product_id") or "").strip()
        raw_offer = str(prod.get("offer_id") or "").strip()

        article_vendor = raw_offer or sku_to_article.get(raw_sku, raw_sku)

        reason = r.get("return_reason_name") or "Покупатель отменил заказ"
        date_raw = (r.get("logistic", {}).get("return_date") or datetime.now().strftime("%Y-%m-%d"))[:10]
        price_val = to_float(prod.get("price", {}).get("price", 0.0))
        qty = int(prod.get("quantity", 1) or 1)

        cancels.append({
            "Дата_отмены": date_raw,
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


def build_stocks(
    wh_rows: List[Dict[str, Any]], 
    fbo_report_map: Dict[str, Dict[str, Any]], 
    all_products_raw: List[Dict[str, Any]]
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """
    ФОРМИРОВАНИЕ ОСТАТКОВ С УМНЫМ ДОБАВЛЕНИЕМ НУЛЕВЫХ ПОЗИЦИЙ В КЛАСТЕР:
    1. Добавляются все фактические остатки со складов Ozon.
    2. Проверяется наличие: есть ли данный товар ХОТЯ БЫ НА ОДНОМ складе каждого кластера.
    3. ТОЛЬКО ЕСЛИ товара НЕТ В ДАННОМ КЛАСТЕРЕ ни на одном складе:
       добавляется РОВНО ОДНА строка с этим кластером и остатком = 0!
    """
    stocks = []
    today = datetime.now().strftime("%Y-%m-%d")

    # Справочник: Кластер -> Основной (опорный) склад этого кластера
    cluster_representative_wh: Dict[str, str] = {}
    for r in wh_rows:
        wh = str(r.get("warehouse_name") or "Склад Ozon FBO").strip()
        cl = define_cluster_by_warehouse(wh)
        if cl not in cluster_representative_wh:
            cluster_representative_wh[cl] = wh

    # Если в списке пока мало складов, добавляем типовые опорные склады Ozon
    default_cluster_wh = {
        "Москва, МО и Дальние регионы": "ХОРУГВИНО_РФЦ",
        "Санкт-Петербург и СЗО": "СПБ_КОЛПИНО_РФЦ",
        "Казань": "КАЗАНЬ_РФЦ_НОВЫЙ",
        "Саратов": "ВОЛГОГРАД_РФЦ",
        "Краснодар": "НОВОРОССИЙСК_РФЦ",
        "Ростов": "РОСТОВ_НА_ДОНУ_2_РФЦ",
        "Воронеж": "ВОРОНЕЖ_2_РФЦ",
        "Невинномысск": "НЕВИННОМЫССК_РФЦ",
        "Махачкала": "МАХАЧКАЛА_РФЦ",
        "Екатеринбург": "ЕКАТЕРИНБУРГ_РФЦ_НОВЫЙ",
        "Тюмень": "ТЮМЕНЬ_РФЦ",
        "Пермь": "ПЕРМЬ_РФЦ",
        "Оренбург": "ОРЕНБУРГ_РФЦ",
        "Уфа": "УФА_РФЦ",
        "Тверь": "ТВЕРЬ_РФЦ",
        "Ярославль": "ЯРОСЛАВЛЬ_РФЦ",
        "Новосибирск": "НОВОСИБИРСК_3_РФЦ",
        "Омск": "ОМСК_РФЦ",
        "Красноярск": "КРАСНОЯРСК_СТАРЦЕВО_РФЦ",
        "Дальний Восток": "ХАБАРОВСК_2_РФЦ",
        "Калининград": "КАЛИНИНГРАД_МРФЦ"
    }
    for cl_name, wh_def in default_cluster_wh.items():
        if cl_name not in cluster_representative_wh:
            cluster_representative_wh[cl_name] = wh_def

    # Все кластеры, с которыми работает бизнес
    all_known_clusters = sorted(list(cluster_representative_wh.keys()))

    placed_on_warehouses = {}
    for r in wh_rows:
        art = str(r.get("item_code") or "").strip()
        free = int(r.get("free_to_sell_amount", 0) or 0)
        placed_on_warehouses[art] = placed_on_warehouses.get(art, 0) + free

    assigned_transit = set()
    art_to_total_transit: Dict[str, int] = {}

    # Множество для проверки наличия товара в кластере: (Артикул, Кластер)
    existing_art_in_cluster = set()

    # 1. Заполняем фактические строки со складов Ozon
    for r in wh_rows:
        art = str(r.get("item_code") or "").strip()
        wh = str(r.get("warehouse_name") or "Склад Ozon FBO").strip()
        cluster_official = define_cluster_by_warehouse(wh)
        free = int(r.get("free_to_sell_amount", 0) or 0)
        promised = int(r.get("promised_amount", 0) or 0)

        # Фиксируем: этот артикул ПРИСУТСТВУЕТ в этом кластере
        existing_art_in_cluster.add((art, cluster_official))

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
            "Кластер": cluster_official,
            "Склад_Кластер": wh,
            "Доступно_к_продаже_шт": free,
            "В_пути_на_склад_шт": transit_qty,
            "В_резерве_шт": promised,
            "Всего_на_складе_шт": total_stock
        })

    # 2. ДОБАВЛЕНИЕ НЕДОСТАЮЩЕГО ТОВАРА ТОЛЬКО ЕСЛИ ЕГО НЕТ В ДАННОМ КЛАСТЕРЕ
    zero_added_count = 0
    for prod in all_products_raw:
        art = str(prod.get("Артикул") or "").strip()
        name_val = str(prod.get("Наименование") or "")

        if not art:
            continue

        for cl in all_known_clusters:
            # ПРОВЕРЯЕМ: если товара НЕТ ни на одном складе этого кластера:
            if (art, cl) not in existing_art_in_cluster:
                # Добавляем РОВНО ОДНУ строку для этого кластера с количеством 0
                rep_wh = cluster_representative_wh.get(cl, "Склад Ozon FBO")
                stocks.append({
                    "Дата_среза": today,
                    "Артикул": art,
                    "Наименование": name_val,
                    "Кластер": cl,
                    "Склад_Кластер": rep_wh,
                    "Доступно_к_продаже_шт": 0,
                    "В_пути_на_склад_шт": 0,
                    "В_резерве_шт": 0,
                    "Всего_на_складе_шт": 0
                })
                # Отмечаем, чтобы не дублировать
                existing_art_in_cluster.add((art, cl))
                zero_added_count += 1

    logging.info(f"Добавлено позиций с остатком 0 в кластеры, где товар отсутствует: {zero_added_count} строк")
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


def build_warehouse_directory(wh_rows: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    wh_dir = []
    seen = set()
    for r in wh_rows:
        wh = str(r.get("warehouse_name") or "").strip()
        if wh and wh not in seen:
            seen.add(wh)
            wh_dir.append({
                "Склад": wh,
                "Кластер": define_cluster_by_warehouse(wh)
            })
    return wh_dir


def safe_save(df: pd.DataFrame, path: str):
    try:
        df.to_csv(path, index=False, encoding="utf-8-sig")
    except PermissionError:
        logging.error(f"Файл {path} открыт в Excel! Закройте его и повторите запуск.")


def run_sync():
    date_from, date_to = get_month_dates()

    # Выбор кабинета по аргументу командной строки:
    #   cab_1 (или 1) — только Кабинет_1_Основной
    #   cab_2 (или 2) — только Кабинет_2
    #   all / без аргумента — оба кабинета последовательно
    import sys as _sys
    cab_arg = _sys.argv[1].strip().lower() if len(_sys.argv) > 1 else "all"
    if cab_arg in ("cab_1", "1"):
        accounts = ACCOUNTS[:1]
        logging.info(">>> Режим: ТОЛЬКО Кабинет 1 <<<")
    elif cab_arg in ("cab_2", "2"):
        accounts = ACCOUNTS[1:]
        logging.info(">>> Режим: ТОЛЬКО Кабинет 2 <<<")
    else:
        accounts = ACCOUNTS
        logging.info(">>> Режим: ОБА кабинета <<<")

    for acc in accounts:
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

        # 1. Каталог товаров
        sku_to_article, fbo_report_map, all_products_raw = engine.fetch_product_catalog_map()

        # 2. Полные остатки с ДОБАВЛЕНИЕМ НУЛЕЙ ТОЛЬКО В ТЕ КЛАСТЕРЫ, ГДЕ ТОВАРА НЕТ
        wh_rows = engine.fetch_warehouse_stocks()
        stocks, art_to_total_transit = build_stocks(wh_rows, fbo_report_map, all_products_raw)

        # 3. Продажи со 100% реальными складами и кластерами
        sales = engine.fetch_sales_postings_v3(date_from, date_to)

        # 4. Отмены и возвраты (за период выгрузки)
        cancels_raw = engine.fetch_returns_and_cancels(date_from, date_to)
        cancels = parse_cancels(cancels_raw, sku_to_article)

        # 5. Каталог "Все товары на ОЗОН"
        all_catalog = build_all_products_catalog(all_products_raw, art_to_total_transit)

        # 6. Справочник складов
        wh_directory = build_warehouse_directory(wh_rows)

        # 7. Сохранение
        safe_save(pd.DataFrame(sales), os.path.join(cab_folder, "Факты_Продажи.csv"))
        safe_save(pd.DataFrame(cancels), os.path.join(cab_folder, "Факты_Отмены.csv"))
        safe_save(pd.DataFrame(stocks), os.path.join(cab_folder, "Факты_Остатки.csv"))
        # Каталог не затираем пустым: если отчёт Ozon не собрался — оставляем файл прошлого прогона
        if all_catalog:
            safe_save(pd.DataFrame(all_catalog), os.path.join(cab_folder, "Все товары на ОЗОН.csv"))
        else:
            logging.warning(f"[{cab_name}] Каталог товаров ПУСТ — файл 'Все товары на ОЗОН.csv' НЕ перезаписан, осталась версия прошлого прогона.")
        safe_save(pd.DataFrame(wh_directory), os.path.join(cab_folder, "Справочник_Складов.csv"))

        total_transit = sum(s["В_пути_на_склад_шт"] for s in stocks)
        total_stock = sum(s["Всего_на_складе_шт"] for s in stocks)

        logging.info(
            f"ИТОГ [{cab_name}]: Продаж={len(sales)}, Отмен/Возвратов={len(cancels)}, "
            f"Строк остатков={len(stocks)}, В пути={total_transit} шт., Всего склад={total_stock} шт.\n"
        )

    logging.info("Синхронизация полностью завершена!")


if __name__ == "__main__":
    run_sync()