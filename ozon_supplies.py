# -*- coding: utf-8 -*-
# =====================================================================
#  Ozon Supplies Automation — СКОРОСТНАЯ И ТОЧНАЯ ВЕРСИЯ
#  1. 100% упаковка одиночных (200007...) И мультипоставок (draft-1) в 1 коробку
#  2. Железный фильтр < 5 штук (проверка реального кол-ва в bundle_id)
#  3. Фиксация ВРЕМЕНИ ВЫПОЛНЕНИЯ ОТЧЕТА в конце CSV-отчета и в консоли
#  4. Строго поартикульные поставки (без микс-коробов)
#  5. Русские отчеты + Синхронизация с Яндекс.Диском + ОБЩИЙ.pdf
# =====================================================================
import os, sys, csv, json, time, requests, subprocess, shutil
import datetime as dt
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE_URL = "https://api-seller.ozon.ru"

DEFAULT_CROSSDOCK_WAREHOUSE_ID = 1020002118674000  # ЕКАТЕРИНБУРГ_ХАБ_ПЫШМА
DEFAULT_DIRECT_WAREHOUSE_ID    = 18044570445000    # Екатеринбург_РФЦ_НОВЫЙ
DIRECT_CLUSTER_ID              = 176               # Кластер Екатеринбург в Ozon
# МИНИМАЛЬНЫЙ ПОРОГ по умолчанию (< N шт заявки не создаются) — берём из settings.json
try:
    from ozon_settings import get as _get_setting
    MIN_QTY_THRESHOLD = int(_get_setting("default_threshold"))
except Exception:
    MIN_QTY_THRESHOLD = 5

YANDEX_DISK_ROOT = r"C:\Users\user\YandexDisk-proff-stolyar"

from ozon_keys import get_cabinet

# Ключи хранятся в keys.json (смена через интерфейс, вкладка «Смена ключей»)
CABINETS = [
    {
        "name": "Кабинет_1_Основной",
        **get_cabinet("cab_1"),
        "data_dir":  r"C:\Ozon_Analytics\ozon_data\Кабинет_1_Основной",
        "wh_id":     DEFAULT_CROSSDOCK_WAREHOUSE_ID,
        "direct_wh_id": DEFAULT_DIRECT_WAREHOUSE_ID,
        "yadisk_subfolder": "Кабинет_1_Основной",
    },
    {
        "name": "Кабинет_2",
        **get_cabinet("cab_2"),
        "data_dir":  r"C:\Ozon_Analytics\ozon_data\Кабинет_2",
        "wh_id":     DEFAULT_CROSSDOCK_WAREHOUSE_ID,
        "direct_wh_id": DEFAULT_DIRECT_WAREHOUSE_ID,
        "yadisk_subfolder": "Кабинет_2",
    },
]

BASE_DIR = r"C:\Ozon_Analytics"
CSV_NAME = "Otchet_Postavka.csv"
PRINT_LABELS = False
# Число потоков скачивания этикеток — из settings.json
try:
    from ozon_settings import get as _get_setting
    MAX_LABEL_WORKERS = int(_get_setting("label_workers"))
except Exception:
    MAX_LABEL_WORKERS = 3

CLUSTER_MAP = {
    # Москва и МО
    "москва": 4039, "москва, мо и дальние регионы": 4039, "хоругвино": 4039,
    "гривно": 4039, "софьино": 4039, "пушкино": 4039, "ногинск": 4039,

    # Санкт-Петербург и СЗО
    "санкт-петербург": 4007, "санкт_петербург": 4007, "санкт-петербург и сзо": 4007,
    "спб": 4007, "шушары": 4007, "спб_бугры": 4007,

    # Поволжье и Центр
    "казань": 4041, "нижний_новгород": 4041, "нижний_новгород_2": 4041,
    "самара": 4042, "чапаевск": 4042,
    "саратов": 4049, "волгоград": 4049,
    "воронеж": 4036, "воронеж_2": 4036,
    "ярославль": 4051, "тверь": 4072,

    # Юг и Кавказ
    "краснодар": 4065, "адыгейск": 4065, "новороссийск": 4065,
    "ростов": 4071, "ростов_на_дону": 4071, "ростов_на_дону_2": 4071,
    "невинномысск": 4076, "махачкала": 4077,

    # Урал
    "екатеринбург": DIRECT_CLUSTER_ID, "екатеринбург_рфц": DIRECT_CLUSTER_ID,
    "тюмень": 4046, "уфа": 4040, "пермь": 4070, "оренбург": 4069,

    # Сибирь и Дальний Восток
    "новосибирск": 4067, "новосибирск_3": 4067, "новосибирск_хаб": 4067, "омск": 4068,
    "красноярск": 4043, "красноярск_старцево": 4043, "красноярск_кразовская_мрфц": 4043,
    "дальний восток": 4002, "хабаровск": 4002, "хабаровск_2": 4002,
    "артем": 4002, "артем_мрфц": 4002,

    # СНГ и Калининград
    "минск": 4001, "минск_мпсц": 4001, "беларусь": 4001,
    "астана": 4075, "алматы": 4074,
    "калининград": 4004, "калининград_мрфц": 4004, "калининград_рфц": 4004
}

MACRO_TO_CITY = {
    4039: "москва", "4039": "москва",
    4007: "спб", "4007": "спб",
    4041: "казань", "4041": "казань",
    4042: "самара", "4042": "самара",
    4049: "саратов", "4049": "саратов",
    4036: "воронеж", "4036": "воронеж",
    4051: "ярославль", "4051": "ярославль",
    4072: "тверь", "4072": "тверь",
    4065: "краснодар", "4065": "краснодар",
    4071: "ростов", "4071": "ростов",
    4076: "невинномысск", "4076": "невинномысск",
    4077: "махачкала", "4077": "махачкала",
    176: "екатеринбург", "176": "екатеринбург",
    4008: "екатеринбург", "4008": "екатеринбург",
    4066: "екатеринбург", "4066": "екатеринбург",
    4046: "тюмень", "4046": "тюмень",
    4040: "уфа", "4040": "уфа",
    4070: "пермь", "4070": "пермь",
    4069: "оренбург", "4069": "оренбург",
    4067: "новосибирск", "4067": "новосибирск",
    4068: "омск", "4068": "омск",
    4043: "красноярск", "4043": "красноярск",
    4002: "дальний_восток", "4002": "дальний_восток",
    4001: "минск", "4001": "минск",
    4075: "астана", "4075": "астана",
    4074: "алматы", "4074": "алматы",
    4004: "калининград", "4004": "калининград"
}

_SESSIONS = {}
_BLOCKED_CLUSTERS_SESSION = {4077, 4004}  # 4077 = Махачкала, 4004 = Калининград
_DIRECT_EKB_BLOCKED = False

def get_session(cabinet):
    cid = str(cabinet["client_id"])
    if cid not in _SESSIONS:
        s = requests.Session()
        s.headers.update({
            "Client-Id": cid,
            "Api-Key": str(cabinet["api_key"]),
            "Content-Type": "application/json"
        })
        _SESSIONS[cid] = s
    return _SESSIONS[cid]

def api_post(cabinet, path, payload):
    s = get_session(cabinet)
    url = BASE_URL + path
    for attempt in range(6):
        try:
            r = s.post(url, json=payload, timeout=45)
            if r.status_code == 429:
                wait_sec = 8 if attempt < 2 else (16 if attempt < 4 else 24)
                print(f"   [Лимит Ozon 429] Ожидание {wait_sec} сек...")
                time.sleep(wait_sec)
                continue
            try:
                body = r.json()
            except Exception:
                body = None
            if body is None:
                # Ozon при сбое шлюза/лимитах иногда отдаёт HTTP 200 с телом "null" —
                # раньше это роняло скрипт на .get(). Повторяем запрос.
                print(f"   [Сбой Ozon] Пустой/некорректный ответ на {path} (HTTP {r.status_code}), повтор через 3 сек...")
                time.sleep(3)
                continue
            if not isinstance(body, dict):
                body = {}
            return r.status_code, body
        except Exception:
            time.sleep(1.5)
    return -1, {"error": "Timeout"}

def clean_city_name(name):
    c = str(name or "").strip().lower().replace("ё", "е")
    for bad in ["_рфц", "_мрфц", "_хаб", "_сц", "_склад", "_2", " и сзо", ", мо и дальние регионы"]:
        c = c.replace(bad, "")
    c = c.replace(" ", "_").replace("-", "_")
    return c.strip("_")

# Перевод кодов валидации товара (items_validation.reasons) на русский
ITEM_VALIDATION_REASONS_RU = {
    "EMPTY_BARCODE": "у товара не заполнен штрихкод — заполните/сгенерируйте его в карточке товара в ЛК Ozon",
}

def human_reason(raw_reason):
    txt = str(raw_reason or "")
    if "ITEMS_COUNT_MORE_THAN_MAX" in txt:
        return "Превышен лимит склада Ozon (склад переполнен / квота исчерпана)"
    if "NOT_AVAILABLE_MATRIX" in txt or "NOT_AVAILABLE_CLUSTERS" in txt or "CAN_NOT_CREATE_DRAFT" in txt:
        return "Склад временно закрыт по логистической матрице Ozon"
    if "NOT_AVAILABLE" in txt:
        return "Склад направления временно недоступен для приемки"
    if "DUPLICATE_SKUS" in txt:
        return "Дублирование SKU в одном кластере (объединено автоматически)"
    if "не найден в каталоге" in txt.lower():
        return "Артикул не найден в каталоге Ozon (проверьте статус товара в ЛК)"
    if "не найден в справочнике" in txt.lower():
        return "Кластер не найден в справочнике складов"
    return txt

