"""Contact sheet of PNGs under a dir: python sheet.py <dir> <out.png> [min_side] [max_files]"""
import sys
from pathlib import Path

import cv2
import numpy as np

root, out = Path(sys.argv[1]), Path(sys.argv[2])
min_side = int(sys.argv[3]) if len(sys.argv) > 3 else 1
max_files = int(sys.argv[4]) if len(sys.argv) > 4 else 60
MAX_W = 1600
TILE_MAX = 520

tiles = []
for p in sorted(root.rglob("*.png")):
    img = cv2.imread(str(p), cv2.IMREAD_UNCHANGED)
    if img is None or min(img.shape[:2]) < min_side:
        continue
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
    if img.shape[2] == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
    scale = min(1.0, TILE_MAX / max(img.shape[:2]))
    if scale < 1.0:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    # checkerboard behind alpha
    h, w = img.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    board = np.where(((yy // 8 + xx // 8) % 2)[..., None] == 0, 200, 150).astype(np.float32)
    a = img[..., 3:4].astype(np.float32) / 255
    rgb = (img[..., :3] * a + board * (1 - a)).astype(np.uint8)
    label = str(p.relative_to(root)).replace("\\", "/")[-60:]
    tile = np.full((h + 16, max(w, 8 * len(label) // 2 + 4), 3), 30, np.uint8)
    tile[16:16 + h, :w] = rgb
    cv2.putText(tile, label, (2, 11), cv2.FONT_HERSHEY_SIMPLEX, 0.33, (0, 255, 255), 1)
    tiles.append(tile)
    if len(tiles) >= max_files:
        break

rows, row, row_w, row_h = [], [], 0, 0
for t in tiles:
    if row and row_w + t.shape[1] + 4 > MAX_W:
        rows.append((row, row_h))
        row, row_w, row_h = [], 0, 0
    row.append(t)
    row_w += t.shape[1] + 4
    row_h = max(row_h, t.shape[0])
if row:
    rows.append((row, row_h))
sheet = np.full((sum(h + 4 for _, h in rows), MAX_W, 3), 20, np.uint8)
y = 0
for r, h in rows:
    x = 0
    for t in r:
        sheet[y:y + t.shape[0], x:x + t.shape[1]] = t[:, :MAX_W - x] if x + t.shape[1] > MAX_W else t
        x += t.shape[1] + 4
    y += h + 4
cv2.imwrite(str(out), sheet)
print(out, sheet.shape, len(tiles), "tiles")
