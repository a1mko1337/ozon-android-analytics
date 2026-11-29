import asyncio
import os
import sys
import shutil
import tempfile
import time
import zipfile
import pandas as pd
import datetime
import glob
import re
import requests
from fastapi import FastAPI, Query, Request
from fastapi.responses import StreamingResponse, HTMLResponse, FileResponse, JSONResponse
from pydantic import BaseModel
from typing import List

app = FastAPI()
import sys as _sup_sys
_sup_sys.path.insert(0, r"C:\Ozon_Analytics")
app.mount('/suppliers', __import__('supplier_orders').asgi_app)


# --- НАСТРОЙКИ ПУТЕЙ ---
BASE_DIR = r"C:\Ozon_Analytics"
# Сервер может лежать в подпапке (например web\) — добавляем корень в путь поиска модулей
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
SYNC_SCRIPT = os.path.join(BASE_DIR, "ozon_sync.py")
PROCESS_SCRIPT = os.path.join(BASE_DIR, "process_ozon.py")
SUPPLIES_SCRIPT = os.path.join(BASE_DIR, "ozon_supplies.py")
LABELS_DIR = os.path.join(BASE_DIR, "labels")
REPORTS_DIR = os.path.join(BASE_DIR, "reports")


def _read_csv_auto(path):
    """Читает CSV, определяя разделитель (';' или ',') по строке заголовка.
    Устойчиво к ';' и ',' внутри кавычек в данных — в отличие от перебора sep."""
    sep = ';'
    try:
        with open(path, encoding="utf-8-sig") as f:
            header = f.readline()
        if header.count(',') > header.count(';'):
            sep = ','
    except Exception:
        pass
    return pd.read_csv(path, sep=sep, encoding="utf-8-sig")

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
# Страница отдаётся из app.html — имя уникально, старый кэш index.html не мешает
INDEX_PATH = os.path.join(CURRENT_DIR, "app.html")
if not os.path.exists(INDEX_PATH):
    INDEX_PATH = os.path.join(CURRENT_DIR, "index.html")

CABINETS = {
    "cab_1": {
        "name": "Кабинет_1_Основной",
        "excel": os.path.join(BASE_DIR, "ozon_data", "Кабинет_1_Основной", "ТОВАРЫ К ОТПРАВКЕ.xlsx"),
        "csv": os.path.join(BASE_DIR, "ozon_data", "Кабинет_1_Основной", "Otchet_Postavka.csv")
    },
    "cab_2": {
        "name": "Кабинет_2",
        "excel": os.path.join(BASE_DIR, "ozon_data", "Кабинет_2", "ТОВАРЫ К ОТПРАВКЕ.xlsx"),
        "csv": os.path.join(BASE_DIR, "ozon_data", "Кабинет_2", "Otchet_Postavka.csv")
    }
}

@app.get("/", response_class=HTMLResponse)
async def read_index():
    if not os.path.exists(INDEX_PATH):
        return "<h1>Ошибка: index.html не найден!</h1>"
    with open(INDEX_PATH, "r", encoding="utf-8") as f:
        return f.read()

# --- ЗАПУСК СКРИПТОВ ---
async def stream_script_output(script_path, script_name, args=[]):
    """Запускает скрипт и стримит его stdout в SSE. Любая ошибка видна в логе."""
    process = None
    try:
        yield f"data: [SYSTEM] Запуск {script_name} (аргументы: {', '.join(args) or 'нет'})...\n\n"
        if not os.path.exists(script_path):
            yield f"data: [ERROR] Скрипт не найден: {script_path}\n\n"
            yield "data: [DONE]\n\n"
            return

        process = await asyncio.create_subprocess_exec(
            sys.executable, "-u", script_path, *args,
            cwd=BASE_DIR,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT
        )
        yield f"data: [SYSTEM] Процесс запущен (PID {process.pid}), рабочая папка: {BASE_DIR}\n\n"

        while True:
            try:
                line = await asyncio.wait_for(process.stdout.readline(), timeout=8.0)
                if not line:
                    break
                text = line.decode('utf-8', errors='replace').strip()
                if text:
                    yield f"data: {text}\n\n"
            except asyncio.TimeoutError:
                yield "data: [WAIT] Скрипт выполняется (нет вывода 8 сек)...\n\n"
                continue

        await process.wait()
        if process.returncode == 0:
            yield f"data: [SYSTEM] {script_name} завершен успешно (код 0).\n\n"
        elif process.returncode == 3:
            yield f"data: [PARTIAL] {script_name} завершен с ЧАСТИЧНЫМ результатом (код 3): созданы не все позиции. Смотрите лог выше и вкладку «Проблемы».\n\n"
        else:
            yield f"data: [FAILED] {script_name} завершен с кодом {process.returncode}! Причины — выше в логе и во вкладке «Проблемы».\n\n"
        yield "data: [DONE]\n\n"
    except asyncio.CancelledError:
        if process:
            try:
                process.kill()
            except Exception:
                pass
        raise
    except Exception as e:
        yield f"data: [ERROR] Сбой запуска {script_name}: {type(e).__name__}: {e}\n\n"
        yield "data: [DONE]\n\n"


@app.get("/api/run-sync")
async def run_sync(cabinet: str = Query("cab_1")):
    # Переключатель управляет выгрузкой:
    # cab_1 / cab_2 — только выбранный кабинет, all — оба последовательно.
    cabinets = ["cab_1", "cab_2"] if cabinet == "all" else [cabinet]

    async def combined():
        for idx, cab in enumerate(cabinets):
            if len(cabinets) > 1:
                yield f"data: [SYSTEM] ===== Кабинет {idx + 1} из {len(cabinets)} ({cab}) =====\n\n"
            async for chunk in stream_script_output(SYNC_SCRIPT, f"ozon_sync.py [{cab}]", [cab]):
                yield chunk

    return StreamingResponse(combined(), media_type="text/event-stream")

@app.get("/api/run-process")
async def run_process(cabinet: str = Query("all")):
    # cabinet: cab_1, cab_2 или all — как на вкладке "Выгрузка данных"
    return StreamingResponse(
        stream_script_output(PROCESS_SCRIPT, "process_ozon.py", [cabinet]),
        media_type="text/event-stream"
    )

@app.get("/api/run-supplies")
async def run_supplies(cabinet: str = Query("cab_1"),
                       threshold: int = Query(5),
                       mode: str = Query("all"),
                       filename: str = Query("Otchet_Postavka.csv")):
    # cabinet: cab_1/cab_2/all · threshold: мин. порог · mode: all/cross/direct
    args = ["create", cabinet, str(threshold), mode, filename]
    return StreamingResponse(
        stream_script_output(SUPPLIES_SCRIPT, "ozon_supplies.py", args),
        media_type="text/event-stream"
    )

@app.get("/api/run-labels")
async def run_labels(cabinet: str = Query("cab_1")):
    # cabinet: cab_1, cab_2 или all
    return StreamingResponse(
        stream_script_output(SUPPLIES_SCRIPT, "ozon_supplies.py", ["labels", cabinet]),
        media_type="text/event-stream"
    )

# --- ЧТЕНИЕ ДАННЫХ И ФАЙЛОВ ---
@app.get("/api/products")
async def get_products(cabinet: str = Query("cab_1")):
    seen = set()
    products = []
    for cid in _cabinet_list(cabinet):
        excel_path = CABINETS.get(cid, {}).get("excel")
        if not excel_path or not os.path.exists(excel_path):
            continue
        try:
            df = pd.read_excel(excel_path, sheet_name="Все товары на ОЗОН").fillna("")
            for _, row in df.iterrows():
                art = str(row.get("Артикул", "")).strip()
                if art and art not in seen:
                    seen.add(art)
                    products.append({
                        "check": bool(row.get("ЧЕК", False)),
                        "article": art,
                        "name": str(row.get("Наименование", "")),
                        "cabinet": cid
                    })
        except Exception:
            continue
    return products

@app.get("/api/supplies-preview")
async def get_supplies_preview(cabinet: str = Query("cab_1")):
    items = []
    for cid in _cabinet_list(cabinet):
        csv_path = CABINETS.get(cid, {}).get("csv")
        if not csv_path or not os.path.exists(csv_path):
            continue
        try:
            df = _read_csv_auto(csv_path).fillna("")
            for _, row in df.iterrows():
                items.append({
                    "article": str(row.get("Артикул", "")),
                    "cluster": str(row.get("Кластер", "")),
                    "qty": str(row.get("К_отправке_итого", "")) or str(row.get("К_отправке", "")),
                    "cabinet": cid
                })
        except Exception:
            continue
    return items


@app.get("/api/list-labels")
async def list_labels(cabinet: str = Query("cab_1")):
    """PDF-этикетки из папок выбранных кабинетов. cabinet='all' — обе папки."""
    files = []
    for cid in _cabinet_list(cabinet):
        cab_name = CABINETS.get(cid, {}).get("name")
        if not cab_name:
            continue
        folder = os.path.join(LABELS_DIR, cab_name)
        if not os.path.exists(folder):
            continue
        for root, dirs, filenames in os.walk(folder):
            for f in filenames:
                if f.lower().endswith('.pdf'):
                    full_path = os.path.join(root, f)
                    rel_path = os.path.relpath(full_path, folder)
                    size_kb = round(os.path.getsize(full_path) / 1024, 1)
                    mtime = os.path.getmtime(full_path)
                    date_str = datetime.datetime.fromtimestamp(mtime).strftime("%d.%m %H:%M")
                    subfolder = os.path.basename(root) if root != folder else ""
                    files.append({
                        "name": f,
                        "subfolder": subfolder,
                        "path": rel_path.replace("\\", "/"),
                        "size": f"{size_kb} KB",
                        "date": date_str,
                        "cabinet": cid
                    })
    files.sort(key=lambda x: (not x["name"].startswith("ОБЩИЙ"), x["subfolder"], x["name"]))
    return files


