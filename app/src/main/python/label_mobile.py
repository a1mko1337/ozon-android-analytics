
import io
from PIL import Image, ImageDraw, ImageFont
C128 = "212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 113222 123122 123221 223211 221132 221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 231113 231311 112133 112331 132131 113123 113321 133121 313121 211331 231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 114131 311141 411131 211412 211214 211232 2331112".split()
W_MM, H_MM = 43.0, 25.0
FONT = "/system/fonts/Roboto-Regular.ttf"
def _seq(t):
    v = [104] + [max(0, min(94, ord(c) - 32)) for c in str(t)]
    s = 104 + sum((i + 1) * x for i, x in enumerate(v[1:]))
    return v + [s - 103 * (s // 103), 106]
def _img(bc, art, name, dpi=300):
    w = int(W_MM / 25.4 * dpi); h = int(H_MM / 25.4 * dpi)
    im = Image.new("RGB", (w, h), "white"); d = ImageDraw.Draw(im)
    mm = dpi / 25.4
    if bc:
        bits = "".join(C128[v] for v in _seq(bc))
        tot = sum(int(c) for c in bits) or 1
        un = (40 * mm) / tot; x = 1.5 * mm
        for i, ch in enumerate(bits):
            kw = int(ch) * un
            if i % 2 == 0:
                d.rectangle([x, 3.9 * mm, x + kw, 14.1 * mm], fill="black")
            x += kw
        f = ImageFont.truetype(FONT, int(3.0 * mm))
        d.text((1.5 * mm, 0.4 * mm), str(bc), font=f, fill="black")
    f2 = ImageFont.truetype(FONT, int(2.4 * mm))
    d.text((1.5 * mm, 14.4 * mm), str(art), font=f2, fill="black")
    f3 = ImageFont.truetype(FONT, int(2.0 * mm))
    d.text((1.5 * mm, 17.4 * mm), str(name)[:60], font=f3, fill="black")
    return im
def pdf(bc, art, name, copies=1, dpi=300):
    n = max(1, min(500, int(copies)))
    imgs = [_img(bc, art, name, dpi) for _ in range(n)]
    buf = io.BytesIO()
    imgs[0].save(buf, "PDF", save_all=True, append_images=imgs[1:], resolution=dpi)
    return buf.getvalue()
def raster(bc, art, name, dpi=300):
    im = _img(bc, art, name, dpi)
    return im.width, im.height, im.tobytes()
