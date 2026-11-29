# -*- coding: utf-8 -*-
# ══════════════════════════════════════════════════════════════════════════════
#  TRADEMART · «Заявки поставщикам» — обработчик + интерфейс + установщик
#  Работает с ЛЮБЫМ сервером: Flask / http.server / FastAPI / aiohttp / Bottle.
#  Если сервер не распознан — поднимает свой сервис на 127.0.0.1:5056.
#
#  Установка:  python supplier_orders.py --install
#  Проверка:   python supplier_orders.py --status
#  Сервис:     python supplier_orders.py --serve
# ══════════════════════════════════════════════════════════════════════════════
import os, io, re, csv, sys, json, shutil, datetime, subprocess
from urllib.parse import quote, urlsplit, parse_qs

BASE_DIR  = os.path.dirname(os.path.abspath(__file__))
OZON_DATA = os.path.join(BASE_DIR, "ozon_data")
SELF_NAME = os.path.basename(__file__)
NOSUP     = "— Без поставщика —"
SIDE_PORT = 5056
SIDE_URL  = "http://127.0.0.1:%d" % SIDE_PORT

CABINETS = {
    "1": {"dir": "Кабинет_1_Основной", "ue": "ЮЭ_1кабинет.csv", "label": "Кабинет 1"},
    "2": {"dir": "Кабинет_2",          "ue": "ЮЭ_2кабинет.csv", "label": "Кабинет 2"},
}


# ─────────────────────────── чтение данных ───────────────────────────
def read_csv_smart(path):
    if not path or not os.path.exists(path) or os.path.getsize(path) == 0:
        return None
    raw = None
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            with open(path, "r", encoding=enc, newline="") as f:
                raw = f.read()
            break
        except Exception:
            continue
    if raw is None:
        return None
    lines = raw.splitlines()
    first = lines[0] if lines else ""
    sep = ";" if first.count(";") > first.count(",") else ","
    return [r for r in csv.reader(io.StringIO(raw), delimiter=sep)
            if any(str(c).strip() for c in r)]


def find_col(header, cands):
    h = [str(x).strip().lower() for x in header]
    for c in cands:
        if c in h:
            return h.index(c)
    for c in cands:
        for i, x in enumerate(h):
            if c in x:
                return i
    return -1


def clean_str(v):
    s = str(v).strip().replace("\xa0", "")
    return s[:-2] if s.endswith(".0") else s


def num(v):
    try:
        return float(str(v).replace(" ", "").replace("\xa0", "").replace(",", ".").replace("₽", ""))
    except Exception:
        return 0.0


def find_ue(cabdir, prefer):
    p = os.path.join(cabdir, prefer)
    if os.path.exists(p):
        return p
    try:
        c = [f for f in os.listdir(cabdir)
             if f.lower().endswith(".csv") and ("юэ" in f.lower() or "ue" in f.lower())]
        if c:
            return os.path.join(cabdir, sorted(c)[0])
    except Exception:
        pass
    return None


def load_cabinet(cab):
    meta   = CABINETS[cab]
    cabdir = os.path.join(OZON_DATA, meta["dir"])
    out = {"cab": cab, "label": meta["label"], "catalog": {}, "needs": {},
           "loaded": {"ue": False, "rep": False}, "errors": []}

    ue = find_ue(cabdir, meta["ue"])
    if ue:
        rows = read_csv_smart(ue)
        if rows:
            h     = rows[0]
            ia    = find_col(h, ["артикул", "артикул товара", "код", "offer_id"])
            isup  = find_col(h, ["поставщик", "контрагент", "производитель", "supplier"])
            icost = find_col(h, ["себестоимость", "закупочная цена", "цена закупки", "закуп", "cost"])
            iname = find_col(h, ["наименование", "название товара", "наименование товара", "название", "товар"])
            if ia >= 0 and isup >= 0:
                for r in rows[1:]:
                    if ia >= len(r):
                        continue
                    a = clean_str(r[ia])
                    if not a:
                        continue
                    out["catalog"][a] = {
                        "supplier": (r[isup].strip() if isup < len(r) and r[isup].strip() else NOSUP),
                        "cost": num(r[icost]) if 0 <= icost < len(r) else 0.0,
                        "name": (r[iname].strip() if 0 <= iname < len(r) else ""),
                    }
                out["loaded"]["ue"] = True
            else:
                out["errors"].append("ЮЭ: не найдены колонки «Артикул» / «Поставщик»")
    else:
        out["errors"].append("Не найден " + meta["ue"] + " в " + meta["dir"])

    rep = os.path.join(cabdir, "Otchet_Postavka.csv")
    if os.path.exists(rep):
        rows = read_csv_smart(rep)
        if rows:
            h      = rows[0]
            ia     = find_col(h, ["артикул", "артикул товара"])
            iq     = find_col(h, ["к_отправке_итого", "к отправке", "количество"])
            iname  = find_col(h, ["наименование", "название товара"])
            icl    = find_col(h, ["кластер", "кластер доставки"])
            isales = find_col(h, ["продажи_шт", "продажи"])
            if ia >= 0 and iq >= 0:
                for r in rows[1:]:
                    if ia >= len(r):
                        continue
                    a = clean_str(r[ia])
                    if not a:
                        continue
                    q  = num(r[iq]) if iq < len(r) else 0.0
                    nm = r[iname].strip() if 0 <= iname < len(r) else ""
                    n  = out["needs"].setdefault(a, {"qty": 0.0, "name": nm, "clusters": [], "sales": 0.0})
                    n["qty"] += q
                    if nm and not n["name"]:
                        n["name"] = nm
                    sl = num(r[isales]) if 0 <= isales < len(r) else 0.0
                    n["clusters"].append({"cl": (r[icl].strip().lower() if 0 <= icl < len(r) else "—"),
                                          "qty": q, "sales": sl})
                    n["sales"] += sl
                out["loaded"]["rep"] = True
            else:
                out["errors"].append("Otchet_Postavka: не найдены колонки «Артикул» / «К_отправке_итого»")
    else:
        out["errors"].append("Не найден Otchet_Postavka.csv в " + meta["dir"])
    return out


def build(cab):
    cabs = ["1", "2"] if cab == "all" else [cab if cab in CABINETS else "1"]
    parts = [load_cabinet(c) for c in cabs]
    catalog, needs, errors, loaded = {}, {}, [], {"ue": False, "rep": False}
    for p in parts:
        for a, v in p["catalog"].items():
            catalog.setdefault(a, dict(v, cab=p["cab"]))
        for a, v in p["needs"].items():
            n = needs.setdefault(a, {"qty": 0.0, "name": v["name"], "clusters": [], "sales": 0.0, "cabs": []})
            n["qty"] += v["qty"]; n["sales"] += v["sales"]
            n["clusters"].extend([dict(c, cab=p["cab"]) for c in v["clusters"]])
            n["cabs"].append(p["cab"])
            if v["name"] and not n["name"]:
                n["name"] = v["name"]
        errors += [p["label"] + ": " + e for e in p["errors"]]
        loaded["ue"] = loaded["ue"] or p["loaded"]["ue"]
        loaded["rep"] = loaded["rep"] or p["loaded"]["rep"]

    rows = []
    for a in sorted(set(list(catalog) + list(needs))):
        cat, nd = catalog.get(a), needs.get(a)
        q = nd["qty"] if nd else 0.0
        rows.append({
            "article": a,
            "name": (cat["name"] if cat and cat["name"] else "") or (nd["name"] if nd and nd["name"] else a),
            "supplier": cat["supplier"] if cat else NOSUP,
            "cost": cat["cost"] if cat else 0.0,
            "qty": int(q) if float(q).is_integer() else q,
            "cab": (cat["cab"] if cat else (nd["cabs"][0] if nd and nd["cabs"] else "1")),
            "clusters": nd["clusters"] if nd else [],
            "sales": nd["sales"] if nd else 0.0,
            "hasNeed": bool(nd),
        })
    return {"rows": rows, "suppliers": sorted({r["supplier"] for r in rows}),
            "loaded": loaded, "errors": errors, "cab": cab}


def make_csv(rows, fname):
    buf = io.StringIO(); buf.write("\ufeff")
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(["Поставщик", "Артикул", "Наименование товара", "Количество", "Себестоимость", "Итого"])
    tu, ts = 0.0, 0.0
    for r in sorted(rows, key=lambda x: (str(x.get("supplier", "")), str(x.get("article", "")))):
        q, c = num(r.get("qty", 0)), num(r.get("cost", 0)); t = q * c
        tu += q; ts += t
        w.writerow([r.get("supplier", ""), r.get("article", ""), r.get("name", ""),
                    int(q) if float(q).is_integer() else q, f"{c:.2f}", f"{t:.2f}"])
    w.writerow(["ИТОГО", "", "", int(tu) if float(tu).is_integer() else tu, "", f"{ts:.2f}"])
    return buf.getvalue().encode("utf-8"), ("attachment; filename*=UTF-8''" + quote(fname + ".xlsx"))


# ─────────────────────────── ядро ответов (без фреймворка) ───────────────────────────
CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
}


COEF_DEF={"ООО \"ПрофСкарлет\"":1.7,"Садхозторг":2.0,"Листок":1.5,"Алкомплект":1.6,"Галацентр":1.5,"ИнструмАгро":1.6,"ИП Иванова":1.5,"Китайцы":1.5,"КОР Хатуна":1.5,"Сами из Китая":2.0,"Следопыт":1.5,"ТриКита":1.6,"Эрафишинг":1.6}
def _sload():
    try: return json.load(io.open(os.path.join(BASE_DIR,"settings.json"),encoding="utf-8-sig"))
    except Exception: return {}
def _ssave(d):
    io.open(os.path.join(BASE_DIR,"settings.json"),"w",encoding="utf-8").write(json.dumps(d,ensure_ascii=False,indent=2))
CLUS_BASE=["москва, мо и дальние регионы","санкт-петербург и сзо","казань","самара","саратов","воронеж","ярославль","тверь","краснодар","ростов","невинномысск","махачкала","екатеринбург","тюмень","уфа","пермь","оренбург","новосибирск","омск","красноярск","дальний восток","калининград","беларусь","астана"]
def clus_all(cab="1"):
    d=_sload(); root=dict(d.get("excluded_clusters_by_cab") or {})
    for cb in ("1","2"): root.setdefault(cb,[])
    agg={}
    for cb in (("1","2") if cab=="all" else (cab,)):
        rows=read_csv_smart(os.path.join(OZON_DATA,CABINETS[cb]["dir"],"Otchet_Postavka.csv"))
        if not rows: continue
        h=rows[0]; ic=find_col(h,["кластер"]); iq=find_col(h,["к_отправке_итого","количество"])
        if ic<0: continue
        for r in rows[1:]:
            if ic>=len(r): continue
            nm=str(r[ic]).strip().lower()
            if not nm: continue
            a=agg.setdefault(nm,{"name":nm,"positions":0,"qty":0}); a["positions"]+=1
            try: a["qty"]+=int(float(str(r[iq]).replace(",",".")))
            except Exception: pass
    for nm in CLUS_BASE: agg.setdefault(nm,{"name":nm,"positions":0,"qty":0})
    ex=sorted(set((root.get("1") or [])+(root.get("2") or []))) if cab=="all" else (root.get(cab) or [])
    return {"ok":True,"clusters":sorted(agg.values(),key=lambda x:-x["qty"]),"excluded":ex,"by_cab":root}
def clus_set(cab,lst):
    if cab not in ("1","2"): cab="1"
    d=_sload(); root=dict(d.get("excluded_clusters_by_cab") or {})
    root[cab]=sorted({str(x).strip().lower() for x in (lst or []) if str(x).strip()})
    d["excluded_clusters_by_cab"]=root
    try: _ssave(d)
    except Exception as e: return {"ok":False,"error":str(e)}
    return {"ok":True,"excluded":root[cab],"by_cab":root}
def coef_all():
    d=_sload(); c=dict(d.get("supplier_coefficients") or {}); ch=False
    sups=set()
    for cb in CABINETS:
        try:
            for v in load_cabinet(cb)["catalog"].values():
                if v.get("supplier"): sups.add(v["supplier"])
        except Exception: pass
    for k in list(COEF_DEF)+sorted(sups):
        if k not in c:
            c[k]=float(COEF_DEF.get(k,2.0)); ch=True
    if ch:
        d["supplier_coefficients"]=c
        try: _ssave(d)
        except Exception: pass
    return {"ok":True,"coef":c,"defaults":COEF_DEF}
def coef_set(m):
    d=_sload(); c=dict(d.get("supplier_coefficients") or {})
    for k,v in (m or {}).items():
        try:
            f=float(v)
            if f>0 and f<=100: c[str(k)]=round(f,3)
        except Exception: pass
    d["supplier_coefficients"]=c
    try: _ssave(d)
    except Exception as e: return {"ok":False,"error":str(e)}
    return {"ok":True,"coef":c}
def _pk(d):
    for k in ["sales_period_days","period_days","sales_days","sales_period","period","days"]:
        if k in d: return k
    for k,v in d.items():
        if ("period" in k.lower() or "day" in k.lower()) and isinstance(v,(int,float)): return k
    return "sales_period_days"
def period_get():
    d={}
    try: d=json.load(io.open(os.path.join(BASE_DIR,"settings.json"),encoding="utf-8-sig"))
    except Exception: pass
    k=_pk(d)
    try: v=int(d.get(k,30))
    except Exception: v=30
    if v not in (7,14,30,60,90): v=30
    return {"ok":True,"key":k,"value":v}
def period_set(v):
    try: v=int(v)
    except Exception: v=0
    if v not in (7,14,30,60,90): return {"ok":False}
    pth=os.path.join(BASE_DIR,"settings.json"); d={}
    try: d=json.load(io.open(pth,encoding="utf-8-sig"))
    except Exception: pass
    k=_pk(d); d[k]=v
    try: io.open(pth,"w",encoding="utf-8").write(json.dumps(d,ensure_ascii=False,indent=2))
    except Exception as e: return {"ok":False,"error":str(e)}
    return {"ok":True,"key":k,"value":v}
COEF_DEF_CAB={"1":{"ООО \"ПрофСкарлет\"":1.7,"Садхозторг":2.0,"Листок":1.5,"Алкомплект":1.6,"Галацентр":1.5,"ИнструмАгро":1.6,"ИП Иванова":1.5,"Китайцы":1.5,"КОР Хатуна":1.5,"Сами из Китая":2.0,"Следопыт":1.5,"ТриКита":1.6,"Эрафишинг":1.6},"2":{"Китайцы":1.5,"НБХОЗОПТ":1.6}}
def coef_all(cab="1"):
    d=_sload(); root=dict(d.get("supplier_coefficients_by_cab") or {}); ch=False
    if "1" not in root:
        root["1"]={k:float(v) for k,v in (d.get("supplier_coefficients") or {}).items() if isinstance(v,(int,float))}; ch=True
    for cb in ("1","2"):
        m=dict(root.get(cb) or {}); sups=set()
        try:
            for v in load_cabinet(cb)["catalog"].values():
                if v.get("supplier"): sups.add(v["supplier"])
        except Exception: pass
        dd=COEF_DEF_CAB.get(cb,{})
        for k in list(dd)+sorted(sups):
            if k not in m: m[k]=float(dd.get(k,2.0)); ch=True
        root[cb]=m
    if ch:
        d["supplier_coefficients_by_cab"]=root; d["supplier_coefficients"]=root.get("1",{})
        try: _ssave(d)
        except Exception: pass
    if cab=="all":
        flat=dict(root.get("1") or {})
        for k,v in (root.get("2") or {}).items():
            if k not in flat: flat[k]=v
    else: flat=root.get(cab) or root.get("1") or {}
    return {"ok":True,"cab":cab,"coef":flat,"by_cab":root,"defaults":COEF_DEF_CAB}
def coef_set(cab,m):
    if cab not in ("1","2"): cab="1"
    d=_sload(); root=dict(d.get("supplier_coefficients_by_cab") or {}); cur=dict(root.get(cab) or {})
    for k,v in (m or {}).items():
        try:
            f=float(v)
            if f>0 and f<=100: cur[str(k)]=round(f,3)
        except Exception: pass
    root[cab]=cur; d["supplier_coefficients_by_cab"]=root
    if cab=="1": d["supplier_coefficients"]=cur
    try: _ssave(d)
    except Exception as e: return {"ok":False,"error":str(e)}
    return {"ok":True,"cab":cab,"coef":cur,"by_cab":root}
def make_xlsx(rows, fname):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    except Exception:
        return make_csv(rows, fname)
    wb=Workbook(); ws=wb.active; ws.title="Заявка"
    ws.append(["Поставщик","Артикул","Наименование товара","Количество","Себестоимость","Итого"])
    th=Side(style="thin",color="D8E2F0"); bd=Border(left=th,right=th,top=th,bottom=th)
    for c in ws[1]:
        c.font=Font(bold=True,color="FFFFFF",size=11); c.fill=PatternFill("solid",fgColor="0B2A5B"); c.alignment=Alignment(horizontal="center",vertical="center"); c.border=bd
    ws.row_dimensions[1].height=24
    data=sorted(rows,key=lambda x:(str(x.get("supplier","")),str(x.get("article",""))))
    tu=0; ts=0.0
    for r in data:
        q=num(r.get("qty",0)); c=num(r.get("cost",0)); t=q*c; tu+=q; ts+=t
        ws.append([r.get("supplier",""),r.get("article",""),r.get("name",""),int(q) if float(q).is_integer() else q,round(c,2),round(t,2)])
    n=ws.max_row
    for row in ws.iter_rows(min_row=2,max_row=n):
        for c in row:
            c.border=bd
            if c.column in (4,5,6): c.alignment=Alignment(horizontal="right")
        row[3].number_format="#,##0"; row[4].number_format="#,##0.00"; row[5].number_format="#,##0.00"
        if row[0].row%2==0:
            for c in row: c.fill=PatternFill("solid",fgColor="F4F7FC")
    ws.append(["ИТОГО","","",tu,"",round(ts,2)]); last=ws.max_row
    for c in ws[last]:
        c.font=Font(bold=True,color="FFFFFF"); c.fill=PatternFill("solid",fgColor="16233B"); c.border=bd
    ws.cell(last,4).number_format="#,##0"; ws.cell(last,6).number_format="#,##0.00"
    for col,w in zip("ABCDEF",(26,18,60,12,16,16)): ws.column_dimensions[col].width=w
    ws.freeze_panes="A2"; ws.auto_filter.ref="A1:F"+str(n)
    bio=io.BytesIO(); wb.save(bio)
    return bio.getvalue(),("attachment; filename*=UTF-8''"+quote(fname+".xlsx"))
def _keys(cab):
    try: d=json.load(io.open(os.path.join(BASE_DIR,"keys.json"),encoding="utf-8-sig"))
    except Exception: return None,None
    out=[]
    def walk(o,pth):
        if isinstance(o,dict):
            ks={str(k).lower():k for k in o}
            ci=next((ks[k] for k in ks if "client" in k),None)
            ak=next((ks[k] for k in ks if "api" in k and "key" in k),None)
            if ci and ak: out.append((pth,str(o[ci]),str(o[ak])))
            for k,v in o.items(): walk(v,pth+"/"+str(k))
    walk(d,"")
    for pth,c,a in out:
        if ("2" in pth)==(cab=="2"): return c,a
    return (out[0][1],out[0][2]) if out else (None,None)
_BC_BUSY={}
_BC_TTL=60
def _bc_bg(cab,force=False):
    if _BC_BUSY.get(cab): return False
    _BC_BUSY[cab]=True
    def _run():
        try: barcodes(cab,force,False)
        except Exception: pass
        finally: _BC_BUSY.pop(cab,None)
    import threading
    threading.Thread(target=_run,daemon=True).start()
    return True
