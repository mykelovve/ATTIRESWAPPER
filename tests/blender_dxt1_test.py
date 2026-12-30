"""Synthetic test: DXT1 codec and old-attire paint repaint.

Run (Blender 4.3+):
  blender --background --factory-startup --python tests/blender_dxt1_test.py -- Source
Exits non-zero on failure. Needs no game files.
"""
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(sys.argv[sys.argv.index('--') + 1]).resolve()))
import dxt1  # noqa: E402

failures = []


def check(ok, what):
    print(('PASS ' if ok else 'FAIL ') + what)
    if not ok:
        failures.append(what)


def make_dds(img):
    """A DXT1 .dds with a full mip chain, from an RGB uint8 image."""
    h, w = img.shape[:2]
    mips = 1
    while max(w >> mips, h >> mips) >= 1 and (w >> mips or h >> mips):
        mips += 1
        if (w >> (mips - 1)) <= 1 and (h >> (mips - 1)) <= 1:
            break
    head = bytearray(128)
    head[:4] = b'DDS '
    struct.pack_into('<IIIIIII', head, 4, 124, 0x1007 | 0x20000, h, w, 0, 0, mips)
    head[84:88] = b'DXT1'
    body = bytearray()
    level = img.astype(np.float32)
    for k in range(mips):
        if k:
            level = dxt1._downsample(level)
        lh, lw = level.shape[:2]
        bw, bh = (lw + 3) // 4, (lh + 3) // 4
        pad = np.zeros((bh * 4, bw * 4, 3), np.float32)
        pad[:lh, :lw] = level
        tiles = pad.reshape(bh, 4, bw, 4, 3).transpose(0, 2, 1, 3, 4).reshape(-1, 16, 3)
        body += dxt1.encode_blocks(tiles).tobytes()
    return bytes(head) + bytes(body)


def run():
    rng = np.random.default_rng(1)
    skin = np.array([200, 150, 120], np.float32)
    img = np.clip(skin + rng.normal(0, 6, (64, 128, 3)), 0, 255).astype(np.uint8)
    img[30:64, 10:118] = 5                      # solid "old trunks" paint
    img[5:7, 20:60] = 10                        # a thin tattoo line
    data = make_dds(img)
    w, h, mips, _ = dxt1.header(data)
    check((w, h) == (128, 64) and mips > 1, 'header reads size and mips (%d x %d, %d mips)' % (w, h, mips))
    back = dxt1.decode_level(data, 0)
    err = np.abs(back.astype(int) - img).mean()
    check(err < 6, 'decode of encoded picture is close (mean error %.2f)' % err)
    same, blocks = dxt1.patch(data, back, np.zeros((64, 128), bool))
    check(same == data and blocks == 0, 'patch with nothing changed keeps every byte')

    changed = np.zeros((64, 128), bool)
    changed[30:34, 10:118] = True
    new_img = back.copy()
    new_img[changed] = skin.astype(np.uint8)
    out, blocks = dxt1.patch(data, new_img, changed)
    got = dxt1.decode_level(out, 0)
    check(len(out) == len(data), 'patched file keeps its size')
    check(np.abs(got[30:34, 10:118].astype(int) - skin).mean() < 8, 'changed texels now read as skin')
    check((got[:28] == back[:28]).all() and (got[36:] == back[36:]).all(),
          'blocks away from the change keep their pixels')
    check(np.abs(dxt1.decode_level(out, 2)[8, 10:28].astype(int) - skin).mean()
          < np.abs(dxt1.decode_level(data, 2)[8, 10:28].astype(int) - skin).mean(),
          'mip levels follow the change')

    known = np.ones((64, 128), bool)
    known[30:64, 10:118] = False
    filled = dxt1.pull_push_fill(back.astype(np.float32), known, ~known)
    check(np.abs(filled[40, 60] - skin).max() < 20, 'fill takes the colour of the skin around it')
    check((filled[known] == back.astype(np.float32)[known]).all(), 'fill leaves known texels alone')

    try:
        dxt1.header(b'DDS ' + bytes(124))
        check(False, 'non-DXT1 data is refused')
    except dxt1.DdsError:
        check(True, 'non-DXT1 data is refused')

    print('RESULT %s (%d failures)' % ('OK' if not failures else 'FAILED', len(failures)))
    return not failures


if __name__ == '__main__':
    sys.exit(0 if run() else 1)