@app.get("/api/labels-sync-status")
async def labels_sync_status(cabinet: str = Query("cab_1")):
    """Реальная сверка локальных этикеток с копиями в папке Яндекс.Диска.
    Считается скопированным файл, который физически лежит в зеркале YANDEX_DISK_ROOT."""
    total = 0
    synced = 0
    missing = []
    for cid in _cabinet_list(cabinet):
        cab_name = CABINETS.get(cid, {}).get("name")
        if not cab_name:
            continue
        local = os.path.join(LABELS_DIR, cab_name)
        remote = os.path.join(YANDEX_DISK_ROOT, cab_name)
        if not os.path.isdir(local):
            continue
        for root, dirs, filenames in os.walk(local):
            for f in filenames:
                if not f.lower().endswith(".pdf"):
                    continue
                total += 1
                rel = os.path.relpath(os.path.join(root, f), local)
                if os.path.isfile(os.path.join(remote, rel)):
                    synced += 1
                else:
                    missing.append(rel.replace("\\", "/"))
    pct = round(synced / total * 100) if total else 0
    return {"total": total, "synced": synced, "pct": pct,
            "missing": missing[:20], "missing_count": len(missing),
            "yadisk_available": os.path.isdir(YANDEX_DISK_ROOT)}


@app.get("/api/download-label")
async def download_label(path: str, cabinet: str):
    cab_name = CABINETS.get(cabinet, {}).get("name")
    safe_path = os.path.normpath(path)
    if not cab_name or safe_path.startswith(".."):
        return {"error": "Неверный путь"}
        
    file_path = os.path.join(LABELS_DIR, cab_name, safe_path)
    if os.path.exists(file_path):
        return FileResponse(file_path, filename=os.path.basename(file_path))
    return {"error": "Файл не найден"}

# --- ОТЧЕТЫ И ПРОБЛЕМЫ ---
@app.get("/api/reports")
async def get_reports(period: str = Query("today"),
                      date_from: str = Query(""),
                      date_to: str = Query("")):
    """period: today | yesterday | week | custom — файлы отчётов за период.
    Для custom нужны date_from/date_to (YYYY-MM-DD)."""
    d = os.path.join(BASE_DIR, "reports")
    if not os.path.isdir(d):
        return {"rows": [], "label": "Нет папки reports", "found": False}

    all_files = [f for f in os.listdir(d) if f.startswith("Заявки_отчет_") and f.endswith(".csv")]
    if not all_files:
        return {"rows": [], "label": "Нет файлов отчётов", "found": False}

    def file_date(fname):
        m = re.search(r"(\d{4}-\d{2}-\d{2})", fname)
        if m:
            try:
                return datetime.date.fromisoformat(m.group(1))
            except ValueError:
                return None
        return None

    today = datetime.date.today()
    targets = []
    if period == "custom":
        try:
            d_from = datetime.date.fromisoformat(date_from) if date_from else today - datetime.timedelta(days=30)
            d_to = datetime.date.fromisoformat(date_to) if date_to else today
        except ValueError:
            return {"rows": [], "label": "Некорректные даты периода", "found": False}
        if d_from > d_to:
            d_from, d_to = d_to, d_from
        targets = [f for f in all_files if (file_date(f) or datetime.date.min) >= d_from
                   and (file_date(f) or datetime.date.min) <= d_to]
        targets.sort(key=lambda f: file_date(f) or datetime.date.min)
    elif period == "yesterday":
        want = today - datetime.timedelta(days=1)
        targets = [f for f in all_files if file_date(f) == want]
    elif period == "week":
        since = today - datetime.timedelta(days=6)
        targets = [f for f in all_files if (file_date(f) or datetime.date.min) >= since]
        targets.sort(key=lambda f: file_date(f) or datetime.date.min)
    else:  # today
        targets = [f for f in all_files if file_date(f) == today]
        if not targets:
            # fallback: свежайший файл, если сегодняшнего нет
            targets = [max(all_files, key=lambda f: os.path.getmtime(os.path.join(d, f)))]

    if not targets:
        label = "Вчера" if period == "yesterday" else "Выбранный период"
        return {"rows": [], "label": f"За {label.lower()} прогон не выполнялся", "found": False}

    rows = []
    for fname in targets:
        path = os.path.join(d, fname)
        try:
            df = _read_csv_auto(path).fillna("")
            rows.extend(df.to_dict(orient="records"))
        except Exception:
            continue

    label = targets[0] if len(targets) == 1 else f"{len(targets)} файлов за неделю"
    return {"rows": rows, "label": label, "found": True}


@app.get("/api/problems")
async def get_problems():
    files = glob.glob(os.path.join(REPORTS_DIR, "Проблемы_*.csv"))
    if not files: return []
    latest = max(files, key=os.path.getctime)
    try:
        df = _read_csv_auto(latest).fillna("")
        return df.to_dict(orient="records")
    except Exception:
        return []

class SelectionItem(BaseModel):
    article: str
    qty: int
    checked: bool
    cabinet: str = None  # кабинет-владелец товара (важно при режиме "Все")

@app.post("/api/save-selection")
async def save_selection(items: List[SelectionItem], cabinet: str = Query("cab_1")):
    # Группируем отметки по кабинету и пишем в соответствующий Excel
    groups = {}
    for it in items:
        cid = it.cabinet if it.cabinet in CABINETS else cabinet
        groups.setdefault(cid, []).append(it)

    saved_any = False
    for cid, group in groups.items():
        excel_path = CABINETS.get(cid, {}).get("excel")
        if not excel_path or not os.path.exists(excel_path):
            continue
        try:
            df = pd.read_excel(excel_path, sheet_name="Все товары на ОЗОН")
            for item in group:
                mask = df["Артикул"].astype(str).str.strip() == item.article
                df.loc[mask, "ЧЕК"] = item.checked
            with pd.ExcelWriter(excel_path, engine='openpyxl', mode='a', if_sheet_exists='replace') as writer:
                df.to_excel(writer, sheet_name="Все товары на ОЗОН", index=False)
            saved_any = True
        except Exception:
            continue

    if saved_any:
        return {"status": "ok"}
    return {"status": "error", "message": "Не удалось сохранить ни в один файл Excel"}


# ============================================================
#  СВОДКИ И ДАШБОРДЫ (динамические данные из папок кабинетов)
# ============================================================

def _cabinet_list(cabinet):
    return list(CABINETS.keys()) if cabinet == "all" else [cabinet]


def _parse_num(v):
    try:
        return int(float(str(v).replace("\xa0", " ").replace(" ", "").replace(",", ".")))
    except (ValueError, TypeError):
        return 0


def _norm_date(v):
    """Нормализует дату к YYYY-MM-DD: понимает ISO (2026-11-20[...]) и ДД.ММ.ГГГГ."""
    s = str(v or "").strip()[:10]
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return s
    m = re.match(r"^(\d{2})\.(\d{2})\.(\d{4})$", s)
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    return ""


_STOCK_COL_NAMES = ["всего_на_складе", "всего на складе"]
_TRANSIT_COL_NAMES = ["в_пути_на_склад", "в пути на склад", "в пути", "ожидается"]
_CLUSTER_COL_NAMES = ["кластер"]


def _find_col(header, exact_names, sub_hints=None):
    hl = [str(h).strip().lower() for h in header]
    for i, h in enumerate(hl):
        if any(n in h for n in exact_names):
            return i
    if sub_hints:
        for i, h in enumerate(hl):
            if any(s in h for s in sub_hints):
                return i
    return None


def _read_stock_csv(path):
    for sep in (";", ","):
        try:
            df = pd.read_csv(path, sep=sep, encoding="utf-8-sig")
            if len(df.columns) >= 2:
                return df
        except Exception:
            continue
    return None


def _pick_stock_file(data_dir):
    if not os.path.isdir(data_dir):
        return None
    files = [f for f in os.listdir(data_dir) if f.lower().endswith(".csv")]
    for f in files:
        if "факты_остатки" in f.lower():
            return os.path.join(data_dir, f)
    for f in files:
        if "остат" in f.lower():
            return os.path.join(data_dir, f)
    return None


@app.get("/api/stock-summary")
async def get_stock_summary(cabinet: str = Query("cab_1")):
    """Итоги из Факты_Остатки.csv. cabinet='all' — суммирует все кабинеты."""
    stock = transit = available = reserve = 0
    clusters_grp = {}
    files = []
    for cab_id in _cabinet_list(cabinet):
        cab = CABINETS.get(cab_id, {})
        data_dir = os.path.join(BASE_DIR, "ozon_data", cab.get("name", ""))
        path = _pick_stock_file(data_dir)
        if not path:
            continue
        df = _read_stock_csv(path)
        if df is None:
            continue
        files.append(os.path.basename(path))
        header = list(df.columns)
        i_stock = _find_col(header, _STOCK_COL_NAMES, ["остаток", "на складе"])
        i_transit = _find_col(header, _TRANSIT_COL_NAMES)
        i_cluster = _find_col(header, _CLUSTER_COL_NAMES)
        i_avail = _find_col(header, ["доступно_к_продаже", "доступно"])
        i_res = _find_col(header, ["в_резерве", "резерв"])
        if i_stock is not None:
            stock += sum(_parse_num(v) for v in df.iloc[:, i_stock])
        if i_transit is not None:
            transit += sum(_parse_num(v) for v in df.iloc[:, i_transit])
        if i_avail is not None:
            available += sum(_parse_num(v) for v in df.iloc[:, i_avail])
        if i_res is not None:
            reserve += sum(_parse_num(v) for v in df.iloc[:, i_res])
        if i_cluster is not None and i_stock is not None:
            for _, row in df.iterrows():
                name = str(row.iloc[i_cluster]).strip() or "—"
                clusters_grp[name] = clusters_grp.get(name, 0) + _parse_num(row.iloc[i_stock])
    clusters = [{"name": k, "qty": v} for k, v in sorted(clusters_grp.items(), key=lambda x: -x[1])[:8]]
    return {"stock": stock, "transit": transit, "available": available, "reserve": reserve,
            "clusters": clusters, "file": "; ".join(files) if files else None}


