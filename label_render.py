import ctypes, zlib
from label_print_win import c128, _txt, _fit, g, u, T, V, W_MM, H_MM
g.CreateCompatibleDC.restype=V
g.CreateCompatibleDC.argtypes=[V]
g.CreateDIBSection.restype=V
g.CreateDIBSection.argtypes=[V,ctypes.c_void_p,T.UINT,ctypes.POINTER(V),V,T.DWORD]
u.GetDC.restype=V
u.GetDC.argtypes=[V]
u.ReleaseDC.argtypes=[V,V]
class BMI(ctypes.Structure):
    _fields_=[("a",T.DWORD),("w",T.LONG),("h",T.LONG),("p",T.WORD),("b",T.WORD),("c",T.DWORD),("s",T.DWORD),("x",T.LONG),("y",T.LONG),("u",T.DWORD),("i",T.DWORD)]
def draw(hdc,dx,dy,bc,art,name):
    pw=int(W_MM/25.4*dx); ph=int(H_MM/25.4*dy)
    wb=g.CreateSolidBrush(0xFFFFFF); bb=g.CreateSolidBrush(0)
    r=T.RECT(0,0,pw,ph); u.FillRect(hdc,ctypes.byref(r),wb)
    bits=c128(bc); tot=sum(int(c) for c in bits) or 1
    bx=int(1.5/25.4*dx); by=int(3.9/25.4*dy)
    bw=int(40.0/25.4*dx); bh=int(10.2/25.4*dy)
    un=bw/float(tot); x=float(bx)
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
    g.DeleteObject(wb); g.DeleteObject(bb)
def raster(bc,art,name,dpi=300):
    w=int(W_MM/25.4*dpi); h=int(H_MM/25.4*dpi)
    sdc=u.GetDC(None); mdc=g.CreateCompatibleDC(sdc)
    bi=BMI(); bi.a=ctypes.sizeof(BMI); bi.w=w; bi.h=-h; bi.p=1; bi.b=24
    ptr=V()
    hb=g.CreateDIBSection(mdc,ctypes.byref(bi),0,ctypes.byref(ptr),None,0)
    old=g.SelectObject(mdc,hb)
    draw(mdc,dpi,dpi,bc,art,name)
    g.GdiFlush()
    stride=((w*3+3)//4)*4
    raw=ctypes.string_at(ptr,stride*h)
    out=bytearray()
    for y in range(h):
        row=raw[y*stride:y*stride+w*3]
        for i in range(0,len(row),3):
            out.append(row[i+2]); out.append(row[i+1]); out.append(row[i])
    g.SelectObject(mdc,old); g.DeleteObject(hb); g.DeleteDC(mdc); u.ReleaseDC(None,sdc)
    return w,h,bytes(out)
def pdf(bc,art,name,copies=1,dpi=300):
    w,h,rgb=raster(bc,art,name,dpi)
    comp=zlib.compress(rgb,6)
    Wp=W_MM*72/25.4; Hp=H_MM*72/25.4
    n=max(1,min(500,int(copies)))
    kids=" ".join("%d 0 R"%(5+i) for i in range(n))
    objs=[]
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(("<< /Type /Pages /Kids [%s] /Count %d >>"%(kids,n)).encode())
    objs.append(("<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode /Length %d >>\nstream\n"%(w,h,len(comp))).encode()+comp+b"\nendstream")
    cs=("q %.2f 0 0 %.2f 0 0 cm /Im0 Do Q"%(Wp,Hp)).encode()
    objs.append(b"<< /Length %d >>\nstream\n"%len(cs)+cs+b"\nendstream")
    for i in range(n):
        objs.append(("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] /Resources << /XObject << /Im0 3 0 R >> >> /Contents 4 0 R >>"%(Wp,Hp)).encode())
    out=bytearray(b"%PDF-1.4\n")
    offs=[]
    for i,o in enumerate(objs):
        offs.append(len(out))
        out+=("%d 0 obj\n"%(i+1)).encode()+o+b"\nendobj\n"
    xref=len(out)
    out+=("xref\n0 %d\n"%(len(objs)+1)).encode()+b"0000000000 65535 f \n"
    for o in offs:
        out+=("%010d 00000 n \n"%o).encode()
    out+=("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF"%(len(objs)+1,xref)).encode()
    return bytes(out)
