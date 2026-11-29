import io as _io
C128 = "212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 113222 123122 123221 223211 221132 221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 231113 231311 112133 112331 132131 113123 113321 133121 313121 211331 231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 114131 311141 411131 211412 211214 211232 2331112".split()
MM = 72.0 / 25.4
def _seq(t):
    v = [104] + [max(0, min(94, ord(c) - 32)) for c in str(t)]
    s = 104 + sum((i + 1) * x for i, x in enumerate(v[1:]))
    return v + [s - 103 * (s // 103), 106]
def _esc(t):
    return str(t).replace(chr(92), chr(92) * 2).replace("(", chr(92) + "(").replace(")", chr(92) + ")")
def build(code, art, n):
    W, H = 43 * MM, 25 * MM
    c = []
    c.append("1 1 1 rg 0 0 %.2f %.2f re f" % (W, H))
    if code:
        w = "".join(C128[v] for v in _seq(code))
        tot = sum(int(ch) for ch in w) or 1
        mw = (40 * MM) / tot
        x = 1.5 * MM
        c.append("0 0 0 rg")
        for i, ch in enumerate(w):
            k = int(ch)
            if i % 2 == 0:
                c.append("%.3f %.3f %.3f %.3f re f" % (x, 9 * MM, k * mw, 11 * MM))
            x += k * mw
        c.append("BT /F1 7 Tf 0 0 0 rg 1 0 0 1 %.2f %.2f Tm (%s) Tj ET" % (W / 2 - len(code) * 2.1, 5.5 * MM, _esc(code)))
    c.append("BT /F1 5 Tf 0 0 0 rg 1 0 0 1 %.2f %.2f Tm (%s) Tj ET" % (W / 2 - len(art) * 1.5, 2.5 * MM, _esc(art)))
    stream = "\n".join(c).encode("latin-1", "replace")
    objs = []
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join("%d 0 R" % (4 + i * 2) for i in range(n))
    objs.append(("<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, n)).encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i in range(n):
        objs.append(("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] /Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (W, H, 5 + i * 2)).encode())
        objs.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    out = _io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offs = []
    for i, o in enumerate(objs):
        offs.append(out.tell())
        out.write(str(i + 1).encode() + b" 0 obj\n" + o + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 " + str(len(objs) + 1).encode() + b"\n0000000000 65535 f \n")
    for off in offs:
        out.write(("%010d 00000 n \n" % off).encode())
    out.write(b"trailer\n<< /Size " + str(len(objs) + 1).encode() + b" /Root 1 0 R >>\nstartxref\n" + str(xref).encode() + b"\n%%EOF")
    return out.getvalue()