def barcodes(cab="1",force=False,peek=False):
    if cab not in CABINETS: cab="1"
    pth=os.path.join(OZON_DATA,CABINETS[cab]["dir"],"Штрихкоды.json")
    try: cache=json.load(io.open(pth,encoding="utf-8"))
    except Exception: cache={}
    arts=sorted({r["article"] for r in build(cab)["rows"]})
    import time as _t
    try: _age=int(_t.time()-os.path.getmtime(pth))
    except Exception: _age=999999
    if peek:
        _stale=_age>_BC_TTL
        if _stale: _bc_bg(cab)
        return {"ok":True,"map":cache,"loaded":0,"error":"","peek":True,"age":_age,"stale":_stale,"refreshing":bool(_BC_BUSY.get(cab)),"need":0,"ozn":sum(1 for v in cache.values() if str(v or "").upper().startswith("OZN"))}
    need=list(arts) if force else [a for a in arts if (a not in cache) or (not str(cache.get(a) or "").upper().startswith("OZN"))]
    cid,key=_keys(cab); got=0; err=""
    if need and cid and key:
        import urllib.request as U
        for i in range(0,len(need),100):
            try:
                rq=U.Request("https://api-seller.ozon.ru/v3/product/info/list",data=json.dumps({"offer_id":need[i:i+100],"product_id":[],"sku":[]}).encode(),headers={"Client-Id":cid,"Api-Key":key,"Content-Type":"application/json"})
                rs=json.loads(U.urlopen(rq,timeout=40).read().decode())
                for it in (rs.get("items") or []):
                    bl=[str(x) for x in (it.get("barcodes") or []) if str(x).strip()]
                    if bl:
                        oz=[x for x in bl if x.upper().startswith("OZN")]
                        cache[str(it.get("offer_id"))]=oz[0] if oz else bl[0]; got+=1
            except Exception as e: err=str(e)[:100]
        try: io.open(pth,"w",encoding="utf-8").write(json.dumps(cache,ensure_ascii=False))
        except Exception: pass
    try: io.open(pth,"w",encoding="utf-8").write(json.dumps(cache,ensure_ascii=False))
    except Exception: pass
    return {"ok":True,"map":cache,"loaded":got,"error":err,"need":len(need),"age":0,"stale":False,"refreshing":False,"ozn":sum(1 for v in cache.values() if str(v or "").upper().startswith("OZN"))}