# --- СВОДКА ПО ПРОДАЖАМ ---
def _pick_sales_file(data_dir):
    if not os.path.isdir(data_dir):
        return None
    files = [f for f in os.listdir(data_dir) if f.lower().endswith(".csv")]
    for f in files:
        if "факты_продажи" in f.lower():
            return os.path.join(data_dir, f)
    for f in files:
        if "продаж" in f.lower() and "остат" not in f.lower():
            return os.path.join(data_dir, f)
    return None


@app.get("/api/sales-debug")
async def sales_debug(cabinet: str = Query("all")):
    """Диагностика продаж: какой файл читается, диапазон дат, строки за сегодня."""
    import collections
    today_str = datetime.date.today().isoformat()
    out = []
    for cab_id in _cabinet_list(cabinet):
        cab = CABINETS.get(cab_id, {})
        data_dir = os.path.join(BASE_DIR, "ozon_data", cab.get("name", ""))
        path = _pick_sales_file(data_dir)
        info = {"cabinet": cab_id, "dir": data_dir, "file": os.path.basename(path) if path else None}
        if not path:
            info["error"] = "файл продаж не найден"
            out.append(info)
            continue
        df = _read_stock_csv(path)
        if df is None:
            info["error"] = "не удалось прочитать CSV"
            out.append(info)
            continue
        header = list(df.columns)
        i_date = _find_col(header, ["дата_заказа", "дата"], ["дата"])
        i_qty = _find_col(header, ["количество"], ["кол-во"])
        info["columns"] = header[:12]
        info["date_col_found"] = i_date is not None
        info["rows"] = len(df)
        if i_date is not None:
            dates = [_norm_date(v) for v in df.iloc[:, i_date]]
            dates = [d for d in dates if d]
            cnt = collections.Counter(dates)
            info["date_min"] = min(dates) if dates else None
            info["date_max"] = max(dates) if dates else None
            info["today"] = today_str
            info["rows_today"] = cnt.get(today_str, 0)
            info["qty_today"] = sum(_parse_num(q) for d, q in zip(df.iloc[:, i_date], df.iloc[:, i_qty])
                                    if _norm_date(d) == today_str) if i_qty is not None else None
            info["last_days"] = dict(sorted(cnt.items())[-5:])
            info["raw_date_sample"] = [str(v) for v in df.iloc[:3, i_date].tolist()]
        out.append(info)
    return {"cabinets": out}


@app.get("/api/sales-summary")
async def get_sales_summary(cabinet: str = Query("cab_1")):
    """Итоги из Факты_Продажи.csv за период из настроек (sync_days).
    Фильтры те же, что на дашборде: только delivered, дата >= сегодня - sync_days.
    cabinet='all' — суммирует все кабинеты."""
    try:
        from ozon_settings import get as _get_setting
        period_days = int(_get_setting("sync_days"))
    except Exception:
        period_days = 30
    period_from = (datetime.date.today() - datetime.timedelta(days=period_days)).isoformat()
    sold = revenue = 0
    top_grp = {}
    files = []
    for cab_id in _cabinet_list(cabinet):
        cab = CABINETS.get(cab_id, {})
        data_dir = os.path.join(BASE_DIR, "ozon_data", cab.get("name", ""))
        path = _pick_sales_file(data_dir)
        if not path:
            continue
        df = _read_stock_csv(path)
        if df is None:
            continue
        files.append(os.path.basename(path))
        header = list(df.columns)
        i_qty = _find_col(header, ["количество"], ["кол-во", "qty"])
        i_rev = _find_col(header, ["выручка"], ["revenue", "сумма"])
        i_status = _find_col(header, ["статус"])
        i_art = _find_col(header, ["артикул"], ["offer", "article"])
        i_name = _find_col(header, ["наименование"], ["название", "наименов"])
        i_date = _find_col(header, ["дата_заказа", "дата"], ["дата"])
        if i_qty is None:
            continue
        use = df
        if i_status is not None:
            mask = df.iloc[:, i_status].astype(str).str.lower().str.strip() == "delivered"
            if mask.any():
                use = df[mask]
        if i_date is not None:
            dcol = use.iloc[:, i_date].map(_norm_date)
            use = use[dcol >= period_from]   # тот же период, что и дашборд
        sold += sum(_parse_num(v) for v in use.iloc[:, i_qty])
        if i_rev is not None:
            revenue += round(float(pd.to_numeric(use.iloc[:, i_rev], errors="coerce").fillna(0).sum()))
        if i_art is not None and i_name is not None:
            for _, row in use.iterrows():
                key = (str(row.iloc[i_art]).strip(), str(row.iloc[i_name]).strip())
                qty = _parse_num(row.iloc[i_qty])
                rev = 0.0
                if i_rev is not None:
                    try:
                        rev = float(row.iloc[i_rev])
                    except (ValueError, TypeError):
                        rev = 0.0
                cur = top_grp.get(key, {"qty": 0, "rev": 0.0})
                cur["qty"] += qty
                cur["rev"] += rev
                top_grp[key] = cur
    top = [{"article": k[0], "name": k[1], "qty": v["qty"], "revenue": round(v["rev"])}
           for k, v in sorted(top_grp.items(), key=lambda x: -x[1]["qty"])[:5]]
    return {"sold": sold, "revenue": revenue, "top": top, "period_days": period_days,
            "file": "; ".join(files) if files else None}


# --- СВОДКА ПО ОТМЕНАМ ---
def _pick_cancels_file(data_dir):
    if not os.path.isdir(data_dir):
        return None
    files = [f for f in os.listdir(data_dir) if f.lower().endswith(".csv")]
    for f in files:
        if "факты_отмены" in f.lower():
            return os.path.join(data_dir, f)
    for f in files:
        if "отмен" in f.lower():
            return os.path.join(data_dir, f)
    return None


@app.get("/api/cancels-summary")
async def get_cancels_summary(cabinet: str = Query("cab_1")):
    """Итоги из Факты_Отмены.csv за последние N дней от текущей даты
    (N = sync_days из настроек, по умолчанию 30). cabinet='all' — все кабинеты.
    Дополнительно считает процент отмен к продажам за тот же период."""
    cancels = lost = sold = 0
    reasons_grp = {}
    files = []
    try:
        from ozon_settings import get as _get_setting
        days = int(_get_setting("sync_days"))
    except Exception:
        days = 30
    if days <= 0:
        days = 30
    date_from = (datetime.datetime.now() - datetime.timedelta(days=days)).strftime("%Y-%m-%d")
    for cab_id in _cabinet_list(cabinet):
        cab = CABINETS.get(cab_id, {})
        data_dir = os.path.join(BASE_DIR, "ozon_data", cab.get("name", ""))
        path = _pick_cancels_file(data_dir)
        if not path:
            continue
        df = _read_stock_csv(path)
        if df is None:
            continue
        files.append(os.path.basename(path))
        header = list(df.columns)
        i_qty = _find_col(header, ["количество_отмен"], ["количество", "кол-во"])
        i_lost = _find_col(header, ["упущенная_выручка"], ["упущенная", "lost"])
        i_reason = _find_col(header, ["причина_отмены"], ["причина"])
        i_date = _find_col(header, ["дата_отмены"], ["дата"])
        # Только последние N дней от текущей даты
        if i_date is not None:
            parsed_dates = pd.to_datetime(df.iloc[:, i_date].astype(str).str[:10], errors="coerce")
            df = df[parsed_dates >= pd.Timestamp(date_from)]
            if df.empty:
                continue
        if i_qty is not None:
            cancels += sum(_parse_num(v) for v in df.iloc[:, i_qty])
        if i_lost is not None:
            lost += round(float(pd.to_numeric(df.iloc[:, i_lost], errors="coerce").fillna(0).sum()))
        if i_reason is not None and i_qty is not None:
            for _, row in df.iterrows():
                name = str(row.iloc[i_reason]).strip() or "Причина не указана"
                reasons_grp[name] = reasons_grp.get(name, 0) + _parse_num(row.iloc[i_qty])
        # Продажи (доставленные) за период выгрузки — база для процента отмен
        spath = _pick_sales_file(data_dir)
        if spath:
            sdf = _read_stock_csv(spath)
            if sdf is not None:
                sh = list(sdf.columns)
                s_qty = _find_col(sh, ["количество"], ["кол-во", "qty"])
                s_status = _find_col(sh, ["статус"])
                if s_qty is not None:
                    suse = sdf
                    if s_status is not None:
                        smask = sdf.iloc[:, s_status].astype(str).str.lower().str.strip() == "delivered"
                        if smask.any():
                            suse = sdf[smask]
                    sold += sum(_parse_num(v) for v in suse.iloc[:, s_qty])
    reasons = [{"name": k, "qty": v, "pct": round(v / cancels * 100, 1) if cancels else 0}
               for k, v in sorted(reasons_grp.items(), key=lambda x: -x[1])[:5]]
    cancel_pct = round(cancels / sold * 100, 1) if sold > 0 else None
    return {"cancels": cancels, "lost_revenue": lost, "reasons": reasons,
            "sold": sold, "cancel_pct": cancel_pct,
            "period_days": days, "date_from": date_from,
            "file": "; ".join(files) if files else None}


