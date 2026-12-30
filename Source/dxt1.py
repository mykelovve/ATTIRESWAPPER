"""Read and patch DXT1 (BC1) .dds textures with numpy (Blender ships numpy).

Only what the swapper needs: decode a mip level to RGB, and write back new
pixels for some 4x4 blocks of every mip level while every other block keeps
its original bytes.
"""
import struct

import numpy as np


class DdsError(ValueError):
    pass


def header(data):
    """(width, height, mip count, data offset) of a DXT1 .dds, or DdsError."""
    if len(data) < 128 or data[:4] != b'DDS ':
        raise DdsError('not a .dds file')
    height, width = struct.unpack_from('<II', data, 12)
    mips = max(1, struct.unpack_from('<I', data, 28)[0])
    if data[84:88] != b'DXT1':
        raise DdsError('not DXT1 (%r)' % data[84:88])
    offset = 128
    for level in range(mips):
        offset += _level_bytes(width, height, level)
    if offset > len(data):
        raise DdsError('file is shorter than its mip levels')
    return width, height, mips, 128


def _level_size(width, height, level):
    return max(1, width >> level), max(1, height >> level)


def _level_bytes(width, height, level):
    w, h = _level_size(width, height, level)
    return ((w + 3) // 4) * ((h + 3) // 4) * 8


def _level_offset(width, height, level):
    return 128 + sum(_level_bytes(width, height, k) for k in range(level))


def _expand565(c):
    c = c.astype(np.uint32)
    r = (c >> 11) & 31
    g = (c >> 5) & 63
    b = c & 31
    return np.stack([(r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)], -1).astype(np.float32)


def _palette(c0, c1):
    a, b = _expand565(c0), _expand565(c1)
    four = (c0 > c1)[..., None]
    p2 = np.where(four, (2 * a + b) / 3, (a + b) / 2)
    p3 = np.where(four, (a + 2 * b) / 3, 0)
    return np.stack([a, b, p2, p3], -2)  # (..., 4, 3)


def decode_level(data, level=0):
    """RGB uint8 array (h, w, 3) of one mip level."""
    width, height, mips, _ = header(data)
    if level >= mips:
        raise DdsError('no mip level %d' % level)
    w, h = _level_size(width, height, level)
    bw, bh = (w + 3) // 4, (h + 3) // 4
    off = _level_offset(width, height, level)
    blocks = np.frombuffer(data, np.uint8, bw * bh * 8, off).reshape(bh, bw, 8)
    c0 = blocks[..., 0].astype(np.uint16) | (blocks[..., 1].astype(np.uint16) << 8)
    c1 = blocks[..., 2].astype(np.uint16) | (blocks[..., 3].astype(np.uint16) << 8)
    bits = (blocks[..., 4].astype(np.uint32) | (blocks[..., 5].astype(np.uint32) << 8)
            | (blocks[..., 6].astype(np.uint32) << 16) | (blocks[..., 7].astype(np.uint32) << 24))
    index = (bits[..., None] >> (2 * np.arange(16, dtype=np.uint32))) & 3  # (bh, bw, 16)
    pal = _palette(c0, c1)
    px = np.take_along_axis(pal, index[..., None].astype(np.int64).repeat(3, -1), -2)  # (bh,bw,16,3)
    img = px.reshape(bh, bw, 4, 4, 3).transpose(0, 2, 1, 3, 4).reshape(bh * 4, bw * 4, 3)
    return np.clip(np.rint(img[:h, :w]), 0, 255).astype(np.uint8)


def _quant565(rgb):
    rgb = np.clip(np.rint(rgb), 0, 255).astype(np.uint32)
    return (((rgb[..., 0] * 31 + 127) // 255) << 11 | ((rgb[..., 1] * 63 + 127) // 255) << 5
            | ((rgb[..., 2] * 31 + 127) // 255)).astype(np.uint16)


def encode_blocks(pixels):
    """DXT1 bytes for blocks: pixels (n, 16, 3) row-major texels -> (n, 8) uint8."""
    px = pixels.astype(np.float32)
    # Endpoints at the ends of the block's main colour axis.
    mean = px.mean(1, keepdims=True)
    centred = px - mean
    cov = np.einsum('nki,nkj->nij', centred, centred)
    axis = np.ones((len(px), 3), np.float32)
    for _ in range(8):
        axis = np.einsum('nij,nj->ni', cov, axis)
        norm = np.linalg.norm(axis, axis=1, keepdims=True)
        axis = np.where(norm > 1e-6, axis / np.maximum(norm, 1e-6), np.float32(1 / 3 ** .5))
    proj = np.einsum('nki,ni->nk', centred, axis)
    lo = mean[:, 0] + axis * proj.min(1, keepdims=True)
    hi = mean[:, 0] + axis * proj.max(1, keepdims=True)
    c0, c1 = _quant565(hi), _quant565(lo)
    swap = c0 < c1
    c0, c1 = np.where(swap, c1, c0), np.where(swap, c0, c1)
    # Equal endpoints would switch on the 3-colour mode; nudge to 4-colour.
    same = c0 == c1
    c0 = np.where(same & (c0 < 0xFFFF), c0 + 1, c0).astype(np.uint16)
    c1 = np.where(same & (c0 == c1), c1 - 1, c1).astype(np.uint16)
    pal = _palette(c0, c1)  # (n, 4, 3)
    dist = ((px[:, :, None, :] - pal[:, None, :, :]) ** 2).sum(-1)  # (n, 16, 4)
    index = dist.argmin(-1).astype(np.uint32)
    bits = (index << (2 * np.arange(16, dtype=np.uint32))).sum(1).astype(np.uint32)
    out = np.empty((len(px), 8), np.uint8)
    out[:, 0], out[:, 1] = c0 & 255, c0 >> 8
    out[:, 2], out[:, 3] = c1 & 255, c1 >> 8
    for k in range(4):
        out[:, 4 + k] = (bits >> (8 * k)) & 255
    return out


def _downsample(img):
    h, w = img.shape[:2]
    if h > 1:
        img = img[: h // 2 * 2]
        img = (img[0::2] + img[1::2]) / 2
    if w > 1:
        img = img[:, : w // 2 * 2]
        img = (img[:, 0::2] + img[:, 1::2]) / 2
    return img


def _shrink_mask(mask):
    h, w = mask.shape
    if h > 1:
        mask = mask[: h // 2 * 2]
        mask = mask[0::2] | mask[1::2]
    if w > 1:
        mask = mask[:, : w // 2 * 2]
        mask = mask[:, 0::2] | mask[:, 1::2]
    return mask


def patch(data, image, changed):
    """New .dds bytes: level 0 pixels where changed, mips rebuilt there.

    image: (h, w, 3) level-0 RGB with the new pixels; changed: (h, w) bool.
    Blocks no changed pixel reaches (at any mip level) keep their bytes.
    """
    width, height, mips, _ = header(data)
    if image.shape[:2] != (height, width) or changed.shape != (height, width):
        raise DdsError('image size does not match the texture')
    out = bytearray(data)
    level_img = image.astype(np.float32)
    mask = changed.astype(bool)
    blocks = 0
    for level in range(mips):
        if level:
            level_img = _downsample(level_img)
            mask = _shrink_mask(mask)
        if not mask.any():
            break
        h, w = level_img.shape[:2]
        bw, bh = (w + 3) // 4, (h + 3) // 4
        pad = np.zeros((bh * 4, bw * 4, 3), np.float32)
        pad[:h, :w] = level_img
        if h < bh * 4:
            pad[h:, :w] = level_img[-1:]
        if w < bw * 4:
            pad[:, w:] = pad[:, w - 1:w]
        mpad = np.zeros((bh * 4, bw * 4), bool)
        mpad[:h, :w] = mask
        touched = mpad.reshape(bh, 4, bw, 4).any((1, 3))
        ys, xs = np.nonzero(touched)
        if not len(ys):
            continue
        tiles = pad.reshape(bh, 4, bw, 4, 3).transpose(0, 2, 1, 3, 4)[ys, xs].reshape(-1, 16, 3)
        encoded = encode_blocks(tiles)
        off = _level_offset(width, height, level)
        arr = np.frombuffer(out, np.uint8, bw * bh * 8, off).reshape(bh, bw, 8).copy()
        arr[ys, xs] = encoded
        out[off:off + bw * bh * 8] = arr.tobytes()
        blocks += len(ys)
    return bytes(out), blocks


def pull_push_fill(image, known, wanted):
    """Fill the wanted pixels of image (float32 h,w,3) from known pixels around them."""
    levels = []
    col = image * known[..., None]
    wt = known.astype(np.float32)
    while True:
        levels.append((col, wt))
        if (wt > 0).all() or min(wt.shape) <= 1:
            break
        col, wt = _downsample(col), _downsample(wt)
    col, wt = levels[-1]
    filled = col / np.maximum(wt, 1e-6)[..., None]
    if not (wt > 0).all():
        rest = col.reshape(-1, 3).sum(0) / max(wt.sum(), 1e-6)
        filled = np.where((wt > 0)[..., None], filled, rest)
    for col, wt in reversed(levels[:-1]):
        h, w = wt.shape
        up = np.repeat(np.repeat(filled, 2, 0), 2, 1)
        if up.shape[0] < h:
            up = np.concatenate([up, up[-1:].repeat(h - up.shape[0], 0)], 0)
        if up.shape[1] < w:
            up = np.concatenate([up, up[:, -1:].repeat(w - up.shape[1], 1)], 1)
        up = up[:h, :w]
        own = col / np.maximum(wt, 1e-6)[..., None]
        a = np.clip(wt, 0, 1)[..., None]
        filled = own * a + up * (1 - a)
    out = image.copy()
    out[wanted] = filled[wanted]
    return out
