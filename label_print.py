import base64 as _b64
C128 = "212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 113222 123122 123221 223211 221132 221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 231113 231311 112133 112331 132131 113123 113321 133121 313121 211331 231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 114131 311141 411131 211412 211214 211232 2331112".split()
def _seq(t):
    v=[104]+[max(0,min(94,ord(c)-32)) for c in str(t)]
    s=104+sum((i+1)*x for i,x in enumerate(v[1:]))
    return v+[s-103*(s//103),106]
def build(mp,art,nm,qty):
    code=mp.get(art,"")
    try: n=max(1,min(5000,int(qty or 1)))
    except Exception: n=1
    def esc(t): return str(t).replace("&","&amp;").replace("<","&lt;").replace(">","&gt;").replace("'","&amp;apos;")
    P=["<rect x='0' y='0' width='43' height='25' fill='#ffffff'/>"]
    P.append("<text x='1.5' y='2.7' font-family='Arial' font-size='1.5' fill='#000'>"+esc(nm[:46] or art)+"</text>")
    if code:
        w="".join(C128[v] for v in _seq(code)); T=sum(int(c) for c in w) or 1; mw=40.0/T; x=1.5
        for i,ch in enumerate(w):
            k=int(ch)
            if i%2==0: P.append("<rect x='"+format(x,'.4f')+"' y='4' width='"+format(k*mw,'.4f')+"' height='11' fill='#000'/>")
            x+=k*mw
        P.append("<text x='21.5' y='17.8' text-anchor='middle' font-family='Arial' font-size='2.2' fill='#000'>"+esc(code)+"</text>")
    else:
        P.append("<text x='21.5' y='10' text-anchor='middle' font-family='Arial' font-size='2' fill='#c00'>Штрихкод не найден</text>")
    P.append("<text x='21.5' y='20.8' text-anchor='middle' font-family='Arial' font-size='1.5' fill='#000'>"+esc(art)+"</text>")
    svg="<svg xmlns='http://www.w3.org/2000/svg' width='43mm' height='25mm' viewBox='0 0 43 25'>"+"".join(P)+"</svg>"
    b=_b64.b64encode(svg.encode("utf-8")).decode()
    ui="<div class='ui' style='position:fixed;top:0;left:0;right:0;background:#0B1220;color:#E8EEF9;font:13px Segoe UI,Arial,sans-serif;padding:10px 14px;display:flex;align-items:center;gap:12px;flex-wrap:wrap;z-index:9'><span>Артикул <b style='color:#22D3EE'>"+esc(art)+"</b></span><span>Копий</span><input type='number' min='1' value='"+str(n)+"' style='width:90px;background:#16233B;border:1px solid #2E4368;border-radius:7px;color:#fff;font:700 15px Consolas,monospace;padding:6px 8px;text-align:center'><button onclick='window.print()' style='background:#005BFF;border:0;color:#fff;border-radius:9px;padding:9px 20px;font-weight:700;cursor:pointer'>Печать</button><i style='color:#8FA3C4;font-size:11px;font-style:normal'>Поля - Нет, масштаб 100, копии - "+str(n)+"</i></div>"
    css="<style>@page{size:43mm 25mm;margin:0}html,body{margin:0;padding:0}img.lb{width:43mm;height:25mm;display:block}@media screen{body{padding-top:56px;background:#0E1628}img.lb{margin:16px auto;box-shadow:0 12px 34px rgba(0,0,0,.55)}}@media print{.ui{display:none!important}img.lb{margin:0;box-shadow:none}}</style>"
    return "<!DOCTYPE html><html lang='ru'><head><meta charset='utf-8'><title>"+esc(art)+"</title>"+css+"</head><body>"+ui+"<img class='lb' src='data:image/svg+xml;base64,"+b+"' style='width:43mm;height:25mm;display:block'><script>window.onload=function(){setTimeout(function(){window.print()},400)}</script></body></html>"