# --- ОТКРЫТИЕ ПАПКИ В ПРОВОДНИКЕ WINDOWS (с выводом окна на передний план) ---
def _find_explorer_windows(keyword="ozon"):
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []
    kw = keyword.lower()
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd, lparam):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if kw in buf.value.lower():
                    found.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return found


@app.get("/api/open-folder")
async def open_folder(target: str = Query("ozon_data")):
    # target: "ozon_data" (по умолчанию) | "labels" | "root" (корень Ozon_Analytics)
    if target == "root":
        folder = BASE_DIR
        keyword = "Ozon_Analytics"
    else:
        safe_target = "labels" if target == "labels" else "ozon_data"
        keyword = "labels" if safe_target == "labels" else "ozon_data"
        folder = os.path.join(BASE_DIR, safe_target)
    if not os.path.isdir(folder):
        try:
            os.makedirs(folder, exist_ok=True)
        except Exception:
            return {"status": "error", "message": "Папка не найдена: " + folder}
    try:
        import ctypes
        import subprocess
        import time
        user32 = ctypes.windll.user32
        subprocess.Popen(["explorer.exe", folder])
        hwnd = None
        for _ in range(20):
            time.sleep(0.25)
            wins = _find_explorer_windows(keyword)
            if wins:
                hwnd = wins[-1]
                break
        if hwnd:
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)
            user32.keybd_event(0x07, 0, 0, 0)
            user32.keybd_event(0x07, 0, 2, 0)
            user32.SetForegroundWindow(hwnd)
        return {"status": "ok", "path": folder}
    except Exception as e:
        return {"status": "error", "message": str(e)}


# --- ДАШБОРД "СКАЧАННЫЕ ФАЙЛЫ" ---
def _fmt_size(size_bytes):
    if size_bytes >= 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} МБ"
    return f"{size_bytes / 1024:.1f} КБ"


@app.get("/api/downloaded-files")
async def get_downloaded_files(cabinet: str = Query("cab_1")):
    """Список CSV-файлов в папках выбранных кабинетов с датой и размером."""
    sections = []
    for cab_id in _cabinet_list(cabinet):
        cab = CABINETS.get(cab_id, {})
        folder = os.path.join(BASE_DIR, "ozon_data", cab.get("name", ""))
        files = []
        if os.path.isdir(folder):
            for fname in os.listdir(folder):
                if not fname.lower().endswith(".csv"):
                    continue
                fpath = os.path.join(folder, fname)
                try:
                    sz = os.path.getsize(fpath)
                    mt = os.path.getmtime(fpath)
                except OSError:
                    continue
                files.append({
                    "name": fname,
                    "size_str": _fmt_size(sz),
                    "mtime": mt,
                    "date": datetime.datetime.fromtimestamp(mt).strftime("%d.%m.%Y %H:%M")
                })
        files.sort(key=lambda x: -x["mtime"])
        sections.append({"cabinet": cab.get("name", cab_id), "files": files})
    return sections



# --- KPI "СОЗДАНО": количество созданных поставок из отчёта заявок ---
@app.get("/api/supplies-created")
async def get_supplies_created(cabinet: str = Query("cab_1")):
    d = os.path.join(BASE_DIR, "reports")
    if not os.path.isdir(d):
        return {"created": 0}
    reps = [f for f in os.listdir(d) if f.startswith("Заявки_отчет_") and f.endswith(".csv")]
    if not reps:
        return {"created": 0}
    latest = os.path.join(d, max(reps, key=lambda f: os.path.getmtime(os.path.join(d, f))))
    cabs = [CABINETS[c]["name"].strip().lower() for c in _cabinet_list(cabinet) if c in CABINETS]
    orders = set()
    try:
        df = _read_csv_auto(latest).fillna("")
        for _, row in df.iterrows():
            cab = str(row.get("Кабинет", "")).strip().lower()
            status = str(row.get("Статус", ""))
            if not cab or cab == "итого" or status.startswith("ЗАВЕРШЕНО"):
                continue
            if not any(cab == c or c in cab or cab in c for c in cabs):
                continue
            nums = str(row.get("Номер_поставки", ""))
            if nums and nums != "-":
                for n in nums.split(";"):
                    n = n.strip()
                    if n and n != "-":
                        orders.add(n)
    except Exception:
        return {"created": 0}
    return {"created": len(orders)}


# --- KPI "ОШИБКИ / ПОВТОРЫ" на вкладке Этикетки ---
@app.get("/api/label-errors")
async def get_label_errors(cabinet: str = Query("cab_1")):
    d = os.path.join(BASE_DIR, "reports")
    if not os.path.isdir(d):
        return {"errors": 0}
    probs = [f for f in os.listdir(d) if f.startswith("Проблемы_") and f.endswith(".csv")]
    if not probs:
        return {"errors": 0}
    latest = os.path.join(d, max(probs, key=lambda f: os.path.getmtime(os.path.join(d, f))))
    cabs = [CABINETS[c]["name"].strip().lower() for c in _cabinet_list(cabinet) if c in CABINETS]
    n = 0
    try:
        df = _read_csv_auto(latest).fillna("")
        for _, row in df.iterrows():
            reason = str(row.get("Причина", "")).lower()
            cab = str(row.get("Кабинет", "")).strip().lower()
            if "этикетк" in reason and any(cab == c or c in cab or cab in c for c in cabs):
                n += 1
    except Exception:
        return {"errors": 0}
    return {"errors": n}


# --- БЛОК "СОЗДАНО ОТПРАВЛЕНИЙ" на вкладке Этикетки ---
@app.get("/api/supplies-ozon-debug")
async def supplies_ozon_debug(cabinet: str = Query("cab_1")):
    """Диагностика: что реально возвращает Ozon по заявкам кабинета —
    номер, статус и число поставок (направлений) в каждой."""
    out = []
    for cid in _cabinet_list(cabinet):
        if cid not in CABINETS:
            continue
        det, err = _ozon_active_orders_full(cid)
        if det is None:
            out.append({"cabinet": cid, "error": err})
        else:
            out.append({"cabinet": cid, "orders": det})
    return {"cabinets": out}


@app.get("/api/supplies-stats")
async def get_supplies_stats(cabinet: str = Query("cab_1")):
    """Статистика по отправлениям из последнего отчёта заявок:
    всего создано, одиночки (200007...), мультипоставки (138370434-1, -2, ...)
    и количество направлений внутри мультипоставок."""
    empty = {"total": 0, "singles": 0, "multi": 0, "directions": 0,
             "ozon_checked": False, "ozon_error": None}
    d = os.path.join(BASE_DIR, "reports")
    if not os.path.isdir(d):
        return empty
    reps = [f for f in os.listdir(d) if f.startswith("Заявки_отчет_") and f.endswith(".csv")]
    if not reps:
        return empty
    latest = os.path.join(d, max(reps, key=lambda f: os.path.getmtime(os.path.join(d, f))))
    cab_ids = [c for c in _cabinet_list(cabinet) if c in CABINETS]
    cabs = [CABINETS[c]["name"].strip().lower() for c in cab_ids]
    raw_singles = set()            # номера одиночных поставок (без дефиса)
    raw_multi_dirs = {}            # база мультипоставки -> {кластеры направлений}
    try:
        df = _read_csv_auto(latest).fillna("")
        for _, row in df.iterrows():
            cab = str(row.get("Кабинет", "")).strip().lower()
            status = str(row.get("Статус", ""))
            if not cab or cab == "итого" or status.startswith("ЗАВЕРШЕНО"):
                continue
            if not any(cab == c or c in cab or cab in c for c in cabs):
                continue
            nums = str(row.get("Номер_поставки", ""))
            if not nums or nums == "-":
                continue
            cluster = str(row.get("Кластер", "")).strip()
            for n in nums.split(";"):
                n = n.strip()
                if not n or n == "-":
                    continue
                # Направление мультипоставки: номер вида <id>-<N>
                m = re.match(r"^(.+)-(\d+)$", n)
                if m:
                    base = m.group(1)
                    raw_multi_dirs.setdefault(base, set())
                    if cluster and cluster != "-":
                        raw_multi_dirs[base].add(cluster)
                else:
                    raw_singles.add(n)
    except Exception:
        return empty

    # Сверка с Ozon: оставляем только реально зарегистрированные (активные) заявки.
    # detail: {order_number: число активных поставок (направлений) в заявке} — точные данные Ozon.
    active_detail = {}
    ozon_checked = True
    ozon_error = None
    for cid in cab_ids:
        det, err = _ozon_active_orders_detail(cid)
        if det is None:
            ozon_checked = False
            if err and not ozon_error:
                ozon_error = err
        else:
            active_detail.update(det)
    active_nums = set(active_detail)
    active_bases = {n.rsplit("-", 1)[0] for n in active_nums}

    if ozon_checked:
        singles_set = {n for n in raw_singles if n in active_nums}
        multi_bases = {b for b in raw_multi_dirs if b in active_bases or any(
            f"{b}-{i}" in active_nums for i in range(1, len(raw_multi_dirs[b]) + 2))}
        # Направления — ТОЧНОЕ число поставок внутри заявки по данным Ozon.
        # Номер в Ozon может быть как базой (139994163), так и с суффиксом (139994163-1) —
        # в этом случае суммируем поставки всех подзаявок с такой базой.
        def _oz_dirs(b):
            if b in active_detail:
                return active_detail[b]
            return sum(v for k, v in active_detail.items() if k.rsplit("-", 1)[0] == b)
        # если заявки нет в detail совсем — fallback на кластеры отчёта
        directions = sum(_oz_dirs(b) or max(len(raw_multi_dirs[b]), 1)
                         for b in multi_bases)
    else:
        # Ozon недоступен — показываем данные локального отчёта как есть
        singles_set = raw_singles
        multi_bases = set(raw_multi_dirs)
        directions = sum(max(len(raw_multi_dirs[b]), 1) for b in multi_bases)
    singles = len(singles_set)
    multi = len(multi_bases)
    return {"total": singles + multi, "singles": singles,
            "multi": multi, "directions": directions,
            "ozon_checked": ozon_checked, "ozon_error": ozon_error}


