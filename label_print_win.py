import ctypes
from ctypes import wintypes as T
V=ctypes.c_void_p
g=ctypes.WinDLL("gdi32",use_last_error=True)
u=ctypes.WinDLL("user32",use_last_error=True)
sp=ctypes.WinDLL("winspool.drv",use_last_error=True)
g.CreateDCW.restype=V
g.CreateFontW.restype=V
g.CreateSolidBrush.restype=V
g.SelectObject.restype=V
g.SelectObject.argtypes=[V,V]
g.DeleteObject.argtypes=[V]
g.DeleteDC.argtypes=[V]
g.StartDocW.argtypes=[V,V]
g.ResetDCW.argtypes=[V,V]
g.StartPage.argtypes=[V]
g.EndPage.argtypes=[V]
g.EndDoc.argtypes=[V]
g.AbortDoc.argtypes=[V]
g.SetBkMode.argtypes=[V,ctypes.c_int]
g.SetTextColor.argtypes=[V,T.DWORD]
g.GetDeviceCaps.argtypes=[V,ctypes.c_int]
u.FillRect.argtypes=[V,ctypes.POINTER(T.RECT),V]
u.DrawTextW.argtypes=[V,T.LPCWSTR,ctypes.c_int,ctypes.POINTER(T.RECT),T.UINT]
sp.DocumentPropertiesW.restype=ctypes.c_long
W_MM=43.0
H_MM=25.0
PAT="212222,222122,222221,121223,121322,131222,122213,122312,132212,221213,221312,231212,112232,122132,122231,113222,123122,123221,223211,221132,221231,213212,223112,312131,311222,321122,321221,312212,322112,322211,212123,212321,232121,111323,131123,131321,112313,132113,132311,211313,231113,231311,112133,112331,132131,113123,113321,133121,313121,211331,231131,213113,213311,213131,311123,311321,331121,312113,312311,332111,314111,221411,431111,111224,111422,121124,121421,141122,141221,112214,112412,122114,122411,142112,142211,241211,221114,413111,241112,134111,111242,121142,121241,114212,124112,124211,411212,421112,421211,212141,214121,412121,111143,111341,131141,114113,114311,411113,411311,113141,114131,311141,411131,211412,211214,211232,2331112".split(",")
def c128(v):
    a=[104]
    for ch in v:
        c=ord(ch); a.append(c-32 if 32<=c<=126 else 0)
    t=104
    for i in range(1,len(a)): t+=a[i]*i
    a.append(t%103); a.append(106)
    return "".join(PAT[x] for x in a)
class PI4(ctypes.Structure):
    _fields_=[("n",T.LPWSTR),("s",T.LPWSTR),("a",T.DWORD)]
class DI(ctypes.Structure):
    _fields_=[("cbSize",ctypes.c_int),("doc",T.LPCWSTR),("out",T.LPCWSTR),("typ",T.LPCWSTR),("fl",T.DWORD)]
def default():
    b=ctypes.create_unicode_buffer(512); n=T.DWORD(512)
    return b.value if sp.GetDefaultPrinterW(b,ctypes.byref(n)) else ""
def printers():
    need=T.DWORD(0); ret=T.DWORD(0)
    sp.EnumPrintersW(6,None,4,None,0,ctypes.byref(need),ctypes.byref(ret))
    if not need.value: return []
    buf=(ctypes.c_ubyte*need.value)()
    if not sp.EnumPrintersW(6,None,4,buf,need.value,ctypes.byref(need),ctypes.byref(ret)): return []
    a=ctypes.cast(buf,ctypes.POINTER(PI4))
    return [a[i].n for i in range(ret.value)]
def is_pdf(pn):
    t=(pn or "").lower()
    return ("pdf" in t) or ("xps" in t) or ("onenote" in t) or ("fax" in t)
class DM(ctypes.Structure):
    _fields_=[("dev",ctypes.c_wchar*32),("spec",T.WORD),("drv",T.WORD),("size",T.WORD),("extra",T.WORD),("fields",T.DWORD),("orient",ctypes.c_short),("paper",ctypes.c_short),("plen",ctypes.c_short),("pwid",ctypes.c_short),("scale",ctypes.c_short),("copies",ctypes.c_short),("src",ctypes.c_short),("qual",ctypes.c_short),("color",ctypes.c_short),("duplex",ctypes.c_short),("yres",ctypes.c_short),("tt",ctypes.c_short),("collate",ctypes.c_short),("form",ctypes.c_wchar*32),("logpix",T.WORD),("bpp",T.DWORD),("pw",T.DWORD),("ph",T.DWORD),("dfl",T.DWORD),("dfreq",T.DWORD),("icm",T.DWORD),("intent",T.DWORD),("media",T.DWORD),("dither",T.DWORD),("r1",T.DWORD),("r2",T.DWORD),("panw",T.DWORD),("panh",T.DWORD)]
def _txt(hdc,t,x,y,w,h,pt,dpi,bold=False,center=False,wrap=False):
    f=g.CreateFontW(-int(round(pt*dpi/72.0)),0,0,0,700 if bold else 400,0,0,0,204,0,0,0,0,"Arial")
    o=g.SelectObject(hdc,f)
    r=T.RECT(int(x),int(y),int(x+w),int(y+h))
    fl=0x800|(0x10 if wrap else 0x24)|(0x1 if center else 0)|(0 if wrap else 0x8000)
    u.DrawTextW(hdc,t,-1,ctypes.byref(r),fl)
    g.SelectObject(hdc,o); g.DeleteObject(f)
