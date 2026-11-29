import os
import re
import math
import pandas as pd

CABINET_DIRS = [
    r'C:\Ozon_Analytics\ozon_data\Кабинет_1_Основной',
    r'C:\Ozon_Analytics\ozon_data\Кабинет_2'
]

# Кластеры, которые нужно полностью исключить из итогового файла Otchet_Postavka.csv
EXCLUDED_CLUSTERS = {
    'минск_мпсц',
    'минск',
    'астана',
    'беларусь',
    'казахстан'
}

# Стандартные кластеры для НОВЫХ товаров (ИСТИНА, но 0 продаж и 0 остатков):
# ставим к отправке 10 шт. на каждый из этих кластеров
DEFAULT_CLUSTERS = [
    'москва, мо и дальние регионы',
    'санкт-петербург и сзо',
    'казань',
    'саратов',
    'краснодар',
    'ростов',
    'воронеж',
    'невинномысск',
    'екатеринбург',
    'тюмень',
    'пермь',
    'оренбург',
    'уфа',
    'тверь',
    'ярославль',
    'новосибирск',
    'омск',
    'красноярск',
    'дальний восток'
]

def clean_str(val):
    if pd.isna(val):
        return ""
    s = str(val).strip().replace('\xa0', '')
    if s.endswith('.0'):
        s = s[:-2]
    return s

def read_csv_smart(filepath):
    """Универсальное чтение CSV с защитой от пустых файлов."""
    if not os.path.exists(filepath) or os.path.getsize(filepath) == 0:
        return pd.DataFrame()

    for enc in ['utf-8-sig', 'utf-8', 'cp1251']:
        for sep in [';', ',']:
            try:
                df = pd.read_csv(filepath, sep=sep, encoding=enc, nrows=5)
                if len(df.columns) > 1:
                    return pd.read_csv(filepath, sep=sep, encoding=enc)
            except pd.errors.EmptyDataError:
                return pd.DataFrame()
            except Exception:
                continue

    try:
        return pd.read_csv(filepath)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()
    except Exception as e:
        print(f"  [ПРЕДУПРЕЖДЕНИЕ] Не удалось прочитать '{filepath}': {e}")
        return pd.DataFrame()

def find_column(df, candidates):
    if df is None or df.empty:
        return None
    for cand in candidates:
        for col in df.columns:
            if cand.lower() == str(col).strip().lower():
                return col
    return None

def normalize_cluster(name):
    if not isinstance(name, str):
        return name
    name = str(name).strip().lower()
    name = re.sub(r'(_рфц|_новый|_старый|_кластер|_склад)', '', name)
    return name

def is_excluded_cluster(cluster_name):
    if pd.isna(cluster_name):
        return False
    s = str(cluster_name).strip().lower()
    if s in EXCLUDED_CLUSTERS:
        return True
    if 'минск' in s or 'астана' in s or 'беларус' in s or 'казахстан' in s:
        return True
    return False

def calculate_to_order(row):
    if row.get('is_added', False):
        return row['К_отправке_итого']
    diff = row['Разница']
    if diff < 1:
        return None
    elif diff <= 10:
        return diff * 1.3
    else:
        return diff * 1.2

def get_allowed_articles(send_list_path):
    if not os.path.exists(send_list_path):
        print(f"  [ВНИМАНИЕ] Файл '{send_list_path}' не найден. Фильтр 'ИСТИНА' отключен.")
        return None

    try:
        df_send = pd.read_excel(send_list_path, header=0)
        col_check = df_send.iloc[:, 0]

        mask = (
            col_check.isin([True, 1]) |
            col_check.astype(str).str.strip().str.upper().isin(['ИСТИНА', 'TRUE', '1'])
        )

        art_col = find_column(df_send, ['Артикул', 'Артикул товара', 'Артикул ИС', 'Код'])
        if not art_col:
            art_col = df_send.columns[2] if len(df_send.columns) > 2 else df_send.columns[0]

        allowed = set(df_send.loc[mask, art_col].dropna().apply(clean_str))
        allowed.discard("")
        print(f"  [Excel] Выбрано с 'ИСТИНА': {len(allowed)} товаров -> {sorted(list(allowed))}")
        return allowed
    except Exception as e:
        print(f"  [ОШИБКА] Чтение Excel: {e}")
        return None