# --- ЭТИКЕТКИ: скачивание папки ZIP и полная очистка ---
YANDEX_DISK_ROOT = r"C:\Users\user\YandexDisk-proff-stolyar"

@app.get("/api/download-label-folder")
async def download_label_folder(path: str, cabinet: str):
    """ZIP-архив всей подпапки с этикетками."""
    cab_name = CABINETS.get(cabinet, {}).get("name")
    safe = os.path.normpath(path)
    if not cab_name or safe.startswith(".."):
        return {"error": "Неверный путь"}
    folder = os.path.join(LABELS_DIR, cab_name, safe)
    if not os.path.isdir(folder):
        return {"error": "Папка не найдена"}
    tmp = os.path.join(tempfile.gettempdir(), f"labels_{cab_name}_{int(time.time()*1000)}.zip")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(folder):
            for f in files:
                fp = os.path.join(root, f)
                z.write(fp, os.path.relpath(fp, folder))
    return FileResponse(tmp, filename=f"{os.path.basename(folder)}.zip")


@app.post("/api/clear-labels")
async def clear_labels(cabinet: str = Query("cab_1")):
    """Удаляет ВСЕ этикетки выбранных кабинетов: локально и из папки Яндекс.Диска."""
    deleted_local = 0
    deleted_yadisk = 0

    def _wipe(folder):
        n = 0
        if os.path.isdir(folder):
            for entry in os.listdir(folder):
                p = os.path.join(folder, entry)
                try:
                    if os.path.isdir(p):
                        shutil.rmtree(p)
                    else:
                        os.remove(p)
                    n += 1
                except Exception:
                    pass
        return n

    for cid in _cabinet_list(cabinet):
        cab_name = CABINETS.get(cid, {}).get("name")
        if not cab_name:
            continue
        deleted_local += _wipe(os.path.join(LABELS_DIR, cab_name))
        deleted_yadisk += _wipe(os.path.join(YANDEX_DISK_ROOT, cab_name))
    return {"deleted_local": deleted_local, "deleted_yadisk": deleted_yadisk}


@app.get("/api/download-labels-all")
async def download_labels_all(cabinet: str = Query("all")):
    """ZIP-архив этикеток: выбранный кабинет или вся папка labels (cabinet='all')."""
    try:
        if cabinet in CABINETS:
            cab_name = CABINETS[cabinet]["name"]
            base = os.path.join(LABELS_DIR, cab_name)
            zip_name = f"labels_{cab_name}_{datetime.date.today()}.zip"
        else:
            cab_name = ""
            base = LABELS_DIR
            zip_name = f"labels_{datetime.date.today()}.zip"
        os.makedirs(base, exist_ok=True)
        tmp = os.path.join(tempfile.gettempdir(), f"labels_{cab_name}_{int(time.time()*1000)}.zip")
        count = 0
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for root, dirs, files in os.walk(base):
                for f in files:
                    fp = os.path.join(root, f)
                    z.write(fp, os.path.relpath(fp, base))
                    count += 1
        print(f"[Labels] ZIP собран ({cabinet}): {count} файлов")
        return FileResponse(tmp, filename=zip_name, media_type="application/zip")
    except Exception as e:
        return {"error": f"Не удалось собрать архив: {e}"}



# --- ПАНЕЛЬ ФАЙЛОВ на вкладке ОТЧЁТЫ ---
@app.get("/api/report-files")
async def report_files():
    d = os.path.join(BASE_DIR, "reports")
    out = {}
    for key, pref in [("orders", "Заявки_отчет_"), ("problems", "Проблемы_")]:
        if not os.path.isdir(d):
            continue
        files = sorted([f for f in os.listdir(d) if f.startswith(pref) and f.endswith(".csv")])
        if not files:
            continue
        p = os.path.join(d, max(files, key=lambda f: os.path.getmtime(os.path.join(d, f))))
        rows = 0
        try:
            df = _read_csv_auto(p)
            rows = max(len(df) - 1, 0)
        except Exception:
            pass
        try:
            sz = _fmt_size(os.path.getsize(p))
        except Exception:
            sz = "—"
        out[key] = {"name": os.path.basename(p), "size": sz, "rows": rows}
    return out


@app.get("/api/download-report")
async def download_report(kind: str = Query("orders")):
    """Скачать свежайший файл отчёта: kind=orders (Заявки_отчет_*.csv) или problems (Проблемы_*.csv)."""
    pref = {"orders": "Заявки_отчет_", "problems": "Проблемы_"}.get(kind)
    if not pref:
        return JSONResponse({"error": "kind должен быть orders или problems"}, status_code=400)
    d = REPORTS_DIR
    if not os.path.isdir(d):
        return JSONResponse({"error": "Папка reports не найдена"}, status_code=404)
    files = [f for f in os.listdir(d) if f.startswith(pref) and f.endswith(".csv")]
    if not files:
        return JSONResponse({"error": "Файл отчёта не найден"}, status_code=404)
    p = os.path.join(d, max(files, key=lambda f: os.path.getmtime(os.path.join(d, f))))
    return FileResponse(p, filename=os.path.basename(p), media_type="text/csv")


@app.post("/api/clear-reports")
async def clear_reports():
    """Удаляет все файлы отчётов (Заявки_отчет_*.csv, Проблемы_*.csv) с ПК."""
    d = os.path.join(BASE_DIR, "reports")
    deleted = 0
    if os.path.isdir(d):
        for fname in os.listdir(d):
            if (fname.startswith("Заявки_отчет_") or fname.startswith("Проблемы_")) and fname.endswith(".csv"):
                try:
                    os.remove(os.path.join(d, fname))
                    deleted += 1
                except Exception:
                    pass
    return {"deleted": deleted}


# --- УПРАВЛЕНИЕ API-КЛЮЧАМИ (keys.json) ---
@app.get("/api/keys")
async def get_keys():
    from ozon_keys import load_keys
    return load_keys()

class KeysPayload(BaseModel):
    cab_1: dict = None
    cab_2: dict = None

@app.post("/api/save-keys")
async def save_keys_endpoint(payload: KeysPayload):
    from ozon_keys import save_keys
    data = {}
    if payload.cab_1:
        data["cab_1"] = payload.cab_1
    if payload.cab_2:
        data["cab_2"] = payload.cab_2
    saved = save_keys(data)
    return {"status": "ok", "saved": saved}


# ============================================================
#  НАСТРОЙКИ СИСТЕМЫ (вкладка «Настройки системы»)
# ============================================================
SERVER_START = time.time()


def _dir_size(path):
    total = 0
    if os.path.isdir(path):
        for root, dirs, files in os.walk(path):
            for f in files:
                try:
                    total += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass
    return total


@app.get("/api/system/status")
async def system_status():
    status = {"yadisk": None, "disk_free_gb": None, "folders": {},
              "settings": None, "error": None}
    try:
        status["yadisk"] = os.path.isdir(YANDEX_DISK_ROOT)
    except Exception as e:
        status["error"] = f"yadisk: {e}"
    try:
        import ctypes
        free_b = ctypes.c_ulonglong(0)
        ctypes.windll.kernel32.GetDiskFreeSpaceExW(ctypes.c_wchar_p("C:\\"), None, None, ctypes.byref(free_b))
        status["disk_free_gb"] = round(free_b.value / (1024**3), 1)
    except Exception:
        pass
    for name, sub in [("ozon_data", "ozon_data"), ("labels", "labels"), ("reports", "reports")]:
        try:
            status["folders"][name] = _fmt_size(_dir_size(os.path.join(BASE_DIR, sub)))
        except Exception:
            status["folders"][name] = "—"
    try:
        from ozon_settings import load_settings
        status["settings"] = load_settings()
    except Exception as e:
        status["error"] = (status["error"] or "") + f" | settings: {e}"
    return status


@app.post("/api/system/test-ozon")
async def test_ozon():
    """Проверка ключей: тестовый запрос к Ozon по обоим кабинетам."""
    try:
        from ozon_keys import load_keys
    except ImportError:
        return {"cab_1": {"ok": False, "name": "?", "error": "ozon_keys.py не найден на диске"},
                "cab_2": {"ok": False, "name": "?", "error": "ozon_keys.py не найден на диске"}}
    result = {}
    for cid in ("cab_1", "cab_2"):
        k = load_keys()[cid]
        try:
            r = requests.post(
                "https://api-seller.ozon.ru/v1/report/products/create",
                headers={"Client-Id": k["client_id"], "Api-Key": k["api_key"],
                         "Content-Type": "application/json"},
                json={"language": "DEFAULT"}, timeout=25
            )
            if r.status_code in (200, 201):
                result[cid] = {"ok": True, "http": r.status_code, "name": k["name"]}
            elif r.status_code in (401, 403):
                result[cid] = {"ok": False, "http": r.status_code, "name": k["name"],
                               "error": "ключи недействительны (401/403) — обновите в «Смена ключей»"}
            else:
                result[cid] = {"ok": False, "http": r.status_code, "name": k["name"],
                               "error": f"HTTP {r.status_code}: {r.text[:100]}"}
        except Exception as e:
            result[cid] = {"ok": False, "http": None, "name": k["name"], "error": str(e)[:120]}
    return result


class SettingsPayload(BaseModel):
    sync_days: int = None
    default_threshold: int = None
    label_workers: int = None
    rotation_days: int = None


