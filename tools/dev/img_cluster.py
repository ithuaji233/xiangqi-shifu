import cv2, numpy as np, glob, os
X0, DX, Y0, DY = 49.0, 77.875, 457.0, 75.111
files = sorted(glob.glob(r"d:\pj\xq\zy\*.webp"))
yy, xx = np.mgrid[-38:39, -38:39]
rr = np.sqrt(xx**2 + yy**2)
ring = (rr >= 24) & (rr <= 34); center_r = rr <= 26
N = 48
def glyph_mask(p):
    hsv = cv2.cvtColor(p, cv2.COLOR_BGR2HSV)
    h,s,v = hsv[...,0], hsv[...,1], hsv[...,2]
    red = (((h < 9) | (h > 170)) & (s > 100) & (v > 55)).astype(np.uint8)
    dark = ((v < 105) & (s < 200)).astype(np.uint8)
    # color choice: compare pixel counts inside center
    rn = int((red & center_r).sum()); dn = int((dark & center_r).sum())
    m = red if rn > dn else dark
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((2,2), np.uint8))
    return m[center_r], ("R" if rn > dn else "B"), rn, dn
def to64(m):
    ys, xs = np.nonzero(m)
    if len(xs) == 0: return np.zeros((N,N), np.uint8), (0,0)
    cy, cx = ys.mean(), xs.mean()
    M = np.float32([[1,0, N/2-cx],[0,1, N/2-cy]])
    return cv2.warpAffine(m*255, M, (N,N), flags=cv2.INTER_NEAREST), (cx,cy)
items = []
boards = {}
for fi, f in enumerate(files):
    img = cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR)
    name = os.path.basename(f)[11:19]
    grid = []
    for r in range(10):
        row = []
        for k in range(9):
            cx = int(round(X0 + k*DX)); cy = int(round(Y0 + r*DY))
            p = img[cy-38:cy+39, cx-38:cx+39]
            pi = p.astype(np.int16)
            wood = ((pi[...,2] - pi[...,0]) > 45) & (pi[...,2] > 120)
            ws = float(wood[ring].mean())
            if ws < 0.5:
                row.append(None); continue
            m, col, rn, dn = glyph_mask(p)
            # only consider glyph in radius 26 around center
            m = (m.astype(np.uint8)); full = np.zeros((77,77), np.uint8); full[center_r] = m
            ys, xs = np.nonzero(full)
            if len(xs) < 30:
                row.append(("?", 0, 0)); continue
            g, cen = to64(full)
            idx = len(items); items.append({"img": name, "col": k, "row": r, "col_": col, "g": g, "i": idx})
            row.append(idx)
        grid.append(row)
    boards[name] = grid
# cluster
clusters = []
for it in items:
    g = it["g"].astype(bool)
    best = -1; bestv = 0
    for ci, c in enumerate(clusters):
        if c["color"] != it["col_"]: continue
        iou = float((g & c["ref"]).sum()) / max(1, int((g | c["ref"]).sum()))
        if iou > bestv: bestv, best = iou, ci
    if bestv >= 0.62:
        it["cl"] = best; clusters[best]["cnt"] += 1
    else:
        it["cl"] = len(clusters); clusters.append({"color": it["col_"], "ref": g.copy(), "cnt": 1, "rep": (it["img"], it["col"], it["row"])})
print("total pieces", len(items), "clusters", len(clusters))
for ci, c in enumerate(clusters):
    print(ci, c["color"], "count", c["cnt"], "rep", c["rep"])
sym = {it["i"]: it["cl"] for it in items}
for name, grid in boards.items():
    print("==", name)
    for r in range(10):
        print(" ".join("." if v is None else (f"{sym[v]:2d}" if isinstance(v,int) else " ?") for v in grid[r]))
