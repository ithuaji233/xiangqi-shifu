import cv2, numpy as np, glob, os
img = cv2.imdecode(np.fromfile(r"d:\pj\xq\zy\img_v3_0218n_3847f476-1d61-42d4-882d-1134b7ba217g.webp", np.uint8), cv2.IMREAD_COLOR)
h, w = img.shape[:2]
print("shape", img.shape)
gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
# examine row darkness in board region
for y in range(390, 430):
    print(y, round(float(gray[y, 30:690].mean()),1), end=" | ")
print()
for y in range(680, 740, 4):
    print(y, round(float(gray[y, 30:690].mean()),1), end=" | ")
print()
# column profile at row of second rank (empty-ish)
col = gray[430:1190, :].astype(np.float32)
# find vertical grid lines: columns where many pixels are darker than local bg
print("col means sample:", [(x, round(float(gray[430:1190, x].mean()),1)) for x in range(0, 720, 20)])
