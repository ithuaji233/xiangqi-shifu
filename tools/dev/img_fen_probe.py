import cv2, numpy as np, glob, os, json
exec(open(r"d:\pj\xq\xiangqi-shifu\tools\img_classify_probe.py", encoding="utf-8-sig").read().split("files = sorted")[0])
order = [("04:59","n_3847f4"),("04:40","n_5d298a"),("03:48","n_43ac72"),("03:41","n_11e1b5"),("03:26","n_a3a492"),("02:50","n_88634a"),("02:14","n_e3045a"),("02:01","n_a62290"),("01:57","n_186102"),("01:21","n_2f5c53"),("01:06","n_c68300"),("00:36","n_d19f1f")]
files = sorted(glob.glob(r"d:\pj\xq\zy\*.webp"))
byname = {os.path.basename(f)[11:19]: f for f in files}
FENMAP = {"rR":"R","rN":"N","rB":"B","rA":"A","rK":"K","rC":"C","rP":"P","bR":"r","bN":"n","bB":"b","bA":"a","bK":"k","bC":"c","bP":"p"}
def decode(img):
    grid=[]
    for r in range(10):
        row=[]
        for k in range(9):
            p = patch(img, X0+k*DX, Y0+r*DY)
            ws, col, m, rn, dn = feats(p)
            if ws < 0.5: row.append(None); continue
            scores=[]
            for lab, tlist in templates.items():
                if lab[0] != col: continue
                scores.append((max(iou_shift(m, t)[0] for t in tlist), lab))
            scores.sort(reverse=True)
            row.append((scores[0][1], round(scores[0][0],2), round(scores[0][0]-scores[1][0],2)))
        grid.append(row)
    return grid
def to_fen(grid, side="b"):
    rows=[]
    for r in range(9, -1, -1):   # FEN starts with black back rank = screen row 9
        s=""; empty=0
        for k in range(8, -1, -1):  # FEN col a..i = screen col 8..0
            v = grid[r][k]
            if v is None: empty+=1
            else:
                if empty: s+=str(empty); empty=0
                s+=FENMAP[v[0]]
        if empty: s+=str(empty)
        rows.append(s)
    return "/".join(rows)+f" {side} - - 0 1"
from cchess import ChessBoard
prev=None
for clock, name in order:
    img = load(byname[name])
    g = decode(img)
    fen = to_fen(g)
    low = [(r,k,v) for r in range(10) for k in range(9) if (v:=g[r][k]) and (v[1]<0.55 or v[2]<0.10)]
    try:
        b = ChessBoard.from_fen(fen.split(" ")[0] + " b")
        legal = [m for m in b.create_moves()]
        nl = len(legal)
    except Exception as e:
        nl = f"ERR {e}"
    cur = {FENMAP[g[r][k][0]].upper() + ("" if FENMAP[g[r][k][0]].isupper() else "'") + f"@{chr(97+8-k)}{9-r}" for r in range(10) for k in range(9) if g[r][k]}
    print(clock, name, "pieces", sum(1 for r in range(10) for k in range(9) if g[r][k]), "legal_moves", nl)
    print("   FEN:", fen)
    if low: print("   LOW:", low)
