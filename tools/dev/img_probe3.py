import cv2, numpy as np, glob, os
X0, DX, Y0, DY = 49.0, 77.875, 457.0, 75.111
files = sorted(glob.glob(r"d:\pj\xq\zy\*.webp"))
yy, xx = np.mgrid[-38:39, -38:39]
rr = np.sqrt(xx**2 + yy**2)
ring = (rr >= 24) & (rr <= 34)
for f in files:
    img = cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR).astype(np.int16)
    name = os.path.basename(f)[11:19]
    rows = []
    for r in range(10):
        line = ""
        for k in range(9):
            cx = int(round(X0 + k*DX)); cy = int(round(Y0 + r*DY))
            p = img[cy-38:cy+39, cx-38:cx+39]
            b,g,rr_ = p[...,0], p[...,1], p[...,2]
            wood = ((rr_ - b) > 45) & (rr_ > 120) & (wood_sum:=True)
            ws = float(wood[ring].mean())
            # red glyph: strong red saturation in center
            hsv = cv2.cvtColor(p.astype(np.uint8), cv2.COLOR_BGR2HSV)
            center = rr <= 22
            redp = ((hsv[...,0] < 8) | (hsv[...,0] > 172)) & (hsv[...,1] > 110) & (hsv[...,2] > 70)
            darkp = (hsv[...,2] < 95) & (center)
            line += f"{ws:.2f}/{float(redp[center].mean()):.2f}/{float(darkp.mean()):.2f} "
        rows.append(line)
    print(name); print("\n".join(rows))
    break
