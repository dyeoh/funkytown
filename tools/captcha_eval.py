"""Offline evaluation of Lie Detector strip fusion and confidence.

    python tools/captcha_eval.py LABELLED_GLOB [--abstain PATH ...] [--json OUT]

Runs the runtime reader (the ONNX model through cv2.dnn, exactly as the bot
does) once per clip, then for every fusion method / evidence threshold /
window size decodes sliding windows and reports:

* accuracy: exact (case-sensitive) answers, averaged per clip so long clips
  do not dominate;
* the confidence cut where precision over all labelled windows reaches
  TARGET_PRECISION, the share of windows answered at that cut, and how many
  windows of the abstain clips (hard captchas the bot failed, labels unknown)
  would clear it.

Clips are .npz with ``strips`` (T x 48 x 192 x 3) and ``label``; a
recording's strips.npz (``attempt`` per strip) is split into one clip per
attempt for --abstain.
"""

import argparse
import glob
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from src.detection import captcha_solver as cs  # noqa: E402

WINDOWS = (20, 40, 60, 90, 120)
CONFIGS = [  # (name, fusion, align, threshold)
    ('mean', cs.FUSE_MEAN, False, 0.12),
    ('mean+align', cs.FUSE_MEAN, True, 0.12),
    ('topk.20', cs.FUSE_TOPK, False, 0.20),
    ('topk.30', cs.FUSE_TOPK, False, 0.30),
    ('topk.40', cs.FUSE_TOPK, False, 0.40),
    ('topk.30+align', cs.FUSE_TOPK, True, 0.30),
    ('topk.40+align', cs.FUSE_TOPK, True, 0.40),
]
TARGET_PRECISION = 0.9


def load_clips(pattern):
    clips = []
    for path in sorted(glob.glob(pattern)):
        data = np.load(path)
        label = str(data['label']) if 'label' in data.files else '?'
        if label != '?':
            clips.append((os.path.basename(path), label, list(data['strips'])))
    return clips


def load_abstain(paths):
    clips = []
    for path in paths:
        data = np.load(path)
        strips = data['strips']
        if 'attempt' not in data.files:
            clips.append((os.path.basename(path), '?', list(strips)))
            continue
        for attempt in np.unique(data['attempt']):
            clips.append((f'{os.path.basename(os.path.dirname(path))}#{attempt}', '?',
                          list(strips[data['attempt'] == attempt])))
    return clips


def windows(n, size):
    if n < size:
        return [(0, n)]
    step = max(1, size // 2)
    return [(start, start + size) for start in range(0, n - size + 1, step)]


def readings(probs, size, fusion, aligned, threshold):
    """[(answer, peak, peak x consensus)] for each sliding window."""
    out = []
    for start, end in windows(len(probs), size):
        part = probs[start:end]
        if aligned:
            part = cs.align(part)
        answer, peak = cs.decode(part, threshold, fusion)
        agree = cs.consensus(part, answer, fusion, threshold)
        out.append((answer, peak, peak * agree))
    return out


def cut_for_precision(scored, target=TARGET_PRECISION):
    """Lowest confidence cut where answered windows reach ``target`` precision: (cut, coverage)."""
    if not scored:
        return None, 0.0
    ordered = sorted(scored, key=lambda item: -item[0])
    best_cut, best_cover, right = None, 0.0, 0
    for i, (conf, correct) in enumerate(ordered, 1):
        right += correct
        if right / i >= target:
            best_cut, best_cover = conf, i / len(ordered)
    return best_cut, best_cover


def evaluate(labelled, abstain, reader):
    probs = {name: reader.column_probs(strips) for name, _label, strips in labelled + abstain}
    rows = []
    for name, fusion, aligned, threshold in CONFIGS:
        for size in WINDOWS:
            per_clip, scored_peak, scored_cons = [], [], []
            for clip, label, _strips in labelled:
                result = readings(probs[clip], size, fusion, aligned, threshold)
                per_clip.append(np.mean([answer == label for answer, _p, _c in result]))
                scored_peak += [(peak, answer == label) for answer, peak, _c in result]
                scored_cons += [(cons, answer == label) for answer, _p, cons in result]
            hard = [r for clip, _l, _s in abstain for r in readings(probs[clip], size, fusion, aligned, threshold)]
            row = {'config': name, 'window': size, 'accuracy': round(float(np.mean(per_clip)), 3),
                   'per_clip': {clip: round(float(a), 2) for (clip, _l, _s), a in zip(labelled, per_clip)}}
            for key, scored, index in (('peak', scored_peak, 1), ('cons', scored_cons, 2)):
                cut, cover = cut_for_precision(scored)
                row[f'{key}_cut'] = None if cut is None else round(cut, 3)
                row[f'{key}_cover'] = round(cover, 2)
                row[f'{key}_hard_fires'] = None if cut is None else sum(r[index] >= cut for r in hard)
            row['hard_windows'] = len(hard)
            rows.append(row)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('labelled')
    ap.add_argument('--abstain', nargs='*', default=[])
    ap.add_argument('--json')
    ap.add_argument('--model', default=cs.MODEL_PATH, help='ONNX model (default: the deployed one)')
    args = ap.parse_args()
    reader = cs.StripReader(args.model)
    labelled, abstain = load_clips(args.labelled), load_abstain(args.abstain)
    print(f"{len(labelled)} labelled clips: {', '.join(f'{c} ({len(s)})' for c, _l, s in labelled)}")
    print(f"{len(abstain)} abstain clips: {', '.join(f'{c} ({len(s)})' for c, _l, s in abstain)}")
    rows = evaluate(labelled, abstain, reader)
    print(f"{'config':15} {'win':>4} {'acc':>5} | {'peak cut':>8} {'cover':>5} {'hard':>5} | "
          f"{'cons cut':>8} {'cover':>5} {'hard':>5} | per clip")
    for r in rows:
        print(f"{r['config']:15} {r['window']:>4} {r['accuracy']:>5} | {str(r['peak_cut']):>8} {r['peak_cover']:>5} "
              f"{str(r['peak_hard_fires']):>5} | {str(r['cons_cut']):>8} {r['cons_cover']:>5} "
              f"{str(r['cons_hard_fires']):>5} | {r['per_clip']}")
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as f:
            json.dump(rows, f, indent=1)


if __name__ == '__main__':
    main()
