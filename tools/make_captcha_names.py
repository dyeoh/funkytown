"""Write the Lie Detector name list (NPC + monster names) from the game's strings dump.

The dump is the TSV of every String.wz value (path, tab, text) that bubut's
tools/wzdump/wzstrings.ps1 writes; rerun both after a game patch:

    python tools/make_captcha_names.py --strings ../bubut/datasets/game_text/strings.tsv

-> assets/detection/lie_detector/captcha_clip/names.txt: one name per line,
whitespace removed (the captcha has none), sorted, ASCII only.
"""

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from src.detection.captcha_names import NAMES_FILE, letters_of  # noqa: E402

NAME_PATH = re.compile(r'^(Npc|Mob)\.img\\.*\\name$')
# The dump's typographic marks, as the captcha would type them.
PLAIN_FORMS = str.maketrans({'\u2019': "'", '\u2018': "'", '\u201c': '"', '\u201d': '"'})


def names_from(strings_path):
    """(names kept, names dropped for non-ASCII characters) of the NPC and monster entries."""
    kept, dropped = set(), set()
    with open(strings_path, encoding='utf-8-sig') as handle:
        for line in handle:
            path, _, text = line.rstrip('\n').partition('\t')
            if not NAME_PATH.match(path):
                continue
            name = re.sub(r'\s', '', text.translate(PLAIN_FORMS))
            if not letters_of(name):
                continue
            if name.isascii():
                kept.add(name)
            else:
                dropped.add(name)
    return sorted(kept), sorted(dropped)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--strings', required=True, help="the strings dump (TSV: path, tab, text)")
    parser.add_argument('--out', default=NAMES_FILE)
    args = parser.parse_args()
    kept, dropped = names_from(args.strings)
    with open(args.out, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write('\n'.join(kept) + '\n')
    print(f"{len(kept)} names -> {os.path.normpath(args.out)}; {len(dropped)} dropped (not ASCII): "
          f"{' '.join(dropped[:20])}")


if __name__ == '__main__':
    main()
