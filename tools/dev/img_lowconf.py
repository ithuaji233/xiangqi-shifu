import cv2, numpy as np, glob, os
exec(open(r"d:\pj\xq\xiangqi-shifu\tools\img_classify_probe.py", encoding="utf-8-sig").read().split("files = sorted")[0])
files = sorted(glob.glob(r"d:\pj\xq\zy\*.webp"))
for f in files:
    img = load(f); name = os.path.basename(f)[11:19]
    for r in range(10):
        for k in range(9):
            p = patch(img, X0+k*DX, Y0+r*DY)
            ws, col, m, rn, dn = feats(p)
            if ws < 0.5: continue
            scores=[]
            for lab, tlist in templates.items():
                if lab[0] != col: continue
                scores.append((max(iou_shift(m, t)[0] for t in tlist), lab))
            scores.sort(reverse=True)
            (s1,l1),(s2,l2) = scores[0], scores[1]
            if s1 < 0.56 or s1-s2 < 0.12:
                print(name, f"r{r}c{k}", "wood=%.2f"%ws, "rn=%d dn=%d"%(rn,dn), "->", l1, round(s1,3), "| 2nd", l2, round(s2,3), "margin", round(s1-s2,3))