def _fit(hdc,t,x,y,w,h,ptmax,ptmin,dpi):
    pt=ptmax
    while pt>ptmin:
        f=g.CreateFontW(-int(round(pt*dpi/72.0)),0,0,0,400,0,0,0,204,0,0,0,0,"Arial")
        o=g.SelectObject(hdc,f)
        r=T.RECT(int(x),int(y),int(x+w),int(y+h))
        u.DrawTextW(hdc,t,-1,ctypes.byref(r),0xC10)
        need=r.bottom-int(y)
        g.SelectObject(hdc,o); g.DeleteObject(f)
        if need<=int(h): break
        pt-=0.3
    _txt(hdc,t,x,y,w,h,pt,dpi,False,False,True)
def add_form(pn):
    try:
        class FI(ctypes.Structure):
            _fields_=[("Flags",T.DWORD),("pName",T.LPWSTR),("Size",T.SIZE),("Area",T.RECT)]
        hp=V()
        if not sp.OpenPrinterW(pn,ctypes.byref(hp),None): return False
        fi=FI(); fi.Flags=1; fi.pName="TM 43x25"
        fi.Size.cx=int(W_MM*1000); fi.Size.cy=int(H_MM*1000)
        fi.Area.left=0; fi.Area.top=0; fi.Area.right=int(W_MM*1000); fi.Area.bottom=int(H_MM*1000)
        sp.AddFormW.argtypes=[V,T.DWORD,ctypes.c_void_p]
        r=sp.AddFormW(hp,1,ctypes.byref(fi))
        sp.ClosePrinter(hp)
        return bool(r)
    except Exception:
        return False
def print_label(bc,art="",name="",copies=1,printer=None):
    if not bc: return {"ok":False,"error":"Нет штрихкода"}
    pn=printer or default()
    if not pn: return {"ok":False,"error":"Принтер не найден"}
    hp=V(); dm=None
    if sp.OpenPrinterW(pn,ctypes.byref(hp),None):
        n=sp.DocumentPropertiesW(None,hp,pn,None,None,0)
        if n>0:
            buf=(ctypes.c_ubyte*n)()
            if sp.DocumentPropertiesW(None,hp,pn,buf,None,2)>0:
                add_form(pn)
                d=ctypes.cast(buf,ctypes.POINTER(DM)).contents
                d.fields|=0x1000F; d.orient=1; d.paper=256
                d.pwid=int(W_MM*10); d.plen=int(H_MM*10); d.copies=1
                d.form="TM 43x25"
                sp.DocumentPropertiesW(None,hp,pn,buf,buf,10)
                dm=buf
        sp.ClosePrinter(hp)
    hdc=g.CreateDCW("WINSPOOL",pn,None,dm)
    if not hdc: return {"ok":False,"error":"Принтер недоступен"}
    try:
        dx=g.GetDeviceCaps(hdc,88) or 203
        dy=g.GetDeviceCaps(hdc,90) or 203
        pw=int(W_MM/25.4*dx); ph=int(H_MM/25.4*dy)
        di=DI(); di.cbSize=ctypes.sizeof(DI); di.doc="TRADEMART"
        if g.StartDocW(hdc,ctypes.byref(di))<=0: return {"ok":False,"error":"Задание не создано"}
        wb=g.CreateSolidBrush(0xFFFFFF); bb=g.CreateSolidBrush(0)
        bits=c128(bc); tot=sum(int(c) for c in bits) or 1
        bx=int(1.5/25.4*dx); by=int(3.9/25.4*dy)
        bw=int(40.0/25.4*dx); bh=int(10.2/25.4*dy)
        un=bw/float(tot); n=max(1,min(2000,int(copies)))
        for _ in range(n):
            g.StartPage(hdc)
            r=T.RECT(0,0,pw,ph); u.FillRect(hdc,ctypes.byref(r),wb)
            x=float(bx)
            for i,ch in enumerate(bits):
                w=float(ch)*un
                if i%2==0:
                    x0=int(round(x)); x1=int(round(x+w))
                    if x1<=x0: x1=x0+1
                    rr=T.RECT(x0,by,x1,by+bh); u.FillRect(hdc,ctypes.byref(rr),bb)
                x+=w
            g.SetBkMode(hdc,1); g.SetTextColor(hdc,0)
            _txt(hdc,bc,bx,int(0.4/25.4*dy),bw,int(3.2/25.4*dy),8.5,dy,True,False)
            _txt(hdc,art,bx,int(14.4/25.4*dy),bw,int(2.8/25.4*dy),7.5,dy,False,False)
            _fit(hdc,name,bx,int(17.4/25.4*dy),bw,int(7.2/25.4*dy),6.4,4.2,dy)
            g.EndPage(hdc)
        g.EndDoc(hdc)
        g.DeleteObject(wb); g.DeleteObject(bb)
        return {"ok":True,"copies":n,"printer":pn,"barcode":bc,"page":[round(pw/dx*25.4,1),round(ph/dy*25.4,1)]}
    except Exception as e:
        try: g.AbortDoc(hdc)
        except Exception: pass
        return {"ok":False,"error":str(e)[:120]}
    finally:
        g.DeleteDC(hdc)
