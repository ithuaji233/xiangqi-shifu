import cv2, numpy as np, glob, os
X0, DX, Y0, DY = 49.0, 77.875, 457.0, 75.111
S = 60; h = S//2
yy, xx = np.mgrid[-h:h, -h:h]; rr = np.sqrt(xx**2 + yy**2)
CR = (rr <= 27)
def load(f):
    return cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR)
def patch(img, cx, cy):
    x, y = int(round(cx)), int(round(cy))
    return img[y-h:y+h, x-h:x+h]
def feats(p):
    pi = p.astype(np.int16)
    wood = ((pi[...,2]-pi[...,0])>45)&(pi[...,2]>120)
    ws = float(wood[(rr>=24)&(rr<=34)].mean())
    hsv = cv2.cvtColor(p, cv2.COLOR_BGR2HSV); H,S_,V = hsv[...,0],hsv[...,1],hsv[...,2]
    red = (((H<=9)|(H>=170)) & (S_>=95) & (V>=55)).astype(np.uint8)
    dark = ((V<=105)).astype(np.uint8)
    rn, dn = int((red&CR).sum()), int((dark&CR).sum())
    col = "r" if rn>dn else "b"
    m = (red if rn>dn else dark) & CR.astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((2,2),np.uint8))
    return ws, col, m & CR.astype(np.uint8), rn, dn
def iou_shift(a, b, R=2):
    best = 0.0; bestd=(0,0)
    for dy in range(-R, R+1):
        for dx in range(-R, R+1):
            bs = np.roll(np.roll(b, dy, 0), dx, 1)
            u = int((a|bs).sum())
            if u:
                v = int((a&bs).sum())/u
                if v > best: best, bestd = v, (dx,dy)
    return best, bestd
BOOT = r"d:\pj\xq\zy\img_v3_0218n_3847f476-1d61-42d4-882d-1134b7ba217g.webp"
boot = load(BOOT)
bootmap = {
 (0,0):"rR",(8,0):"rR", (1,0):"rN",(7,0):"rN", (2,0):"rB",(6,0):"rB", (3,0):"rA",(5,0):"rA", (4,0):"rK",
 (4,2):"rC",(7,2):"rC",
 (0,3):"rP",(2,3):"rP",(4,3):"rP",(6,3):"rP",(8,3):"rP",
 (0,6):"bP",(2,6):"bP",(4,6):"bP",(6,6):"bP",(8,6):"bP",
 (1,7):"bC",(7,7):"bC",
 (0,9):"bR",(8,9):"bR",(1,9):"bN",(7,9):"bN",(2,9):"bB",(6,9):"bB",(3,9):"bA",(5,9):"bA",(4,9):"bK",
}
templates = {}
for (k,r), lab in bootmap.items():
    ws, col, m, rn, dn = feats(patch(boot, X0+k*DX, Y0+r*DY))
    templates.setdefault(lab, []).append(m)
print("template classes:", {k: len(v) for k,v in sorted(templates.items())})
files = sorted(glob.glob(r"d:\pj\xq\zy\*.webp"))
out = {}
for f in files:
    img = load(f); name = os.path.basename(f)[11:19]
    grid=[]; mins=[]; margins=[]
    for r in range(10):
        row=[]
        for k in range(9):
            p = patch(img, X0+k*DX, Y0+r*DY)
            ws, col, m, rn, dn = feats(p)
            if ws < 0.5:
                row.append(None); continue
            scores=[]
            for lab, tlist in templates.items():
                if lab[0] != col: continue
                best = max(iou_shift(m, t)[0] for t in tlist)
                scores.append((best, lab))
            scores.sort(reverse=True)
            (s1,l1),(s2,l2) = scores[0], scores[1]
            row.append(l1); mins.append(round(s1,2)); margins.append(round(s1-s2,2))
        grid.append(row)
    out[name]=grid
    print("==", name, "pieces", sum(1 for row in grid for v in row if v), "minIoU", min(mins), "minMargin", min(margins))
    for r in range(10):
        print(" ".join(".." if v is None else v for v in grid[r]))