def core(method, path, query, body):
    """Возвращает (status, headers_dict, bytes) или None, если путь не наш."""
    p = path.rstrip("/") or "/"
    if method == "OPTIONS" and p.startswith("/suppliers"):
        return 204, dict(CORS), b""
    if p == "/suppliers/api/barcodes":
        return 200,{**CORS,"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store"},json.dumps(barcodes(query.get("cab","1"),query.get("force")=="1",query.get("peek")=="1"),ensure_ascii=False).encode("utf-8")
    if p == "/suppliers/api/labelsend":
        import label_print_win as LW
        cb=query.get("cab","1"); art=query.get("art","")
        try: nn=max(1,min(2000,int(query.get("n","1"))))
        except Exception: nn=1
        nm=""
        try: nm=next(((r.get("name") or r.get("title") or "") for r in build(cb)["rows"] if r.get("article")==art),"")
        except Exception: pass
        tgt=query.get("printer") or LW.default()
        if LW.is_pdf(tgt):
            import label_render as LR
            from urllib.parse import quote
            data=LR.pdf(barcodes(cb)["map"].get(art,""),art,nm,nn)
            dd=os.path.join(BASE_DIR,"labels")
            os.makedirs(dd,exist_ok=True)
            fn=(art or "label")+"_43x25.pdf"
            io.open(os.path.join(dd,fn),"wb").write(data)
            rr={"ok":True,"pdf":True,"copies":nn,"printer":tgt,"page":[43.0,25.0],"url":"/suppliers/api/labelpdf?cab="+cb+"&art="+quote(art)+"&n="+str(nn),"file":os.path.join(dd,fn)}
        else:
            rr=LW.print_label(barcodes(cb)["map"].get(art,""),art,nm,nn,tgt or None)
        return 200,{**CORS,"Content-Type":"application/json; charset=utf-8"},json.dumps(rr,ensure_ascii=False).encode("utf-8")
    if p == "/suppliers/api/printers":
        import label_print_win as LW
        return 200,{**CORS,"Content-Type":"application/json; charset=utf-8"},json.dumps({"ok":True,"default":LW.default(),"saved":"","list":LW.printers()},ensure_ascii=False).encode("utf-8")
    if p == "/suppliers/print.js":
        try: js=io.open(os.path.join(BASE_DIR,"print_ui.js"),encoding="utf-8").read()
        except Exception: js=""
        return 200,{**CORS,"Content-Type":"application/javascript; charset=utf-8","Cache-Control":"no-store"},js.encode("utf-8")
    if p == "/suppliers/api/labelpdf":
        import label_render as LR
        cb=query.get("cab","1"); art=query.get("art","")
        try: nn=max(1,min(500,int(query.get("n","1"))))
        except Exception: nn=1
        nm=""
        try: nm=next(((r.get("name") or r.get("title") or "") for r in build(cb)["rows"] if r.get("article")==art),"")
        except Exception: pass
        data=LR.pdf(barcodes(cb)["map"].get(art,""),art,nm,nn)
        return 200,{**CORS,"Content-Type":"application/pdf","Content-Disposition":"inline; filename=label.pdf","Cache-Control":"no-store"},data
    if p == "/suppliers/coef.js":
        try: js=io.open(os.path.join(BASE_DIR,"coef_ui.js"),encoding="utf-8").read()
        except Exception: js=""
        return 200,{**CORS,"Content-Type":"application/javascript; charset=utf-8","Cache-Control":"no-store"},js.encode("utf-8")
    if p == "/suppliers/dash.js":
        try: js=io.open(os.path.join(BASE_DIR,"dash_ui.js"),encoding="utf-8").read()
        except Exception: js=""
        return 200,{**CORS,"Content-Type":"application/javascript; charset=utf-8","Cache-Control":"no-store"},js.encode("utf-8")
    if p == "/suppliers/api/kpi":
        import re as _re, glob as _gl, datetime as _dt
        out={"ok":True,"problems":None,"created":None,"sent":None,"success":None,"src":[]}
        def _rd(f):
            try: return io.open(f,encoding="utf-8-sig",errors="ignore").read()
            except Exception: return ""
        fs=_gl.glob(os.path.join(OZON_DATA,"**","*.*"),recursive=True)
        for f in fs:
            n=os.path.basename(f).lower()
            if not (n.endswith(".csv") or n.endswith(".json")): continue
            mt=_dt.datetime.fromtimestamp(os.path.getmtime(f)).strftime("%d.%m %H:%M")
            if ("проблем" in n or "problem" in n) and n.endswith(".csv"):
                ln=[x for x in _rd(f).splitlines() if x.strip()]
                out["problems"]=max(0,len(ln)-1); out["problems_date"]=mt
                out["src"].append(os.path.basename(f))
            if ("заявк" in n or "suppl" in n or "supply" in n or "result" in n or "status" in n):
                txt=_rd(f)
                m=_re.search(r"(created|создано)[\"\s:=]+(\d+)",txt,_re.I)
                if m: out["created"]=int(m.group(2)); out["created_date"]=mt
                m2=_re.search(r"(sent|approved|отправлено|одобрено)[\"\s:=]+(\d+)",txt,_re.I)
                if m2: out["sent"]=int(m2.group(2))
                m3=_re.search(r"(success|успешн)[\"\s:=]+(\d+)",txt,_re.I)
                if m3: out["success"]=int(m3.group(2))
                if m or m2: out["src"].append(os.path.basename(f))
        return 200,{**CORS,"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store"},json.dumps(out,ensure_ascii=False).encode("utf-8")
    if p == "/suppliers/api/coef_defaults":
        try: d=COEF_DEF
        except Exception: d={}
        return 200,{**CORS,"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store"},json.dumps({"ok":True,"defaults":d},ensure_ascii=False).encode("utf-8")
    if p == "/suppliers/settings.js":
        try: js=io.open(os.path.join(BASE_DIR,"settings_ui.js"),encoding="utf-8").read()
        except Exception: js=""
        return 200,{**CORS,"Content-Type":"application/javascript; charset=utf-8","Cache-Control":"no-store"},js.encode("utf-8")
    if p == "/suppliers/module.js":
        h = dict(CORS); h["Content-Type"] = "application/javascript; charset=utf-8"
        h["Cache-Control"] = "no-store"
        return 200, h, MODULE_JS.encode("utf-8")
    if p == "/suppliers/api/period":
        h = dict(CORS); h["Content-Type"]="application/json; charset=utf-8"; h["Cache-Control"]="no-store"
        if method == "POST":
            try: bb=json.loads((body or b"{}").decode("utf-8"))
            except Exception: bb={}
            r=period_set(bb.get("value",30))
        else: r=period_get()
        return 200,h,json.dumps(r,ensure_ascii=False).encode("utf-8")
    if p == "/suppliers/api/clusters":
        h=dict(CORS); h["Content-Type"]="application/json; charset=utf-8"; h["Cache-Control"]="no-store"
        if method=="POST":
            try: bb=json.loads((body or b"{}").decode("utf-8"))
            except Exception: bb={}
            r=clus_set(bb.get("cab") or query.get("cab","1"), bb.get("excluded") or [])
        else: r=clus_all(query.get("cab","1"))
        return 200,h,json.dumps(r,ensure_ascii=False).encode("utf-8")
    if p == "/suppliers/api/coef":
        h=dict(CORS); h["Content-Type"]="application/json; charset=utf-8"; h["Cache-Control"]="no-store"
        if method=="POST":
            try: bb=json.loads((body or b"{}").decode("utf-8"))
            except Exception: bb={}
            r=coef_set(bb.get("cab") or query.get("cab","1"), bb.get("coef") or {})
        else: r=coef_all(query.get("cab","1"))
        return 200,h,json.dumps(r,ensure_ascii=False).encode("utf-8")
    if p == "/suppliers/extras.js":
        h=dict(CORS); h["Content-Type"]="application/javascript; charset=utf-8"; h["Cache-Control"]="no-store"
        try: bb=io.open(os.path.join(BASE_DIR,"supplier_extras.js"),encoding="utf-8").read()
        except Exception: bb=""
        return 200,h,bb.encode("utf-8")
    if p == "/suppliers/api/data":
        h = dict(CORS); h["Content-Type"] = "application/json; charset=utf-8"
        h["Cache-Control"] = "no-store"
        return 200, h, json.dumps(build(query.get("cab", "1")), ensure_ascii=False).encode("utf-8")
    if p == "/suppliers/api/export":
        try:
            data = json.loads((body or b"{}").decode("utf-8"))
        except Exception:
            data = {}
        blob, disp = make_xlsx(data.get("rows", []), data.get("filename", "Заявка"))
        h = dict(CORS); h["Content-Type"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"; h["Content-Disposition"] = disp
        return 200, h, blob
    if p in ("/suppliers", ""):
        h = dict(CORS); h["Content-Type"] = "text/html; charset=utf-8"
        return 200, h, STANDALONE_PAGE.encode("utf-8")
    return None


# ── адаптер для http.server (BaseHTTPRequestHandler) ──
def handle_http(h):
    u = urlsplit(h.path)
    if not u.path.startswith("/suppliers"):
        return False
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    body = b""
    try:
        ln = int(h.headers.get("Content-Length") or 0)
        if ln:
            body = h.rfile.read(ln)
    except Exception:
        pass
    res = core(h.command, u.path, q, body)
    if res is None:
        return False
    st, hd, bl = res
    h.send_response(st)
    for k, v in hd.items():
        h.send_header(k, v)
    h.send_header("Content-Length", str(len(bl)))
    h.end_headers()
    if bl and h.command != "HEAD":
        h.wfile.write(bl)
    return True


# ── адаптер Flask (если установлен) ──
try:
    from flask import Blueprint, request, Response
    supplier_bp = Blueprint("supplier_orders", __name__, url_prefix="/suppliers")

    @supplier_bp.route("", defaults={"sub": ""})
    @supplier_bp.route("/", defaults={"sub": ""})
    @supplier_bp.route("/<path:sub>", methods=["GET", "POST", "OPTIONS"])
    def _any(sub):
        res = core(request.method, "/suppliers/" + sub if sub else "/suppliers",
                   request.args.to_dict(), request.get_data())
        if res is None:
            return Response("not found", status=404)
        st, hd, bl = res
        return Response(bl, status=st, headers=hd)
except Exception:
    supplier_bp = None


# ── адаптер ASGI (FastAPI / Starlette) ──
async def asgi_app(scope, receive, send):
    if scope["type"] != "http":
        return
    path = scope.get("path", "")
    if not path.startswith("/suppliers"):
        path = "/suppliers" + (path if path.startswith("/") else "/" + path)
    q = {k: v[0] for k, v in parse_qs(scope.get("query_string", b"").decode()).items()}
    body = b""
    while True:
        msg = await receive()
        body += msg.get("body", b"")
        if not msg.get("more_body"):
            break
    res = core(scope.get("method", "GET"), path, q, body) or (404, dict(CORS), b"not found")
    st, hd, bl = res
    headers = [(k.lower().encode(), v.encode()) for k, v in hd.items()]
    headers.append((b"content-length", str(len(bl)).encode()))
    await send({"type": "http.response.start", "status": st, "headers": headers})
    await send({"type": "http.response.body", "body": bl})


def attach_aiohttp(app):
    async def _h(request):
        from aiohttp import web
        body = await request.read()
        res = core(request.method, request.path, dict(request.query), body)
        if res is None:
            return web.Response(status=404, text="not found")
        st, hd, bl = res
        return web.Response(status=st, body=bl, headers=hd)
    app.router.add_route("*", "/suppliers", _h)
    app.router.add_route("*", "/suppliers/{tail:.*}", _h)
    return app


# ── свой сервис (когда сервер программы не распознан) ──
def serve(port=SIDE_PORT):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _go(self):
            if not handle_http(self):
                self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers()

        do_GET = do_POST = do_OPTIONS = do_HEAD = _go

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    print("Сервис «Заявки поставщикам»: " + SIDE_URL + "/suppliers/")
    srv.serve_forever()


STANDALONE_PAGE = """<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8">
<title>Заявки поставщикам</title><style>
body{margin:0;background:#0B1220;color:#E8EEF9;font-family:"Segoe UI",system-ui,sans-serif}
nav{padding:12px 18px;border-bottom:1px solid #22334F;display:flex;gap:10px}
nav a{color:#8FA3C4;text-decoration:none;padding:7px 13px;border-radius:9px;font-size:13px}
main{padding:0}#problems{display:none}</style></head><body>
<nav><a href="#problems">Проблемы</a></nav>
<main><section id="problems"></section></main>
<script>location.hash="#suppliers";</script>
<script src="/suppliers/module.js" defer></script>
</body></html>"""


# ══════════════════════════════════════════════════════════════════════════════
#  ИНТЕРФЕЙС
# ══════════════════════════════════════════════════════════════════════════════
MODULE_JS = r"""(function () {
"use strict";
if (window.__supOrdersInstalled) return;
window.__supOrdersInstalled = true;

var SCRIPT_SRC = (document.currentScript && document.currentScript.src) || "";
var ORIGIN = location.origin;
try { if (SCRIPT_SRC) ORIGIN = new URL(SCRIPT_SRC, location.href).origin; } catch (e) {}
var BASES = [ORIGIN];
if (ORIGIN !== location.origin) BASES.push(location.origin);
else BASES.push("http://127.0.0.1:5056");
var API_BASE = BASES[0];

var NOSUP = "— Без поставщика —";
var HUES = ["#005BFF", "#F91155", "#A3E635", "#FFB020", "#22D3EE", "#8B5CF6", "#FB923C", "#2DD4BF"];
function supColor(s) {
  if (s === NOSUP) return "#FF4D4F";
  var h = 0; for (var i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return HUES[h % HUES.length];
}
var fM = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
var fI = new Intl.NumberFormat("ru-RU");
function money(v) { return fM.format(v || 0) + " \u20BD"; }
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
  });
}
function apiGet(path) {
  var i = 0;
  function attempt() {
    return fetch(BASES[i] + "/suppliers/api/" + path, { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); API_BASE = BASES[i]; return r; })
      .catch(function (e) { i++; if (i < BASES.length) return attempt(); throw e; });
  }
  return attempt();
}

var CSS = `
#supPanel{--s-bg:#0B1220;--s-bg2:#0E1628;--s-card:#121C30;--s-card2:#16233B;--s-line:#22334F;
--s-line2:#2E4368;--s-txt:#E8EEF9;--s-mut:#8FA3C4;--s-dim:#5E7396;--s-blue:#005BFF;--s-blue2:#3D82FF;
--s-mag:#F91155;--s-acid:#A3E635;--s-ok:#17C964;--s-warn:#FFB020;--s-err:#FF4D4F;
--s-mono:"JetBrains Mono","Cascadia Code",Consolas,monospace;
color:var(--s-txt);font-size:14px;line-height:1.45;position:relative;isolation:isolate;padding:18px}
#supPanel[data-theme="light"]{--s-bg:#F4F7FC;--s-bg2:#EAF0F9;--s-card:#FFFFFF;--s-card2:#F7FAFF;
--s-line:#D8E2F0;--s-line2:#BFCFE4;--s-txt:#12203A;--s-mut:#5A6E90;--s-dim:#8496B4}
#supPanel *{box-sizing:border-box}
#supPanel::before{content:"";position:absolute;inset:0;z-index:-1;border-radius:16px;pointer-events:none;
background:radial-gradient(40% 36% at 10% 0%,rgba(0,91,255,.14),transparent 70%),
radial-gradient(34% 32% at 92% 4%,rgba(249,17,85,.10),transparent 70%),
radial-gradient(44% 40% at 80% 100%,rgba(45,212,191,.08),transparent 70%)}
#supPanel ::-webkit-scrollbar{width:11px;height:11px}
#supPanel ::-webkit-scrollbar-track{background:var(--s-bg2);border-radius:8px}
#supPanel ::-webkit-scrollbar-thumb{background:linear-gradient(180deg,var(--s-blue),#7B3FF2);border-radius:8px;border:2px solid var(--s-bg2)}
#supPanel ::-webkit-scrollbar-thumb:hover{background:linear-gradient(180deg,var(--s-blue2),var(--s-mag))}
#supPanel *{scrollbar-width:thin;scrollbar-color:var(--s-blue) var(--s-bg2)}
#supPanel button,#supPanel input,#supPanel select{font-family:inherit;font-size:inherit}
#supPanel button{cursor:pointer}
#supPanel :focus-visible{outline:2px solid var(--s-blue2);outline-offset:2px;border-radius:6px}
.sup-head{display:flex;align-items:flex-start;gap:14px;flex-wrap:wrap;margin-bottom:14px}
.sup-head h2{margin:0;font-size:20px;font-weight:700}
.sup-head p{margin:4px 0 0;color:var(--s-mut);font-size:12.5px;max-width:640px}
.sup-cab{display:flex;background:var(--s-bg2);border:1px solid var(--s-line);border-radius:10px;padding:3px;margin-left:auto}
.sup-cab button{border:0;background:transparent;color:var(--s-mut);padding:7px 15px;border-radius:8px;font-size:12.5px;font-weight:600;transition:.18s}
.sup-cab button.on{background:linear-gradient(135deg,var(--s-blue),#2B6BFF);color:#fff;box-shadow:0 4px 14px -4px rgba(0,91,255,.7)}
.sup-bar{display:flex;flex-wrap:wrap;gap:9px;align-items:center;padding:11px 13px;margin-bottom:12px;
background:var(--s-card);border:1px solid var(--s-line);border-radius:14px}
.sup-f{display:flex;align-items:center;gap:8px;background:var(--s-bg2);border:1px solid var(--s-line);border-radius:10px;padding:7px 11px}
.sup-f:focus-within{border-color:var(--s-blue2);box-shadow:0 0 0 3px rgba(0,91,255,.16)}
.sup-f input,.sup-f select{background:transparent;border:0;color:var(--s-txt);outline:none;min-width:0;font-size:13px}
.sup-f select option{background:var(--s-card2);color:var(--s-txt)}
.sup-search{flex:1 1 210px;max-width:330px}.sup-search input{width:100%}
.sup-t{display:flex;align-items:center;gap:8px;cursor:pointer;user-select:none;font-size:12.5px;color:var(--s-mut);
background:var(--s-bg2);border:1px solid var(--s-line);border-radius:10px;padding:7px 11px;transition:.16s}
.sup-t:hover{border-color:var(--s-line2);color:var(--s-txt)}
.sup-t input{display:none}
.sup-sw{width:32px;height:18px;border-radius:20px;background:var(--s-bg);border:1px solid var(--s-line2);position:relative;transition:.2s;flex:0 0 auto}
.sup-sw::after{content:"";position:absolute;top:2px;left:2px;width:12px;height:12px;border-radius:50%;background:var(--s-dim);transition:.2s}
.sup-t input:checked+.sup-sw{background:linear-gradient(90deg,var(--s-blue),#7B3FF2);border-color:var(--s-blue2)}
.sup-t input:checked+.sup-sw::after{left:16px;background:#fff}
.sup-t input:checked~span:last-child{color:var(--s-txt)}
.sup-b{display:inline-flex;align-items:center;gap:7px;border:1px solid var(--s-line2);border-radius:10px;
padding:8px 13px;font-size:12.5px;font-weight:600;color:var(--s-txt);background:var(--s-card2);transition:.16s;white-space:nowrap}
.sup-b:hover{transform:translateY(-1px);border-color:var(--s-blue2);box-shadow:0 6px 18px -8px rgba(0,91,255,.6)}
.sup-b.pri{background:linear-gradient(135deg,var(--s-blue),#2B6BFF);border-color:transparent;color:#fff}
.sup-b.mag{background:linear-gradient(135deg,var(--s-mag),#FF4D7D);border-color:transparent;color:#fff}
.sup-b.dgr{border-color:rgba(255,77,79,.42);color:#FF9A9B}
.sup-b.sm{padding:5px 9px;font-size:11.5px;border-radius:8px}
.sup-b[disabled]{opacity:.42;pointer-events:none}
.sup-sp{flex:1 1 auto}
.sup-hint{display:flex;align-items:center;gap:7px;font-size:11.5px;color:var(--s-dim)}
.sup-hint i{width:7px;height:7px;border-radius:50%;background:var(--s-warn);box-shadow:0 0 8px var(--s-warn);display:block}
.sup-hint.ok i{background:var(--s-ok);box-shadow:0 0 8px var(--s-ok)}
.sup-hint.bad i{background:var(--s-err);box-shadow:0 0 8px var(--s-err)}
.sup-main{display:flex;gap:14px;align-items:flex-start}
.sup-tw{flex:1 1 auto;min-width:0;background:var(--s-card);border:1px solid var(--s-line);border-radius:14px;overflow:hidden}
.sup-scroll{max-height:min(66vh,720px);overflow:auto}
.sup-tbl{width:100%;border-collapse:separate;border-spacing:0;min-width:900px}
.sup-tbl thead th{position:sticky;top:0;z-index:3;background:linear-gradient(180deg,var(--s-card2),var(--s-card));
color:var(--s-mut);font-size:10.5px;letter-spacing:.7px;text-transform:uppercase;font-weight:700;
padding:11px 12px;border-bottom:1px solid var(--s-line2);text-align:left;white-space:nowrap;user-select:none}
.sup-tbl th.s{cursor:pointer;transition:.15s}
.sup-tbl th.s:hover{color:var(--s-txt);background:var(--s-card2)}
.sup-tbl th .ar{color:var(--s-blue2);margin-left:5px;font-size:10px}
.sup-tbl td{padding:8px 12px;border-bottom:1px solid rgba(34,51,79,.45);vertical-align:middle}
#supPanel[data-theme="light"] .sup-tbl td{border-bottom:1px solid rgba(191,207,228,.5)}
.sup-tbl tbody tr{transition:background .14s;animation:supIn .3s ease both}
.sup-tbl tbody tr:hover{background:rgba(0,91,255,.07)}
.sup-tbl tbody tr.sel{background:rgba(0,91,255,.13);box-shadow:inset 3px 0 0 var(--s-blue)}
.sup-tbl tbody tr.zero{opacity:.6}
.sup-tbl tbody tr.nos{box-shadow:inset 3px 0 0 var(--s-warn)}
#supPanel.compact .sup-tbl td{padding:4px 10px}
@keyframes supIn{from{opacity:0;transform:translateY(4px)}to{opacity:1;transform:none}}
.sup-cb{appearance:none;width:17px;height:17px;border-radius:5px;border:1.5px solid var(--s-line2);
background:var(--s-bg2);cursor:pointer;position:relative;vertical-align:middle;transition:.15s}
.sup-cb:hover{border-color:var(--s-blue2)}
.sup-cb:checked{background:linear-gradient(135deg,var(--s-blue),#7B3FF2);border-color:var(--s-blue2)}
.sup-cb:checked::after{content:"\\2713";position:absolute;inset:0;display:grid;place-items:center;color:#fff;font-size:11px;font-weight:800}
.sup-cb:indeterminate{background:var(--s-blue);border-color:var(--s-blue2)}
.sup-cb:indeterminate::after{content:"\\2013";position:absolute;inset:0;display:grid;place-items:center;color:#fff;font-weight:800}
.sup-chip{display:inline-flex;align-items:center;gap:7px;font-size:12px;font-weight:600;max-width:180px}
.sup-chip i{width:9px;height:9px;border-radius:3px;flex:0 0 auto;display:block}
.sup-chip span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--s-txt)}
.sup-art{font-family:var(--s-mono);font-size:12.5px;color:#22D3EE;cursor:pointer;border:0;background:none;padding:0}
.sup-art:hover{text-decoration:underline}
.sup-nm{font-size:12.5px;max-width:330px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sup-nm small{display:block;color:var(--s-dim);font-size:10.5px}
.sup-num{font-family:var(--s-mono);font-variant-numeric:tabular-nums}
.sup-q{display:flex;align-items:center;gap:4px}
.sup-st{width:24px;height:26px;border-radius:7px;border:1px solid var(--s-line2);background:var(--s-bg2);
color:var(--s-mut);display:grid;place-items:center;font-size:14px;line-height:1;transition:.14s}
.sup-st:hover{color:#fff;border-color:var(--s-blue2);background:var(--s-card2)}
.sup-q input,.sup-ci{width:66px;background:var(--s-bg2);border:1px solid var(--s-line2);border-radius:7px;
color:var(--s-txt);font-family:var(--s-mono);font-size:13px;padding:5px 7px;text-align:right;transition:.15s}
.sup-q input:focus,.sup-ci:focus{border-color:var(--s-blue2);outline:none;box-shadow:0 0 0 3px rgba(0,91,255,.18)}
.sup-q input.ed,.sup-ci.ed{border-color:var(--s-warn);color:var(--s-warn)}
.sup-cw{display:flex;align-items:center;gap:5px;justify-content:flex-end}
.sup-cw em{color:var(--s-dim);font-size:11px;font-style:normal}
.sup-tot{font-weight:700;font-size:13.5px;text-align:right;white-space:nowrap;display:block}
.sup-tot.big{color:var(--s-acid)}
.sup-tot.fl{animation:supFl .5s ease}
@keyframes supFl{0%{color:var(--s-acid);text-shadow:0 0 14px rgba(163,230,53,.75)}100%{}}
.sup-empty{padding:46px 20px;text-align:center;color:var(--s-dim)}
.sup-empty b{display:block;color:var(--s-mut);font-size:15px;margin-bottom:6px}
.sup-side{flex:0 0 336px;display:flex;flex-direction:column;background:var(--s-card);
border:1px solid var(--s-line);border-radius:14px;overflow:hidden;max-height:min(66vh,720px)}
.sup-sh{padding:13px 15px 10px;border-bottom:1px solid var(--s-line)}
.sup-sh h3{margin:0;font-size:12px;letter-spacing:.7px;text-transform:uppercase;color:var(--s-mut);display:flex;align-items:center;gap:8px}
.sup-sh h3::before{content:"";width:8px;height:8px;border-radius:2px;background:linear-gradient(135deg,var(--s-blue),var(--s-mag));box-shadow:0 0 10px rgba(0,91,255,.7)}
.sup-sh div{font-size:11.5px;color:var(--s-dim);margin-top:4px}
.sup-list{flex:1 1 auto;overflow:auto;padding:10px 11px;display:flex;flex-direction:column;gap:8px}
.sup-card{background:var(--s-bg2);border:1px solid var(--s-line);border-radius:12px;padding:10px 12px;transition:.18s;animation:supIn .35s ease both}
.sup-card:hover{border-color:var(--s-line2);transform:translateX(-2px)}
.sup-card .r1{display:flex;align-items:center;gap:8px}
.sup-card .nm{font-weight:700;font-size:13px;flex:1 1 auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sup-card .sm{font-family:var(--s-mono);font-weight:700;font-size:14px;white-space:nowrap}
.sup-card .r2{display:flex;gap:10px;margin-top:5px;font-size:11px;color:var(--s-mut);flex-wrap:wrap}
.sup-card .bar{height:5px;border-radius:4px;background:var(--s-bg);margin-top:7px;overflow:hidden}
.sup-card .bar i{display:block;height:100%;border-radius:4px;transition:width .45s cubic-bezier(.2,.8,.2,1)}
.sup-card .ac{display:flex;gap:6px;margin-top:8px}
.sup-grand{flex:0 0 auto;border-top:1px solid var(--s-line2);padding:13px 15px;
background:linear-gradient(180deg,rgba(0,91,255,.10),rgba(249,17,85,.06))}
.sup-grand .lb{font-size:10.5px;letter-spacing:.7px;text-transform:uppercase;color:var(--s-mut)}
.sup-grand .vl{font-family:var(--s-mono);font-size:25px;font-weight:800;margin-top:2px;
background:linear-gradient(90deg,var(--s-txt),var(--s-acid));-webkit-background-clip:text;background-clip:text;-webkit-text-fill-color:transparent}
.sup-grand .vl.fl{animation:supG .55s ease}
@keyframes supG{0%{transform:scale(1.04);filter:brightness(1.5)}100%{transform:scale(1)}}
.sup-grand .mt{display:flex;gap:13px;margin-top:6px;font-size:11.5px;color:var(--s-mut);flex-wrap:wrap}
.sup-grand .mt b{color:var(--s-txt);font-family:var(--s-mono)}
.sup-grand .sl{margin-top:7px;font-size:11.5px;color:#22D3EE}
.sup-grand .ga{display:flex;gap:8px;margin-top:10px}
.sup-grand .ga .sup-b{flex:1;justify-content:center}
.sup-log{margin-top:12px;display:flex;align-items:center;gap:12px;padding:8px 13px;background:var(--s-bg2);
border:1px solid var(--s-line);border-radius:10px;font-family:var(--s-mono);font-size:11.5px;overflow:hidden;min-height:34px}
.sup-log .t{color:var(--s-dim)}
.sup-log .m{color:var(--s-mut);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sup-bg{padding:1px 7px;border-radius:5px;font-weight:700;font-size:10px}
.sup-bg.OK{background:rgba(23,201,100,.16);color:var(--s-ok)}
.sup-bg.INFO{background:rgba(56,189,248,.16);color:#38BDF8}
.sup-bg.WARN{background:rgba(255,176,32,.16);color:var(--s-warn)}
.sup-bg.ERR{background:rgba(255,77,79,.16);color:var(--s-err)}
.sup-scrim{position:fixed;inset:0;background:rgba(4,8,16,.7);backdrop-filter:blur(3px);z-index:9998;opacity:0;pointer-events:none;transition:.25s}
.sup-scrim.on{opacity:1;pointer-events:auto}
.sup-dr{position:fixed;top:0;right:0;bottom:0;width:410px;max-width:94vw;z-index:9999;background:var(--s-card);
border-left:1px solid var(--s-line2);box-shadow:0 18px 60px -18px rgba(0,0,0,.8);transform:translateX(103%);
transition:transform .3s cubic-bezier(.2,.9,.3,1);display:flex;flex-direction:column;color:var(--s-txt)}
.sup-dr.on{transform:none}
.sup-dr .dh{padding:15px 17px;border-bottom:1px solid var(--s-line);display:flex;gap:10px;align-items:flex-start}
.sup-dr .dh h3{margin:0;font-size:15.5px}
.sup-dr .da{font-family:var(--s-mono);color:#22D3EE;font-size:12.5px;margin-top:2px}
.sup-dr .db{flex:1;overflow:auto;padding:15px 17px}
.sup-dr .df{padding:13px 17px;border-top:1px solid var(--s-line);display:flex;gap:8px;align-items:center}
.sup-x{width:30px;height:30px;border-radius:8px;border:1px solid var(--s-line2);background:var(--s-bg2);
color:var(--s-mut);display:grid;place-items:center;margin-left:auto;flex:0 0 auto}
.sup-x:hover{color:var(--s-txt);border-color:var(--s-blue2)}
.sup-g2{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:13px 0}
.sup-cell{background:var(--s-bg2);border:1px solid var(--s-line);border-radius:10px;padding:10px 12px}
.sup-cell .k{font-size:10px;letter-spacing:.6px;text-transform:uppercase;color:var(--s-dim)}
.sup-cell .v{font-family:var(--s-mono);font-size:17px;font-weight:700;margin-top:3px}
.sup-cell .v.ac{color:var(--s-acid)}
.sup-de{display:flex;gap:10px;margin-bottom:13px}
.sup-de label{flex:1}
.sup-de .k{font-size:10px;letter-spacing:.6px;text-transform:uppercase;color:var(--s-dim);display:block;margin-bottom:5px}
.sup-de input{width:100%;background:var(--s-bg2);border:1px solid var(--s-line2);border-radius:8px;color:var(--s-txt);
font-family:var(--s-mono);font-size:15px;padding:8px 10px;text-align:right}
.sup-de input:focus{border-color:var(--s-blue2);outline:none}
.sup-dt{width:100%;border-collapse:collapse;font-size:12px}
.sup-dt th{background:transparent;border-bottom:1px solid var(--s-line2);padding:6px 8px;font-size:10px;
color:var(--s-mut);text-transform:uppercase;text-align:left}
.sup-dt td{padding:6px 8px;border-bottom:1px solid rgba(34,51,79,.4)}
.sup-toasts{position:fixed;left:50%;bottom:26px;transform:translateX(-50%);z-index:10000;display:flex;flex-direction:column;gap:8px;align-items:center}
.sup-toast{display:flex;align-items:center;gap:12px;background:var(--s-card2);border:1px solid var(--s-line2);
border-radius:12px;padding:10px 16px;font-size:13px;color:var(--s-txt);box-shadow:0 18px 50px -18px rgba(0,0,0,.75);animation:supIn .28s ease}
.sup-toast .u{color:var(--s-acid);font-weight:700;background:none;border:0;text-decoration:underline;font-size:13px}
.sup-pop{position:absolute;right:0;top:100%;margin-top:6px;z-index:40;width:270px;background:var(--s-card2);
border:1px solid var(--s-line2);border-radius:12px;padding:11px;box-shadow:0 18px 50px -18px rgba(0,0,0,.75);display:none}
.sup-pop.on{display:block;animation:supIn .2s ease}
.sup-pop h4{margin:0 0 8px;font-size:11px;color:var(--s-mut);text-transform:uppercase;letter-spacing:.6px}
.sup-vr{display:flex;gap:6px;align-items:center;padding:5px 7px;border-radius:8px}
.sup-vr:hover{background:var(--s-bg2)}
.sup-vr button.ap{flex:1;text-align:left;background:none;border:0;color:var(--s-txt);font-size:12.5px}
.sup-vr button.dl{color:var(--s-err);background:none;border:0;font-size:13px}
.sup-vs{display:flex;gap:6px;margin-top:8px}
.sup-vs input{flex:1;background:var(--s-bg2);border:1px solid var(--s-line2);border-radius:8px;color:var(--s-txt);padding:6px 9px;font-size:12px}
.sup-file{position:relative;overflow:hidden}
.sup-file input[type=file]{position:absolute;inset:0;opacity:0;cursor:pointer}
.sup-wrapv{position:relative}
/*STEPPER-FIX*/
#supPanel input[type=number]::-webkit-outer-spin-button,
#supPanel input[type=number]::-webkit-inner-spin-button,
.sup-dr input[type=number]::-webkit-outer-spin-button,
.sup-dr input[type=number]::-webkit-inner-spin-button{-webkit-appearance:none;appearance:none;margin:0;display:none;width:0;height:0}
#supPanel input[type=number],.sup-dr input[type=number]{-moz-appearance:textfield;appearance:textfield}
#supPanel .sup-q input{text-align:center;padding-left:4px;padding-right:4px}
#supPanel .sup-st{user-select:none;touch-action:none;font-weight:700}
#supPanel .sup-st:active{transform:scale(.88);background:var(--s-blue);border-color:var(--s-blue2);color:#fff}
#supPanel .sup-st.holding{background:linear-gradient(135deg,var(--s-blue),#7B3FF2);border-color:var(--s-blue2);color:#fff;box-shadow:0 0 12px -2px rgba(0,91,255,.9)}

@media(max-width:1180px){.sup-main{flex-direction:column}.sup-side{flex:1 1 auto;width:100%;max-height:none}.sup-list{max-height:280px}.sup-scroll{max-height:56vh}}
@media(max-width:640px){.sup-cab{margin-left:0}.sup-nm{max-width:150px}.sup-dr{width:100vw}}
`;

var S = { cab: "1", rows: [], base: {}, suppliers: [], search: "", sup: "all", onlyPos: false,
          compact: false, sortKey: "supplier", sortDir: 1, sel: new Set(), loaded: {}, errors: [],
          drawer: null, started: false };
var OV = {};
function ovKey(c) { return "tm_sup_ov_" + c; }
function loadOv(c) { try { return JSON.parse(localStorage.getItem(ovKey(c))) || { qty: {}, cost: {} }; } catch (e) { return { qty: {}, cost: {} }; } }
function saveOv(c) { try { localStorage.setItem(ovKey(c), JSON.stringify(OV[c])); } catch (e) {} }
["1", "2", "all"].forEach(function (c) { OV[c] = loadOv(c); });

function eff(r) {
  var o = OV[S.cab] || { qty: {}, cost: {} };
  var q = o.qty[r.article] != null ? o.qty[r.article] : r.qty;
  var c = o.cost[r.article] != null ? o.cost[r.article] : r.cost;
  return Object.assign({}, r, { qty: q, cost: c, total: q * c,
    edQ: o.qty[r.article] != null, edC: o.cost[r.article] != null });
}
function view() {
  var r = S.rows.map(eff), q = S.search.trim().toLowerCase();
  if (q) r = r.filter(function (x) {
    return x.article.toLowerCase().indexOf(q) >= 0 || x.name.toLowerCase().indexOf(q) >= 0 || x.supplier.toLowerCase().indexOf(q) >= 0;
  });
  if (S.sup !== "all") r = r.filter(function (x) { return x.supplier === S.sup; });
  if (S.onlyPos) r = r.filter(function (x) { return x.qty > 0; });
  var k = S.sortKey, d = S.sortDir;
  return r.sort(function (a, b) {
    var va = a[k], vb = b[k];
    if (typeof va === "string") { va = va.toLowerCase(); vb = String(vb).toLowerCase();
      return va < vb ? -d : va > vb ? d : (a.article < b.article ? -1 : 1); }
    return (va - vb) * d || (a.article < b.article ? -1 : 1);
  });
}
function totals(rows) {
  var by = new Map(), g = 0, u = 0, p = 0;
  rows.forEach(function (r) {
    if (!by.has(r.supplier)) by.set(r.supplier, { sum: 0, units: 0, pos: 0 });
    var s = by.get(r.supplier); s.sum += r.total; s.units += r.qty; if (r.qty > 0) s.pos++;
    g += r.total; u += r.qty; if (r.qty > 0) p++;
  });
  var sc = 0; by.forEach(function (s) { if (s.sum > 0 || s.units > 0) sc++; });
  return { by: by, grand: g, units: u, pos: p, supCount: sc };
}

var panel, el = {};
function q(id) { return panel.querySelector("#" + id); }

function markup() {
  return `
<div class="sup-head">
  <div>
    <h2>Заявки поставщикам</h2>
    <p>Количество — из <b>Otchet_Postavka.csv</b> (сумма по артикулу), поставщик и себестоимость — из <b>ЮЭ_кабинет.csv</b>. Правьте количество вручную — суммы пересчитываются сразу.</p>
  </div>
  <div class="sup-cab" id="supCab">
    <button data-c="1" class="on">Каб. 1</button><button data-c="2">Каб. 2</button><button data-c="all">Все</button>
  </div>
</div>
<div class="sup-bar">
  <label class="sup-f sup-search"><input id="supQ" type="search" placeholder="Поиск: артикул, товар, поставщик…"></label>
  <label class="sup-f"><select id="supFilter"><option value="all">Все поставщики</option></select></label>
  <label class="sup-f"><select id="supSort">
    <option value="supplier">Сортировка: поставщик</option><option value="article">по артикулу</option>
    <option value="name">по наименованию</option><option value="qty">по количеству</option>
    <option value="cost">по себестоимости</option><option value="total">по сумме</option></select></label>
  <button class="sup-b sm" id="supDir">▲ по возрастанию</button>
  <label class="sup-t"><input type="checkbox" id="supPos"><span class="sup-sw"></span><span>Только с кол-вом</span></label>
  <label class="sup-t"><input type="checkbox" id="supCmp"><span class="sup-sw"></span><span>Компактно</span></label>
  <div class="sup-wrapv">
    <button class="sup-b" id="supViews">Виды</button>
    <div class="sup-pop" id="supPop"><h4>Сохранённые виды</h4><div id="supVList"></div>
      <div class="sup-vs"><input id="supVName" placeholder="Название вида…" maxlength="30"><button class="sup-b sm pri" id="supVSave">Сохранить</button></div>
    </div>
  </div>
  <div class="sup-sp"></div>
  <span class="sup-hint" id="supHint"><i></i><span id="supHintT">загрузка…</span></span>
  <button class="sup-b" id="supRefresh">Обновить</button>
  <button class="sup-b sup-file">ЮЭ<input type="file" id="supFUE" accept=".csv"></button>
  <button class="sup-b sup-file">Отчёт<input type="file" id="supFRep" accept=".csv"></button>
  <button class="sup-b dgr" id="supReset">Сбросить кол-ва</button>
  <button class="sup-b pri" id="supExpAll">Экспорт общий</button>
</div>
<div class="sup-main">
  <div class="sup-tw"><div class="sup-scroll">
    <table class="sup-tbl"><thead><tr>
      <th style="width:38px;text-align:center"><input type="checkbox" class="sup-cb" id="supCbAll"></th>
      <th class="s" data-k="supplier">Поставщик<span class="ar"></span></th>
      <th class="s" data-k="article">Артикул<span class="ar"></span></th>
      <th class="s" data-k="name">Наименование товара<span class="ar"></span></th>
      <th class="s" data-k="qty">Количество<span class="ar"></span></th>
      <th class="s" data-k="cost">Себестоимость<span class="ar"></span></th>
      <th class="s" data-k="total" style="text-align:right">Итого<span class="ar"></span></th>
    </tr></thead><tbody id="supBody"></tbody></table>
    <div class="sup-empty" id="supEmpty" hidden><b>Нет строк</b><span>Измените поиск или фильтр</span></div>
  </div></div>
  <aside class="sup-side">
    <div class="sup-sh"><h3>Калькуляция по поставщикам</h3><div id="supSub">пересчёт в реальном времени</div></div>
    <div class="sup-list" id="supList"></div>
    <div class="sup-grand">
      <div class="lb">Итого по всем поставщикам</div>
      <div class="vl sup-num" id="supGrand">0 ₽</div>
      <div class="mt"><span>Позиций: <b id="supPosCnt">0</b></span><span>Штук: <b id="supUnits">0</b></span><span>Поставщиков: <b id="supCnt">0</b></span></div>
      <div class="sl" id="supSelInfo" hidden></div>
      <div class="ga"><button class="sup-b mag" id="supExpSel" disabled>Экспорт выбранных</button><button class="sup-b" id="supClr" disabled>Снять</button></div>
    </div>
  </aside>
</div>
<div class="sup-log" id="supLog"></div>`;
}

function drawerMarkup() {
  return `<div class="dh"><div><h3 id="supDN">—</h3><div class="da" id="supDA">—</div><div id="supDS" style="margin-top:8px"></div></div>
  <button class="sup-x" id="supDX">✕</button></div>
  <div class="db">
    <div class="sup-g2"><div class="sup-cell"><div class="k">Количество</div><div class="v" id="supDQ">0</div></div>
    <div class="sup-cell"><div class="k">Итого</div><div class="v ac" id="supDT">0 ₽</div></div></div>
    <div class="sup-de"><label><span class="k">Количество, шт</span><input type="number" id="supDQI" min="0" step="1"></label>
    <label><span class="k">Себестоимость, ₽</span><input type="number" id="supDCI" min="0" step="0.01"></label></div>
    <div class="sup-cell" style="margin-bottom:13px"><div class="k">Источник</div><div class="v" style="font-size:12.5px" id="supDSrc">—</div></div>
    <h4 style="margin:0 0 8px;font-size:10.5px;letter-spacing:.7px;text-transform:uppercase;color:var(--s-mut)">Разбивка по кластерам</h4>
    <table class="sup-dt"><thead><tr><th>Кластер</th><th style="text-align:right">К отправке</th><th style="text-align:right">Продажи</th></tr></thead><tbody id="supDCl"></tbody></table>
    <div class="sup-empty" id="supDNo" style="padding:18px" hidden>Продаж нет — количество 0</div>
  </div>
  <div class="df"><button class="sup-b sm" id="supDM">−10</button><button class="sup-b sm" id="supDP">+10</button>
  <button class="sup-b sm dgr" id="supDZ">Обнулить</button><div class="sup-sp"></div><button class="sup-b sm pri" id="supDOK">Готово</button></div>`;
}

function render() {
  var v = view();
  renderTable(v); renderSide(S.rows.map(eff)); renderFilter(); syncAll(v); selUI();
  el.empty.hidden = v.length > 0;
  panel.querySelectorAll(".sup-tbl th.s").forEach(function (th) {
    th.querySelector(".ar").textContent = th.dataset.k === S.sortKey ? (S.sortDir > 0 ? "▲" : "▼") : "";
  });
  var ok = S.loaded.ue && S.loaded.rep;
  el.hint.className = "sup-hint" + (ok ? " ok" : (S.errors.length ? " bad" : ""));
  el.hintT.textContent = ok ? ("ЮЭ + отчёт загружены · " + cabLabel())
    : (S.errors[0] || (S.started ? "файлы не найдены — загрузите вручную" : "ожидание загрузки"));
  el.sub.textContent = cabLabel() + " · пересчёт в реальном времени";
}
function cabLabel() { return S.cab === "all" ? "Оба кабинета" : ("Кабинет " + S.cab); }

function renderTable(v) {
  var f = document.createDocumentFragment();
  v.forEach(function (r, i) {
    var tr = document.createElement("tr");
    tr.dataset.art = r.article;
    tr.className = (S.sel.has(r.article) ? "sel " : "") + (r.qty === 0 ? "zero " : "") + (r.supplier === NOSUP ? "nos" : "");
    tr.style.animationDelay = Math.min(i * 12, 260) + "ms";
    var c = supColor(r.supplier);
    tr.innerHTML =
      '<td style="text-align:center"><input type="checkbox" class="sup-cb rc" ' + (S.sel.has(r.article) ? "checked" : "") + '></td>' +
      '<td><span class="sup-chip"><i style="background:' + c + ';box-shadow:0 0 8px ' + c + '"></i><span>' + esc(r.supplier) + '</span></span></td>' +
      '<td><button class="sup-art">' + esc(r.article) + '</button></td>' +
      '<td><div class="sup-nm" title="' + esc(r.name) + '">' + esc(r.name) + (r.hasNeed ? '' : '<small>продаж нет · 0</small>') + '</div></td>' +
      '<td><div class="sup-q"><button class="sup-st qm">−</button><input type="number" class="qi' + (r.edQ ? " ed" : "") + '" min="0" step="1" value="' + r.qty + '"><button class="sup-st qp">+</button></div></td>' +
      '<td><div class="sup-cw"><input type="number" class="sup-ci' + (r.edC ? " ed" : "") + '" min="0" step="0.01" value="' + r.cost + '"><em>₽</em></div></td>' +
      '<td><span class="sup-tot sup-num' + (r.total >= 10000 ? " big" : "") + '">' + money(r.total) + '</span></td>';
    f.appendChild(tr);
  });
  el.body.replaceChildren(f);
}

function renderSide(rows) {
  rows = rows.filter(function (r) { return S.sel.has(r.article); });
  var t = totals(rows), sups = Array.from(t.by.entries()).sort(function (a, b) { return b[1].sum - a[1].sum; });
  var max = Math.max.apply(null, [1].concat(sups.map(function (s) { return s[1].sum; })));
  var f = document.createDocumentFragment();
  sups.forEach(function (pair, i) {
    var name = pair[0], s = pair[1], c = supColor(name);
    var d = document.createElement("div");
    d.className = "sup-card"; d.style.animationDelay = Math.min(i * 35, 280) + "ms";
    d.innerHTML = '<div class="r1"><i style="background:' + c + ';width:9px;height:9px;border-radius:3px;display:block;box-shadow:0 0 8px ' + c + '"></i>' +
      '<span class="nm" title="' + esc(name) + '">' + esc(name) + '</span><span class="sm" style="color:' + c + '">' + money(s.sum) + '</span></div>' +
      '<div class="r2"><span>' + s.pos + ' поз.</span><span>' + fI.format(s.units) + ' шт</span><span>' + (t.grand > 0 ? (s.sum / t.grand * 100).toFixed(1) : "0.0") + '%</span></div>' +
      '<div class="bar"><i style="width:' + (s.sum / max * 100) + '%;background:linear-gradient(90deg,' + c + ',' + c + '88)"></i></div>' +
      '<div class="ac"><button class="sup-b sm ex" data-s="' + esc(name) + '">Экспорт заявки</button>' +
      '<button class="sup-b sm on" data-s="' + esc(name) + '">Показать</button>' +
      '<button class="sup-b sm pk" data-s="' + esc(name) + '">Отметить</button></div>';
    f.appendChild(d);
  });
  el.list.replaceChildren(f);
  if (!sups.length) { var d = document.createElement(`div`); d.className = `sup-empty`; d.innerHTML = `<b>Ничего не отмечено</b>Отметьте товары галочками слева - расчёт появится здесь`; el.list.appendChild(d); }
  var nt = money(t.grand);
  if (el.grand.textContent !== nt) { el.grand.textContent = nt; el.grand.classList.remove("fl"); void el.grand.offsetWidth; el.grand.classList.add("fl"); }
  el.pos.textContent = fI.format(t.pos); el.units.textContent = fI.format(t.units); el.cnt.textContent = fI.format(t.supCount);
}

function renderFilter() {
  var cur = S.sup, sups = Array.from(new Set(S.rows.map(function (r) { return r.supplier; }))).sort(function (a, b) { return a.localeCompare(b, "ru"); });
  el.filter.innerHTML = '<option value="all">Все поставщики</option>' + sups.map(function (s) { return '<option value="' + esc(s) + '">' + esc(s) + '</option>'; }).join("");
  el.filter.value = sups.indexOf(cur) >= 0 ? cur : "all"; S.sup = el.filter.value;
}
function syncAll(v) {
  var n = v.filter(function (r) { return S.sel.has(r.article); }).length;
  el.cbAll.checked = v.length > 0 && n === v.length;
  el.cbAll.indeterminate = n > 0 && n < v.length;
}
function selUI() {
  var n = S.sel.size;
  el.expSel.disabled = n === 0; el.clr.disabled = n === 0;
  if (n) {
    var rows = S.rows.map(eff).filter(function (r) { return S.sel.has(r.article); });
    var s = rows.reduce(function (a, r) { return a + r.total; }, 0), u = rows.reduce(function (a, r) { return a + r.qty; }, 0);
    el.selInfo.hidden = false; el.selInfo.textContent = "Выбрано: " + n + " поз. · " + fI.format(u) + " шт · " + money(s);
  } else el.selInfo.hidden = true;
}
function updRow(a) {
  var r = S.rows.find(function (x) { return x.article === a; }); if (!r) return;
  var e = eff(r), tr = el.body.querySelector('tr[data-art="' + CSS.escape(a) + '"]');
  if (tr) {
    var tc = tr.querySelector(".sup-tot");
    tc.textContent = money(e.total); tc.classList.toggle("big", e.total >= 10000);
    tc.classList.remove("fl"); void tc.offsetWidth; tc.classList.add("fl");
    var qi = tr.querySelector(".qi"), ci = tr.querySelector(".sup-ci");
    if (document.activeElement !== qi) qi.value = e.qty;
    if (document.activeElement !== ci) ci.value = e.cost;
    qi.classList.toggle("ed", e.edQ); ci.classList.toggle("ed", e.edC);
    tr.classList.toggle("zero", e.qty === 0);
  }
  renderSide(S.rows.map(eff)); selUI();
  if (S.drawer === a) fillDrawer(a);
}
function setQty(a, v) {
  v = Math.max(0, Math.round(Number(v) || 0));
  var o = OV[S.cab], b = S.base[a] ? S.base[a].qty : 0;
  if (v === b) delete o.qty[a]; else o.qty[a] = v;
  saveOv(S.cab); updRow(a);
}
function setCost(a, v) {
  v = Math.max(0, Number(v) || 0);
  var o = OV[S.cab], b = S.base[a] ? S.base[a].cost : 0;
  if (Math.abs(v - b) < 0.005) delete o.cost[a]; else o.cost[a] = v;
  saveOv(S.cab); updRow(a);
}

function loadData(cab) {
  S.started = true;
  log("INFO", "Чтение файлов · " + (cab === "all" ? "оба кабинета" : "кабинет " + cab));
  el.hintT.textContent = "загрузка…";
  return apiGet("data?cab=" + encodeURIComponent(cab))
    .then(function (r) { return r.json(); })
    .then(function (d) {
      S.rows = d.rows || []; S.suppliers = d.suppliers || [];
      S.loaded = d.loaded || {}; S.errors = d.errors || [];
      window.__supRaw={}; S.rows.forEach(function (x) { window.__supRaw[x.article]=x.qty; }); if(window.__supCoefApply)window.__supCoefApply(1); S.base = {}; S.rows.forEach(function (x) { S.base[x.article] = { qty: x.qty, cost: x.cost }; });
      S.sel.clear(); render();
      log(S.errors.length ? "WARN" : "OK", "Артикулов: " + S.rows.length + " · поставщиков: " + S.suppliers.length + (S.errors.length ? " · " + S.errors[0] : ""));
    })
    .catch(function (e) {
      S.rows = []; S.base = {}; S.loaded = {};
      S.errors = ["Обработчик недоступен (" + e.message + "). Запустите: python supplier_orders.py --serve"];
      render(); log("ERR", "Нет связи с обработчиком. Запустите сервис или загрузите CSV вручную.");
    });
}

function exportRows(kind, sup) {
  var rows = S.rows.map(eff), use;
  if (kind === "selected") use = rows.filter(function (r) { return S.sel.has(r.article); });
  else if (kind === "supplier") {
    var inS = rows.filter(function (r) { return r.supplier === sup; });
    var sel = inS.filter(function (r) { return S.sel.has(r.article); });
    var pos = inS.filter(function (r) { return r.qty > 0; });
    use = sel.length ? sel : (pos.length ? pos : inS);
  } else {
    var sel2 = rows.filter(function (r) { return S.sel.has(r.article); });
    use = sel2.length ? sel2 : rows.filter(function (r) { return r.qty > 0; });
  }
  if (!use.length) { toast("Нет позиций для экспорта"); return; }
  var name = kind === "supplier" ? "Заявка_" + sup.replace(/[^\wА-Яа-яЁё-]+/g, "_")
    : kind === "selected" ? "Заявка_выбранные" : "Заявка_ОБЩАЯ";
  name += "_" + (S.cab === "all" ? "Оба" : "Каб" + S.cab) + "_" + new Date().toISOString().slice(0, 10);
  fetch(API_BASE + "/suppliers/api/export", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ filename: name, rows: use.map(function (r) {
      return { supplier: r.supplier, article: r.article, name: r.name, qty: r.qty, cost: r.cost }; }) }) })
    .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.blob(); })
    .then(function (b) {
      var a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = name + ".xlsx";
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 4000);
      var sum = use.reduce(function (t, r) { return t + r.total; }, 0);
      log("OK", "Экспорт: " + name + ".csv · " + use.length + " поз. · " + money(sum));
      toast("Файл сохранён: " + name + ".xlsx");
    })
    .catch(function (e) { log("ERR", "Ошибка экспорта: " + e.message); toast("Ошибка экспорта"); });
}

var scrim, drawer;
function openDrawer(a) { S.drawer = a; fillDrawer(a); drawer.classList.add("on"); scrim.classList.add("on"); }
function closeDrawer() { drawer.classList.remove("on"); scrim.classList.remove("on"); S.drawer = null; }
function fillDrawer(a) {
  var r = S.rows.find(function (x) { return x.article === a; }); if (!r) return;
  var e = eff(r), c = supColor(r.supplier);
  drawer.querySelector("#supDN").textContent = r.name;
  drawer.querySelector("#supDA").textContent = r.article;
  drawer.querySelector("#supDS").innerHTML = '<span class="sup-chip"><i style="background:' + c + '"></i><span>' + esc(r.supplier) + '</span></span>';
  drawer.querySelector("#supDQ").textContent = fI.format(e.qty);
  drawer.querySelector("#supDT").textContent = money(e.total);
  var qi = drawer.querySelector("#supDQI"), ci = drawer.querySelector("#supDCI");
  if (document.activeElement !== qi) qi.value = e.qty;
  if (document.activeElement !== ci) ci.value = e.cost;
  drawer.querySelector("#supDSrc").textContent = r.hasNeed
    ? ("Otchet_Postavka.csv · " + r.clusters.length + " кластер(ов) · продажи " + fI.format(r.sales) + " шт")
    : "Продаж нет — количество 0";
  drawer.querySelector("#supDCl").innerHTML = r.clusters.map(function (x) {
    return '<tr><td>' + esc(x.cl) + (S.cab === "all" ? ' <span style="color:var(--s-dim)">К' + esc(x.cab) + '</span>' : "") +
      '</td><td class="sup-num" style="text-align:right">' + fI.format(x.qty) + '</td>' +
      '<td class="sup-num" style="text-align:right;color:var(--s-mut)">' + fI.format(x.sales) + '</td></tr>';
  }).join("");
  drawer.querySelector("#supDNo").hidden = r.clusters.length > 0;
}

var toastBox;
function toast(msg, undoLabel, fn) {
  var t = document.createElement("div"); t.className = "sup-toast";
  t.innerHTML = "<span>" + esc(msg) + "</span>" + (undoLabel ? '<button class="u">' + esc(undoLabel) + "</button>" : "");
  if (undoLabel) t.querySelector(".u").addEventListener("click", function () { fn && fn(); t.remove(); });
  toastBox.appendChild(t);
  setTimeout(function () { t.style.transition = ".3s"; t.style.opacity = "0"; setTimeout(function () { t.remove(); }, 320); }, undoLabel ? 8000 : 3400);
}
function log(lv, msg) {
  if (!el.log) return;
  var s = document.createElement("span");
  s.style.cssText = "display:flex;gap:7px;align-items:center;white-space:nowrap";
  s.innerHTML = '<span class="t">[' + new Date().toTimeString().slice(0, 8) + ']</span><span class="sup-bg ' + lv + '">' + lv + '</span><span class="m">' + esc(msg) + "</span>";
  el.log.prepend(s);
  while (el.log.children.length > 3) el.log.lastChild.remove();
}

function getViews() { try { return JSON.parse(localStorage.getItem("tm_sup_views")) || []; } catch (e) { return []; } }
function setViews(v) { try { localStorage.setItem("tm_sup_views", JSON.stringify(v)); } catch (e) {} }
function renderViews() {
  var v = getViews();
  el.vlist.innerHTML = v.length ? v.map(function (x, i) {
    return '<div class="sup-vr"><button class="ap" data-i="' + i + '">' + esc(x.name) + '</button><button class="dl" data-d="' + i + '">✕</button></div>';
  }).join("") : '<div style="color:var(--s-dim);font-size:12px;padding:4px 7px">Пока нет сохранённых видов</div>';
}

function parseCSV(text) {
  text = text.replace(/^\uFEFF/, "");
  var first = text.slice(0, text.indexOf("\n") < 0 ? text.length : text.indexOf("\n"));
  var sep = first.split(";").length > first.split(",").length ? ";" : ",";
  var rows = [], row = [], cur = "", inQ = false;
  for (var i = 0; i < text.length; i++) {
    var c = text[i];
    if (inQ) { if (c === '"') { if (text[i + 1] === '"') { cur += '"'; i++; } else inQ = false; } else cur += c; }
    else if (c === '"') inQ = true;
    else if (c === sep) { row.push(cur); cur = ""; }
    else if (c === "\n") { row.push(cur); rows.push(row); row = []; cur = ""; }
    else if (c !== "\r") cur += c;
  }
  if (cur.length || row.length) { row.push(cur); rows.push(row); }
  return rows.filter(function (r) { return r.some(function (c) { return String(c).trim() !== ""; }); });
}
function colIdx(h, cands) {
  var n = h.map(function (x) { return String(x).trim().toLowerCase(); });
  for (var i = 0; i < cands.length; i++) { var k = n.indexOf(cands[i]); if (k >= 0) return k; }
  for (var j = 0; j < cands.length; j++) { for (var m = 0; m < n.length; m++) if (n[m].indexOf(cands[j]) >= 0) return m; }
  return -1;
}
function decodeBuf(b) {
  try { return new TextDecoder("utf-8", { fatal: true }).decode(b); }
  catch (e) { try { return new TextDecoder("windows-1251").decode(b); } catch (e2) { return new TextDecoder("utf-8").decode(b); } }
}
var localCat = null, localNeeds = null;
function rebuildLocal() {
  var cat = localCat || {}, nd = localNeeds || {};
  var arts = Array.from(new Set(Object.keys(cat).concat(Object.keys(nd)))).sort();
  S.rows = arts.map(function (a) {
    var c = cat[a], n = nd[a];
    return { article: a, name: (c && c.name) || (n && n.name) || a, supplier: c ? c.supplier : NOSUP,
      cost: c ? c.cost : 0, qty: n ? n.qty : 0, clusters: n ? n.clusters : [], sales: n ? n.sales : 0, hasNeed: !!n };
  });
  S.base = {}; S.rows.forEach(function (x) { S.base[x.article] = { qty: x.qty, cost: x.cost }; });
  S.suppliers = Array.from(new Set(S.rows.map(function (r) { return r.supplier; }))).sort();
  S.errors = []; render();
}

function norm(t) { return String(t || "").replace(/\s+/g, " ").trim(); }
function findNav() {
  var nodes = document.querySelectorAll("a,button,li,div[role='tab'],span[role='tab']");
  for (var i = 0; i < nodes.length; i++) {
    if (norm(nodes[i].textContent) === "Проблемы" && nodes[i].children.length <= 3) return nodes[i];
  }
  for (var j = 0; j < nodes.length; j++) {
    if (/^Проблемы/.test(norm(nodes[j].textContent)) && nodes[j].children.length <= 3) return nodes[j];
  }
  return null;
}
function resolveSection(navItem) {
  var keys = [];
  var href = navItem.getAttribute("href") || "";
  if (href.indexOf("#") === 0 && href.length > 1) keys.push(href.slice(1));
  ["data-tab", "data-target", "data-section", "data-view", "aria-controls"].forEach(function (a) {
    var v = navItem.getAttribute(a); if (v) keys.push(v.replace(/^#/, ""));
  });
  for (var i = 0; i < keys.length; i++) {
    var t = document.getElementById(keys[i]) ||
      document.querySelector('[data-section="' + keys[i] + '"]') ||
      document.querySelector('[data-tab-panel="' + keys[i] + '"]') ||
      document.querySelector('[data-panel="' + keys[i] + '"]');
    if (t) return t;
  }
  return null;
}
function detectActiveClass(items) {
  var count = {};
  items.forEach(function (n) {
    Array.prototype.forEach.call(n.classList, function (c) { count[c] = (count[c] || 0) + 1; });
  });
  var pref = ["active", "is-active", "current", "selected", "on", "tab-active", "nav-active", "is-current"];
  for (var i = 0; i < pref.length; i++) if (count[pref[i]] === 1) return pref[i];
  for (var k in count) if (count[k] === 1 && /act|curr|sel|on$/i.test(k)) return k;
  return null;
}

/*STEPPER-FIX*/
function supInScope(node) {
  return !!(node && node.closest && (node.closest("#supPanel") || node.closest(".sup-dr")));
}
function supApplyRow(tr) {
  if (!tr) return;
  var art = tr.dataset.art;
  var qiEl = tr.querySelector(".qi"), ciEl = tr.querySelector(".sup-ci");
  if (!qiEl || !ciEl) return;
  var qv = Math.max(0, Math.round(Number(qiEl.value) || 0));
  var cv = Math.max(0, Number(ciEl.value) || 0);
  var ov = OV[S.cab];
  var bq = S.base[art] ? S.base[art].qty : 0;
  var bc = S.base[art] ? S.base[art].cost : 0;
  if (qv === bq) delete ov.qty[art]; else ov.qty[art] = qv;
  if (Math.abs(cv - bc) < 0.005) delete ov.cost[art]; else ov.cost[art] = cv;
  saveOv(S.cab);
  var tot = qv * cv;
  var tc = tr.querySelector(".sup-tot");
  if (tc) {
    tc.textContent = money(tot);
    tc.classList.toggle("big", tot >= 10000);
    tc.classList.remove("fl"); void tc.offsetWidth; tc.classList.add("fl");
  }
  qiEl.classList.toggle("ed", ov.qty[art] != null);
  ciEl.classList.toggle("ed", ov.cost[art] != null);
  tr.classList.toggle("zero", qv === 0);
  try { renderSide(S.rows.map(eff)); selUI(); } catch (err) {}
  if (S.drawer === art) { try { fillDrawer(art); } catch (err) {} }
}
function supStep(btn) {
  var tr = btn.closest("tr");
  if (!tr) return;
  var qiEl = tr.querySelector(".qi");
  if (!qiEl) return;
  var cur = Math.max(0, Math.round(Number(qiEl.value) || 0));
  var delta = btn.classList.contains("qp") ? 1 : -1;
  qiEl.value = Math.max(0, cur + delta);
  supApplyRow(tr);
}
var supHoldDelay = null, supHoldTimer = null, supLastPointer = 0;
function supStopHold() {
  if (supHoldDelay) { clearTimeout(supHoldDelay); supHoldDelay = null; }
  if (supHoldTimer) { clearInterval(supHoldTimer); supHoldTimer = null; }
  var held = document.querySelectorAll("#supPanel .sup-st.holding");
  for (var i = 0; i < held.length; i++) held[i].classList.remove("holding");
}
function supBtnFrom(e) {
  var t = e.target;
  if (!t || !t.closest) return null;
  var btn = t.closest(".sup-st");
  return (btn && supInScope(btn)) ? btn : null;
}
var SUP_DOWN = window.PointerEvent ? "pointerdown" : "mousedown";
var SUP_UP   = window.PointerEvent ? "pointerup"   : "mouseup";

window.addEventListener(SUP_DOWN, function (e) {
  var btn = supBtnFrom(e);
  if (!btn) return;
  if (e.button != null && e.button !== 0) return;
  e.preventDefault();
  e.stopImmediatePropagation();
  supLastPointer = Date.now();
  supStopHold();
  btn.classList.add("holding");
  supStep(btn);
  supHoldDelay = setTimeout(function () {
    supHoldTimer = setInterval(function () { supStep(btn); }, 75);
  }, 420);
}, true);
window.addEventListener(SUP_UP, supStopHold, true);
window.addEventListener("pointercancel", supStopHold, true);
window.addEventListener("blur", supStopHold, true);
document.addEventListener("mouseleave", supStopHold, true);

window.addEventListener("click", function (e) {
  var btn = supBtnFrom(e);
  if (!btn) return;
  e.preventDefault();
  e.stopImmediatePropagation();
  if (Date.now() - supLastPointer > 700) supStep(btn);
}, true);

window.addEventListener("keydown", function (e) {
  if (e.key !== "Enter" && e.key !== " " && e.key !== "Spacebar") return;
  var btn = supBtnFrom(e);
  if (!btn) return;
  e.preventDefault();
  e.stopImmediatePropagation();
  supStep(btn);
}, true);

function supInputSync(e) {
  var t = e.target;
  if (!t || !t.classList) return;
  if (!t.classList.contains("qi") && !t.classList.contains("sup-ci")) return;
  var tr = t.closest("tr");
  if (!tr || !supInScope(tr)) return;
  supApplyRow(tr);
}
window.addEventListener("input", supInputSync, true);
window.addEventListener("change", supInputSync, true);

var supHiddenNodes = [];
function supRoot() {
  var m = document.querySelector(`main`) || document.querySelector(`[role=main]`) || document.querySelector(`.content`) || document.querySelector(`#content`);
  if (m) return m;
  var p = panel && panel.parentElement;
  return (p && p !== document.body) ? p : document.body;
}
function supShowHost() {
  supHiddenNodes.forEach(function (x) { x[0].style.display = x[1] || ``; });
  supHiddenNodes = [];
}
function supHideHost() {
  supShowHost();
  var root = supRoot();
  if (panel && root && root !== document.body && panel.parentElement !== root) root.appendChild(panel);
  var list = [];
  if (root && root !== document.body) Array.prototype.forEach.call(root.children, function (n) { if (n !== panel) list.push(n); });
  Array.prototype.forEach.call(document.querySelectorAll(`[data-section],[data-tab-panel],[data-page]`), function (n) { if (n !== panel && list.indexOf(n) < 0) list.push(n); });
  list.forEach(function (n) { supHiddenNodes.push([n, n.style.display]); n.style.display = `none`; });
}
function install() {
  var st = document.createElement("style"); st.textContent = CSS; document.head.appendChild(st);

  var navRef = findNav();
  var section = navRef ? resolveSection(navRef) : null;
  var container = section ? section.parentElement : (document.querySelector("main") || document.body);

  panel = document.createElement("section");
  panel.id = "supPanel";
  panel.style.display = "none";
  panel.setAttribute("data-section", "suppliers");
  panel.innerHTML = markup();
  if (section && section.parentElement === container) container.insertBefore(panel, section.nextSibling);
  else container.appendChild(panel);

  try {
    var bg = getComputedStyle(document.body).backgroundColor.match(/\d+/g);
    if (bg && bg.length >= 3) {
      var lum = (0.2126 * +bg[0] + 0.7152 * +bg[1] + 0.0722 * +bg[2]) / 255;
      panel.setAttribute("data-theme", lum > 0.55 ? "light" : "dark");
    } else panel.setAttribute("data-theme", "dark");
  } catch (e) { panel.setAttribute("data-theme", "dark"); }

  scrim = document.createElement("div"); scrim.className = "sup-scrim";
  drawer = document.createElement("aside"); drawer.className = "sup-dr"; drawer.innerHTML = drawerMarkup();
  toastBox = document.createElement("div"); toastBox.className = "sup-toasts";
  document.body.appendChild(scrim); document.body.appendChild(drawer); document.body.appendChild(toastBox);
  ["--s-bg", "--s-bg2", "--s-card", "--s-card2", "--s-line", "--s-line2", "--s-txt", "--s-mut", "--s-dim",
   "--s-blue", "--s-blue2", "--s-mag", "--s-acid", "--s-ok", "--s-warn", "--s-err", "--s-mono"].forEach(function (v) {
    drawer.style.setProperty(v, getComputedStyle(panel).getPropertyValue(v));
    toastBox.style.setProperty(v, getComputedStyle(panel).getPropertyValue(v));
  });

  ["body:supBody", "empty:supEmpty", "list:supList", "grand:supGrand", "pos:supPosCnt", "units:supUnits",
   "cnt:supCnt", "selInfo:supSelInfo", "expSel:supExpSel", "clr:supClr", "cbAll:supCbAll",
   "filter:supFilter", "hint:supHint", "hintT:supHintT", "sub:supSub", "log:supLog", "vlist:supVList",
   "pop:supPop"].forEach(function (p) { var a = p.split(":"); el[a[0]] = q(a[1]); });

  var navItem = null, navSiblings = [], activeClass = null;
  if (navRef) {
    navItem = navRef.cloneNode(true);
    navItem.removeAttribute("id");
    ["data-tab", "data-target", "data-section", "data-view", "aria-controls", "onclick"].forEach(function (a) { navItem.removeAttribute(a); });
    if (navItem.tagName === "A") navItem.setAttribute("href", "#suppliers");
    navItem.setAttribute("data-sup-nav", "1");
    navItem.setAttribute("title", "Заявки поставщикам");
    if (navItem.children.length) {
      var txt = null;
      navItem.querySelectorAll("*").forEach(function (n) { if (!txt && norm(n.textContent) === "Проблемы") txt = n; });
      (txt || navItem).textContent = "Заявки поставщикам";
    } else navItem.textContent = "Заявки поставщикам";
    navRef.parentNode.insertBefore(navItem, navRef.nextSibling);
    navSiblings = Array.prototype.slice.call(navRef.parentNode.children).filter(function (n) {
      return n.nodeType === 1 && n.tagName === navRef.tagName;
    });
    activeClass = detectActiveClass(navSiblings);
  }

  var sections = section ? Array.prototype.slice.call(container.children).filter(function (n) {
    return n !== panel && n.nodeType === 1 && /^(SECTION|DIV|ARTICLE|MAIN)$/.test(n.tagName);
  }) : [];
  var origDisplay = new Map();
  sections.forEach(function (s) { origDisplay.set(s, s.style.display); });

  function activate() {
    supHideHost();
    panel.style.display = "block";
    if (navItem) {
      navSiblings.forEach(function (n) { if (activeClass && n !== navItem) n.classList.remove(activeClass); n.removeAttribute("aria-selected"); });
      if (activeClass) navItem.classList.add(activeClass);
      navItem.setAttribute("aria-selected", "true");
      if (!activeClass) { navItem.style.background = "linear-gradient(135deg,rgba(0,91,255,.28),rgba(249,17,85,.18))"; navItem.style.borderRadius = "9px"; }
    }
    loadData(S.cab);
  }
  function deactivate() {
    supShowHost();
    panel.style.display = "none";
    if (navItem) {
      if (activeClass) navItem.classList.remove(activeClass);
      navItem.removeAttribute("aria-selected");
      navItem.style.background = "";
    }
  }

  document.addEventListener("click", function (e) {
    if (navItem && (e.target === navItem || navItem.contains(e.target))) {
      e.preventDefault(); e.stopPropagation(); activate(); return;
    }
    if (panel.style.display !== "none" && navSiblings.some(function (n) { return n.contains(e.target); })) deactivate();
    if (!panel.contains(e.target) && !el.pop.contains(e.target)) el.pop.classList.remove("on");
  }, true);

  if (location.hash === "#suppliers") setTimeout(activate, 60);

  q("supCab").addEventListener("click", function (e) {
    var b = e.target.closest("button"); if (!b) return;
    S.cab = b.dataset.c; S.sup = "all"; S.sel.clear(); closeDrawer();
    q("supCab").querySelectorAll("button").forEach(function (x) { x.classList.toggle("on", x === b); });
    loadData(S.cab);
  });
  q("supQ").addEventListener("input", function (e) { S.search = e.target.value; render(); });
  el.filter.addEventListener("change", function (e) { S.sup = e.target.value; render(); });
  q("supSort").addEventListener("change", function (e) { S.sortKey = e.target.value; render(); });
  q("supDir").addEventListener("click", function () {
    S.sortDir *= -1; this.textContent = S.sortDir > 0 ? "▲ по возрастанию" : "▼ по убыванию"; render();
  });
  q("supPos").addEventListener("change", function (e) { S.onlyPos = e.target.checked; render(); });
  q("supCmp").addEventListener("change", function (e) { S.compact = e.target.checked; panel.classList.toggle("compact", e.target.checked); });
  q("supRefresh").addEventListener("click", function () { localCat = localNeeds = null; loadData(S.cab); });
  q("supReset").addEventListener("click", function () {
    var snap = JSON.stringify(OV[S.cab]);
    OV[S.cab] = { qty: {}, cost: {} }; saveOv(S.cab); render();
    toast("Количества возвращены к значениям из отчёта", "Отменить", function () {
      OV[S.cab] = JSON.parse(snap); saveOv(S.cab); render(); log("INFO", "Сброс отменён");
    });
    log("WARN", "Сброс ручных количеств · " + cabLabel());
  });
  q("supExpAll").addEventListener("click", function () { exportRows("combined"); });
  el.expSel.addEventListener("click", function () { exportRows("selected"); });
  el.clr.addEventListener("click", function () { S.sel.clear(); render(); });
  el.cbAll.addEventListener("change", function (e) {
    view().forEach(function (r) { if (e.target.checked) S.sel.add(r.article); else S.sel.delete(r.article); });
    render(); log("INFO", e.target.checked ? "Отмечены все видимые позиции" : "Выделение снято");
  });

  el.body.addEventListener("input", function (e) {
    var tr = e.target.closest("tr"); if (!tr) return;
    if (e.target.classList.contains("qi")) setQty(tr.dataset.art, e.target.value);
    else if (e.target.classList.contains("sup-ci")) setCost(tr.dataset.art, e.target.value);
  });
  el.body.addEventListener("click", function (e) {
    var tr = e.target.closest("tr"); if (!tr) return;
    var a = tr.dataset.art, r = S.rows.find(function (x) { return x.article === a; }); if (!r) return;
    var en = eff(r);
    if (e.target.classList.contains("qm")) setQty(a, en.qty - 1);
    else if (e.target.classList.contains("qp")) setQty(a, en.qty + 1);
    else if (e.target.classList.contains("rc")) {
      if (e.target.checked) S.sel.add(a); else S.sel.delete(a);
      tr.classList.toggle("sel", e.target.checked); syncAll(view()); selUI(); renderSide(S.rows.map(eff));
    } else if (e.target.classList.contains("sup-art")) openDrawer(a);
  });
  panel.querySelectorAll(".sup-tbl th.s").forEach(function (th) {
    th.addEventListener("click", function () {
      var k = th.dataset.k;
      if (S.sortKey === k) S.sortDir *= -1; else { S.sortKey = k; S.sortDir = 1; }
      q("supSort").value = k;
      q("supDir").textContent = S.sortDir > 0 ? "▲ по возрастанию" : "▼ по убыванию";
      render();
    });
  });
  el.list.addEventListener("click", function (e) {
    var b = e.target.closest("button"); if (!b) return;
    var s = b.dataset.s; if (!s) return;
    if (b.classList.contains("ex")) exportRows("supplier", s);
    else if (b.classList.contains("on")) { S.sup = s; el.filter.value = s; render(); }
    else if (b.classList.contains("pk")) {
      var rows = S.rows.filter(function (r) { return r.supplier === s; });
      var allIn = rows.every(function (r) { return S.sel.has(r.article); });
      rows.forEach(function (r) { if (allIn) S.sel.delete(r.article); else S.sel.add(r.article); });
      render(); log("INFO", (allIn ? "Снято выделение: " : "Отмечен поставщик: ") + s);
    }
  });

  q("supViews").addEventListener("click", function (e) { e.stopPropagation(); renderViews(); el.pop.classList.toggle("on"); });
  q("supVSave").addEventListener("click", function () {
    var v = getViews(), nm = q("supVName").value.trim() || ("Вид " + (v.length + 1));
    v.push({ name: nm, cab: S.cab, search: S.search, sup: S.sup, onlyPos: S.onlyPos, compact: S.compact, sortKey: S.sortKey, sortDir: S.sortDir });
    setViews(v); q("supVName").value = ""; renderViews(); log("OK", "Вид «" + nm + "» сохранён");
  });
  el.vlist.addEventListener("click", function (e) {
    var v = getViews();
    if (e.target.dataset.d != null) { v.splice(+e.target.dataset.d, 1); setViews(v); renderViews(); return; }
    var i = e.target.dataset.i; if (i == null) return;
    var x = v[+i];
    S.search = x.search; S.sup = x.sup; S.onlyPos = x.onlyPos; S.compact = x.compact; S.sortKey = x.sortKey; S.sortDir = x.sortDir;
    q("supQ").value = x.search; q("supPos").checked = x.onlyPos; q("supCmp").checked = x.compact;
    q("supSort").value = x.sortKey; q("supDir").textContent = x.sortDir > 0 ? "▲ по возрастанию" : "▼ по убыванию";
    panel.classList.toggle("compact", x.compact);
    el.pop.classList.remove("on");
    if (x.cab !== S.cab) {
      S.cab = x.cab;
      q("supCab").querySelectorAll("button").forEach(function (b) { b.classList.toggle("on", b.dataset.c === x.cab); });
      loadData(S.cab);
    } else render();
    log("INFO", "Применён вид «" + x.name + "»");
  });

  drawer.querySelector("#supDX").addEventListener("click", closeDrawer);
  drawer.querySelector("#supDOK").addEventListener("click", closeDrawer);
  scrim.addEventListener("click", closeDrawer);
  drawer.querySelector("#supDQI").addEventListener("input", function (e) { if (S.drawer) setQty(S.drawer, e.target.value); });
  drawer.querySelector("#supDCI").addEventListener("input", function (e) { if (S.drawer) setCost(S.drawer, e.target.value); });
  drawer.querySelector("#supDM").addEventListener("click", function () {
    if (!S.drawer) return; var r = S.rows.find(function (x) { return x.article === S.drawer; }); setQty(S.drawer, eff(r).qty - 10);
  });
  drawer.querySelector("#supDP").addEventListener("click", function () {
    if (!S.drawer) return; var r = S.rows.find(function (x) { return x.article === S.drawer; }); setQty(S.drawer, eff(r).qty + 10);
  });
  drawer.querySelector("#supDZ").addEventListener("click", function () {
    if (!S.drawer) return;
    var snap = JSON.stringify(OV[S.cab]), a = S.drawer;
    setQty(a, 0);
    toast("Позиция обнулена", "Отменить", function () { OV[S.cab] = JSON.parse(snap); saveOv(S.cab); render(); });
  });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") { closeDrawer(); el.pop.classList.remove("on"); } });

  q("supFUE").addEventListener("change", function (e) {
    var f = e.target.files[0]; if (!f) return;
    f.arrayBuffer().then(function (b) {
      var rows = parseCSV(decodeBuf(b)); if (rows.length < 2) { toast("Файл ЮЭ пуст"); return; }
      var h = rows[0];
      var ia = colIdx(h, ["артикул", "артикул товара", "код", "offer_id"]);
      var is = colIdx(h, ["поставщик", "контрагент", "производитель"]);
      var ic = colIdx(h, ["себестоимость", "закупочная цена", "цена закупки", "закуп"]);
      var inm = colIdx(h, ["наименование", "название товара", "название", "товар"]);
      if (ia < 0 || is < 0) { toast("В ЮЭ не найдены колонки Артикул / Поставщик"); return; }
      var cat = {};
      for (var i = 1; i < rows.length; i++) {
        var r = rows[i], a = String(r[ia] || "").trim().replace(/\.0$/, ""); if (!a) continue;
        cat[a] = { supplier: String(r[is] || "").trim() || NOSUP,
          cost: ic >= 0 ? parseFloat(String(r[ic]).replace(",", ".")) || 0 : 0,
          name: inm >= 0 ? String(r[inm] || "").trim() : "" };
      }
      localCat = cat; S.loaded.ue = true; rebuildLocal();
      log("OK", "ЮЭ загружен вручную: " + Object.keys(cat).length + " артикулов");
      toast("ЮЭ загружен: " + Object.keys(cat).length + " артикулов");
    });
    e.target.value = "";
  });
  q("supFRep").addEventListener("change", function (e) {
    var f = e.target.files[0]; if (!f) return;
    f.arrayBuffer().then(function (b) {
      var rows = parseCSV(decodeBuf(b)); if (rows.length < 2) { toast("Отчёт пуст"); return; }
      var h = rows[0];
      var ia = colIdx(h, ["артикул", "артикул товара"]);
      var iq = colIdx(h, ["к_отправке_итого", "к отправке", "количество"]);
      var inm = colIdx(h, ["наименование", "название товара"]);
      var icl = colIdx(h, ["кластер"]);
      var isl = colIdx(h, ["продажи_шт", "продажи"]);
      if (ia < 0 || iq < 0) { toast("В отчёте не найдены Артикул / К_отправке_итого"); return; }
      var nd = {};
      for (var i = 1; i < rows.length; i++) {
        var r = rows[i], a = String(r[ia] || "").trim().replace(/\.0$/, ""); if (!a) continue;
        var qq = parseFloat(String(r[iq]).replace(",", ".")) || 0;
        if (!nd[a]) nd[a] = { qty: 0, name: inm >= 0 ? String(r[inm] || "").trim() : "", clusters: [], sales: 0 };
        nd[a].qty += qq;
        var sl = isl >= 0 ? parseFloat(String(r[isl]).replace(",", ".")) || 0 : 0;
        nd[a].sales += sl;
        nd[a].clusters.push({ cl: icl >= 0 ? String(r[icl] || "").trim().toLowerCase() : "—", qty: qq, sales: sl, cab: S.cab });
      }
      localNeeds = nd; S.loaded.rep = true; rebuildLocal();
      log("OK", "Otchet_Postavka загружен вручную: " + Object.keys(nd).length + " артикулов");
      toast("Отчёт загружен: " + Object.keys(nd).length + " артикулов");
    });
    e.target.value = "";
  });

  render();
  log("OK", "Вкладка «Заявки поставщикам» встроена после «Проблемы»");
  if (!navItem) log("WARN", "Пункт «Проблемы» не найден — вкладка доступна по адресу #suppliers");
}

window.__sup={S:S,OV:OV,eff:eff,render:render,renderSide:renderSide,updRow:updRow,loadData:loadData};
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", install);
else install();
})();
(function(){try{var b=document.createElement(`script`);b.src=`/suppliers/extras.js`;b.async=false;document.head.appendChild(b);}catch(e){}})();
(function(){
var O=location.origin;try{var cs=document.currentScript;if(cs&&cs.src)O=new URL(cs.src,location.href).origin;}catch(e){}
var BY={},DF={},GR=[],last=``;
function cur(){var h=window.__sup;return (h&&h.S&&h.S.cab)||`1`;}
function kv(c,n){var m=BY[c]||{};return m[n]!=null?Number(m[n]):2;}
window.__supCoefApply=function(init){var h=window.__sup;if(!h||!h.S||!h.S.rows.length)return;var raw=window.__supRaw||{};h.S.rows.forEach(function(r){var b=raw[r.article]!=null?raw[r.article]:r.qty;var c=(r.cab===`1`||r.cab===`2`)?r.cab:(h.S.cab===`2`?`2`:`1`);r.rawQty=b;r.coef=kv(c,r.supplier);r.qty=Math.ceil(b*r.coef);});if(!init){try{h.render();}catch(e){}}};
function card(c,n){var d=document.createElement(`div`);d.setAttribute(`data-n`,n);d.style.cssText=`background:linear-gradient(158deg,rgba(0,91,255,.09),rgba(11,18,32,.72));border:1px solid #22334F;border-radius:12px;padding:9px 11px`;var hd=document.createElement(`div`);hd.style.cssText=`display:flex;align-items:center;gap:7px;margin-bottom:7px`;var nm=document.createElement(`span`);nm.style.cssText=`font-size:11.5px;font-weight:600;color:#E8EEF9;overflow:hidden;text-overflow:ellipsis;white-space:nowrap`;nm.textContent=n;var bg=document.createElement(`b`);bg.style.cssText=`margin-left:auto;font:800 12px Consolas,monospace;color:#A3E635`;hd.appendChild(nm);hd.appendChild(bg);var row=document.createElement(`div`);row.style.cssText=`display:flex;align-items:center;gap:5px`;var st=`width:26px;height:26px;border-radius:7px;border:1px solid #2E4368;background:#0E1628;color:#8FA3C4;font-size:14px;cursor:pointer`;var bm=document.createElement(`button`);bm.textContent=`-`;bm.style.cssText=st;var bp=document.createElement(`button`);bp.textContent=`+`;bp.style.cssText=st;var inp=document.createElement(`input`);inp.type=`number`;inp.step=`0.1`;inp.min=`0.1`;inp.style.cssText=`flex:1;min-width:0;background:#0B1220;border:1px solid #2E4368;border-radius:7px;color:#E8EEF9;font:700 13px Consolas,monospace;padding:5px 7px;text-align:center`;row.appendChild(bm);row.appendChild(inp);row.appendChild(bp);d.appendChild(hd);d.appendChild(row);inp.addEventListener(`input`,function(){push(c,n,inp.value);});bm.addEventListener(`click`,function(e){e.stopPropagation();push(c,n,kv(c,n)-0.1);});bp.addEventListener(`click`,function(e){e.stopPropagation();push(c,n,kv(c,n)+0.1);});d._i=inp;d._b=bg;return d;}
function push(c,n,v){v=Math.max(0.1,Math.min(100,Math.round((Number(v)||2)*100)/100));if(!BY[c])BY[c]={};BY[c][n]=v;paint();window.__supCoefApply(0);var o={};o[n]=v;fetch(O+`/suppliers/api/coef`,{method:`POST`,headers:{[`Content-Type`]:`application/json`},body:JSON.stringify({cab:c,coef:o})}).then(function(r){return r.json();}).then(function(d){if(d&&d.by_cab){BY=d.by_cab;paint();window.__supCoefApply(0);}}).catch(function(){});}
function paint(){GR.forEach(function(g){if(!g.isConnected)return;var c=g.getAttribute(`data-cab`)===`cur`?cur():g.getAttribute(`data-cab`);var m=BY[c]||{};var ns=Object.keys(m).sort(function(a,b){return a.localeCompare(b,`ru`);});if(g.childElementCount!==ns.length){g.textContent=``;ns.forEach(function(n){g.appendChild(card(c,n));});}Array.prototype.forEach.call(g.children,function(d){var n=d.getAttribute(`data-n`);if(document.activeElement!==d._i)d._i.value=kv(c,n);d._b.textContent=kv(c,n).toFixed(2);var dd=(DF[c]||{})[n];d.style.borderColor=(dd!=null&&Math.abs(kv(c,n)-dd)<0.001)?`#22334F`:`#FFB020`;});var lb=g.parentNode.querySelector(`[data-lab]`);if(lb)lb.textContent=(c===`1`?`Кабинет 1`:`Кабинет 2`);});}
function panel(id,c,title){var w=document.createElement(`div`);w.id=id;w.style.cssText=`background:linear-gradient(158deg,#101C33,#0B1322);border:1px solid #22334F;border-radius:16px;padding:14px 16px;margin-bottom:14px`;var hd=document.createElement(`div`);hd.style.cssText=`display:flex;align-items:center;gap:9px;margin-bottom:11px;flex-wrap:wrap`;var t=document.createElement(`b`);t.style.cssText=`font-size:11.5px;letter-spacing:.8px;text-transform:uppercase;color:#E8EEF9`;t.textContent=title;var lb=document.createElement(`span`);lb.setAttribute(`data-lab`,`1`);lb.style.cssText=`font-size:10.5px;font-weight:700;color:#22D3EE;border:1px solid #2E4368;border-radius:7px;padding:2px 8px`;var hn=document.createElement(`span`);hn.style.cssText=`font-size:10.5px;color:#5E7396`;hn.textContent=`количество из отчёта × коэффициент, округление вверх`;hd.appendChild(t);hd.appendChild(lb);hd.appendChild(hn);var g=document.createElement(`div`);g.setAttribute(`data-cab`,c);g.style.cssText=`display:grid;grid-template-columns:repeat(auto-fill,minmax(206px,1fr));gap:9px;max-height:280px;overflow-y:auto;padding-right:6px`;w.appendChild(hd);w.appendChild(g);GR.push(g);return w;}
function mount(){var sp=document.getElementById(`supPanel`);if(sp&&!document.getElementById(`tmCoefX`)){var w=panel(`tmCoefX`,`cur`,`Региональные коэффициенты`);var hd=sp.querySelector(`.sup-head`);sp.insertBefore(w,hd?hd.nextSibling:sp.firstChild);}var btn=null,bs=document.querySelectorAll(`button`);for(var i=0;i<bs.length;i++){if((bs[i].textContent||``).toLowerCase().indexOf(`сохранить параметры`)>=0){btn=bs[i];break;}}var ce=null;if(btn){var n=btn;while(n&&n.parentElement){if(n.parentElement.children.length>=2&&n.querySelectorAll(`select`).length>=1){ce=n;break;}n=n.parentElement;}}var host=ce?ce.parentElement:null;[`tmCoefSet1`,`tmCoefSet2`].forEach(function(id){var e=document.getElementById(id);if(e&&host&&e.parentElement!==host)e.remove();});if(host&&!document.getElementById(`tmCoefSet1`)){var p1=panel(`tmCoefSet1`,`1`,`Коэффициенты · Кабинет 1`),p2=panel(`tmCoefSet2`,`2`,`Коэффициенты · Кабинет 2`);host.insertBefore(p1,ce.nextSibling);host.insertBefore(p2,p1.nextSibling);}paint();}
function load(){fetch(O+`/suppliers/api/coef?cab=`+cur(),{cache:`no-store`}).then(function(r){return r.json();}).then(function(d){if(d&&d.by_cab){BY=d.by_cab;DF=d.defaults||{};last=cur();paint();window.__supCoefApply(0);}}).catch(function(){});}
setInterval(function(){mount();if(cur()!==last)load();},1500);setTimeout(function(){mount();load();},700);
})();
(function(){
var O=location.origin;try{var cs=document.currentScript;if(cs&&cs.src)O=new URL(cs.src,location.href).origin;}catch(e){}
var CL=[],EX=[],CAB=`1`,G=null,INF=null;
function cabOf(){var b=document.querySelectorAll(`button,a`);for(var i=0;i<b.length;i++){var t=(b[i].textContent||``).trim();if((t===`Каб. 2`||t===`Каб.2`)&&/active|selected|current|on/.test(String(b[i].className)))return `2`;}return `1`;}
function host(){var a=document.querySelectorAll(`div,section`),b=null;for(var i=0;i<a.length;i++){var t=(a[i].textContent||``).toLowerCase();if(t.indexOf(`статус выполнения задачи`)>=0&&t.indexOf(`осталось`)>=0){if(!b||t.length<(b.textContent||``).length)b=a[i];}}if(!b)return null;var n=b;while(n&&n.parentElement&&n.parentElement.children.length<2)n=n.parentElement;return n;}
function chip(c){var b=document.createElement(`button`);b.setAttribute(`data-cl`,c.name);b.style.cssText=`display:flex;flex-direction:column;gap:2px;align-items:flex-start;border-radius:10px;padding:7px 10px;cursor:pointer;transition:.16s;border:1px solid #22334F;background:rgba(11,18,32,.7);min-width:0;text-align:left`;var t=document.createElement(`span`);t.style.cssText=`font-size:11.5px;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%`;t.textContent=c.name;var q=document.createElement(`span`);q.style.cssText=`font:600 10px Consolas,monospace;opacity:.8`;q.textContent=c.positions?c.positions+` поз · `+c.qty+` шт`:`нет в отчёте`;b.appendChild(t);b.appendChild(q);b._t=t;b._q=q;b._c=c;b.addEventListener(`click`,function(e){e.stopPropagation();tog(c.name);});return b;}
function paint(){if(!G)return;var on=0,off=0,qty=0;Array.prototype.forEach.call(G.children,function(b){var n=b.getAttribute(`data-cl`),ex=EX.indexOf(n)>=0,c=b._c;b.style.background=ex?`rgba(249,17,85,.12)`:`linear-gradient(135deg,rgba(23,201,100,.18),rgba(45,212,191,.10))`;b.style.borderColor=ex?`rgba(249,17,85,.55)`:`rgba(23,201,100,.5)`;b._t.style.color=ex?`#FF9A9B`:`#A3E635`;b._q.style.color=ex?`#FF9A9B`:`#8FA3C4`;b.style.opacity=c&&c.positions?1:.5;if(ex)off++;else{on++;if(c)qty+=c.qty;}});if(INF)INF.textContent=`включено `+on+` · отключено `+off+` · к отправке `+qty+` шт`;}
function save(){paint();fetch(O+`/suppliers/api/clusters`,{method:`POST`,headers:{[`Content-Type`]:`application/json`},body:JSON.stringify({cab:CAB,excluded:EX})}).catch(function(){});}
function tog(n){var i=EX.indexOf(n);if(i>=0)EX.splice(i,1);else EX.push(n);save();}
function fill(){if(!G)return;if(G.childElementCount!==CL.length){G.textContent=``;CL.forEach(function(c){G.appendChild(chip(c));});}paint();}
function mk(){var w=document.createElement(`div`);w.id=`tmClusTop`;w.style.cssText=`background:linear-gradient(158deg,#101C33,#0B1322);border:1px solid #22334F;border-radius:16px;padding:14px 16px;margin:0 0 14px;position:relative;overflow:hidden`;var bar=document.createElement(`div`);bar.style.cssText=`position:absolute;left:0;right:0;top:0;height:2px;background:linear-gradient(90deg,#005BFF,#22D3EE,#A3E635,#FFB020,#F91155)`;var hd=document.createElement(`div`);hd.style.cssText=`display:flex;align-items:center;gap:10px;margin-bottom:11px;flex-wrap:wrap`;var t=document.createElement(`b`);t.style.cssText=`font-size:11.5px;letter-spacing:.8px;text-transform:uppercase;color:#E8EEF9`;t.textContent=`Кластеры к поставке`;INF=document.createElement(`span`);INF.style.cssText=`font:600 11px Consolas,monospace;color:#22D3EE`;var st=`border:1px solid #2E4368;background:#16233B;color:#8FA3C4;border-radius:9px;padding:5px 11px;font-size:11px;font-weight:600;cursor:pointer`;var b1=document.createElement(`button`);b1.textContent=`Включить все`;b1.style.cssText=`margin-left:auto;`+st;var b2=document.createElement(`button`);b2.textContent=`Снять все`;b2.style.cssText=st;b1.addEventListener(`click`,function(e){e.stopPropagation();EX=[];save();});b2.addEventListener(`click`,function(e){e.stopPropagation();EX=CL.map(function(c){return c.name;});save();});hd.appendChild(t);hd.appendChild(INF);hd.appendChild(b1);hd.appendChild(b2);G=document.createElement(`div`);G.style.cssText=`display:grid;grid-template-columns:repeat(auto-fill,minmax(152px,1fr));gap:8px;max-height:210px;overflow-y:auto;padding-right:6px;scrollbar-width:thin;scrollbar-color:#005BFF #0B1220`;w.appendChild(bar);w.appendChild(hd);w.appendChild(G);return w;}
function mount(){var h=host();if(h&&h.parentElement&&!document.getElementById(`tmClusTop`)){h.parentElement.insertBefore(mk(),h.nextSibling);fill();}}
function load(){CAB=cabOf();fetch(O+`/suppliers/api/clusters?cab=`+CAB,{cache:`no-store`}).then(function(r){return r.json();}).then(function(d){if(d&&d.clusters){CL=d.clusters;EX=(d.excluded||[]).slice();fill();}}).catch(function(){});}
setInterval(function(){mount();if(cabOf()!==CAB)load();},1800);setTimeout(function(){mount();load();},700);
})();
(function(){
function T(e){return (e.textContent||``).replace(/\s+/g,` `).toLowerCase();}
function find(){var a=document.querySelectorAll(`div,section,aside`),b=null;for(var i=0;i<a.length;i++){var t=T(a[i]);if(t.indexOf(`лог выполнения`)>=0&&(t.indexOf(`ожидание`)>=0||t.indexOf(`info`)>=0||t.indexOf(`warn`)>=0||t.indexOf(`err`)>=0)){if(!b||t.length<T(b).length)b=a[i];}}return b;}
function css(){if(document.getElementById(`tmLogCss`))return;var st=document.createElement(`style`);st.id=`tmLogCss`;st.textContent=`.tmLogCard{position:relative!important;display:flex!important;flex-direction:column!important;height:clamp(440px,56vh,680px)!important;min-height:440px!important}.tmLogCard>:first-child{flex:0 0 auto}.tmLogCard>:not(:first-child){flex:1 1 auto!important;min-height:0!important;height:auto!important;max-height:none!important;overflow-y:auto!important;overflow-x:hidden!important;scrollbar-width:thin;scrollbar-color:#005BFF #0B1220}.tmLogCard>:not(:first-child) *{max-height:none!important}.tmLogCard>:not(:first-child)::-webkit-scrollbar{width:10px}.tmLogCard>:not(:first-child)::-webkit-scrollbar-track{background:#0B1220;border-radius:8px}.tmLogCard>:not(:first-child)::-webkit-scrollbar-thumb{background:linear-gradient(180deg,#005BFF,#8B5CF6);border-radius:8px;border:2px solid #0B1220}.tmLogDown{position:absolute;right:16px;bottom:14px;z-index:6;border:1px solid #2E4368;background:linear-gradient(135deg,#005BFF,#8B5CF6);color:#fff;border-radius:9px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;display:none}.tmLogDown.on{display:block}.tmLive{display:inline-flex;align-items:center;gap:5px;margin-left:10px;font-size:9.5px;font-weight:800;color:#17C964}.tmLive i{width:7px;height:7px;border-radius:50%;background:#17C964;box-shadow:0 0 8px #17C964;animation:tmPulse 1.6s infinite}.tmLive.hot i{animation:tmPulse .45s infinite;background:#A3E635}@keyframes tmPulse{0%,100%{opacity:1}50%{opacity:.3}}`;document.head.appendChild(st);}
var cur=null,obs=null,btn=null,live=null,pin=true,mt=0;
function boxes(){var r=[];if(!cur)return r;var a=cur.querySelectorAll(`*`);for(var i=0;i<a.length;i++){var e=a[i];if(e.scrollHeight>e.clientHeight+4){var oy=getComputedStyle(e).overflowY;if(oy===`auto`||oy===`scroll`)r.push(e);}}return r;}
function bot(e){return e.scrollHeight-e.clientHeight-e.scrollTop<48;}
function down(){boxes().forEach(function(e){e.scrollTop=e.scrollHeight;});pin=true;if(btn)btn.classList.remove(`on`);}
function sync(){var far=false;boxes().forEach(function(e){if(pin)e.scrollTop=e.scrollHeight;else if(!bot(e))far=true;});if(btn)btn.classList.toggle(`on`,far);}
function mut(){if(live){live.classList.add(`hot`);clearTimeout(mt);mt=setTimeout(function(){live.classList.remove(`hot`);},900);}if(pin)down();sync();}
function go(){var c=find();if(!c)return;css();if(c!==cur){cur=c;pin=true;if(obs)obs.disconnect();obs=new MutationObserver(mut);obs.observe(c,{childList:true,subtree:true,characterData:true});btn=document.createElement(`button`);btn.className=`tmLogDown`;btn.textContent=`вниз`;btn.addEventListener(`click`,function(e){e.stopPropagation();down();});c.appendChild(btn);var hd=c.firstElementChild;if(hd&&!hd.querySelector(`.tmLive`)){live=document.createElement(`span`);live.className=`tmLive`;var d=document.createElement(`i`);live.appendChild(d);live.appendChild(document.createTextNode(`LIVE`));hd.appendChild(live);}c.addEventListener(`scroll`,function(ev){var e=ev.target;if(!e||e===c||!e.clientHeight)return;pin=bot(e);if(btn)btn.classList.toggle(`on`,!pin);},true);setTimeout(down,150);}c.classList.add(`tmLogCard`);if(btn&&btn.parentElement!==c)c.appendChild(btn);sync();}
setInterval(go,1500);setTimeout(go,800);
})();
(function(){
var O=location.origin;try{var cs=document.currentScript;if(cs&&cs.src)O=new URL(cs.src,location.href).origin;}catch(e){}
var OP=[7,14,30,60,90],V=30,box=null,lab=null,busy=0;
function T(e){return (e.textContent||``).replace(/\s+/g,` `).toLowerCase();}
function card(){var a=document.querySelectorAll(`div,section`),b=null;for(var i=0;i<a.length;i++){var t=T(a[i]);if(t.indexOf(`период выгрузки`)>=0&&t.indexOf(`дней`)>=0){if(!b||t.length<T(b).length)b=a[i];}}return b;}
function sel(){var s=document.querySelectorAll(`select`);for(var i=0;i<s.length;i++){var v=[];for(var j=0;j<s[i].options.length;j++)v.push(+s[i].options[j].value);if(OP.every(function(x){return v.indexOf(x)>=0;}))return s[i];}return null;}
function toast(m){var t=document.createElement(`div`);t.textContent=m;t.style.cssText=`position:fixed;left:50%;bottom:26px;transform:translateX(-50%);z-index:10001;padding:10px 18px;border-radius:12px;font:600 13px Segoe UI,sans-serif;color:#fff;background:linear-gradient(135deg,#005BFF,#8B5CF6)`;document.body.appendChild(t);setTimeout(function(){t.style.transition=`.3s`;t.style.opacity=`0`;setTimeout(function(){t.remove();},320);},2400);}
function paint(){if(!box)return;Array.prototype.forEach.call(box.children,function(b){var on=+b.dataset.d===V;b.style.background=on?`linear-gradient(135deg,#005BFF,#8B5CF6)`:`rgba(11,18,32,.7)`;b.style.color=on?`#fff`:`#8FA3C4`;b.style.borderColor=on?`#3D82FF`:`#22334F`;});if(lab)lab.textContent=V+` дней`;}
function set(v){if(busy||v===V)return;var old=V;V=v;paint();busy=1;fetch(O+`/suppliers/api/period`,{method:`POST`,headers:{[`Content-Type`]:`application/json`},body:JSON.stringify({value:v})}).then(function(r){return r.json();}).then(function(d){busy=0;if(!d||!d.ok){V=old;paint();toast(`Не удалось сохранить период`);return;}var s=sel();if(s)s.value=String(v);toast(`Период выгрузки: `+v+` дней`);}).catch(function(){busy=0;V=old;paint();});}
function build(){var c=card();if(!c||document.getElementById(`tmPeriod`))return;var vs=c.querySelectorAll(`*`),lv=null;for(var i=0;i<vs.length;i++){if(!vs[i].children.length&&/^\d+\s*дней/.test((vs[i].textContent||``).trim())){lv=vs[i];break;}}lab=lv;box=document.createElement(`div`);box.id=`tmPeriod`;box.style.cssText=`display:flex;gap:6px;margin-top:10px;flex-wrap:wrap`;OP.forEach(function(d){var b=document.createElement(`button`);b.dataset.d=d;b.textContent=d;b.style.cssText=`flex:1 1 auto;min-width:42px;padding:6px 0;border-radius:9px;border:1px solid #22334F;font:700 12px Consolas,monospace;cursor:pointer;transition:.18s`;b.addEventListener(`click`,function(e){e.stopPropagation();set(d);});box.appendChild(b);});((lv&&lv.parentElement)||c).appendChild(box);paint();}
function load(){fetch(O+`/suppliers/api/period`,{cache:`no-store`}).then(function(r){return r.json();}).then(function(d){if(d&&d.value){V=d.value;paint();}}).catch(function(){var s=sel();if(s)V=+s.value;paint();});}
setInterval(build,2000);setTimeout(function(){build();load();},700);
})();
(function(){
var O=location.origin;try{var cs=document.currentScript;if(cs&&cs.src)O=new URL(cs.src,location.href).origin;}catch(e){}
var M=new Intl.NumberFormat(`ru-RU`,{minimumFractionDigits:2,maximumFractionDigits:2}),I=new Intl.NumberFormat(`ru-RU`);
function cab(){var b=document.querySelectorAll(`button,a`);for(var i=0;i<b.length;i++){var t=(b[i].textContent||``).trim();if((t===`Каб. 2`||t===`Каб.2`)&&/active|selected|current|on/.test(String(b[i].className)))return `2`;}return `1`;}
function host(){var a=document.querySelectorAll(`div,section,aside`),b=null;for(var i=0;i<a.length;i++){var t=a[i].textContent||``;if(t.indexOf(`Скачанные файлы`)>=0&&t.indexOf(`.csv`)>=0){if(!b||t.length<(b.textContent||``).length)b=a[i];}}return b;}
function ensure(){var h=host();if(!h||!h.parentElement)return null;var c=document.getElementById(`ueCard`);if(!c){c=h.cloneNode(false);c.id=`ueCard`;c.style.padding=`16px 18px`;h.parentElement.insertBefore(c,h);}else if(c.nextElementSibling!==h)h.parentElement.insertBefore(c,h);return c;}
function row(l,v,col){var d=document.createElement(`div`);d.style.cssText=`display:flex;justify-content:space-between;gap:10px;font-size:12px;color:#8FA3C4;margin-bottom:6px`;var a=document.createElement(`span`);a.textContent=l;var b=document.createElement(`b`);b.style.cssText=`color:`+col+`;white-space:nowrap;font-family:Consolas,monospace`;b.textContent=v;d.appendChild(a);d.appendChild(b);return d;}
function draw(d){var c=ensure();if(!c)return;var rows=d.rows||[],wc=rows.filter(function(x){return x.cost>0;}),tot=rows.length,cov=tot?Math.round(wc.length/tot*100):0,sum=0,buy=0,by={};wc.forEach(function(x){sum+=x.cost;buy+=(x.qty||0)*x.cost;by[x.supplier]=(by[x.supplier]||0)+x.cost;});var avg=wc.length?sum/wc.length:0,top=Object.keys(by).map(function(k){return{n:k,v:by[k]};}).sort(function(a,b){return b.v-a.v;}).slice(0,3),mx=Math.max.apply(null,[1].concat(top.map(function(x){return x.v;})));c.textContent=``;var hd=document.createElement(`div`);hd.style.cssText=`display:flex;align-items:center;gap:8px;margin-bottom:12px`;var dot=document.createElement(`span`);dot.style.cssText=`width:8px;height:8px;border-radius:2px;background:linear-gradient(135deg,#FFB020,#F91155)`;var ti=document.createElement(`span`);ti.style.cssText=`font-size:11px;letter-spacing:.8px;text-transform:uppercase;font-weight:700;color:#FFB020`;ti.textContent=`Юнит-экономика`;var cs=document.createElement(`span`);cs.style.cssText=`margin-left:auto;font-size:10px;color:#5E7396`;cs.textContent=`.csv`;hd.appendChild(dot);hd.appendChild(ti);hd.appendChild(cs);c.appendChild(hd);c.appendChild(row(`Артикулов с себестоимостью`,I.format(wc.length),`#E8EEF9`));c.appendChild(row(`Средняя себестоимость`,M.format(avg)+` ₽`,`#FFB020`));c.appendChild(row(`Закупка по заявке`,M.format(buy)+` ₽`,`#A3E635`));var bw=document.createElement(`div`);bw.style.cssText=`margin:12px 0 10px`;var bl=document.createElement(`div`);bl.style.cssText=`display:flex;justify-content:space-between;font-size:11px;color:#8FA3C4;margin-bottom:5px`;var bn=document.createElement(`span`);bn.textContent=`Покрытие себестоимостью`;var bp=document.createElement(`b`);bp.style.color=`#A3E635`;bp.textContent=cov+`%`;bl.appendChild(bn);bl.appendChild(bp);var tr=document.createElement(`div`);tr.style.cssText=`height:8px;border-radius:5px;background:#0E1628;border:1px solid #22334F;overflow:hidden`;var fi=document.createElement(`i`);fi.style.cssText=`display:block;height:100%;width:`+cov+`%;background:linear-gradient(90deg,#FFB020,#A3E635);transition:width .6s`;tr.appendChild(fi);var sb=document.createElement(`div`);sb.style.cssText=`margin-top:5px;font-size:10px;color:#5E7396`;sb.textContent=I.format(wc.length)+` из `+I.format(tot)+` артикулов`;bw.appendChild(bl);bw.appendChild(tr);bw.appendChild(sb);c.appendChild(bw);var th=document.createElement(`div`);th.style.cssText=`font-size:10px;letter-spacing:.6px;text-transform:uppercase;color:#5E7396;margin:10px 0 6px`;th.textContent=`Топ поставщиков`;c.appendChild(th);top.forEach(function(x){var w=document.createElement(`div`);w.style.marginBottom=`6px`;var r=document.createElement(`div`);r.style.cssText=`display:flex;justify-content:space-between;gap:8px;font-size:11px;color:#8FA3C4`;var n=document.createElement(`span`);n.style.cssText=`overflow:hidden;text-overflow:ellipsis;white-space:nowrap`;n.textContent=x.n;var v=document.createElement(`b`);v.style.cssText=`color:#E8EEF9;white-space:nowrap`;v.textContent=M.format(x.v)+` ₽`;r.appendChild(n);r.appendChild(v);var t2=document.createElement(`div`);t2.style.cssText=`height:4px;border-radius:3px;background:#0E1628;margin-top:3px;overflow:hidden`;var f2=document.createElement(`i`);f2.style.cssText=`display:block;height:100%;width:`+(x.v/mx*100)+`%;background:linear-gradient(90deg,#FFB020,#F91155)`;t2.appendChild(f2);w.appendChild(r);w.appendChild(t2);c.appendChild(w);});var ft=document.createElement(`div`);ft.style.cssText=`margin-top:10px;font-size:10px;color:#5E7396`;ft.textContent=`ЮЭ_кабинет.csv · обновлено `+new Date().toTimeString().slice(0,5);c.appendChild(ft);}
var last=``,tick=0;
function load(){var c=cab();fetch(O+`/suppliers/api/data?cab=`+c,{cache:`no-store`}).then(function(r){return r.json();}).then(function(d){last=c;draw(d);}).catch(function(){});}
setInterval(function(){tick++;var c=ensure();if(c&&!c.childElementCount)load();if(last!==cab())load();if(tick%20===0)load();},3000);setTimeout(load,1000);
})();
(function(){
var O=location.origin;try{var cs=document.currentScript;if(cs&&cs.src)O=new URL(cs.src,location.href).origin;}catch(e){}
var P=[`#005BFF`,`#22D3EE`,`#A3E635`,`#FFB020`,`#F91155`,`#8B5CF6`,`#FB923C`,`#2DD4BF`],N0=new Intl.NumberFormat(`ru-RU`,{maximumFractionDigits:0}),N2=new Intl.NumberFormat(`ru-RU`,{minimumFractionDigits:2,maximumFractionDigits:2});
function T(e){return (e.textContent||``).replace(/\s+/g,` `).toLowerCase();}
function cab(){var b=document.querySelectorAll(`button,a`);for(var i=0;i<b.length;i++){var t=(b[i].textContent||``).trim();if((t===`Каб. 2`||t===`Каб.2`)&&/active|selected|current|on/.test(String(b[i].className)))return `2`;}return `1`;}
function find(k,x){var a=document.querySelectorAll(`div,section,aside`),b=null;for(var i=0;i<a.length;i++){var t=T(a[i]);if(t.indexOf(k)>=0&&t.indexOf(x)>=0){if(!b||t.length<T(b).length)b=a[i];}}return b;}
function skin(c){if(!c)return;c.style.background=`linear-gradient(158deg,#101C33,#0B1322)`;c.style.border=`1px solid #22334F`;c.style.borderRadius=`18px`;c.style.overflow=`visible`;}
function bars(sum){var a=sum.querySelectorAll(`*`);for(var i=0;i<a.length;i++){var e=a[i];if(!e.style||!e.style.width||!/%$/.test(e.style.width))continue;var c=`#22D3EE`,d=`#005BFF`,n=e;for(var j=0;j<7&&n;j++){var t=T(n);if(t.indexOf(`продаж`)>=0){c=`#A3E635`;d=`#2DD4BF`;break;}if(t.indexOf(`отмен`)>=0){c=`#F91155`;d=`#FFB020`;break;}n=n.parentElement;}e.style.setProperty(`background`,`linear-gradient(90deg,`+c+`,`+d+`)`,`important`);e.style.setProperty(`height`,`9px`,`important`);e.style.setProperty(`border-radius`,`6px`,`important`);var q=e.parentElement;if(q){q.style.setProperty(`background`,`#0B1220`,`important`);q.style.setProperty(`height`,`9px`,`important`);q.style.setProperty(`border-radius`,`6px`,`important`);q.style.setProperty(`overflow`,`hidden`,`important`);}}}
function render(d){var h=document.getElementById(`tmHero`);if(!h)return;var r=d.rows||[],pos=0,un=0,buy=0,by={};r.forEach(function(x){var q=x.qty||0;if(q>0)pos++;un+=q;var b=q*(x.cost||0);buy+=b;if(b>0)by[x.supplier]=(by[x.supplier]||0)+b;});var top=Object.keys(by).map(function(k){return{n:k,v:by[k]};}).sort(function(a,b){return b.v-a.v;}),seg=top.slice(0,7),rest=top.slice(7).reduce(function(a,x){return a+x.v;},0);if(rest>0)seg.push({n:`Прочие`,v:rest});var tot=seg.reduce(function(a,x){return a+x.v;},0)||1;h.textContent=``;var hd=document.createElement(`div`);hd.style.cssText=`display:flex;align-items:center;gap:10px;margin-bottom:14px`;var dt=document.createElement(`i`);dt.style.cssText=`width:9px;height:9px;border-radius:3px;background:linear-gradient(135deg,#005BFF,#22D3EE)`;var tb=document.createElement(`b`);tb.style.cssText=`font-size:12px;letter-spacing:.9px;text-transform:uppercase;color:#E8EEF9`;tb.textContent=`Пульс поставки`;var cb=document.createElement(`span`);cb.style.cssText=`margin-left:auto;font-size:10.5px;color:#5E7396`;cb.textContent=`кабинет `+cab();hd.appendChild(dt);hd.appendChild(tb);hd.appendChild(cb);h.appendChild(hd);var kg=document.createElement(`div`);kg.style.cssText=`display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px`;[[`Артикулов`,N0.format(r.length),`#22D3EE`],[`Позиций`,N0.format(pos),`#A3E635`],[`Штук`,N0.format(un),`#FFB020`],[`Закупка`,N2.format(buy)+` ₽`,`#F91155`]].forEach(function(x){var k=document.createElement(`div`);k.style.cssText=`background:linear-gradient(160deg,rgba(0,91,255,.10),rgba(11,18,32,.6));border:1px solid #22334F;border-radius:14px;padding:12px 14px`;var em=document.createElement(`em`);em.style.cssText=`display:block;font-style:normal;font-size:10px;letter-spacing:.7px;text-transform:uppercase;color:#8FA3C4`;em.textContent=x[0];var b=document.createElement(`b`);b.style.cssText=`display:block;margin-top:6px;font-family:Consolas,monospace;font-size:22px;font-weight:800;color:`+x[2];b.textContent=x[1];k.appendChild(em);k.appendChild(b);kg.appendChild(k);});h.appendChild(kg);var cp=document.createElement(`div`);cp.style.cssText=`display:flex;justify-content:space-between;font-size:10.5px;text-transform:uppercase;color:#5E7396;margin:16px 0 7px`;var c1=document.createElement(`span`);c1.textContent=`Закупка по поставщикам`;var c2=document.createElement(`span`);c2.textContent=seg.length+` групп`;cp.appendChild(c1);cp.appendChild(c2);h.appendChild(cp);var br=document.createElement(`div`);br.style.cssText=`display:flex;gap:2px;height:16px;border-radius:9px;overflow:hidden;background:#0B1220;border:1px solid #1B2A45;padding:2px`;seg.forEach(function(x,i){var e=document.createElement(`i`);e.title=x.n;e.style.cssText=`display:block;height:100%;border-radius:6px;width:`+(x.v/tot*100)+`%;background:linear-gradient(90deg,`+P[i%8]+`,`+P[(i+3)%8]+`)`;br.appendChild(e);});h.appendChild(br);var lg=document.createElement(`div`);lg.style.cssText=`display:flex;flex-wrap:wrap;gap:8px;margin-top:10px`;seg.forEach(function(x,i){var sp=document.createElement(`span`);sp.style.cssText=`display:inline-flex;align-items:center;gap:6px;font-size:11px;color:#8FA3C4;background:rgba(11,18,32,.7);border:1px solid #1B2A45;border-radius:9px;padding:4px 9px`;var dd=document.createElement(`i`);dd.style.cssText=`width:8px;height:8px;border-radius:2px;background:`+P[i%8];sp.appendChild(dd);sp.appendChild(document.createTextNode(x.n+` `));var bb=document.createElement(`b`);bb.style.cssText=`color:#E8EEF9;font-family:Consolas,monospace`;bb.textContent=N0.format(x.v)+` ₽`;sp.appendChild(bb);lg.appendChild(sp);});h.appendChild(lg);}
function size(){var w=document.getElementById(`tmSync`);if(!w)return;if(window.innerWidth<1280){w.style.gridTemplateColumns=`1fr`;w.style.height=`auto`;return;}w.style.gridTemplateColumns=`minmax(0,2.15fr) minmax(290px,1fr)`;w.style.height=Math.max(360,window.innerHeight-w.getBoundingClientRect().top-22)+`px`;}
function load(){fetch(O+`/suppliers/api/data?cab=`+cab(),{cache:`no-store`}).then(function(r){return r.json();}).then(render).catch(function(){});}
function build(){var sum=find(`сводка по данным`,`склад`);if(!sum)return;var par=sum.parentElement,w=document.getElementById(`tmSync`);if(!w||!w.contains(sum)){var log=null,fil=null,ue=null;Array.prototype.forEach.call(par.children,function(c){var t=T(c);if(c.id===`ueCard`)ue=c;else if(t.indexOf(`лог выполнения`)>=0)log=c;else if(t.indexOf(`скачанные файлы`)>=0)fil=c;});w=document.createElement(`div`);w.id=`tmSync`;w.style.cssText=`display:grid;gap:16px;align-items:stretch;grid-column:1/-1;width:100%`;par.insertBefore(w,sum);var m=document.createElement(`div`),rr=document.createElement(`div`);var cs=`display:flex;flex-direction:column;gap:14px;min-width:0;min-height:0;overflow-y:auto;overflow-x:hidden;padding-right:8px`;m.style.cssText=cs;rr.style.cssText=cs;w.appendChild(m);w.appendChild(rr);var h=document.createElement(`div`);h.id=`tmHero`;h.style.cssText=`padding:18px 20px;flex:0 0 auto`;skin(h);m.appendChild(h);m.appendChild(sum);[log,ue,fil].forEach(function(c){if(c)rr.appendChild(c);});[sum,log,ue,fil].forEach(skin);load();}bars(sum);size();}
var lc=``;window.addEventListener(`resize`,size);setInterval(function(){build();if(lc!==cab()){lc=cab();load();}},2500);setTimeout(function(){build();lc=cab();load();},900);
})();
(function(){
var O=location.origin;try{var c=document.currentScript;if(c&&c.src)O=new URL(c.src,location.href).origin;}catch(e){}
var P=[`#005BFF`,`#22D3EE`,`#A3E635`,`#FFB020`,`#F91155`,`#8B5CF6`,`#FB923C`,`#2DD4BF`],N0=new Intl.NumberFormat(`ru-RU`,{maximumFractionDigits:0}),N2=new Intl.NumberFormat(`ru-RU`,{minimumFractionDigits:2,maximumFractionDigits:2}),last=``;
function cab(){var b=document.querySelectorAll(`button,a`);for(var i=0;i<b.length;i++){var t=(b[i].textContent||``).trim();if((t===`Каб. 2`||t===`Каб.2`)&&/active|selected|current|on/.test(String(b[i].className)))return `2`;}return `1`;}
function tmHeroDraw(d){var h=document.getElementById(`tmHero`);if(!h)return;var r=d.rows||[],pos=0,un=0,buy=0,by={};r.forEach(function(x){var q=x.qty||0;if(q>0)pos++;un+=q;var b=q*(x.cost||0);buy+=b;if(b>0)by[x.supplier]=(by[x.supplier]||0)+b;});var top=Object.keys(by).map(function(k){return{n:k,v:by[k]};}).sort(function(a,b){return b.v-a.v;}).slice(0,8),tot=top.reduce(function(a,x){return a+x.v;},0)||1;h.textContent=``;var hd=document.createElement(`div`);hd.style.cssText=`display:flex;align-items:center;gap:10px;margin-bottom:12px`;var tb=document.createElement(`b`);tb.style.cssText=`font-size:12px;letter-spacing:.9px;text-transform:uppercase;color:#E8EEF9`;tb.textContent=`Пульс поставки`;var cb=document.createElement(`span`);cb.style.cssText=`margin-left:auto;font-size:10.5px;color:#5E7396`;cb.textContent=`кабинет `+cab();hd.appendChild(tb);hd.appendChild(cb);h.appendChild(hd);var kg=document.createElement(`div`);kg.style.cssText=`display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px`;[[`Артикулов`,N0.format(r.length),`#22D3EE`],[`Позиций`,N0.format(pos),`#A3E635`],[`Штук`,N0.format(un),`#FFB020`],[`Закупка`,N2.format(buy)+` ₽`,`#F91155`]].forEach(function(x){var k=document.createElement(`div`);k.style.cssText=`background:rgba(0,91,255,.08);border:1px solid #22334F;border-radius:12px;padding:10px 12px`;var e=document.createElement(`em`);e.style.cssText=`display:block;font-style:normal;font-size:10px;text-transform:uppercase;color:#8FA3C4`;e.textContent=x[0];var b=document.createElement(`b`);b.style.cssText=`display:block;margin-top:5px;font-family:Consolas,monospace;font-size:20px;color:`+x[2];b.textContent=x[1];k.appendChild(e);k.appendChild(b);kg.appendChild(k);});h.appendChild(kg);var br=document.createElement(`div`);br.style.cssText=`display:flex;gap:2px;height:14px;border-radius:8px;overflow:hidden;background:#0B1220;border:1px solid #1B2A45;padding:2px;margin-top:14px`;top.forEach(function(x,i){var e=document.createElement(`i`);e.title=x.n;e.style.cssText=`display:block;height:100%;border-radius:5px;width:`+(x.v/tot*100)+`%;background:`+P[i%8];br.appendChild(e);});h.appendChild(br);var lg=document.createElement(`div`);lg.style.cssText=`display:flex;flex-wrap:wrap;gap:7px;margin-top:9px`;top.forEach(function(x,i){var sp=document.createElement(`span`);sp.style.cssText=`display:inline-flex;align-items:center;gap:5px;font-size:10.5px;color:#8FA3C4`;var dd=document.createElement(`i`);dd.style.cssText=`width:7px;height:7px;border-radius:2px;background:`+P[i%8];sp.appendChild(dd);sp.appendChild(document.createTextNode(x.n));lg.appendChild(sp);});h.appendChild(lg);}
function load(){fetch(O+`/suppliers/api/data?cab=`+cab(),{cache:`no-store`}).then(function(r){return r.json();}).then(function(d){last=cab();tmHeroDraw(d);}).catch(function(){});}
setInterval(function(){var h=document.getElementById(`tmHero`);if(h&&!h.childElementCount)load();if(last!==cab())load();},2000);setTimeout(load,1200);
})();
(function(){
var act=null;
function mine(){return document.querySelector(`[data-sup-nav]`);}
function freq(list){var m={};list.forEach(function(n){Array.prototype.forEach.call(n.classList,function(c){m[c]=(m[c]||0)+1;});});return m;}
function fix(){var me=mine();var sp=document.getElementById(`supPanel`);if(!me||!sp||!me.parentElement)return;if(sp.style.display===`none`)return;var sib=Array.prototype.filter.call(me.parentElement.children,function(n){return n.nodeType===1&&n.tagName===me.tagName;});var f=freq(sib);var rare=[];for(var k in f){if(f[k]===1)rare.push(k);}sib.forEach(function(n){if(n===me)return;rare.forEach(function(c){if(n.classList.contains(c)){if(!act)act=c;n.classList.remove(c);}});n.style.background=``;n.style.boxShadow=``;n.style.borderColor=``;n.removeAttribute(`aria-selected`);});if(act)me.classList.add(act);me.setAttribute(`aria-selected`,`true`);if(!act){me.style.background=`linear-gradient(135deg,rgba(0,91,255,.28),rgba(249,17,85,.18))`;me.style.borderRadius=`9px`;}}
document.addEventListener(`click`,function(){setTimeout(fix,60);setTimeout(fix,260);},true);setInterval(fix,900);setTimeout(fix,700);
})();
(function(){
function vis(){var h=window.__sup;if(!h||!h.S)return [];var q=(h.S.search||``).trim().toLowerCase();return h.S.rows.filter(function(r){if(q&&(r.article+` `+r.name+` `+r.supplier).toLowerCase().indexOf(q)<0)return false;if(h.S.sup!==`all`&&r.supplier!==h.S.sup)return false;var e=h.eff(r);if(h.S.onlyPos&&!(e.qty>0))return false;return true;});}
function mk(txt,fn){var b=document.createElement(`button`);b.className=`sup-b`;b.textContent=txt;b.style.cssText=`border:1px solid #2E4368;background:#16233B;color:#E8EEF9;border-radius:10px;padding:8px 13px;font-size:12.5px;font-weight:600;cursor:pointer;white-space:nowrap`;b.addEventListener(`click`,function(e){e.stopPropagation();fn(b);});b.addEventListener(`mouseenter`,function(){b.style.borderColor=`#3D82FF`;});b.addEventListener(`mouseleave`,function(){b.style.borderColor=`#2E4368`;});return b;}
function mount(){var sp=document.getElementById(`supPanel`);if(!sp)return;var bar=sp.querySelector(`.sup-bar`);if(!bar||document.getElementById(`tmSelBtns`))return;var w=document.createElement(`div`);w.id=`tmSelBtns`;w.style.cssText=`display:flex;gap:8px;align-items:center`;var all=mk(`Выделить все`,function(){var h=window.__sup;if(!h)return;vis().forEach(function(r){h.S.sel.add(r.article);});h.render();});var non=mk(`Снять выделение`,function(){var h=window.__sup;if(!h)return;h.S.sel.clear();h.render();});w.appendChild(all);w.appendChild(non);var hint=bar.querySelector(`.sup-hint`);bar.insertBefore(w,hint||null);w._a=all;}
function tick(){mount();var w=document.getElementById(`tmSelBtns`);var h=window.__sup;if(w&&h&&w._a){var n=h.S.sel.size;w._a.textContent=n?(`Выделить все (`+n+`)`):`Выделить все`;}}
setInterval(tick,1200);setTimeout(tick,900);
})();
"""


# ══════════════════════════════════════════════════════════════════════════════
#  УСТАНОВЩИК
# ══════════════════════════════════════════════════════════════════════════════
STAMP = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
SKIP_DIRS = {"__pycache__", "ozon_data", "labels", "reports", ".git", "node_modules",
             "help", "debug_Кабинет_1_Основной", "debug_Кабинет_2", "venv", ".venv", "site-packages"}
TAG_REL = '<script src="/suppliers/module.js" defer></script>'
TAG_ABS = '<script src="' + SIDE_URL + '/suppliers/module.js" defer></script>'


def _backup(p):
    d = p + ".bak_" + STAMP
    shutil.copy2(p, d)
    return d


def _py_files():
    out = []
    for root, dirs, files in os.walk(BASE_DIR):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            if f.endswith((".py", ".pyw")) and f != SELF_NAME:
                p = os.path.join(root, f)
                try:
                    out.append((p, open(p, encoding="utf-8", errors="ignore").read()))
                except Exception:
                    pass
    return out


def _detect():
    cands = []
    for p, s in _py_files():
        kind, score = None, 0
        if re.search(r"=\s*Flask\s*\(", s):
            kind, score = "flask", 40
        elif re.search(r"=\s*FastAPI\s*\(", s):
            kind, score = "fastapi", 40
        elif re.search(r"web\.Application\s*\(", s) and "aiohttp" in s:
            kind, score = "aiohttp", 40
        elif re.search(r"=\s*Bottle\s*\(", s):
            kind, score = "bottle", 40
        elif re.search(r"BaseHTTPRequestHandler|SimpleHTTPRequestHandler", s) and "def do_GET" in s:
            kind, score = "httpserver", 40
        if not kind:
            continue
        score += len(re.findall(r"self\.path\s*==|@\w+\.(route|get|post)\(", s))
        if "serve_forever(" in s or "app.run(" in s or "uvicorn.run(" in s:
            score += 15
        cands.append((score, kind, p, s))
    cands.sort(key=lambda x: -x[0])
    return cands


def _indent_after(src, pos):
    nl = src.find("\n", pos)
    if nl < 0:
        return "    "
    m = re.match(r"[ \t]*", src[nl + 1:])
    return m.group(0) if m.group(0) else "    "


def _patch_flask(src, path):
    m = re.search(r"^([ \t]*)(\w+)\s*=\s*Flask\s*\(", src, re.M)
    if not m:
        return None
    i = src.index("(", m.start()); depth, j, qc = 0, i, None
    while j < len(src):
        c = src[j]
        if qc:
            if c == "\\":
                j += 2; continue
            if c == qc:
                qc = None
        elif c in "\"'":
            qc = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                break
        j += 1
    eol = src.find("\n", j); eol = len(src) if eol < 0 else eol
    ind, var = m.group(1), m.group(2)
    inj = ("\n" + ind + "import sys as _sup_sys\n"
           + ind + "_sup_sys.path.insert(0, r\"" + BASE_DIR + "\")\n"
           + ind + "from supplier_orders import supplier_bp as _sup_bp\n"
           + ind + "if _sup_bp is not None: " + var + ".register_blueprint(_sup_bp)\n")
    return src[:eol] + inj + src[eol:]


def _patch_httpserver(src, path):
    cls = re.search(r"^([ \t]*)class\s+(\w+)\s*\([^)]*(?:BaseHTTPRequestHandler|SimpleHTTPRequestHandler)[^)]*\)\s*:", src, re.M)
    if not cls:
        return None
    cname = cls.group(2)
    out = src
    hooked = False
    for meth in ("do_GET", "do_POST", "do_OPTIONS", "do_HEAD"):
        m = re.search(r"^([ \t]*)def\s+" + meth + r"\s*\([^\n]*\)\s*:\s*\n", out, re.M)
        if not m:
            continue
        body_ind = _indent_after(out, m.end() - 1)
        if len(body_ind) <= len(m.group(1)):
            body_ind = m.group(1) + "    "
        inj = (body_ind + "import sys as _sup_sys\n"
               + body_ind + "_sup_sys.path.insert(0, r\"" + BASE_DIR + "\")\n"
               + body_ind + "from supplier_orders import handle_http as _sup_h\n"
               + body_ind + "if _sup_h(self): return\n")
        out = out[:m.end()] + inj + out[m.end():]
        hooked = True
    if not hooked:
        return None
    # гарантируем do_POST / do_OPTIONS
    tail = ("\n\n# --- TRADEMART: Заявки поставщикам ---\n"
            "import sys as _sup_sys\n_sup_sys.path.insert(0, r\"" + BASE_DIR + "\")\n"
            "from supplier_orders import handle_http as _sup_h\n"
            "def _sup_dispatch(self):\n"
            "    if not _sup_h(self):\n"
            "        self.send_response(404); self.send_header('Content-Length','0'); self.end_headers()\n"
            "for _m in ('do_POST', 'do_OPTIONS'):\n"
            "    if not hasattr(" + cname + ", _m): setattr(" + cname + ", _m, _sup_dispatch)\n")
    lines = out.split("\n")
    ci = None
    for i, l in enumerate(lines):
        if re.match(r"^[ \t]*class\s+" + cname + r"\s*\(", l):
            ci = i; break
    if ci is None:
        return out + tail
    cind = len(re.match(r"[ \t]*", lines[ci]).group(0))
    end = len(lines)
    for k in range(ci + 1, len(lines)):
        l = lines[k]
        if not l.strip() or l.lstrip().startswith("#"):
            continue
        if len(re.match(r"[ \t]*", l).group(0)) <= cind:
            end = k; break
    return "\n".join(lines[:end]) + tail + "\n" + "\n".join(lines[end:])


def _patch_simple(src, marker, inj_lines):
    m = re.search(marker, src, re.M)
    if not m:
        return None
    i = src.index("(", m.start()); depth, j, qc = 0, i, None
    while j < len(src):
        c = src[j]
        if qc:
            if c == "\\":
                j += 2; continue
            if c == qc:
                qc = None
        elif c in "\"'":
            qc = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                break
        j += 1
    eol = src.find("\n", j); eol = len(src) if eol < 0 else eol
    ind, var = m.group(1), m.group(2)
    inj = "\n" + ind + "import sys as _sup_sys\n" + ind + "_sup_sys.path.insert(0, r\"" + BASE_DIR + "\")\n"
    inj += "".join(ind + l.replace("{APP}", var) + "\n" for l in inj_lines)
    return src[:eol] + inj + src[eol:]


def _find_index():
    best = None
    for root, dirs, files in os.walk(BASE_DIR):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            if f != "index.html":
                continue
            p = os.path.join(root, f)
            try:
                s = open(p, encoding="utf-8", errors="ignore").read()
            except Exception:
                continue
            if "Проблемы" in s and "TRADEMART" in s.upper():
                return p, s
            if best is None and "Проблемы" in s:
                best = (p, s)
    return best if best else (None, None)


def _set_tag(html, tag):
    html = re.sub(r'[ \t]*<script[^>]*src="[^"]*/suppliers/module\.js"[^>]*>\s*</script>\s*', "", html, flags=re.I)
    m = re.search(r"</body\s*>", html, re.I)
    return (html[:m.start()] + "  " + tag + "\n" + html[m.start():]) if m else html + "\n" + tag + "\n"


def _write_side_launchers():
    bat = os.path.join(BASE_DIR, "start_supplier_tab.bat")
    vbs = os.path.join(BASE_DIR, "start_supplier_tab.vbs")
    py = sys.executable or "python"
    open(bat, "w", encoding="cp1251", errors="replace").write(
        "@echo off\r\nchcp 65001 >nul\r\ncd /d \"" + BASE_DIR + "\"\r\n"
        "\"" + py + "\" supplier_orders.py --serve\r\npause\r\n")
    open(vbs, "w", encoding="cp1251", errors="replace").write(
        'Set s = CreateObject("WScript.Shell")\r\n'
        's.CurrentDirectory = "' + BASE_DIR + '"\r\n'
        's.Run """"' + py + '"" supplier_orders.py --serve", 0, False\r\n')
    startup = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup")
    if os.path.isdir(startup):
        try:
            shutil.copy2(vbs, os.path.join(startup, "tradeMart_supplier_tab.vbs"))
        except Exception:
            pass
    try:
        subprocess.Popen([py, os.path.join(BASE_DIR, SELF_NAME), "--serve"],
                         cwd=BASE_DIR, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass
    return bat, vbs


def _install():
    print("=" * 70)
    print("  TRADEMART · установка вкладки «Заявки поставщикам»")
    print("=" * 70)
    changed, mode = [], None
    cands = _detect()
    if cands:
        print("\n[1] Найденные серверы:")
        for sc, kind, p, _ in cands[:5]:
            print("    %-11s %s  (вес %d)" % (kind, os.path.relpath(p, BASE_DIR), sc))
        sc, kind, path, src = cands[0]
        if "supplier_orders" in src:
            print("    обработчик уже подключён — пропускаю")
            mode = "same"
        else:
            new = None
            if kind == "flask":
                new = _patch_flask(src, path)
            elif kind == "httpserver":
                new = _patch_httpserver(src, path)
            elif kind == "fastapi":
                new = _patch_simple(src, r"^([ \t]*)(\w+)\s*=\s*FastAPI\s*\(",
                                    ["{APP}.mount('/suppliers', __import__('supplier_orders').asgi_app)"])
            elif kind == "aiohttp":
                new = _patch_simple(src, r"^([ \t]*)(\w+)\s*=\s*web\.Application\s*\(",
                                    ["__import__('supplier_orders').attach_aiohttp({APP})"])
            elif kind == "bottle":
                new = _patch_simple(src, r"^([ \t]*)(\w+)\s*=\s*Bottle\s*\(",
                                    ["{APP}.mount('/suppliers', __import__('supplier_orders').bottle_app())"])
            if new:
                try:
                    compile(new, path, "exec")
                except SyntaxError as e:
                    print("    [!] правка ломает синтаксис (" + str(e.msg) + ") — файл НЕ изменён")
                else:
                    changed.append(_backup(path))
                    open(path, "w", encoding="utf-8").write(new)
                    print("    ✓ обработчик подключён к " + os.path.relpath(path, BASE_DIR))
                    mode = "same"
    if mode is None:
        print("\n[1] Сервер программы не распознан → включаю автономный сервис " + SIDE_URL)
        bat, vbs = _write_side_launchers()
        print("    ✓ сервис запущен, ярлык автозапуска добавлен")
        print("    запуск вручную: " + os.path.basename(bat))
        mode = "side"

    idx, html = _find_index()
    if idx:
        print("\n[2] Интерфейс: " + os.path.relpath(idx, BASE_DIR))
        tag = TAG_REL if mode == "same" else TAG_ABS
        new = _set_tag(html, tag)
        if new != html:
            changed.append(_backup(idx))
            open(idx, "w", encoding="utf-8").write(new)
        print("    ✓ подключено: " + tag)
    else:
        print("\n[2] index.html не найден — добавьте перед </body>:")
        print("    " + (TAG_REL if mode == "same" else TAG_ABS))

    print("\n[3] Данные:")
    for cab, d, ue in (("1", "Кабинет_1_Основной", "ЮЭ_1кабинет.csv"), ("2", "Кабинет_2", "ЮЭ_2кабинет.csv")):
        p = os.path.join(OZON_DATA, d)
        print("    Кабинет %s: %s — %s | Otchet_Postavka.csv — %s" % (
            cab, ue, "есть" if os.path.exists(os.path.join(p, ue)) else "НЕТ",
            "есть" if os.path.exists(os.path.join(p, "Otchet_Postavka.csv")) else "НЕТ"))

    print("\n" + "=" * 70)
    if mode == "same":
        print("  ГОТОВО. Перезапустите сервер программы и нажмите Ctrl+F5.")
    else:
        print("  ГОТОВО. Сервис уже работает — просто нажмите Ctrl+F5 в браузере.")
        print("  Проверка сервиса: " + SIDE_URL + "/suppliers/")
    print("  Вкладка появится в меню сразу после «Проблемы».")
    if changed:
        print("\n  Резервные копии:")
        for c in changed:
            print("   " + c)
    print("=" * 70)


def _status():
    print("Папка проекта: " + BASE_DIR)
    c = _detect()
    print("Серверы: " + (", ".join("%s → %s" % (k, os.path.relpath(p, BASE_DIR)) for _, k, p, _ in c[:5]) or "не найдены"))
    idx, html = _find_index()
    print("index.html: " + (os.path.relpath(idx, BASE_DIR) if idx else "не найден"))
    if html:
        m = re.search(r'<script[^>]*src="([^"]*/suppliers/module\.js)"', html)
        print("Тег модуля: " + (m.group(1) if m else "НЕ подключён"))
    try:
        import urllib.request
        with urllib.request.urlopen(SIDE_URL + "/suppliers/api/data?cab=1", timeout=3) as r:
            d = json.loads(r.read().decode())
        print("Автономный сервис: РАБОТАЕТ · артикулов " + str(len(d.get("rows", []))))
    except Exception as e:
        print("Автономный сервис: не отвечает (" + type(e).__name__ + ")")


def bottle_app():
    import bottle
    app = bottle.Bottle()

    @app.route("/<path:path>", method=["GET", "POST", "OPTIONS"])
    def _r(path):
        res = core(bottle.request.method, "/" + path, dict(bottle.request.query), bottle.request.body.read())
        if res is None:
            return bottle.HTTPResponse(status=404, body="not found")
        st, hd, bl = res
        return bottle.HTTPResponse(status=st, body=bl, headers=hd)
    return app


if __name__ == "__main__":
    if "--install" in sys.argv:
        _install()
    elif "--status" in sys.argv:
        _status()
    else:
        serve()