@app.get("/api/system/settings")
async def system_settings_get():
    from ozon_settings import load_settings
    return load_settings()


@app.post("/api/system/settings")
async def system_settings_save(payload: SettingsPayload):
    from ozon_settings import save_settings
    patch = {k: v for k, v in payload.dict().items() if v is not None}
    return {"status": "ok", "settings": save_settings(patch)}


@app.post("/api/system/cleanup")
async def system_cleanup(target: str = Query("both"), days: int = Query(30)):
    """Удаляет файлы в reports/labels старше N дней."""
    import time as _time
    cutoff = _time.time() - days * 86400
    deleted = {"reports": 0, "labels": 0}

    def _clean(folder):
        n = 0
        if os.path.isdir(folder):
            for root, dirs, files in os.walk(folder):
                for f in files:
                    fp = os.path.join(root, f)
                    try:
                        if os.path.getmtime(fp) < cutoff:
                            os.remove(fp)
                            n += 1
                    except OSError:
                        pass
            # пустые папки
            for root, dirs, files in os.walk(folder, topdown=False):
                for d in dirs:
                    try:
                        os.rmdir(os.path.join(root, d))
                    except OSError:
                        pass
        return n

    if target in ("reports", "both"):
        deleted["reports"] = _clean(os.path.join(BASE_DIR, "reports"))
    if target in ("labels", "both"):
        deleted["labels"] = _clean(os.path.join(BASE_DIR, "labels"))
    return {"status": "ok", "deleted": deleted}


@app.post("/api/system/reset-counter")
async def reset_counter():
    reset = []
    for cid, cab in CABINETS.items():
        p = os.path.join(BASE_DIR, "ozon_data", cab["name"], "run_counter.txt")
        try:
            with open(p, "w") as f:
                f.write("0")
            reset.append(cab["name"])
        except Exception:
            pass
    return {"status": "ok", "reset": reset}


@app.get("/api/system/backup")
async def system_backup():
    """ZIP с keys.json + settings.json."""
    tmp = os.path.join(tempfile.gettempdir(), f"trademart_backup_{int(time.time()*1000)}.zip")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for fname in ("keys.json", "settings.json", "keys.json.bak"):
            fp = os.path.join(BASE_DIR, fname)
            if os.path.exists(fp):
                z.write(fp, fname)
    return FileResponse(tmp, filename=f"trademart_backup_{datetime.date.today()}.zip",
                        media_type="application/zip")


@app.get("/api/system/info")
async def system_info():
    import platform
    files = []
    try:
        for f in sorted(os.listdir(BASE_DIR)):
            if f.endswith((".py", ".json")) and not f.endswith(".bak"):
                fp = os.path.join(BASE_DIR, f)
                if os.path.isfile(fp):
                    files.append({"name": f,
                                  "size": _fmt_size(os.path.getsize(fp)),
                                  "date": datetime.datetime.fromtimestamp(
                                      os.path.getmtime(fp)).strftime("%d.%m.%Y %H:%M")})
    except Exception:
        pass
    uptime = int(time.time() - SERVER_START)
    # Контроль библиотек, необходимых для работы системы
    import importlib.metadata as im
    REQUIRED_LIBS = [
        ("fastapi", True), ("uvicorn", True), ("pandas", True),
        ("requests", True), ("openpyxl", True),
        ("pypdf", False), ("PyPDF2", False),
    ]
    libs = []
    for lib_name, required in REQUIRED_LIBS:
        try:
            ver = im.version(lib_name)
        except Exception:
            ver = None
        libs.append({"name": lib_name, "version": ver, "required": required})
    # pypdf и PyPDF2 взаимозаменяемы: считаем PDF-библиотеку доступной, если есть хотя бы одна
    pdf_ok = any(l["version"] for l in libs if l["name"] in ("pypdf", "PyPDF2"))
    for l in libs:
        if l["name"] in ("pypdf", "PyPDF2"):
            l["alt_ok"] = pdf_ok
    return {
        "python": platform.python_version(),
        "pandas": pd.__version__,
        "uptime_sec": uptime,
        "uptime": f"{uptime // 3600} ч {(uptime % 3600) // 60} мин",
        "files": files,
        "libs": libs,
    }


@app.post("/api/system/create-task")
async def create_scheduler_task(task_time: str = Query("08:00"),
                                start_date: str = Query(""),
                                freq: str = Query("daily"),
                                day_of_week: str = Query("")):
    """Создаёт задачу автовыгрузки через schtasks (требует права администратора).
    freq: daily | weekly (день недели) | once (однократно в дату)."""
    import subprocess
    try:
        hh, mm = task_time.split(":")
        assert 0 <= int(hh) <= 23 and 0 <= int(mm) <= 59
    except Exception:
        return {"status": "error", "message": "Некорректное время (HH:MM)"}

    py_exe = sys.executable
    script = os.path.join(BASE_DIR, "ozon_sync.py")
    tr = '"' + py_exe + '" "' + script + '" all'

    cmd = ["schtasks", "/Create", "/F", "/TN", "TRADEMART_AutoSync",
           "/TR", tr, "/ST", task_time]

    if freq == "weekly":
        # schtasks /D принимает английские сокращения (MON..SUN) на любой локали
        DAYS = {"ПН": "MON", "ВТ": "TUE", "СР": "WED", "ЧТ": "THU",
                "ПТ": "FRI", "СБ": "SAT", "ВС": "SUN"}
        dow = DAYS.get((day_of_week or "ПН").upper(), "MON")
        cmd += ["/SC", "WEEKLY", "/D", dow]
        if start_date:
            try:
                d = datetime.date.fromisoformat(start_date)
                cmd += ["/SD", d.strftime("%d.%m.%Y")]
            except ValueError:
                pass
    elif freq == "once":
        if not start_date:
            return {"status": "error", "message": "Для разового запуска укажите дату"}
        try:
            d = datetime.date.fromisoformat(start_date)
        except ValueError:
            return {"status": "error", "message": "Некорректная дата"}
        cmd += ["/SC", "ONCE", "/SD", d.strftime("%d.%m.%Y")]
    else:
        cmd += ["/SC", "DAILY"]
        if start_date:
            try:
                d = datetime.date.fromisoformat(start_date)
                cmd += ["/SD", d.strftime("%d.%m.%Y")]
            except ValueError:
                pass

    try:
        r = subprocess.run(cmd, capture_output=True, timeout=30,
                           encoding="cp866", errors="replace")
        out_text = ((r.stdout or "") + (r.stderr or "")).strip()
        ok = r.returncode == 0
        return {"status": "ok" if ok else "error", "code": r.returncode,
                "output": out_text[:400] or ("код выхода " + str(r.returncode))}
    except Exception as e:
        return {"status": "error", "message": str(e)[:300]}


@app.get("/api/system/task-bat")
async def task_bat(task_time: str = Query("08:00"), start_date: str = Query("")):
    """Генерирует create_autosync_task.bat — гарантированное создание задачи
    через правый клик -> Запуск от имени администратора."""
    sd = ""
    if start_date:
        try:
            sd = datetime.date.fromisoformat(start_date).strftime("%d.%m.%Y")
        except ValueError:
            sd = ""
    py = sys.executable
    script = os.path.join(BASE_DIR, "ozon_sync.py")
    tr = f'\\"{py}\\" \"{script}\" all'
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        'title Создание задачи TRADEMART AutoSync',
        "echo Создаю ежедневную задачу автовыгрузки (время: " + task_time + ")...",
        "schtasks /Create /F /TN \"TRADEMART_AutoSync\" /TR \"{}\" /SC DAILY /ST {}{}{}".format(
            tr, task_time, " /SD " + sd if sd else "", ""),
        "if %errorlevel%==0 (echo. && echo ГОТОВО: задача TRADEMART_AutoSync создана.) else (echo. && echo ОШИБКА создания задачи, код %errorlevel%)",
        "echo.",
        "pause",
    ]
    tmp = os.path.join(tempfile.gettempdir(), "create_autosync_task.bat")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return FileResponse(tmp, filename="create_autosync_task.bat",
                        media_type="application/bat")


# --- АВТОЗАПУСК СЕРВЕРА ПРИ ВХОДЕ В WINDOWS ---
SERVER_TASK_NAME = "TRADEMART_Server"

def _server_task_exists():
    import subprocess
    r = subprocess.run(["schtasks", "/Query", "/TN", SERVER_TASK_NAME],
                       capture_output=True, timeout=15)
    return r.returncode == 0

@app.get("/api/system/server-autostart")
async def server_autostart_status():
    return {"enabled": _server_task_exists(), "task": SERVER_TASK_NAME}

@app.post("/api/system/server-autostart")
async def server_autostart_toggle(action: str = Query("create")):
    """action: create — задача на автозапуск сервера при входе; remove — удалить."""
    import subprocess
    if action == "remove":
        r = subprocess.run(["schtasks", "/Delete", "/F", "/TN", SERVER_TASK_NAME],
                           capture_output=True, timeout=15,
                           encoding="cp866", errors="replace")
        return {"status": "ok" if r.returncode == 0 else "error",
                "output": ((r.stdout or "") + (r.stderr or "")).strip()[:200],
                "enabled": _server_task_exists()}
    py_exe = sys.executable
    main_script = os.path.abspath(__file__)
    tr = '"' + py_exe + '" "' + main_script + '"'
    r = subprocess.run(
        ["schtasks", "/Create", "/F", "/TN", SERVER_TASK_NAME,
         "/TR", tr, "/SC", "ONLOGON", "/RL", "HIGHEST"],
        capture_output=True, timeout=30, encoding="cp866", errors="replace")
    return {"status": "ok" if r.returncode == 0 else "error",
            "output": ((r.stdout or "") + (r.stderr or "")).strip()[:300],
            "enabled": _server_task_exists()}