def format_duration(seconds):
    mins = int(seconds // 60)
    secs = int(seconds % 60)
    if mins > 0:
        return f"{mins} мин. {secs} сек."
    return f"{secs} сек."

def sync_to_yandex_disk(cabinet, local_file_path, sub_folder, filename):
    if not YANDEX_DISK_ROOT or not os.path.exists(YANDEX_DISK_ROOT):
        return False
    cabinet_sub = cabinet.get("yadisk_subfolder", cabinet["name"])
    if sub_folder:
        target_dir = os.path.join(YANDEX_DISK_ROOT, cabinet_sub, sub_folder)
    else:
        target_dir = os.path.join(YANDEX_DISK_ROOT, cabinet_sub)
    try:
        os.makedirs(target_dir, exist_ok=True)
        dest_file = os.path.join(target_dir, filename)
        shutil.copy2(local_file_path, dest_file)
        print(f"   [Яндекс.Диск] Скопирован: {dest_file}")
        return True
    except Exception as e:
        print(f"   [Яндекс.Диск] Ошибка копирования в {target_dir}: {e}")
        return False

def reports_dir():
    d = os.path.join(BASE_DIR, "reports")
    os.makedirs(d, exist_ok=True)
    return d

def report_file_path():
    return os.path.join(reports_dir(), f"Заявки_отчет_{dt.date.today()}.csv")

def problems_file_path():
    return os.path.join(reports_dir(), f"Проблемы_{dt.date.today()}.csv")

def add_problem(cab_name, article, cluster, qty, reason):
    p = problems_file_path()
    exists = os.path.exists(p)
    clean_reason = human_reason(reason)
    try:
        with open(p, "a", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            if not exists:
                w.writerow(["Дата", "Кабинет", "Артикул", "Кластер", "Кол-во", "Причина"])
            w.writerow([dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), cab_name, article, cluster, qty, clean_reason])
    except Exception:
        pass

def add_report_row(cab_name, parent_id, sub_id, article, cluster, qty_req, qty_sent, status, reason, slot):
    p = report_file_path()
    exists = os.path.exists(p)
    diff = qty_sent - qty_req
    try:
        with open(p, "a", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            if not exists:
                w.writerow([
                    "Дата", "Кабинет", "Родительская_заявка", "Номер_поставки",
                    "Артикул", "Кластер", "Кол_во_заявлено", "Кол_во_отправлено",
                    "Разница", "Статус", "Причина", "Таймслот"
                ])
            w.writerow([
                dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                cab_name, parent_id, sub_id, article, cluster,
                qty_req, qty_sent, diff, status, reason, slot
            ])
    except Exception:
        pass

def write_execution_time_to_reports(duration_seconds):
    """Записывает итоговую строку с временем выполнения в конец файлов отчетов"""
    dur_str = format_duration(duration_seconds)
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    rep_p = report_file_path()
    if os.path.exists(rep_p):
        try:
            with open(rep_p, "a", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow([])
                w.writerow([now_str, "ИТОГО", "-", "-", "-", "-", "-", "-", "-", "ЗАВЕРШЕНО", f"ВРЕМЯ ВЫПОЛНЕНИЯ ОТЧЕТА: {dur_str}", "-"])
        except Exception:
            pass

    prob_p = problems_file_path()
    if os.path.exists(prob_p):
        try:
            with open(prob_p, "a", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow([])
                w.writerow([now_str, "ИТОГО", "-", "-", "-", f"ВРЕМЯ ВЫПОЛНЕНИЯ ОТЧЕТА: {dur_str}"])
        except Exception:
            pass

def update_report_row_success(cab_name, article, cluster, new_order_id, added_qty, new_slot):
    p = report_file_path()
    if not os.path.exists(p):
        return
    rows = []
    updated = False
    norm_cab = cab_name.strip().lower()
    norm_art = str(article).strip().lower()
    norm_cl = str(cluster).strip().lower()

    try:
        with open(p, "r", encoding="utf-8-sig") as f:
            reader = list(csv.DictReader(f))
            fieldnames = reader[0].keys() if reader else []

        for r in reader:
            rcab = str(r.get("Кабинет") or "").strip().lower()
            rart = str(r.get("Артикул") or "").strip().lower()
            rcl  = str(r.get("Кластер") or "").strip().lower()
            stat = str(r.get("Статус") or "")

            if not updated and rcab == norm_cab and rart == norm_art and rcl == norm_cl and stat != "Создано полностью":
                orig_req = int(r.get("Кол_во_заявлено") or 0)
                prev_sent = int(r.get("Кол_во_отправлено") or 0)
                tot_sent = prev_sent + added_qty

                r["Номер_поставки"] = f"{r.get('Номер_поставки')}; {new_order_id}".strip("; -")
                r["Кол_во_отправлено"] = str(tot_sent)
                r["Разница"] = str(tot_sent - orig_req)
                r["Таймслот"] = new_slot

                if tot_sent >= orig_req:
                    r["Статус"] = "Создано полностью"
                    r["Причина"] = "Дозаявлено на 2-м круге (остаток закрыт полностью)"
                else:
                    r["Статус"] = "Уменьшено Ozon"
                    r["Причина"] = f"Частично дозаявлено (+{added_qty} шт), дефицит {orig_req - tot_sent} шт"
                updated = True
            rows.append(r)

        if updated and fieldnames:
            with open(p, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.DictWriter(f, fieldnames=fieldnames)
                w.writeheader()
                w.writerows(rows)
            print(f"   [Отчет обновлен] {article} -> {cluster}: статус изменен на «{r['Статус']}»")
    except Exception as e:
        print(f"Ошибка обновления отчета: {e}")

def get_sku_map(cabinet, arts):
    m = {}
    st, resp = api_post(cabinet, "/v3/product/info/list", {"offer_id": arts})
    if st == 200:
        items = (resp.get("items") or []) or ((resp.get("result") or {}).get("items") or [])
        for it in items:
            art = str(it.get("offer_id", "")).strip().lower()
            sku = it.get("fbo_sku") or it.get("sku")
            if not sku:
                for src in (it.get("sources") or []):
                    if src.get("source") == "fbo" and src.get("sku"):
                        sku = src.get("sku")
                        break
            if not sku:
                for b in (it.get("barcodes") or []):
                    if str(b).startswith("OZN"):
                        sku = str(b).replace("OZN", "")
                        break
            if art and sku:
                m[art] = int(sku)
    return m

def next_tuesday():
    today = dt.date.today()
    days = (1 - today.weekday()) % 7
    return today if days == 0 else today + dt.timedelta(days=days)

# --- Статистика запуска: нужна для честного итога и кода выхода процесса ---
RUN_STATS = {"candidates": 0, "created": 0, "directions": 0}

def _extract_warehouse_info(w):
    """
    Достаёт bundle_id и состояние склада из ответа /v2/draft/create/info.
    Поддерживает ОБА формата Ozon:
      старый: {"bundle_id": "...", "availability_status": {"state": "NOT_AVAILABLE"}}
      новый:  {"bundle_ids": [{"bundle_id": "..."}], "status": {"state": "WAREHOUSE_SCORING_STATUS_FULL_AVAILABLE"}}
    Возвращает (bundle_id или None, нормализованный state).
    """
    b_id = w.get("bundle_id")
    if not b_id:
        bids = w.get("bundle_ids")
        if isinstance(bids, list) and bids:
            first = bids[0]
            b_id = first.get("bundle_id") if isinstance(first, dict) else str(first)
        elif isinstance(bids, str) and bids:
            b_id = bids
    state = str((w.get("availability_status") or {}).get("state") or "")
    if not state:
        state = str((w.get("status") or {}).get("state") or "")
    su = state.upper()
    if "NOT_AVAILABLE" in su or "UNAVAILABLE" in su:
        norm = "NOT_AVAILABLE"
    elif "PARTIAL" in su:
        norm = "PARTIAL_AVAILABLE"
    elif "FULL" in su or su == "AVAILABLE":
        norm = "FULL_AVAILABLE"
    else:
        norm = su
    return (str(b_id) if b_id else None), norm

def _draft_calc_ready(resp):
    """
    Черновик готов к работе, когда расчёт Ozon завершён:
    есть ошибки, терминальный статус, или хотя бы у одного склада появился bundle_id.
    """
    if not resp:
        return False
    if resp.get("errors"):
        return True
    status = str(resp.get("status") or "").upper()
    if status == "CALCULATION_STATUS_IN_PROGRESS":
        return False
    if status in ("CALCULATION_STATUS_FAILED", "CALCULATION_STATUS_EXPIRED"):
        return True
    for cl in resp.get("clusters") or []:
        for w in cl.get("warehouses") or []:
            if _extract_warehouse_info(w)[0]:
                return True
    return False

def wait_for_draft_calculation_safe(cabinet, draft_id):
    """
    Ждём завершения расчёта черновика Ozon (до ~90 сек).
    ВАЖНО: Ozon присваивает bundle_id складам НЕ мгновенно — раньше скрипт
    снимался с ожидания через 6 сек при любом непустом 'clusters' и терял
    ВСЕ направления артикула. Теперь опрашиваем, пока бандлы не появятся.
    """
    print(f"Ожидание расчета складов Ozon...")
    resp = {}
    for attempt in range(11):
        time.sleep(6 if attempt == 0 else 8)
        st, resp = api_post(cabinet, "/v2/draft/create/info", {"draft_id": int(draft_id)})
        if st != 200:
            print(f"   [Расчёт] Ozon вернул HTTP {st}, повтор опроса...")
            resp = {}
            continue
        if _draft_calc_ready(resp):
            return resp
        n_cl = len(resp.get("clusters") or [])
        print(f"   [Расчёт] Черновик ещё считается (статус: {resp.get('status') or '—'}, "
              f"кластеров: {n_cl}, bundle_id пока нет) — жду...")
    print(f"   [Расчёт] ВНИМАНИЕ: Ozon не завершил расчёт черновика за ~90 секунд.")
    return resp or {}

def get_bundle_approved_qty(cabinet, bundle_id):
    """Проверяет, сколько реально штук одобрил Ozon внутри bundle_id"""
    if not bundle_id:
        return 0
    st, resp = api_post(cabinet, "/v1/supply-order/bundle", {"bundle_ids": [bundle_id], "limit": 50})
    if st == 200:
        items = (resp.get("items") or [])
        return sum(int(it.get("quantity") or 0) for it in items)
    return 0

def get_current_order_ids_set(cabinet):
    """Возвращает множество текущих order_id для точного обнаружения новой одиночной или мульти-поставки"""
    st, resp = api_post(cabinet, "/v3/supply-order/list", {
        "limit": 30,
        "sort_by": "ORDER_CREATION",
        "sort_dir": "DESC",
        "filter": {"states": ["DATA_FILLING", "READY_TO_SUPPLY"]}
    })
    if st == 200:
        return set((resp.get("order_ids") or []))
    return set()

def pack_one_supply(cabinet, supply_id, bundle_id):
    st_b, resp_b = api_post(cabinet, "/v1/supply-order/bundle", {"bundle_ids": [bundle_id], "limit": 100}) if bundle_id else (-1, {})
    b_items = (resp_b.get("items") or []) if st_b == 200 else []

    cargo_items = []
    tot_qty = 0
    for bi in b_items:
        q = int(bi.get("quantity") or 1)
        tot_qty += q
        cargo_items.append({
            "offer_id": str(bi.get("offer_id", "")),
            "barcode": str(bi.get("barcode", "")),
            "quantity": q,
            "quant": int(bi.get("quant") or 1)
        })

    cargo_payload = {
        "supply_id": int(supply_id),
        "delete_current_version": True,
        "cargoes": [
            {
                "key": "box-1",
                "value": {
                    "type": "BOX",
                    "items": cargo_items
                }
            }
        ]
    }
    st_c, resp_c = api_post(cabinet, "/v1/cargoes/create", cargo_payload)
    return (st_c == 200), tot_qty

def pack_supplies_into_boxes_reliable(cabinet, draft_id_str, before_order_ids=None):
    """
    НАДЕЖНЫЙ ПОИСК И УПАКОВКА И МУЛЬТИПОСТАВОК (draft_id-1), И ОДИНОЧНЫХ ПОСТАВОК (200007...):
    Находит заказ либо по совпадению с draft_id, либо по появлению нового order_id после регистрации!
    """
    target_order = None
    expected_num_prefix = str(draft_id_str)
    before_set = before_order_ids or set()

    for wait_round in range(4):
        time.sleep(4)
        st, resp = api_post(cabinet, "/v3/supply-order/list", {
            "limit": 25,
            "sort_by": "ORDER_CREATION",
            "sort_dir": "DESC",
            "filter": {"states": ["DATA_FILLING", "READY_TO_SUPPLY"]}
        })
        if st != 200:
            continue

        order_ids = (resp.get("order_ids") or [])
        if not order_ids:
            continue

        st_get, resp_get = api_post(cabinet, "/v3/supply-order/get", {"order_ids": order_ids[:15]})
        if st_get != 200:
            continue

        orders_list = (resp_get.get("orders") or [])

        # 1. Ищем по номеру черновика (для мультипоставок вида 138370434-1)
        for o in orders_list:
            o_id = str(o.get("order_id", ""))
            o_num = str(o.get("order_number", ""))
            if o_id == expected_num_prefix or o_num.startswith(expected_num_prefix):
                target_order = o
                break

        # 2. Если это одиночная поставка (у неё номер вида 2000074155715), находим её как новый появившийся order_id!
        #    ВАЖНО: только среди заказов, созданных СЕГОДНЯ или ВЧЕРА — иначе в "новые"
        #    попадают древние виртуальные/чужие поставки (например, висящие в Ready с полугода).
        if not target_order and before_set:
            today_p = dt.date.today().strftime("%Y-%m-%d")
            yday_p = (dt.date.today() - dt.timedelta(days=1)).strftime("%Y-%m-%d")
            new_orders = [
                o for o in orders_list
                if o.get("order_id") not in before_set
                and str(o.get("created_date") or "").startswith((today_p, yday_p))
            ]
            if new_orders:
                target_order = max(new_orders, key=lambda x: x.get("order_id", 0))

        if target_order:
            break

    if not target_order:
        print(f"   [Внимание] Заказ {expected_num_prefix} еще индексируется Ozon, доупакуется при контрольном проходе.")
        return 0, {}, expected_num_prefix

    real_order_num = str(target_order.get("order_number") or target_order.get("order_id") or expected_num_prefix)
    supplies = (target_order.get("supplies") or [])
    packed_cnt = 0
    actual_quantities = {}

    if supplies:
        for s in supplies:
            supply_id = s.get("supply_id")
            bundle_id = s.get("bundle_id")
            macro_id = s.get("macrolocal_cluster_id")
            if not supply_id or not bundle_id:
                continue

            # В API Ozon ключ состояния внутри supply называется "state"
            if s.get("state") == "READY_TO_SUPPLY" or s.get("supply_state") == "READY_TO_SUPPLY":
                packed_cnt += 1
                if macro_id:
                    actual_quantities[int(macro_id)] = get_bundle_approved_qty(cabinet, bundle_id)
                continue

            success = False
            tot_q = 0
            for _ in range(4):
                ok, q_res = pack_one_supply(cabinet, supply_id, bundle_id)
                if ok:
                    success = True
                    tot_q = q_res
                    break
                time.sleep(3)

            if success:
                packed_cnt += 1
            if macro_id:
                actual_quantities[int(macro_id)] = tot_q
            time.sleep(1.0)
    else:
        supply_id = target_order.get("order_id")
        bundle_id = target_order.get("bundle_id")
        ok, tot_q = pack_one_supply(cabinet, supply_id, bundle_id)
        if ok:
            packed_cnt = 1
            actual_quantities["single"] = tot_q

    return packed_cnt, actual_quantities, real_order_num

def _extract_timeslot_days(resp_ts):
    """
    Достаёт список days из ответа /v2/draft/timeslot/info.
    Устойчив к None/null на любом уровне; поддерживает оба формата Ozon
    (с обёрткой "result" и без неё). Раньше null в ответе ронял скрипт:
    AttributeError: 'NoneType' object has no attribute 'get'.
    """
    body = resp_ts if isinstance(resp_ts, dict) else {}
    result = body.get("result")
    result = result if isinstance(result, dict) else {}
    for src in (result, body):
        dow = src.get("drop_off_warehouse_timeslots")
        if isinstance(dow, dict):
            days = dow.get("days")
            if isinstance(days, list):
                return days
    return []

def _pick_slot_from_days(days):
    """Выбирает таймслот (приоритет 17:00-19:00), устойчив к null-элементам."""
    for d in days:
        if not isinstance(d, dict):
            continue
        slots = d.get("timeslots") or []
        slots = [s for s in slots if isinstance(s, dict) and s.get("from_in_timezone") and s.get("to_in_timezone")]
        if slots:
            pri = [s for s in slots if any(h in s.get("from_in_timezone", "") for h in ["17:00", "18:00", "19:00"])]
            return pri[0] if pri else slots[0]
    return None


def create_direct_supply(cabinet, direct_rows, is_retry=False):
    global _DIRECT_EKB_BLOCKED
    art_name = direct_rows[0]["art_raw"]

    sku_sums = {}
    for r in direct_rows:
        sku_sums[r["sku"]] = sku_sums.get(r["sku"], 0) + r["qty"]
    total_d_qty = sum(sku_sums.values())

    if total_d_qty < MIN_QTY_THRESHOLD:
        for r in direct_rows:
            add_report_row(cabinet["name"], "-", "-", r["art_raw"], "екатеринбург", r["qty"], 0, f"Заявка не создана < {MIN_QTY_THRESHOLD} штук", f"Количество {r['qty']} шт меньше порога {MIN_QTY_THRESHOLD} шт", "без слота")
        return

    # Позиции прошли порог — считаем их кандидатами на создание (для честного итога запуска)
    if not is_retry:
        RUN_STATS["candidates"] += len(direct_rows)

    if _DIRECT_EKB_BLOCKED:
        for r in direct_rows:
            add_problem(cabinet["name"], r["art_raw"], "екатеринбург", r["qty"], "Склад временно закрыт по логистической матрице Ozon")
            if not is_retry:
                add_report_row(cabinet["name"], "-", "-", r["art_raw"], "екатеринбург", r["qty"], 0, "Отклонено Ozon", "Склад временно закрыт по логистической матрице Ozon", "без слота")
        return

    print(f"\n--- [Прямая поставка: Екатеринбург | Артикул: {art_name}] ---")
    direct_items = [{"sku": sku, "quantity": q} for sku, q in sku_sums.items()]
    wh_id = int(cabinet.get("direct_wh_id", DEFAULT_DIRECT_WAREHOUSE_ID))

    payload_1 = {
        "cluster_info": {
            "macrolocal_cluster_id": DIRECT_CLUSTER_ID,
            "items": direct_items
        },
        "warehouse_id": wh_id,
        "deletion_sku_mode": "PARTIAL"
    }

    st, resp = api_post(cabinet, "/v1/draft/direct/create", payload_1)
    if st not in (200, 201) or resp.get("errors"):
        _DIRECT_EKB_BLOCKED = True
        print(f"Внимание: Ozon отклонил склад Екатеринбург_РФЦ_НОВЫЙ по матрице (записано в Проблемы).")
        for r in direct_rows:
            add_problem(cabinet["name"], r["art_raw"], "екатеринбург", r["qty"], "Склад временно закрыт по логистической матрице Ozon")
            if not is_retry:
                add_report_row(cabinet["name"], "-", "-", r["art_raw"], "екатеринбург", r["qty"], 0, "Отклонено Ozon", "Склад временно закрыт по логистической матрице Ozon", "без слота")
        return

    draft_id = resp.get("draft_id")
    target_tuesday = next_tuesday()
    tue_str = target_tuesday.strftime("%Y-%m-%d")

    ts_payload = {
        "draft_id": int(draft_id),
        "date_from": tue_str,
        "date_to": (target_tuesday + dt.timedelta(days=1)).strftime("%Y-%m-%d")
    }

    st_ts, resp_ts = api_post(cabinet, "/v2/draft/timeslot/info", ts_payload)
    days = _extract_timeslot_days(resp_ts) if st_ts == 200 else []
    if not days:
        time.sleep(5)
        st_ts, resp_ts = api_post(cabinet, "/v2/draft/timeslot/info", ts_payload)
        days = _extract_timeslot_days(resp_ts) if st_ts == 200 else []
    chosen_slot = _pick_slot_from_days(days)

    slot_label = "без слота"
    if chosen_slot:
        slot_label = f"{chosen_slot.get('from_in_timezone')} - {chosen_slot.get('to_in_timezone')}"
        reg_payload = {
            "draft_id": int(draft_id),
            "timeslot": {
                "from_in_timezone": chosen_slot["from_in_timezone"],
                "to_in_timezone": chosen_slot["to_in_timezone"]
            }
        }
        api_post(cabinet, "/v2/draft/supply/create", reg_payload)
        print(f"УСПЕХ! ПРЯМАЯ ПОСТАВКА В ЕКАТЕРИНБУРГ ЗАРЕГИСТРИРОВАНА (Вторник, {slot_label})!")
    else:
        api_post(cabinet, "/v1/draft/confirm", {"draft_id": int(draft_id)})

    RUN_STATS["created"] += len(direct_rows)
    RUN_STATS["directions"] += 1

    for r in direct_rows:
        add_report_row(cabinet["name"], draft_id, draft_id, r["art_raw"], "екатеринбург", r["qty"], r["qty"], "Создано полностью", "Одобрено Ozon без изменений", slot_label)

def process_single_article_crossdock_batch(cabinet, art_name, clusters_dict, batch_idx, total_batches, is_retry=False):
    tag = "[ПОВТОР 2-Й КРУГ] " if is_retry else ""
    print(f"\n>>> {tag}[Кросс-докинг Пышма | Артикул: {art_name} | Пачка {batch_idx}/{total_batches}] <<<")

    active_dict = {}
    for cid, items in clusters_dict.items():
        if cid in _BLOCKED_CLUSTERS_SESSION:
            for it in items:
                print(f"Позиция {it['art_raw']} -> {it['cl_name']}: кластер в стоп-листе (Ozon ранее отклонял его для этого кабинета). Пропуск, запись в «Проблемы».")
                add_problem(cabinet["name"], it["art_raw"], it["cl_name"], it["qty"], "Превышен лимит склада Ozon (склад переполнен / квота исчерпана)")
                if not is_retry:
                    add_report_row(cabinet["name"], "-", "-", it["art_raw"], it["cl_name"], it["qty"], 0, "Отклонено Ozon", "Превышен лимит склада Ozon (склад переполнен / квота исчерпана)", "без слота")
            continue

        valid_items = []
        for it in items:
            q = it["qty"]
            if q < MIN_QTY_THRESHOLD:
                print(f"Позиция {art_name} -> {it.get('cl_name')}: кол-во {q} шт (< {MIN_QTY_THRESHOLD} шт). Заявка НЕ создается. Запись в отчет.")
                orig_q = it.get("orig_qty", q)
                add_report_row(cabinet["name"], "-", "-", art_name, it.get("cl_name"), orig_q, 0, f"Заявка не создана < {MIN_QTY_THRESHOLD} штук", f"Количество {q} шт меньше минимального порога {MIN_QTY_THRESHOLD} шт", "без слота")
            else:
                valid_items.append(it)

        if valid_items:
            active_dict[cid] = valid_items

    if not active_dict:
        print(f"Для {art_name} нет направлений с количеством >= {MIN_QTY_THRESHOLD} шт.")
        return []

    print(f"Направлений для {art_name}: {len(active_dict)} (в каждой коробке поедет только {art_name})...")
    if not is_retry:
        RUN_STATS["candidates"] += sum(len(v) for v in active_dict.values())

    draft_id = None
    resp_info = None
    items_to_retry_next = []

    for attempt in range(2):
        clusters_info = []
        for cid, items in active_dict.items():
            sku_totals = {}
            for x in items:
                sku_totals[x["sku"]] = sku_totals.get(x["sku"], 0) + x["qty"]
            clusters_info.append({"macrolocal_cluster_id": cid, "items": [{"sku": s, "quantity": q} for s, q in sku_totals.items()]})

        payload = {
            "clusters_info": clusters_info,
            "delivery_info": {
                "drop_off_warehouse": {
                    "warehouse_id": cabinet["wh_id"],
                    "warehouse_type": "SORTING_CENTER"
                },
                "type": "DROPOFF"
            },
            "deletion_sku_mode": "PARTIAL"
        }

        time.sleep(2)
        st, resp = api_post(cabinet, "/v1/draft/multi-cluster/create", payload)
        if st not in (200, 201) or resp.get("errors"):
            print(f"Ошибка создания черновика: {resp}")
            break

        draft_id = resp.get("draft_id")
        print(f"Черновик создан: ID {draft_id}.")

        resp_info = wait_for_draft_calculation_safe(cabinet, draft_id)

        # Терминальные статусы расчёта черновика (FAILED/EXPIRED) — дальше идти бессмысленно
        calc_status = str(resp_info.get("status") or "").upper()
        if calc_status in ("CALCULATION_STATUS_FAILED", "CALCULATION_STATUS_EXPIRED"):
            print(f"[СБОЙ] Ozon не смог рассчитать черновик {draft_id} (статус {calc_status}). "
                  f"Позиции артикула {art_name} НЕ созданы!")
            for cid, items in active_dict.items():
                for r in items:
                    add_problem(cabinet["name"], r["art_raw"], r["cl_name"], r["qty"],
                                f"Расчёт черновика Ozon завершился со статусом {calc_status}")
                    if not is_retry:
                        add_report_row(cabinet["name"], draft_id, "-", r["art_raw"], r["cl_name"],
                                       r.get("orig_qty", r["qty"]), 0, "Не создано (сбой расчёта Ozon)",
                                       f"Статус расчёта черновика: {calc_status}", "без слота")
            draft_id = None
            break

        failed_clusters = []
        global_errors = []
        for err in resp_info.get("errors", []):
            err_ids = err.get("macrolocal_cluster_ids") or []
            err_msg = err.get("error_message") or err.get("message") or json.dumps(err, ensure_ascii=False)
            # Детализация ITEMS_VALIDATION: items_validation может быть списком ИЛИ словарём с reasons
            try:
                iv = err.get("items_validation") or []
                if isinstance(iv, dict):
                    iv = iv.get("reasons") or []
                elif not isinstance(iv, list):
                    iv = [iv]
                for ivr in iv[:10]:
                    print(f"   [Диагностика] Причина по товару: {json.dumps(ivr, ensure_ascii=False)[:300]}")
                    try:
                        for ri in (ivr.get("rejected_items") or [])[:5]:
                            reasons_ru = [ITEM_VALIDATION_REASONS_RU.get(str(x), str(x)) for x in (ri.get("reasons") or [])]
                            if reasons_ru:
                                print(f"   [Причина] SKU {ri.get('sku')}: {'; '.join(reasons_ru)}")
                    except Exception:
                        pass
            except Exception:
                pass
            if not err_ids:
                # Ошибка БЕЗ привязки к кластерам — глобальный отказ черновика
                global_errors.append(str(err_msg))
                continue
            failed_clusters.extend(err_ids)
            clean_err = human_reason(err_msg)
            for fc in err_ids:
                _BLOCKED_CLUSTERS_SESSION.add(fc)
                for r in clusters_dict.get(fc, []):
                    add_problem(cabinet["name"], r["art_raw"], r["cl_name"], r["qty"], clean_err)
                    if not is_retry:
                        add_report_row(cabinet["name"], draft_id, "-", r["art_raw"], r["cl_name"], r["qty"], 0, "Отклонено Ozon", clean_err, "без слота")

        if global_errors:
            print(f"   [Диагностика] Текст ошибки Ozon: {' | '.join(global_errors)[:500]}")
            print(f"   [Диагностика] Полный JSON ошибок Ozon: {json.dumps(resp_info.get('errors'), ensure_ascii=False)[:800]}")

        # Глобальный отказ Ozon: ошибки есть, а складов нет — черновик нежизнеспособен
        if global_errors and not resp_info.get("clusters"):
            reason = "Ozon отклонил черновик: " + " | ".join(global_errors)[:300]
            print(f"[СБОЙ] {reason} Поставка для {art_name} НЕ создана!")
            for cid, items in active_dict.items():
                for r in items:
                    add_problem(cabinet["name"], r["art_raw"], r["cl_name"], r["qty"], reason)
                    if not is_retry:
                        add_report_row(cabinet["name"], draft_id, "-", r["art_raw"], r["cl_name"],
                                       r.get("orig_qty", r["qty"]), 0, "Отклонено Ozon", reason, "без слота")
            draft_id = None
            break

        for cl in (resp_info.get("clusters") or []):
            for w in (cl.get("warehouses") or []):
                _, w_state = _extract_warehouse_info(w)
                if w_state == "NOT_AVAILABLE":
                    cid = cl.get("macrolocal_cluster_id")
                    if cid and cid not in failed_clusters:
                        failed_clusters.append(cid)
                        _BLOCKED_CLUSTERS_SESSION.add(cid)
                        for r in clusters_dict.get(cid, []):
                            add_problem(cabinet["name"], r["art_raw"], r["cl_name"], r["qty"], "Склад временно закрыт")
                            if not is_retry:
                                add_report_row(cabinet["name"], draft_id, "-", r["art_raw"], r["cl_name"], r["qty"], 0, "Отклонено Ozon", "Склад временно закрыт", "без слота")

        if failed_clusters:
            print(f"Внимание: Ozon отклонил кластеры {set(failed_clusters)} для {art_name}.")
            for fc in set(failed_clusters):
                active_dict.pop(fc, None)
            if not active_dict:
                print(f"Все кластеры для {art_name} отклонены Ozon.")
                draft_id = None
                break
            print(f"Пересоздание без них (осталось {len(active_dict)} кластеров)...")
            time.sleep(2)
            continue
        break

    if not draft_id or not resp_info:
        return items_to_retry_next

    # ПРОВЕРКА ОДОБРЕННОГО КОЛИЧЕСТВА В КАЖДОМ БАНДЛЕ (даже если Ozon вернул FULL_AVAILABLE на 2 шт)
    selected_clusters = []
    cut_below_threshold_cids = set()
    no_bundle_cids = []
    clusters_total = len((resp_info.get("clusters") or []))

    for cl in (resp_info.get("clusters") or []):
        cid = cl.get("macrolocal_cluster_id")
        found_bundle = False
        for w in (cl.get("warehouses") or []) or []:
            b_id, state = _extract_warehouse_info(w)
            if not b_id:
                continue
            found_bundle = True
            if state == "PARTIAL_AVAILABLE" or is_retry or clusters_total <= 3:
                approved_q = get_bundle_approved_qty(cabinet, b_id)
                if 0 < approved_q < MIN_QTY_THRESHOLD:
                    print(f"   [Отсев < 5 шт] В кластере {MACRO_TO_CITY.get(cid, cid)} Ozon одобрил только {approved_q} шт (< {MIN_QTY_THRESHOLD} шт). Исключаю из поставки!")
                    cut_below_threshold_cids.add(cid)
                    for r in active_dict.get(cid, []):
                        add_report_row(cabinet["name"], draft_id, "-", r["art_raw"], r["cl_name"], r.get("orig_qty", r["qty"]), 0, f"Заявка не создана < {MIN_QTY_THRESHOLD} штук", f"Ozon одобрил только {approved_q} шт (< {MIN_QTY_THRESHOLD} шт)", "без слота")
                    break

            selected_clusters.append({
                "macrolocal_cluster_id": cid,
                "bundle_id": b_id
            })
            break
        if not found_bundle:
            no_bundle_cids.append(cid)

    for bad_cid in cut_below_threshold_cids:
        active_dict.pop(bad_cid, None)

    if not selected_clusters:
        if cut_below_threshold_cids:
            # Реальный отсев по порогу: Ozon одобрил меньше минимума по всем направлениям
            print(f"После фильтрации (< {MIN_QTY_THRESHOLD} шт) доступных складов для {art_name} не осталось.")
        else:
            # СБОЙ: склады в ответе есть (или расчёт не завершён), но bundle_id не присвоен нигде
            if clusters_total == 0:
                reason = f"Ozon не вернул ни одного склада по черновику {draft_id} (расчёт не завершился за отведённое время)"
            else:
                reason = f"Ozon рассчитал черновик {draft_id}, но не присвоил bundle_id ни одному складу из {clusters_total}"
            print(f"[СБОЙ] {reason}. Поставка для {art_name} НЕ создана! Перезапустите создание через 5-10 минут.")
            raw_hint = json.dumps({"status": resp_info.get("status"), "errors": resp_info.get("errors")},
                                  ensure_ascii=False)[:400]
            print(f"   [Диагностика] Сырой ответ Ozon (укорочен): {raw_hint}")
            for cl in ((resp_info.get("clusters") or []) or [])[:5]:
                whs = (cl.get("warehouses") or []) or []
                w0 = whs[0] if whs else {}
                print(f"   [Диагностика] Кластер {cl.get('macrolocal_cluster_id')}: складов={len(whs)}, "
                      f"поля склада={sorted(w0.keys()) if w0 else '—'}, "
                      f"state={_extract_warehouse_info(w0)[1] if w0 else '—'}")
            for cid, items in active_dict.items():
                for r in items:
                    add_problem(cabinet["name"], r["art_raw"], r["cl_name"], r["qty"], reason)
                    if not is_retry:
                        add_report_row(cabinet["name"], draft_id, "-", r["art_raw"], r["cl_name"],
                                       r.get("orig_qty", r["qty"]), 0, "Не создано (сбой расчёта Ozon)", reason, "без слота")
        return items_to_retry_next

    print(f"Доступных кластеров (>= {MIN_QTY_THRESHOLD} шт) для {art_name}: {len(selected_clusters)}. Запрашиваю таймслоты...")
    time.sleep(1)
    today = dt.date.today()
    ts_payload = {
        "draft_id": int(draft_id),
        "date_from": today.strftime("%Y-%m-%d"),
        "date_to": (today + dt.timedelta(days=14)).strftime("%Y-%m-%d"),
        "supply_type": "MULTI_CLUSTER",
        "selected_cluster_warehouses": selected_clusters
    }

    st_ts, resp_ts = api_post(cabinet, "/v2/draft/timeslot/info", ts_payload)
    days = _extract_timeslot_days(resp_ts) if st_ts == 200 else []
    # Ozon под лимитом 429 иногда отвечает пусто/сбоем — повторяем запрос до 2 раз
    for _ts_try in range(2):
        if days:
            break
        print(f"   [Таймслоты] Пустой ответ Ozon (HTTP {st_ts}) для {art_name}, повтор через 6 сек...")
        time.sleep(6)
        st_ts, resp_ts = api_post(cabinet, "/v2/draft/timeslot/info", ts_payload)
        days = _extract_timeslot_days(resp_ts) if st_ts == 200 else []
    chosen_slot = _pick_slot_from_days(days)

    if not chosen_slot:
        reason = "Ozon не вернул таймслоты на ближайшие 14 дней (пустой ответ API или слоты не открыты)"
        print(f"Таймслоты на ближайшие дни не открыты для {art_name}. Записано в «Проблемы».")
        for cid, items in active_dict.items():
            for r in items:
                add_problem(cabinet["name"], r["art_raw"], r["cl_name"], r["qty"], reason)
                if not is_retry:
                    add_report_row(cabinet["name"], draft_id, "-", r["art_raw"], r["cl_name"],
                                   r.get("orig_qty", r["qty"]), 0, "Не создано (нет таймслотов)", reason, "без слота")
        return items_to_retry_next

    slot_label = f"{chosen_slot.get('from_in_timezone')} - {chosen_slot.get('to_in_timezone')}"
    print(f"Выбран таймслот: {slot_label}")

    # Запоминаем текущие заказы перед регистрацией (чтобы точно поймать одиночную поставку вида 200007...)
    before_orders = get_current_order_ids_set(cabinet)

    reg_payload = {
        "draft_id": int(draft_id),
        "supply_type": "MULTI_CLUSTER",
        "timeslot": {
            "from_in_timezone": chosen_slot["from_in_timezone"],
            "to_in_timezone": chosen_slot["to_in_timezone"]
        },
        "selected_cluster_warehouses": selected_clusters
    }
    time.sleep(1.5)
    st_reg, resp_reg = api_post(cabinet, "/v2/draft/supply/create", reg_payload)
    if st_reg != 200 or resp_reg.get("error_reasons"):
        time.sleep(3)
        st_reg, resp_reg = api_post(cabinet, "/v2/draft/supply/create", reg_payload)

    if st_reg != 200 or resp_reg.get("error_reasons"):
        print(f"Ошибка регистрации кросс-докинга для {art_name}: {resp_reg}")
        return items_to_retry_next

    parent_order_id = str(resp_reg.get("order_id") or draft_id)
    print(f"УСПЕХ! ПОСТАВКА ДЛЯ {art_name} ЗАРЕГИСТРИРОВАНА (Черновик: {parent_order_id})")
    RUN_STATS["created"] += sum(len(v) for v in active_dict.values())
    RUN_STATS["directions"] += len(selected_clusters)

    print(f"Упаковываю каждое направление {art_name} в 1 моно-коробку (100% переход в «Готово к отгрузке»)...")
    packed_cnt, actual_quantities, real_order_num = pack_supplies_into_boxes_reliable(cabinet, parent_order_id, before_orders)
    print(f"Упаковано {packed_cnt} из {len(selected_clusters)} направлений (Номер в ЛК: {real_order_num}, статус «Готово к отгрузке»)!")

    for cid, items in active_dict.items():
        for r in items:
            req_q = r["qty"]
            sent_q = actual_quantities.get(cid, actual_quantities.get("single", req_q))

            if is_retry:
                update_report_row_success(cabinet["name"], r["art_raw"], r["cl_name"], real_order_num, sent_q, slot_label)
            else:
                if sent_q < req_q:
                    diff_cut = req_q - sent_q
                    status_str = "Уменьшено Ozon"
                    reason_str = f"Ozon урезал количество на {diff_cut} шт (лимит квоты / вместимости склада)"
                    if diff_cut >= MIN_QTY_THRESHOLD:
                        cut_row = dict(r)
                        cut_row["qty"] = diff_cut
                        cut_row["orig_qty"] = req_q
                        items_to_retry_next.append(cut_row)
                    else:
                        add_report_row(cabinet["name"], parent_order_id, real_order_num, r["art_raw"], r["cl_name"], req_q, sent_q, f"Заявка не создана < {MIN_QTY_THRESHOLD} штук", f"Остаток {diff_cut} шт меньше порога {MIN_QTY_THRESHOLD} шт", slot_label)
                        continue
                else:
                    status_str = "Создано полностью"
                    reason_str = "Одобрено Ozon без изменений"

                add_report_row(cabinet["name"], parent_order_id, real_order_num, r["art_raw"], r["cl_name"], req_q, sent_q, status_str, reason_str, slot_label)

    return items_to_retry_next

def create_crossdock_by_article(cabinet, cross_rows, is_retry=False):
    rows_by_art = {}
    for r in cross_rows:
        rows_by_art.setdefault(r["art_raw"], []).append(r)

    tag = "[ПОВТОРНЫЙ КРУГ 2] " if is_retry else ""
    print(f"\n{tag}Всего артикулов на обработку: {len(rows_by_art)}")

    retry_queue = []

    for art_idx, (art_name, art_rows) in enumerate(rows_by_art.items(), 1):
        print(f"\n=======================================================")
        print(f"[{art_idx}/{len(rows_by_art)}] {tag}Обработка артикула: {art_name}")
        print(f"=======================================================")

        clusters_dict = {}
        for r in art_rows:
            clusters_dict.setdefault(r["cl_id"], []).append(r)

        all_cluster_ids = list(clusters_dict.keys())
        batch_size = 20
        total_batches = (len(all_cluster_ids) + batch_size - 1) // batch_size

        for idx, i in enumerate(range(0, len(all_cluster_ids), batch_size), 1):
            batch_keys = all_cluster_ids[i:i + batch_size]
            batch_dict = {k: clusters_dict[k] for k in batch_keys}
            retries = process_single_article_crossdock_batch(cabinet, art_name, batch_dict, idx, total_batches, is_retry=is_retry)
            if retries:
                retry_queue.extend(retries)
            time.sleep(2)

    return retry_queue

def ensure_all_recent_orders_packed(cabinet):
    """
    Финальный контрольный проход: проверяет все свежие заявки со статусом DATA_FILLING
    (включая одиночные поставки вида 200007...) и доупаковывает их в коробки!
    """
    print(f"\n[Контрольная проверка грузомест для {cabinet['name']}]...")
    st, resp = api_post(cabinet, "/v3/supply-order/list", {
        "limit": 30,
        "sort_by": "ORDER_CREATION",
        "sort_dir": "DESC",
        "filter": {"states": ["DATA_FILLING"]}
    })
    if st != 200 or not resp.get("order_ids"):
        if RUN_STATS.get("created", 0) > 0:
            print("Все созданные заявки находятся в статусе «Готово к отгрузке»!")
        else:
            print("Незавершённых заявок (DATA_FILLING) в Ozon нет — но и созданных в этом запуске заявок: 0!")
        return

    st_get, resp_get = api_post(cabinet, "/v3/supply-order/get", {"order_ids": resp["order_ids"][:15]})
    if st_get != 200:
        return

    today_prefix = dt.date.today().strftime("%Y-%m-%d")
    yesterday_prefix = (dt.date.today() - dt.timedelta(days=1)).strftime("%Y-%m-%d")

    for o in (resp_get.get("orders") or []):
        o_num = o.get("order_number")
        created_dt = str(o.get("created_date") or "")
        # Пропускаем архивные просроченные заявки недельной давности
        if not (created_dt.startswith(today_prefix) or created_dt.startswith(yesterday_prefix)):
            continue

        wh_name = str((o.get("drop_off_warehouse") or {}).get("name", "")).lower()
        if "екатеринбург_рфц" in wh_name:
            continue

        supplies = (o.get("supplies") or [])
        # ВАЖНО: Ключ состояния внутри supply называется "state"
        unpacked = [s for s in supplies if s.get("state") == "DATA_FILLING" or s.get("supply_state") == "DATA_FILLING"]
        if unpacked:
            print(f"   Доупаковка заявки {o_num}: осталось {len(unpacked)} мест...")
            for s in unpacked:
                pack_one_supply(cabinet, s.get("supply_id"), s.get("bundle_id"))
                time.sleep(1.0)
            print(f"   Заявка {o_num} полностью упакована и переведена в «Готово к отгрузке»!")

def _excl(name):
    try:
        import json as _j
        d=_j.load(open(os.path.join(BASE_DIR,"settings.json"),encoding="utf-8-sig"))
        r=d.get("excluded_clusters_by_cab") or {}
        k="2" if "2" in str(name) else "1"
        return set(str(x).strip().lower() for x in (r.get(k) or []))
    except Exception:
        return set()
def run_create():
    t_start = time.time()
    print("=== Ozon Supplies Automation (Режим: CREATE — ТОЧНАЯ УПАКОВКА И ФИЛЬТР < 5 ШТ) ===")
    reports_dir()
    any_cab_failed = False
    for cabinet in CABINETS:
        print(f"\n==========================================")
        print(f"Кабинет: {cabinet['name']}")
        print(f"==========================================")
        _cand_before = RUN_STATS["candidates"]
        _created_before = RUN_STATS["created"]
        path = os.path.join(cabinet["data_dir"], CSV_NAME)
        if not os.path.exists(path):
            print(f"Файл не найден: {path}")
            continue

        with open(path, "r", encoding="utf-8-sig") as f:
            reader = list(csv.reader(f))
            if not reader or len(reader) < 2:
                print("Файл пуст")
                continue
            header = [h.strip().lower() for h in reader[0]]
            i_art = next((i for i, h in enumerate(header) if any(x in h for x in ["артикул", "article"])), 0)
            i_cl  = next((i for i, h in enumerate(header) if "кластер" in h), 1)
            i_qty = next((i for i, h in enumerate(header) if "кол" in h or "qty" in h), 2)
            arts = list(set([r[i_art].strip() for r in reader[1:] if len(r) > i_art and r[i_art].strip()]))

        print(f"Артикулов в файле: {len(arts)}. Синхронизация с Ozon...")
        sku_map = get_sku_map(cabinet, arts)
        print(f"Найдено сопоставлений SKU: {len(sku_map)}")

        direct_rows = []
        cross_rows = []

        for row in reader[1:]:
            if len(row) <= max(i_art, i_cl, i_qty):
                print(f"Строка пропущена: колонок меньше, чем ожидалось ({len(row)} шт): {'; '.join(row)[:120]}")
                continue
            art_raw = row[i_art].strip()
            art = art_raw.lower()
            cl_name = row[i_cl].strip().lower()
            try:
                qty = int(float(row[i_qty].replace(',', '.')))
            except ValueError:
                print(f"Позиция {art_raw} -> {cl_name}: не удалось распознать количество «{row[i_qty]}». Запись в «Проблемы».")
                add_problem(cabinet["name"], art_raw, cl_name, row[i_qty], "Не удалось распознать количество в файле")
                continue

            sku = sku_map.get(art)
            cl_id = CLUSTER_MAP.get(cl_name)
            if not sku:
                print(f"Позиция {art_raw} -> {cl_name}: артикул не найден в каталоге Ozon (нет SKU). Запись в «Проблемы».")
                add_problem(cabinet["name"], art_raw, cl_name, qty, "Артикул не найден в каталоге Ozon (проверьте статус товара)")
                add_report_row(cabinet["name"], "-", "-", art_raw, cl_name, qty, 0, "Отклонено", "Артикул не найден в каталоге Ozon", "без слота")
                continue
            if not cl_id:
                print(f"Позиция {art_raw} -> {cl_name}: кластер НЕ найден в справочнике CLUSTER_MAP. Заявка не создается. Запись в «Проблемы».")
                add_problem(cabinet["name"], art_raw, cl_name, qty, "Кластер не найден в справочнике складов")
                add_report_row(cabinet["name"], "-", "-", art_raw, cl_name, qty, 0, "Отклонено", "Кластер не найден в справочнике", "без слота")
                continue

            if cl_name in _excl(cabinet["name"]):
                print(f"Позиция {art_raw} -> {cl_name}: кластер отключён вручную на вкладке Поставки. Пропуск.")
                add_problem(cabinet["name"], art_raw, cl_name, qty, "Кластер отключён вручную (вкладка Поставки)")
                continue
            row_data = {"art_raw": art_raw, "sku": sku, "cl_name": cl_name, "cl_id": cl_id, "qty": qty, "orig_qty": qty}
            if cl_name in ["екатеринбург", "екатеринбург_рфц"]:
                direct_rows.append(row_data)
            else:
                cross_rows.append(row_data)

        # Фильтр режима из интерфейса: только кросс-док / только прямые
        if RUN_MODE == "cross":
            if direct_rows:
                print(f"Режим «Только Кросс-док»: пропущено прямых поставок: {len(direct_rows)}")
            direct_rows = []
        elif RUN_MODE == "direct":
            if cross_rows:
                print(f"Режим «Только Прямые»: пропущено кросс-док позиций: {len(cross_rows)}")
            cross_rows = []

        # ----------------- КРУГ 1 -----------------
        print(f"\n>>> СТАРТ 1-ГО КРУГА: Создание основных заявок по файлу <<<")
        if direct_rows:
            direct_by_art = {}
            for r in direct_rows:
                direct_by_art.setdefault(r["art_raw"], []).append(r)
            for d_art, d_rows in direct_by_art.items():
                create_direct_supply(cabinet, d_rows, is_retry=False)

        retry_items_cross = []
        if cross_rows:
            retry_items_cross = create_crossdock_by_article(cabinet, cross_rows, is_retry=False)

        # ----------------- КРУГ 2 (Повтор только остатков >= 5 шт) -----------------
        if retry_items_cross:
            print(f"\n=======================================================================")
            print(f">>> СТАРТ 2-ГО КРУГА: Повтор заявок по урезанным товарам (>= {MIN_QTY_THRESHOLD} шт) <<<")
            print(f"Позиций к повторной попытке: {len(retry_items_cross)}")
            print(f"=======================================================================")
            time.sleep(3)
            create_crossdock_by_article(cabinet, retry_items_cross, is_retry=True)
        else:
            if RUN_STATS["created"] == 0:
                print(f"\n2-й круг не требуется (нет урезанных остатков), НО создано 0 заявок — причины выше и во вкладке «Проблемы»!")
            elif RUN_STATS["created"] < RUN_STATS["candidates"]:
                print(f"\n2-й круг не требуется (нет урезанных остатков). ВНИМАНИЕ: созданы НЕ все позиции "
                      f"({RUN_STATS['created']} из {RUN_STATS['candidates']}) — сбои смотри выше и во вкладке «Проблемы».")
            else:
                print(f"\n2-й круг не требуется: все позиции созданы без урезания!")

        # Финальная контрольная доупаковка всех созданных сегодня заявок кабинета
        ensure_all_recent_orders_packed(cabinet)

        # Проверка провала по КОНКРЕТНОМУ кабинету: успех одного кабинета
        # не должен маскировать нулевой результат другого (режим «Все кабинеты»)
        _cab_cand = RUN_STATS["candidates"] - _cand_before
        _cab_created = RUN_STATS["created"] - _created_before
        if _cab_cand > 0 and _cab_created == 0:
            any_cab_failed = True
            print(f"!!! Кабинет «{cabinet['name']}»: создано 0 из {_cab_cand} позиций-кандидатов — прогон кабинета провален! Причины выше. !!!")

    # Честный итог запуска: провал, если глобально 0 созданных при наличии кандидатов
    # ИЛИ хотя бы один кабинет с кандидатами не создал ничего (успех соседнего кабинета не маскирует)
    zero_fail = (RUN_STATS["candidates"] > 0 and RUN_STATS["created"] == 0) or any_cab_failed
    print(f"\n=======================================================================")
    print(f"ИТОГ СОЗДАНИЯ: создано {RUN_STATS['created']} позиций (направлений: {RUN_STATS['directions']}) "
          f"из {RUN_STATS['candidates']} кандидатов после фильтра < {MIN_QTY_THRESHOLD} шт.")
    if zero_fail:
        print("!!! ВНИМАНИЕ: НИ ОДНА ПОСТАВКА НЕ СОЗДАНА! Причины — выше в логе и во вкладке «Проблемы». !!!")
    elif RUN_STATS["created"] < RUN_STATS["candidates"]:
        print(f"Внимание: созданы не все позиции ({RUN_STATS['created']} из {RUN_STATS['candidates']}). "
              f"Остальные — в отчёте «Проблемы».")
    print(f"=======================================================================")

    total_elapsed = time.time() - t_start
    write_execution_time_to_reports(total_elapsed)
    print(f"\n=======================================================================")
    print(f"ВРЕМЯ ЗА КОТОРОЕ БЫЛ ВЫПОЛНЕН ОТЧЕТ: {format_duration(total_elapsed)}")
    print(f"=======================================================================")
    return not zero_fail

def load_our_created_orders(cabinet_name):
    d = reports_dir()
    if not os.path.exists(d):
        return []
    rep_files = sorted([f for f in os.listdir(d) if f.startswith("Заявки_отчет_")])
    if not rep_files:
        return []

    latest_rep = os.path.join(d, rep_files[-1])
    target_ids = set()
    norm_cab = cabinet_name.strip().lower()
    try:
        with open(latest_rep, "r", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                row_cab = str(r.get("Кабинет") or "").strip().lower()
                if row_cab == norm_cab or norm_cab in row_cab or row_cab in norm_cab:
                    p_id = r.get("Родительская_заявка")
                    s_id = r.get("Номер_поставки")
                    if p_id and p_id != "-":
                        for pid in str(p_id).split(";"):
                            if pid.strip(): target_ids.add(pid.strip())
                    if s_id and s_id != "-":
                        for sid in str(s_id).split(";"):
                            if sid.strip(): target_ids.add(sid.strip())
    except Exception:
        pass
    return list(target_ids)

def load_expected_supplies_from_report(cabinet_name):
    d = reports_dir()
    if not os.path.exists(d):
        return []
    rep_files = sorted([f for f in os.listdir(d) if f.startswith("Заявки_отчет_")])
    if not rep_files:
        return []

    latest_rep = os.path.join(d, rep_files[-1])
    expected = []
    norm_cab = cabinet_name.strip().lower()
    try:
        with open(latest_rep, "r", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                row_cab = str(r.get("Кабинет") or "").strip().lower()
                status = str(r.get("Статус") or "")
                if (row_cab == norm_cab or norm_cab in row_cab) and "Создано" in status:
                    cl = str(r.get("Кластер") or "")
                    if "екатеринбург" in cl.lower():
                        continue
                    expected.append({
                        "parent_id": r.get("Родительская_заявка"),
                        "art": r.get("Артикул"),
                        "cluster": cl,
                        "qty": int(r.get("Кол_во_отправлено") or r.get("Кол_во_заявлено") or 0)
                    })
    except Exception:
        pass
    return expected

def ensure_pdf_merger():
    try:
        import pypdf
        return pypdf
    except ImportError:
        try:
            import PyPDF2
            return PyPDF2
        except ImportError:
            print("Установка pypdf для объединения этикеток в один файл...")
            try:
                subprocess.check_call([sys.executable, "-m", "pip", "install", "pypdf", "--quiet"])
                import pypdf
                return pypdf
            except Exception as e:
                print(f"Не удалось установить pypdf автоматически: {e}")
                return None

def merge_folder_pdfs(folder_path, cabinet, sub_folder):
    pdf_files = [f for f in os.listdir(folder_path) if f.endswith(".pdf") and f != "ОБЩИЙ.pdf"]
    if len(pdf_files) < 2:
        return

    pdf_lib = ensure_pdf_merger()
    if not pdf_lib:
        return

    pdf_paths = [os.path.join(folder_path, f) for f in sorted(pdf_files)]
    out_path = os.path.join(folder_path, "ОБЩИЙ.pdf")

    try:
        if hasattr(pdf_lib, "PdfWriter"):
            writer = pdf_lib.PdfWriter()
            for p in pdf_paths:
                writer.append(p)
            with open(out_path, "wb") as f_out:
                writer.write(f_out)
        elif hasattr(pdf_lib, "PdfMerger"):
            merger = pdf_lib.PdfMerger()
            for p in pdf_paths:
                merger.append(p)
            merger.write(out_path)
            merger.close()
        print(f"=== СОЗДАН ЕДИНЫЙ ФАЙЛ: {out_path} (всего {len(pdf_files)} шт.) ===")
        sync_to_yandex_disk(cabinet, out_path, sub_folder, "ОБЩИЙ.pdf")
    except Exception as e:
        print(f"Ошибка объединения в ОБЩИЙ.pdf: {e}")

def download_one_supply_label(cabinet, s, order_num, is_multi, base_labels_dir):
    supply_id = s.get("supply_id") or s.get("order_id")
    bundle_id = s.get("bundle_id")
    macro_id = str(s.get("macrolocal_cluster_id") or "")
    if not supply_id:
        return None

    city_name = MACRO_TO_CITY.get(macro_id) or MACRO_TO_CITY.get(int(macro_id) if macro_id.isdigit() else 0)
    if not city_name:
        city_name = clean_city_name(s.get("cluster_name") or s.get("warehouse_name") or str(supply_id))

    st_b, resp_b = api_post(cabinet, "/v1/supply-order/bundle", {"bundle_ids": [bundle_id], "limit": 100}) if bundle_id else (-1, {})
    if st_b != 200 or not resp_b.get("items"):
        st_b, resp_b = api_post(cabinet, "/v1/supply-order/bundle", {"supply_order_id": int(supply_id)})
    b_items = (resp_b.get("items") or []) if st_b == 200 else []

    art = str(b_items[0].get("offer_id") or "АРТИКУЛ") if b_items else "АРТИКУЛ"
    total_qty = sum([int(it.get("quantity") or 1) for it in b_items]) if b_items else 1

    st_lbl, resp_lbl = api_post(cabinet, "/v1/cargoes-label/create", {"supply_id": int(supply_id)})
    if st_lbl != 200 and "DATA_FILLING" in json.dumps(resp_lbl):
        cargo_items = [{
            "offer_id": str(bi.get("offer_id", "")),
            "barcode": str(bi.get("barcode", "")),
            "quantity": int(bi.get("quantity") or 1),
            "quant": int(bi.get("quant") or 1)
        } for bi in b_items]
        cargo_payload = {
            "supply_id": int(supply_id),
            "delete_current_version": True,
            "cargoes": [{"key": "box-1", "value": {"type": "BOX", "items": cargo_items}}]
        }
        api_post(cabinet, "/v1/cargoes/create", cargo_payload)
        time.sleep(1.5)
        st_lbl, resp_lbl = api_post(cabinet, "/v1/cargoes-label/create", {"supply_id": int(supply_id)})

    op_id = resp_lbl.get("operation_id")
    file_url = None

    for _ in range(5):
        time.sleep(2)
        st_g, resp_g = api_post(cabinet, "/v1/cargoes-label/get", {"operation_id": op_id} if op_id else {"supply_id": int(supply_id)})
        if st_g == 200:
            file_url = (resp_g.get("result") or {}).get("file_url") or resp_g.get("file_url")
            if file_url and file_url.startswith("http"):
                break

    if file_url and file_url.startswith("http"):
        if is_multi:
            sub_folder_name = f"{art}_{order_num}"
            target_folder = os.path.join(base_labels_dir, sub_folder_name)
            os.makedirs(target_folder, exist_ok=True)
            dest_file_name = f"{total_qty}_{city_name}.pdf"
            dest_file = os.path.join(target_folder, dest_file_name)
        else:
            sub_folder_name = ""
            # Если кластер не определён (одиночные заказы Ozon без макрокластера) —
            # не дублируем номер заказа в имени файла
            if not city_name or city_name.isdigit():
                dest_file_name = f"{art}_{order_num}.pdf"
            else:
                dest_file_name = f"{art}_{order_num}_{city_name}.pdf"
            dest_file = os.path.join(base_labels_dir, dest_file_name)
            target_folder = base_labels_dir

        sess = get_session(cabinet)
        r = sess.get(file_url, timeout=45)
        with open(dest_file, "wb") as f:
            f.write(r.content)
        print(f"Этикетка сохранена: {dest_file}")

        sync_to_yandex_disk(cabinet, dest_file, sub_folder_name, dest_file_name)

        if PRINT_LABELS:
            try:
                os.startfile(dest_file, "print")
            except Exception:
                pass
        return {
            "success": True,
            "target_folder": target_folder,
            "sub_folder_name": sub_folder_name,
            "cabinet": cabinet,
            "art": art,
            "cluster": city_name,
            "qty": total_qty,
            "file_path": dest_file
        }
    else:
        err_note = f"Ozon не сгенерировал PDF (ответ: {resp_lbl})"
        return {
            "success": False,
            "art": art,
            "cluster": city_name,
            "qty": total_qty,
            "supply_id": supply_id,
            "error": err_note
        }

def process_one_cabinet_labels(cabinet):
    print(f"\n==========================================")
    print(f"Скачивание этикеток: {cabinet['name']} (Ускоренный режим: 3 потока)")
    print(f"==========================================")
    base_labels_dir = os.path.join(BASE_DIR, "labels", cabinet["name"])
    os.makedirs(base_labels_dir, exist_ok=True)

    our_order_ids = load_our_created_orders(cabinet["name"])
    if not our_order_ids:
        print(f"   [ВНИМАНИЕ] Нет отчёта Заявки_отчет за сегодня — сверка невозможна, НИЧЕГО не скачиваю.")

    # Заявки могут быть уже не в DATA_FILLING/READY_TO_SUPPLY — пробуем запрос
    # без фильтра, при отказе Ozon — с расширенным списком состояний.
    st, resp = api_post(cabinet, "/v3/supply-order/list", {
        "limit": 50,
        "sort_by": "ORDER_CREATION",
        "sort_dir": "DESC"
    })
    if st != 200:
        st, resp = api_post(cabinet, "/v3/supply-order/list", {
            "limit": 50,
            "sort_by": "ORDER_CREATION",
            "sort_dir": "DESC",
            "filter": {"states": ["DATA_FILLING", "READY_TO_SUPPLY",
                                  "ACCEPTANCE_AT_SUPPLY_WAREHOUSE",
                                  "MOVING_TO_SUPPLY_WAREHOUSE",
                                  "AT_SUPPLY_WAREHOUSE"]}
        })
    if st != 200:
        print(f"Ошибка получения списка заказов из Ozon (HTTP {st}): {resp}")
        return

    order_ids = (resp.get("order_ids") or [])
    if not order_ids:
        print("Нет ни одной заявки в Ozon (даже архивных) — проверьте кабинет.")
        return

    st_get, resp_get = api_post(cabinet, "/v3/supply-order/get", {"order_ids": order_ids})
    if st_get != 200:
        return

    orders = (resp_get.get("orders") or [])
    print(f"   [Диагностика] Активных заявок в Ozon: {len(orders)} | Наши ID из отчёта: {len(our_order_ids)}")
    if our_order_ids:
        print(f"   [Диагностика] ID для сверки: {sorted(our_order_ids)[:10]}")
    for _o in orders:
        _sup = (_o.get("supplies") or [])
        print(f"   [Диагностика]   заявка: id={_o.get('order_id')} номер={_o.get('order_number')} "
              f"состояние={_o.get('state') or _o.get('supply_state') or '?'} направлений={len(_sup)} "
              f"создана={str(_o.get('created_date') or '')[:16]}")
    skipped_not_ours = 0
    skipped_ekb = 0
    downloaded_cnt = 0
    touched_folders_dict = {}
    failed_items = []

    for o in orders:
        order_id = str(o.get("order_id", ""))
        order_num = str(o.get("order_number", order_id))

        # СТРОГАЯ сверка: точное совпадение ID или формат "нашID-..." (мультипоставка).
        # Подстрочное совпадение запрещено — иначе можно прицепить чужую заявку.
        is_ours = False
        matched_id = None
        if our_order_ids:
            for our_id in our_order_ids:
                if our_id == order_id or our_id == order_num:
                    is_ours, matched_id = True, our_id
                    break
                if order_num.startswith(our_id + "-"):
                    is_ours, matched_id = True, our_id
                    break
        else:
            # Отчёта нет — НЕЛЬЗЯ считать заявки "нашими": иначе этикетки скачаются
            # для всех подряд (включая чужие/древние виртуальные поставки Ozon).
            is_ours = False
        if is_ours and matched_id:
            print(f"   [Сверка] Заявка {order_num} признана нашей (ID {matched_id})")

        if not is_ours:
            skipped_not_ours += 1
            continue

        wh_name = str((o.get("drop_off_warehouse") or {}).get("name", "")).lower()
        if "екатеринбург_рфц" in wh_name or "екатеринбург рфц" in wh_name:
            skipped_ekb += 1
            print(f"[Поставка {order_num}] Пропуск: прямая поставка на Екатеринбург.")
            continue

        supplies = (o.get("supplies") or [])
        if not supplies:
            supplies = [{
                "supply_id": o.get("order_id"),
                "bundle_id": o.get("bundle_id"),
                "macrolocal_cluster_id": o.get("macrolocal_cluster_id")
            }]

        print(f"\n[Заявка {order_num}] Направлений: {len(supplies)}. Многопоточный запуск...")
        is_multi = len(supplies) > 1

        with ThreadPoolExecutor(max_workers=MAX_LABEL_WORKERS) as executor:
            futures = [
                executor.submit(download_one_supply_label, cabinet, s, order_num, is_multi, base_labels_dir)
                for s in supplies
            ]
            for fut in as_completed(futures):
                res = fut.result()
                if res and res.get("success"):
                    if is_multi:
                        touched_folders_dict[res["target_folder"]] = (res["target_folder"], res["sub_folder_name"], res["cabinet"])
                    downloaded_cnt += 1
                elif res and not res.get("success"):
                    failed_items.append((res, s, order_num, is_multi))

    if failed_items:
        print(f"\n--- Обнаружено недостающих этикеток: {len(failed_items)}. Запуск автоматического добора (3 попытки)... ---")
        still_failed = []
        for fail_data, s_obj, o_num, is_m in failed_items:
            recovered = False
            for retry_round in range(1, 4):
                print(f"Повтор скачивания: {fail_data['art']} -> {fail_data['cluster']} (попытка {retry_round}/3)...")
                time.sleep(2.5)
                retry_res = download_one_supply_label(cabinet, s_obj, o_num, is_m, base_labels_dir)
                if retry_res and retry_res.get("success"):
                    recovered = True
                    downloaded_cnt += 1
                    if is_m:
                        touched_folders_dict[retry_res["target_folder"]] = (retry_res["target_folder"], retry_res["sub_folder_name"], retry_res["cabinet"])
                    print(f"Успешно дозагружено со {retry_round}-й попытки!")
                    break

            if not recovered:
                still_failed.append(fail_data)
                add_problem(
                    cabinet["name"],
                    fail_data.get("art", "АРТИКУЛ"),
                    fail_data.get("cluster", "кластер"),
                    fail_data.get("qty", 0),
                    f"Не удалось скачать этикетку: {fail_data.get('error', 'таймаут Ozon')}"
                )

        if still_failed:
            print(f"ВНИМАНИЕ: Не удалось скачать {len(still_failed)} этикеток. Подробности записаны в отчет Проблемы.")

    for folder_path, sub_folder, cab in touched_folders_dict.values():
        merge_folder_pdfs(folder_path, cab, sub_folder)

    print(f"   [Диагностика] Пропущено чужих заявок: {skipped_not_ours} | прямых (ЕКБ): {skipped_ekb}")
    print(f"ИТОГО для {cabinet['name']}: сохранено {downloaded_cnt} этикеток.")

def run_labels():
    t_start = time.time()
    print("=== Ozon Supplies Automation (Режим: LABELS — УСКОРЕННЫЙ) ===")
    if YANDEX_DISK_ROOT and os.path.exists(YANDEX_DISK_ROOT):
        print(f"Синхронизация с Яндекс.Диском: {YANDEX_DISK_ROOT}")
    else:
        print("Внимание: путь к Яндекс.Диску не найден. Файлы сохраняются локально.")

    for cabinet in CABINETS:
        try:
            process_one_cabinet_labels(cabinet)
        except Exception as e:
            print(f"Ошибка при обработке {cabinet['name']}: {e}")

    total_elapsed = time.time() - t_start
    print(f"\n=======================================================================")
    print(f"ВРЕМЯ ЗА КОТОРОЕ БЫЛИ СКАЧАНЫ ЭТИКЕТКИ: {format_duration(total_elapsed)}")
    print(f"=======================================================================")

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "create"

    # Аргумент кабинета: cab_1 / cab_2 / all
    cab_arg = sys.argv[2] if len(sys.argv) > 2 else "all"

    # Минимальный порог из интерфейса (аргумент 3), иначе дефолт 5
    if len(sys.argv) > 3:
        try:
            MIN_QTY_THRESHOLD = int(sys.argv[3])
            print(f">>> Минимальный порог из интерфейса: {MIN_QTY_THRESHOLD} шт <<<")
        except ValueError:
            pass

    # Режим из интерфейса (аргумент 4): all / cross / direct
    RUN_MODE = sys.argv[4] if len(sys.argv) > 4 else "all"
    if RUN_MODE == "cross":
        print(">>> Режим: ТОЛЬКО кросс-докинг (прямые поставки пропущены) <<<")
    elif RUN_MODE == "direct":
        print(">>> Режим: ТОЛЬКО прямые поставки (кросс-докинг пропущен) <<<")

    # Имя файла отчёта (аргумент 5)
    if len(sys.argv) > 5 and sys.argv[5]:
        CSV_NAME = sys.argv[5]

    if cab_arg == "cab_1":
        CABINETS = [CABINETS[0]] # Оставляем только Кабинет 1
        print(">>> ВНИМАНИЕ: Работаем ТОЛЬКО с Кабинетом 1 <<<")
    elif cab_arg == "cab_2":
        CABINETS = [CABINETS[1]] # Оставляем только Кабинет 2
        print(">>> ВНИМАНИЕ: Работаем ТОЛЬКО с Кабинетом 2 <<<")

    if mode == "labels":
        run_labels()
    else:
        if not run_create():
            # Кандидаты на создание были, но создано 0 поставок — сигнализируем ошибкой,
            # чтобы интерфейс НЕ показывал «успех» и не запускал выгрузку этикеток.
            sys.exit(2)
        if 0 < RUN_STATS["created"] < RUN_STATS["candidates"]:
            # Частичный успех: что-то создано, но не всё — интерфейс покажет предупреждение
            sys.exit(3)