def process_cabinet(base_dir):
    print("\n" + "=" * 65)
    print(f"НАЧАЛО ОБРАБОТКИ: {base_dir}")
    print("=" * 65)

    if not os.path.exists(base_dir):
        print(f"Папка не существует: {base_dir}")
        return

    sales_path = os.path.join(base_dir, 'Факты_Продажи.csv')
    stock_path = os.path.join(base_dir, 'Факты_Остатки.csv')
    output_path = os.path.join(base_dir, 'Otchet_Postavka.csv')
    all_goods_path = os.path.join(base_dir, 'Все товары на ОЗОН.csv')
    send_list_path = os.path.join(base_dir, 'ТОВАРЫ К ОТПРАВКЕ.xlsx')
    counter_path = os.path.join(base_dir, 'run_counter.txt')

    for req in [sales_path, stock_path]:
        if not os.path.exists(req):
            print(f"  [ОШИБКА] Отсутствует обязательный файл: {req}")
            return

    # 1. Читаем список товаров с флагом "ИСТИНА"
    allowed_articles = get_allowed_articles(send_list_path)

    # 2. Читаем исходные данные
    df_sales = read_csv_smart(sales_path)
    df_stocks = read_csv_smart(stock_path)
    df_all_goods = read_csv_smart(all_goods_path)

    if df_all_goods.empty:
        print(f"  [ПРЕДУПРЕЖДЕНИЕ] Файл '{all_goods_path}' пуст или не содержит колонок. Названия будут взяты из остатков.")

    if df_sales.empty and df_stocks.empty:
        print(f"  [ОШИБКА] Файлы продаж и остатков пусты в папке: {base_dir}")
        return

    col_art_sales = find_column(df_sales, ['Артикул', 'Артикул товара'])
    col_qty_sales = find_column(df_sales, ['Количество', 'Количество, шт', 'Продажи_шт'])
    col_clust_sales = find_column(df_sales, ['Кластер', 'Кластер доставки', 'Склад_Кластер'])

    col_art_stocks = find_column(df_stocks, ['Артикул', 'Артикул товара'])
    col_qty_stocks = find_column(df_stocks, ['Всего_на_складе_шт', 'Доступно к продаже', 'Остатки_шт', 'Всего на складе'])
    # ФИКС: «Склад_Кластер» = имя СКЛАДА, «Кластер» = имя кластера. Берём «Кластер»,
    # иначе остатки не склеиваются с продажами (пере-заказ).
    col_clust_stocks = find_column(df_stocks, ['Кластер', 'Кластер доставки', 'Склад_Кластер'])
    col_name_stocks = find_column(df_stocks, ['Наименование', 'Название товара', 'Наименование товара'])

    col_art_all = find_column(df_all_goods, ['Артикул', 'Артикул товара'])
    col_name_all = find_column(df_all_goods, ['Наименование', 'Название товара', 'Наименование товара'])

    # Очистка артикулов
    if not df_sales.empty and col_art_sales:
        df_sales['Артикул_clean'] = df_sales[col_art_sales].apply(clean_str)
    else:
        df_sales = pd.DataFrame(columns=['Артикул_clean', 'Кластер_норм', 'Количество_число'])

    if not df_stocks.empty and col_art_stocks:
        df_stocks['Артикул_clean'] = df_stocks[col_art_stocks].apply(clean_str)
    else:
        df_stocks = pd.DataFrame(columns=['Артикул_clean', 'Кластер_норм', 'Остаток_число'])

    if not df_all_goods.empty and col_art_all:
        df_all_goods['Артикул_clean'] = df_all_goods[col_art_all].apply(clean_str)
    else:
        df_all_goods = pd.DataFrame(columns=['Артикул_clean'])

    # Если есть список "ИСТИНА", фильтруем по нему
    if allowed_articles is not None:
        df_sales = df_sales[df_sales['Артикул_clean'].isin(allowed_articles)].copy()
        df_stocks = df_stocks[df_stocks['Артикул_clean'].isin(allowed_articles)].copy()
        if not df_all_goods.empty:
            df_all_goods = df_all_goods[df_all_goods['Артикул_clean'].isin(allowed_articles)].copy()

    # Защита: после фильтрации датафрейм мог стать пустым (нет продаж у отмеченного товара) —
    # служебные колонки должны существовать в любом случае, иначе groupby упадёт с KeyError
    if 'Кластер_норм' not in df_sales.columns:
        df_sales['Кластер_норм'] = pd.Series(dtype=object)
        df_sales['Количество_число'] = pd.Series(dtype=float)
    if 'Кластер_норм' not in df_stocks.columns:
        df_stocks['Кластер_норм'] = pd.Series(dtype=object)
        df_stocks['Остаток_число'] = pd.Series(dtype=float)

    # Справочник названий для артикулов
    name_dict = {}
    if not df_all_goods.empty and col_art_all and col_name_all:
        for _, r in df_all_goods[[col_art_all, col_name_all]].dropna().iterrows():
            name_dict[clean_str(r[col_art_all])] = str(r[col_name_all]).strip()
    if not df_stocks.empty and col_art_stocks and col_name_stocks:
        for _, r in df_stocks[[col_art_stocks, col_name_stocks]].dropna().iterrows():
            clean_a = clean_str(r[col_art_stocks])
            if clean_a not in name_dict:
                name_dict[clean_a] = str(r[col_name_stocks]).strip()

    # 3. Нормализация кластеров и исключение минск_мпсц и астана
    if not df_sales.empty and col_clust_sales:
        df_sales['Кластер_норм'] = df_sales[col_clust_sales].apply(normalize_cluster)
        df_sales = df_sales[~df_sales['Кластер_норм'].apply(is_excluded_cluster)].copy()
        df_sales['Количество_число'] = pd.to_numeric(df_sales[col_qty_sales], errors='coerce').fillna(0)

    if not df_stocks.empty and col_clust_stocks:
        df_stocks['Кластер_норм'] = df_stocks[col_clust_stocks].apply(normalize_cluster)
        df_stocks = df_stocks[~df_stocks['Кластер_норм'].apply(is_excluded_cluster)].copy()
        df_stocks['Остаток_число'] = pd.to_numeric(df_stocks[col_qty_stocks], errors='coerce').fillna(0)

    # 4. Агрегация (без устаревшего inplace=True)
    sales_grouped = df_sales.groupby(['Артикул_clean', 'Кластер_норм'], as_index=False)['Количество_число'].sum()
    sales_grouped = sales_grouped.rename(columns={'Количество_число': 'Продажи_шт', 'Кластер_норм': 'Кластер'})

    stocks_grouped = df_stocks.groupby(['Артикул_clean', 'Кластер_норм'], as_index=False)['Остаток_число'].sum()
    stocks_grouped = stocks_grouped.rename(columns={'Остаток_число': 'Остатки_шт', 'Кластер_норм': 'Кластер'})

    # 5. Объединение по (Артикул, Кластер)
    df_merged = pd.merge(stocks_grouped, sales_grouped, on=['Артикул_clean', 'Кластер'], how='outer')
    df_merged['Продажи_шт'] = df_merged['Продажи_шт'].fillna(0)
    df_merged['Остатки_шт'] = df_merged['Остатки_шт'].fillna(0)
    df_merged['Разница'] = df_merged['Продажи_шт'] - df_merged['Остатки_шт']

    # 6. Обработка товаров, которых нет в остатках на кластерах
    all_clusters = list(df_sales['Кластер_норм'].dropna().unique())
    if len(all_clusters) == 0:
        all_clusters = list(df_stocks['Кластер_норм'].dropna().unique())
    if len(all_clusters) == 0:
        # Новый товар: нет ни продаж, ни остатков — берём стандартный список кластеров
        all_clusters = list(DEFAULT_CLUSTERS)
    all_clusters = [cl for cl in all_clusters if not is_excluded_cluster(cl)]

    target_articles = allowed_articles if allowed_articles is not None else set(df_all_goods['Артикул_clean'])
    existing_articles = set(df_merged['Артикул_clean'].unique())
    missing_from_merged = target_articles - existing_articles

    add_rows = []
    for art in missing_from_merged:
        for cl in all_clusters:
            add_rows.append({
                'Артикул_clean': art,
                'Кластер': cl,
                'Продажи_шт': 0,
                'Остатки_шт': 0,
                'Разница': 0,
                'К_отправке_итого': 10,
                'is_added': True
            })

    df_merged['is_added'] = False
    zero_mask = (df_merged['Остатки_шт'] == 0) & (df_merged['Продажи_шт'] == 0)
    df_merged.loc[zero_mask, 'К_отправке_итого'] = 10
    df_merged.loc[zero_mask, 'is_added'] = True

    if add_rows:
        df_merged = pd.concat([df_merged, pd.DataFrame(add_rows)], ignore_index=True)

    # Дополнительная защита: убираем исключённые кластеры перед расчётом
    df_merged = df_merged[~df_merged['Кластер'].apply(is_excluded_cluster)].copy()

    if df_merged.empty:
        print("  [ИНФО] Нет данных для выгрузки в отчёт.")
        return

    # 7. Расчёт количества
    calculated = df_merged.apply(calculate_to_order, axis=1)
    df_merged['К_отправке_итого'] = df_merged['К_отправке_итого'].combine_first(calculated)

    df_result = df_merged[df_merged['К_отправке_итого'].notna()].copy()
    df_result['К_отправке_итого'] = df_result['К_отправке_итого'].apply(lambda x: math.ceil(x) if pd.notna(x) else 10)

    # 8. Счётчик запусков
    if not os.path.exists(counter_path):
        with open(counter_path, 'w') as f:
            f.write('0')
    with open(counter_path, 'r') as f:
        try:
            run_count = int(f.read().strip())
        except ValueError:
            run_count = 0

    run_count += 1
    with open(counter_path, 'w') as f:
        f.write(str(run_count))

    print(f"  Счётчик запусков: #{run_count}")
    if run_count % 5 != 0:
        df_final = df_result[df_result['К_отправке_итого'] >= 10].copy()
    else:
        df_final = df_result.copy()

    # Проставляем Артикул и Наименование
    df_final['Артикул'] = df_final['Артикул_clean']
    df_final['Наименование'] = df_final['Артикул_clean'].map(name_dict).fillna(df_final['Артикул_clean'])

    columns_order = ['Артикул', 'Наименование', 'К_отправке_итого', 'Кластер', 'Продажи_шт', 'Остатки_шт', 'Разница']
    df_final = df_final[columns_order].sort_values(by=['Артикул', 'Кластер'])

    # Сохраняем
    df_final.to_csv(output_path, index=False, encoding='utf-8-sig')
    print(f"  ИТОГО СОХРАНЕНО: {output_path} (строк: {len(df_final)})")

def main():
    # Выбор кабинета по аргументу командной строки:
    #   cab_1 (или 1) — только Кабинет_1_Основной
    #   cab_2 (или 2) — только Кабинет_2
    #   all / без аргумента — оба кабинета последовательно
    import sys as _sys
    cab_arg = _sys.argv[1].strip().lower() if len(_sys.argv) > 1 else "all"
    if cab_arg in ("cab_1", "1"):
        dirs = CABINET_DIRS[:1]
        print(">>> Режим: ТОЛЬКО Кабинет 1 <<<")
    elif cab_arg in ("cab_2", "2"):
        dirs = CABINET_DIRS[1:]
        print(">>> Режим: ТОЛЬКО Кабинет 2 <<<")
    else:
        dirs = CABINET_DIRS
        print(">>> Режим: ОБА кабинета <<<")

    for cabinet_dir in dirs:
        process_cabinet(cabinet_dir)

if __name__ == '__main__':
    main()