@app.get("/logo.png")
async def serve_logo():
    """Отдаёт логотип (ищет рядом с main.py, затем в корне проекта)."""
    candidates = [
        os.path.join(CURRENT_DIR, "logo.png"),
        os.path.join(BASE_DIR, "web", "logo.png"),
        os.path.join(BASE_DIR, "logo.png"),
    ]
    for path in candidates:
        if os.path.exists(path):
            return FileResponse(path, media_type="image/png")
    return {"detail": "logo.png not found"}


# ============================================================
#  ДАШБОРД — сводная панель (вкладка №1)
# ============================================================
@app.get("/api/dashboard")
async def get_dashboard():
    import glob as _glob
    today = datetime.date.today()
    today_str = today.isoformat()
    result = {"kpis": {}, "pipeline": [], "clusters": [], "spark": []}

    cab_names = [CABINETS[c]["name"] for c in CABINETS]

    # --- Продажи: за ПЕРИОД из настроек (sync_days) + спарклайн 7 дней ---
    try:
        from ozon_settings import get as _get_setting
        period_days = int(_get_setting("sync_days"))
    except Exception:
        period_days = 30
    period_from = (today - datetime.timedelta(days=period_days)).isoformat()
    daily = {}
    sold_period = 0
    rev_period = 0
    sold_today = 0
    rev_today = 0
    sold_period_cabs = []
    for cid, cab in CABINETS.items():
        cab_sold = 0
        cab_rev = 0
        p = _pick_sales_file(os.path.join(BASE_DIR, "ozon_data", cab["name"]))
        if p:
            df = _read_stock_csv(p)
            if df is not None:
                header = list(df.columns)
                i_date = _find_col(header, ["дата_заказа", "дата"], ["дата"])
                i_qty = _find_col(header, ["количество"], ["кол-во"])
                i_rev = _find_col(header, ["выручка"], [])
                i_status = _find_col(header, ["статус"])
                use = df
                if i_status is not None:
                    _mask = df.iloc[:, i_status].astype(str).str.lower().str.strip() == "delivered"
                    if _mask.any():
                        use = df[_mask]      # только проданные — как в сводке выгрузки
                if i_date is not None and i_qty is not None:
                    for _, row in use.iterrows():
                        d = _norm_date(row.iloc[i_date])
                        if not d:
                            continue
                        q = _parse_num(row.iloc[i_qty])
                        daily[d] = daily.get(d, 0) + q
                        rev = 0.0
                        if i_rev is not None:
                            try:
                                rev = float(row.iloc[i_rev])
                            except (ValueError, TypeError):
                                rev = 0.0
                        if d == today_str:
                            sold_today += q
                            rev_today += rev
                        if d >= period_from:      # период из настроек системы
                            sold_period += q
                            cab_sold += q
                            rev_period += rev
                            cab_rev += rev
        sold_period_cabs.append({"id": cid, "name": cab["name"], "qty": cab_sold, "rev": round(cab_rev)})
    result["spark"] = [daily.get((today - datetime.timedelta(days=i)).isoformat(), 0)
                       for i in range(6, -1, -1)]
    result["kpis"]["sold_today"] = sold_today
    result["kpis"]["revenue_today"] = round(rev_today)
    result["kpis"]["sold_period"] = sold_period
    result["kpis"]["revenue_period"] = round(rev_period)
    result["kpis"]["sold_period_cabs"] = sold_period_cabs
    result["kpis"]["period_days"] = period_days

    # --- Заявки и успешность (отчёт за сегодня) ---
    orders, ok_cnt, total_rows, qty_sent, problems_today = set(), 0, 0, 0, 0
    prob_by_cluster = {}
    rep = os.path.join(BASE_DIR, "reports", f"Заявки_отчет_{today_str}.csv")
    if os.path.exists(rep):
        try:
            df = _read_csv_auto(rep).fillna("")
            for _, row in df.iterrows():
                if str(row.get("Кабинет", "")).strip().lower() == "итого":
                    continue
                st = str(row.get("Статус", ""))
                if st.strip().upper() == "ЗАВЕРШЕНО":
                    continue
                total_rows += 1
                qty_sent += _parse_num(row.get("Кол_во_отправлено", 0))
                num = str(row.get("Номер_поставки", "")).strip()
                if num and num != "-":
                    orders.add(num)
                if "Создано полностью" in st:
                    ok_cnt += 1
        except Exception:
            pass
    result["kpis"]["orders_today"] = len(orders)
    result["kpis"]["success_pct"] = round(ok_cnt / total_rows * 100) if total_rows else None
    result["kpis"]["qty_sent_today"] = qty_sent

    # --- Проблемы за сегодня + по кластерам ---
    pp = os.path.join(BASE_DIR, "reports", f"Проблемы_{today_str}.csv")
    if os.path.exists(pp):
        try:
            df = _read_csv_auto(pp).fillna("")
            for _, row in df.iterrows():
                if str(row.get("Кабинет", "")).strip().lower() == "итого":
                    continue
                problems_today += 1
                cl = str(row.get("Кластер", "")).strip().lower() or "—"
                reason = str(row.get("Причина", "")).lower()
                state = "warn"
                if any(x in reason for x in ["лимит", "квот", "переполнен"]):
                    state = "bad"
                cur = prob_by_cluster.get(cl, {"qty": 0, "state": "warn"})
                cur["qty"] += 1
                if state == "bad":
                    cur["state"] = "bad"
                prob_by_cluster[cl] = cur
        except Exception:
            pass
    result["kpis"]["problems_today"] = problems_today

    # --- Тепловая карта кластеров ---
    ALL_CLUSTERS = ["москва", "санкт-петербург и сзо", "казань", "саратов", "краснодар",
                    "ростов", "воронеж", "невинномысск", "махачкала", "екатеринбург",
                    "тюмень", "пермь", "оренбург", "уфа", "тверь", "ярославль",
                    "новосибирск", "омск", "красноярск", "дальний восток", "калининград"]
    SHORT = {"москва": "Москва", "санкт-петербург и сзо": "СПб", "казань": "Казань",
             "саратов": "Саратов", "краснодар": "Краснод.", "ростов": "Ростов",
             "воронеж": "Воронеж", "невинномысск": "Невинн.", "махачкала": "Махачк.",
             "екатеринбург": "Екатеринб.", "тюмень": "Тюмень", "пермь": "Пермь",
             "оренбург": "Оренбург", "уфа": "Уфа", "тверь": "Тверь", "ярославль": "Ярославль",
             "новосибирск": "Новосиб.", "омск": "Омск", "красноярск": "Красноярск",
             "дальний восток": "Д.Восток", "калининград": "Калинингр."}
    for cl in ALL_CLUSTERS:
        info = prob_by_cluster.get(cl)
        if info:
            result["clusters"].append({"name": SHORT[cl], "state": info["state"], "qty": info["qty"]})
        else:
            result["clusters"].append({"name": SHORT[cl], "state": "ok", "qty": 0})
    for cl, label in [("минск", "Минск"), ("астана", "Астана")]:
        result["clusters"].append({"name": label, "state": "off", "qty": prob_by_cluster.get(cl, {}).get("qty", 0)})

    # --- Пайплайн: реальные статусы ---
    def _mtime(path):
        try:
            return os.path.getmtime(path)
        except OSError:
            return 0

    def _day_time(ts):
        if ts >= datetime.datetime.combine(today, datetime.time.min).timestamp():
            return datetime.datetime.fromtimestamp(ts).strftime("%H:%M")
        return None

    sync_ts = 0
    for cab in CABINETS.values():
        d = os.path.join(BASE_DIR, "ozon_data", cab["name"])
        for pref in ("Факты_Остатки", "Факты_Продажи"):
            files = _glob.glob(os.path.join(d, pref + "*.csv"))
            if files:
                sync_ts = max(sync_ts, _mtime(files[0]))
    proc_ts = 0
    for cab in CABINETS.values():
        p = os.path.join(BASE_DIR, "ozon_data", cab["name"], "Otchet_Postavka.csv")
        proc_ts = max(proc_ts, _mtime(p))
    labels_today = 0
    lab_dir = os.path.join(BASE_DIR, "labels")
    if os.path.isdir(lab_dir):
        day_start = datetime.datetime.combine(today, datetime.time.min).timestamp()
        for root, dirs, files in os.walk(lab_dir):
            for f in files:
                if f.lower().endswith(".pdf") and _mtime(os.path.join(root, f)) >= day_start:
                    labels_today += 1

    st_sync = _day_time(sync_ts)
    st_proc = _day_time(proc_ts)
    result["pipeline"] = [
        {"key": "sync", "title": "Синхронизация", "state": "done" if st_sync else "pending",
         "sub": st_sync or "не запускалась"},
        {"key": "process", "title": "Сборка CSV", "state": "done" if st_proc else "pending",
         "sub": st_proc or "ожидание"},
        {"key": "supplies", "title": "Поставки", "state": "done" if orders else ("active" if st_proc else "pending"),
         "sub": f"{len(orders)} заявок" if orders else "ожидание"},
        {"key": "labels", "title": "Этикетки", "state": "done" if labels_today else "pending",
         "sub": f"{labels_today} файлов" if labels_today else "ожидание"},
    ]
    result["kpis"]["labels_today"] = labels_today
    return result


@app.get("/api/system/check-internet")
async def check_internet():
    """Быстрая проверка доступности интернета (через Ozon API)."""
    try:
        r = requests.head("https://api-seller.ozon.ru", timeout=6)
        return {"online": True, "http": r.status_code}
    except Exception:
        try:
            requests.get("https://api-seller.ozon.ru", timeout=6)
            return {"online": True}
        except Exception as e:
            return {"online": False, "error": str(e)[:100]}


