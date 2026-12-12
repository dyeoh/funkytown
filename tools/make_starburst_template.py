"""Cut the starburst notice's text-edge template from a real frame.

The "Lie Detector Test Activated / To enter, first / Click N times" notice
(src/detection/starburst.py) has its letters in random colours on a blurred,
random-coloured blob, so it is matched by the letters' edges. This keeps only
the four text lines of a known frame (countdown 09 on Maple, 2026-12-01) and
writes them as a binary edge image.

Usage: python tools/make_starburst_template.py [frame] [out]
"""

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.detection.starburst import EDGE_MIN, edge_map  # noqa: E402

SOURCE = ROOT / 'tests' / 'fixtures' / 'lie_detector' / 'starburst_countdown09.jpg'
OUT = ROOT / 'assets' / 'detection' / 'lie_detector' / 'starburst_text_edges.png'
# The text block in SOURCE (x0, y0, x1, y1) and its four lines (y0, y1); the
# countdown digits above it are left out (they change every second).
BLOCK = (140, 210, 308, 354)
LINES = ((214, 231), (255, 271), (294, 312), (334, 351))


def build(frame):
    """Binary edge image of the four text lines (everything between them blank)."""
    x0, y0, x1, y1 = BLOCK
    edges = (edge_map(frame) > EDGE_MIN).astype(np.uint8) * 255
    template = np.zeros((y1 - y0, x1 - x0), np.uint8)
    for top, bottom in LINES:
        template[top - y0:bottom - y0] = edges[top:bottom, x0:x1]
    return template


def main(argv):
    source = Path(argv[1]) if len(argv) > 1 else SOURCE
    out = Path(argv[2]) if len(argv) > 2 else OUT
    frame = cv2.imread(str(source))
    if frame is None:
        raise SystemExit(f'cannot read {source}')
    cv2.imwrite(str(out), build(frame))
    print(f'wrote {out}')


if __name__ == '__main__':
    main(sys.argv)
