import cv2, numpy as np, glob, os, json
files = sorted(glob.glob(r"d:\pj\xq\zy\*.webp"))
for f in files:
    img = cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    roi = gray[380:1240, :]
    # vertical lines: for each row compute darkness vs local horizontal median -> thin dark vertical structures
    med = cv2.medianBlur(roi, 15).astype(np.int16)
    dark = (med - roi.astype(np.int16))
    dark = np.clip(dark, 0, 60)
    vprof = dark[40:800, :].sum(axis=0).astype(np.float32)
    hprof = dark[:, 30:690].sum(axis=1).astype(np.float32)
    # smooth
    k = np.ones(3)/3
    vprof = np.convolve(vprof, k, 'same'); hprof = np.convolve(hprof, k, 'same')
    vx = sorted(np.argsort(vprof)[-60:].tolist())
    # cluster peaks
    def peaks(prof, minv):
        p=[]
        thr = np.percentile(prof, 92)
        idx = np.where(prof >= max(thr, minv))[0]
        groups=[]; cur=[]
        for i in idx:
            if cur and i - cur[-1] > 4: groups.append(cur); cur=[]
            cur.append(i)
        if cur: groups.append(cur)
        return [(int(np.mean(g)), int(max(prof[g]))) for g in groups]
    print(os.path.basename(f)[:18], "V:", peaks(vprof, 3000), "H(y+380):", [(p[0]+380,p[1]) for p in peaks(hprof, 3000)])