# --- СВЕРКА: какие поставки из отчёта НЕ имеют этикеток в папке labels ---
def _ozon_active_order_numbers(cab_id):
    """Номера (order_number) активных заявок кабинета из Ozon.
    Возвращает (set номеров, None) или (None, текст ошибки) — тогда сверка без Ozon."""
    detail, err = _ozon_active_orders_detail(cab_id)
    if detail is None:
        return None, err
    return set(detail.keys()), None


def _ozon_active_orders_detail(cab_id):
    """Активные заявки кабинета из Ozon: {order_number: число АКТИВНЫХ поставок (направлений) в заявке}.
    Число направлений берётся из массива supplies самой заявки — это точные данные Ozon,
    а не строки локального отчёта. Возвращает (dict, None) или (None, текст ошибки)."""
    orders, err = _ozon_active_orders_full(cab_id)
    if orders is None:
        return None, err
    return {o["order_number"]: o["supplies_active"] for o in orders}, None


_OZON_ORDERS_CACHE = {}   # cab_id -> (timestamp, orders)
_OZON_ORDERS_TTL = 60     # сек — два блока страницы делят один ответ Ozon


def _ozon_active_orders_full(cab_id):
    """Активные заявки кабинета из Ozon с подробностями:
    [{order_number, state, supplies_total, supplies_active, supply_ids}].
    Возвращает (list, None) или (None, текст ошибки).
    Результат кэшируется на 60 сек, при HTTP 429 — повторы с нарастающей паузой."""
    cached = _OZON_ORDERS_CACHE.get(cab_id)
    if cached and time.time() - cached[0] < _OZON_ORDERS_TTL:
        return cached[1], None
    try:
        # ozon_keys.py читает keys.json по относительному пути — читаем из BASE_DIR
        cwd = os.getcwd()
        try:
            os.chdir(BASE_DIR)
            from ozon_keys import load_keys
            k = load_keys()[cab_id]
        finally:
            os.chdir(cwd)
        headers = {"Client-Id": k["client_id"], "Api-Key": k["api_key"], "Content-Type": "application/json"}

        def _post(url, payload):
            """POST с повторами при 429 (rate limit): пауза 1.5с, 3с, 4.5с."""
            r = None
            for attempt in range(4):
                r = requests.post(url, headers=headers, json=payload, timeout=25)
                if r.status_code != 429:
                    break
                time.sleep(1.5 * (attempt + 1))
            return r

        # 1) Список заявок — формат v3 (как в рабочем ozon_supplies.py):
        # filter со списком статусов ОБЯЗАТЕЛЕН (пустой {} не проходит валидацию).
        # Берём все «живые» статусы; CANCELLED/COMPLETED/REJECTED не входят.
        active_states = [
            "DATA_FILLING", "READY_TO_SUPPLY", "ACCEPTED_AT_SUPPLY_WAREHOUSE",
            "IN_TRANSIT", "ACCEPTANCE_AT_STORAGE_WAREHOUSE",
            "REPORTS_CONFIRMATION_AWAITING", "REPORT_REJECTED", "OVERDUE",
        ]
        order_ids = []
        last_id = ""
        for _ in range(20):  # до 2000 заявок
            payload = {"filter": {"states": active_states}, "limit": 100,
                       "sort_by": "ORDER_CREATION", "sort_dir": "DESC"}
            if last_id:
                payload["last_id"] = last_id
            r = _post("https://api-seller.ozon.ru/v3/supply-order/list", payload)
            if r.status_code != 200:
                snippet = (r.text or "")[:150].replace("\n", " ")
                return None, f"HTTP {r.status_code} (supply-order/list): {snippet}"
            body = r.json() or {}
            ids = [str(x) for x in (body.get("order_ids") or [])]
            if not ids:
                break
            order_ids.extend(ids)
            new_last = str(body.get("last_id") or "")
            if len(ids) < 100 or not new_last or new_last == last_id:
                break
            last_id = new_last
        if not order_ids:
            return [], None
        # 2) Детали заявок — номер (order_number), статус и состав (supplies = направления).
        # /v3/supply-order/get принимает максимум 50 id за запрос.
        orders = []
        for i in range(0, len(order_ids), 50):
            chunk = order_ids[i:i + 50]
            r2 = _post("https://api-seller.ozon.ru/v3/supply-order/get", {"order_ids": chunk})
            if r2.status_code != 200:
                snippet = (r2.text or "")[:150].replace("\n", " ")
                return None, f"HTTP {r2.status_code} (supply-order/get): {snippet}"
            for o in (r2.json() or {}).get("orders", []):
                state = str(o.get("state") or "").upper()
                if state == "CANCELLED":
                    continue
                num = str(o.get("order_number") or o.get("supply_order_number") or o.get("order_id") or "")
                if not num:
                    continue
                sups_all = o.get("supplies") or []
                sups = [s for s in sups_all
                        if str(s.get("state") or s.get("supply_state") or "").upper() != "CANCELLED"]
                orders.append({
                    "order_number": num,
                    "state": state,
                    "supplies_total": len(sups_all),
                    "supplies_active": len(sups) if sups else 1,
                    "supply_ids": [str(s.get("supply_id") or "") for s in sups][:20],
                })
        _OZON_ORDERS_CACHE[cab_id] = (time.time(), orders)
        return orders, None
    except Exception as e:
        return None, str(e)[:120]


@app.get("/api/labels-check")
async def labels_check(cabinet: str = Query("all")):
    """Сравнивает номера поставок из отчёта с файлами в labels.
    Учитываются только заявки, которые ещё АКТИВНЫ в Ozon (отменённые пропускаются)."""
    d = os.path.join(BASE_DIR, "reports")
    reps = [f for f in os.listdir(d) if f.startswith("Заявки_отчет_") and f.endswith(".csv")] if os.path.isdir(d) else []
    if not reps:
        return {"error": "Нет файлов отчётов"}
    latest = os.path.join(d, max(reps, key=lambda f: os.path.getmtime(os.path.join(d, f))))

    # Собираем номера по кабинетам
    per_cab = {}
    try:
        df = _read_csv_auto(latest).fillna("")
    except Exception:
        return {"error": "Не удалось прочитать отчёт"}
    for _, row in df.iterrows():
        cab = str(row.get("Кабинет", "")).strip()
        if cab.lower() == "итого" or not cab:
            continue
        art = str(row.get("Артикул", "")).strip()
        nums = str(row.get("Номер_поставки", ""))
        for n in nums.split(";"):
            n = n.strip()
            if n and n != "-":
                per_cab.setdefault(cab, {}).setdefault(n, set()).add(art)

    result = {"checked": 0, "missing": [], "inactive": [], "ozon_checked": True, "ozon_error": None,
              "missing_labels": [], "labels_expected": 0, "labels_found": 0}
    for cab_name, numbers in per_cab.items():
        cab_id = next((cid for cid, c in CABINETS.items() if c.get("name") == cab_name), None)
        if cabinet != "all" and CABINETS.get(cabinet, {}).get("name") != cab_name:
            continue
        active_detail, oz_err = _ozon_active_orders_detail(cab_id) if cab_id else (None, "кабинет не найден")
        if active_detail is None:
            result["ozon_checked"] = False
            if oz_err and not result["ozon_error"]:
                result["ozon_error"] = oz_err
        active_nums = set(active_detail) if active_detail is not None else None
        active_bases = {n.rsplit("-", 1)[0] for n in active_nums} if active_nums is not None else set()
        lab_dir = os.path.join(LABELS_DIR, cab_name)
        existing = []
        if os.path.isdir(lab_dir):
            for root, dirs, files in os.walk(lab_dir):
                existing.extend(dirs)
                existing.extend(files)
        for num, arts in numbers.items():
            # Заявки, которых уже нет в Ozon (отменены/архив) — не требуют этикеток
            if active_nums is not None and num not in active_nums and num.rsplit("-", 1)[0] not in active_bases:
                result["inactive"].append({"cabinet": cab_name, "number": num, "articles": sorted(arts)[:3]})
                continue
            result["checked"] += 1
            if not any(num in name for name in existing):
                result["missing"].append({
                    "cabinet": cab_name,
                    "number": num,
                    "articles": sorted(arts)[:3]
                })
        # Подсчёт этикеток ПО НАПРАВЛЕНИЯМ: Ozon говорит, сколько поставок в заявке,
        # сравниваем с числом PDF (без ОБЩИЙ.pdf) внутри папки заявки
        if active_detail is not None and os.path.isdir(lab_dir):
            subdirs = [os.path.join(lab_dir, sd) for sd in os.listdir(lab_dir)
                       if os.path.isdir(os.path.join(lab_dir, sd))]
            done_folders = set()
            for onum, sup_cnt in active_detail.items():
                base = onum.rsplit("-", 1)[0]
                folder = next((sd for sd in subdirs
                               if onum in os.path.basename(sd) or base in os.path.basename(sd)), None)
                if not folder or folder in done_folders:
                    continue
                done_folders.add(folder)
                pdfs = [f for f in os.listdir(folder)
                        if f.lower().endswith(".pdf")
                        and not f.startswith(("ОБЩИЙ", "Общий", "обший", "ОБЩИИ"))]
                result["labels_expected"] += sup_cnt
                result["labels_found"] += len(pdfs)
                if len(pdfs) < sup_cnt:
                    result["missing_labels"].append({
                        "cabinet": cab_name,
                        "number": onum,
                        "folder": os.path.basename(folder),
                        "expected": sup_cnt,
                        "found": len(pdfs),
                    })
    return result

if __name__ == "__main__":
    import uvicorn
    print("Server started! Open http://localhost:8000")
    uvicorn.run(app, host="127.0.0.1", port=8000)