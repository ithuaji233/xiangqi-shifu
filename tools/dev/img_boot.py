import cv2, numpy as np
X0, DX, Y0, DY = 49.0, 77.875, 457.0, 75.111
f = r"d:\pj\xq\zy\img_v3_0218n_3847f476-1d61-42d4-882d-1134b7ba217g.webp"
img = cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR)
S = 60; h = S//2
yy, xx = np.mgrid[-h:h, -h:h]; rr = np.sqrt(xx**2 + yy**2)
def extract(cx, cy):
    x, y = int(round(cx)), int(round(cy))
    p = img[y-h:y+h, x-h:x+h]
    hsv = cv2.cvtColor(p, cv2.COLOR_BGR2HSV); H,S_,V = hsv[...,0],hsv[...,1],hsv[...,2]
    red = (((H<=9)|(H>=170)) & (S_>=95) & (V>=55)).astype(np.uint8)
    dark = ((V<=105)).astype(np.uint8)
    cr = rr<=27
    rn, dn = int((red&cr).sum()), int((dark&cr).sum())
    m = red if rn>dn else dark
    m = m & ((rr<=27).astype(np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((2,2),np.uint8))
    return m, ("R" if rn>dn else "B"), p
def show(m, rows=32):
    # downsample 60x60 to 30x30 by block max
    d = m.reshape(30,2,30,2).max(axis=(1,3))
    return "\n".join("".join("#" if v else "." for v in row) for row in d)
## pieces of 3847f476
cells = []
for r in range(10):
    for k in range(9):
        m, col, p = extract(X0+k*DX, Y0+r*DY)
        pi = p.astype(np.int16)
        wood = ((pi[...,2]-pi[...,0])>45)&(pi[...,2]>120)
        if float(wood[(rr>=24)&(rr<=34)].mean())>0.5:
            cells.append((k,r,col,m))
print("pieces:", len(cells))
# greedy cluster with shift search
def iou_shift(a,b):
    best=0
    for dy in (-1,0,1):
        for dx in (-1,0,1):
            bs = np.roll(np.roll(b,dy,0),dx,1)
            u = int((a|bs).sum())
            if u: best=max(best, int((a&bs).sum())/u)
    return best
cl=[]
for k,r,col,m in cells:
    lab=None
    for c in cl:
        if c["col"]==col and iou_shift(m,c["m"])>0.62: lab=c; break
    if lab is None:
        lab={"col":col,"m":m.copy(),"cells":[]}; cl.append(lab)
    lab["cells"].append((k,r))
print("bootstrap clusters:", len(cl))
for i,c in enumerate(cl):
    print(f"--- cluster {i} color={c['col']} cells={c['cells']}")
    print(show(c["m"]))
