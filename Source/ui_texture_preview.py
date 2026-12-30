"""Reliable picture embedding for the privately bundled formatter renderer.

The original Windows texconv resize can fail with E_NOINTERFACE in Wine or a
Windows installation missing the relevant image component. Retry at the source
size, within a strict memory limit, then perform the original NumPy downsample.
Geometry, materials, shaders and all original viewer controls are unchanged.
"""
from __future__ import annotations

import base64
import html
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import zlib

MAX_RGBA_BYTES = 256 * 1024 * 1024
MAX_PREVIEW_SIDE = 1024
# Shader numbers the viewer uses to tell skin, eyes and lashes from clothing.
LIBRARY_SHADERS = {'body': 25, 'head': 23, 'eye_l': 18, 'eye_r': 18, 'eyelash': 20}
_diagnostics = []


def reset_diagnostics():
    _diagnostics.clear()


def diagnostics():
    return list(_diagnostics)


def _fallback_picture(path, alpha=False, hair_mask=False):
    import numpy as np
    from gmf_legacy23_normals import _tool_path, rgba_layout
    from gmf_local_textures import prepare_local_dds

    source = Path(path)
    if not source.is_file() or source.stat().st_size > MAX_RGBA_BYTES:
        raise ValueError("DDS is unavailable or exceeds the 256 MiB input limit")
    raw, _ = prepare_local_dds(source.read_bytes())
    if len(raw) < 128 or raw[:4] != b"DDS ":
        raise ValueError("The texture is not a supported DDS image")
    height, width = struct.unpack_from("<II", raw, 12)
    if not width or not height or max(width, height) > 16384:
        raise ValueError("DDS dimensions are invalid or exceed 16384 pixels")
    if width * height * 4 > MAX_RGBA_BYTES:
        raise ValueError("Full-size texture decode would exceed 256 MiB")

    with tempfile.TemporaryDirectory(prefix="mykelovve-picture-fallback-") as temporary:
        directory = Path(temporary)
        source_copy = directory / "picture.dds"
        source_copy.write_bytes(raw)
        out = directory / "decoded"
        out.mkdir()
        completed = subprocess.run(
            [str(_tool_path()), "-nogpu", "-nologo", "-y", "-m", "1", "-dx10",
             "-f", "R8G8B8A8_UNORM", "-ft", "DDS", "-o", str(out), str(source_copy)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=45,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env={**os.environ, "OMP_NUM_THREADS": "2"},
        )
        decoded_file = out / "picture.dds"
        if completed.returncode or not decoded_file.is_file():
            detail = completed.stdout.decode(errors="replace").strip()[-1200:]
            raise ValueError("Texture conversion failed (exit %s): %s" % (completed.returncode, detail))
        if decoded_file.stat().st_size > MAX_RGBA_BYTES + 148:
            raise ValueError("Decoded image exceeds the 256 MiB limit")
        decoded = decoded_file.read_bytes()
        layout = rgba_layout(decoded)
    width, height = layout["width"], layout["height"]
    if not width or not height or width * height * 4 > MAX_RGBA_BYTES:
        raise ValueError("Decoded DDS dimensions exceed the memory limit")
    pixels = np.frombuffer(decoded, np.uint8, count=width * height * 4, offset=148).reshape(height, width, 4)
    step = max(1, (max(width, height) + MAX_PREVIEW_SIDE - 1) // MAX_PREVIEW_SIDE)
    pixels = pixels[::step, ::step].copy()
    if hair_mask:
        _route_hair_mask(pixels, np)
    if not alpha:
        pixels[:, :, 3] = 255
    height, width = pixels.shape[:2]
    scanlines = b"".join(b"\x00" + row.tobytes() for row in pixels)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(scanlines, 6)) + chunk(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def _unique_child(directory, name, directory_only=False):
    try:
        matches = [p for p in Path(directory).iterdir()
                   if p.name.casefold() == name.casefold() and not p.is_symlink()
                   and (p.is_dir() if directory_only else p.is_file())]
    except OSError:
        return None, 0
    return matches[0] if len(matches) == 1 else None, len(matches)


def _install_material_relative_pictures(preview):
    """Resolve renamed-pack links in memory, never repair source/game files.

    MTLS/JMTL references contain the old character path's hashes in many ports.
    An exact same-scope material and a unique, explicitly named color DDS are
    usable for display even when that path no longer matches the folder name.
    Existing valid links win. Ambiguous/missing assets remain unresolved.
    """
    original = preview.material_pictures
    if getattr(original, '_mykelovve_material_relative', False):
        return

    def pictures(model_path, tex_index, mat_index):
        result = original(model_path, tex_index, mat_index)
        scope = Path(model_path).parent
        material_dir, material_count = _unique_child(scope, 'Materials', True)
        texture_dir, texture_count = _unique_child(scope, 'Textures', True)
        sidecar, _ = _unique_child(scope, Path(model_path).stem + '.mtls')
        names = []
        if sidecar:
            try:
                names = [str(name) for name, _ in preview.read_mtls(str(sidecar))]
            except (OSError, ValueError, struct.error, IndexError):
                pass
        if not names and material_dir:
            names = [p.stem for p in material_dir.iterdir()
                     if p.is_file() and p.suffix.casefold() == '.jmtl']
        for name in dict.fromkeys(names):
            key = name.casefold()
            # MTLS names are data, not paths. Do not allow a material to escape
            # its own selected model scope or borrow another character's DDS.
            if not name or any(c in name for c in '/\\:') or name in ('.', '..'):
                continue
            current = result.get(key)
            if current and current.get('file') and Path(current['file']).is_file():
                _diagnostics.append({'kind': 'material_binding', 'model': str(model_path),
                                     'material': name, 'status': 'resolved', 'preview_only': True,
                                     'path': str(current['file']), 'shader': current.get('shader'),
                                     'declared_color_ref': current.get('color'),
                                     'declared_combo_ref': current.get('combo'),
                                     'method': 'existing declared material and texture links'})
                continue
            required = scope.name.casefold() == 'basemodel' and key in ('body', 'head')
            event = {'kind': 'material_binding', 'model': str(model_path), 'material': name,
                     'status': 'unresolved', 'preview_only': True}
            if material_count == 0 and texture_count == 1 and texture_dir is not None:
                # One-file material library (2K25-style .mtls, no .jmtl files):
                # show the color picture named after the material.
                wanted = ('eye_color' if key in ('eye_l', 'eye_r') else key + '_color')
                picture, count = _unique_child(texture_dir, wanted + '.dds')
                shader = LIBRARY_SHADERS.get(key, 21)
                if picture is not None:
                    result[key] = {'shader': shader, 'color': None, 'variant': None, 'combo': None,
                                   'root': None, 'tip': None, 'npc': False, 'file': str(picture), 'where': 'mod'}
                    _diagnostics.append(dict(event, status='recovered', path=str(picture), shader=shader,
                                             method='one-file material library with a same-named local picture'))
                    continue
            if material_count != 1 or material_dir is None:
                if required:
                    _diagnostics.append(dict(event, error='Local Materials folder is missing or ambiguous'))
                continue
            material, count = _unique_child(material_dir, name + '.jmtl')
            if count != 1 or material is None:
                if required or count > 1:
                    _diagnostics.append(dict(event, error='Local material file is missing or ambiguous'))
                continue
            try:
                info = dict(preview.read_jmtl(str(material)))
            except (OSError, ValueError, struct.error, IndexError):
                if required:
                    _diagnostics.append(dict(event, error='Local material file could not be read'))
                continue
            is_hair = info.get('shader') == preview.HAIR_SHADER and not info.get('npc')
            link = info.get('combo') if is_hair else info.get('color')
            direct = tex_index.get(link)
            method = 'local material with its declared texture hash'
            if direct and Path(direct).is_file():
                texture = Path(direct)
            else:
                texture = None
                if texture_count != 1 or texture_dir is None:
                    if required:
                        _diagnostics.append(dict(event, error='Local Textures folder is missing or ambiguous'))
                    continue
                stem = key[:-6] if is_hair and key.endswith('_alpha') else key
                stems = [stem + ('_rai' if is_hair else '_color')]
                if key in ('eye_l', 'eye_r'):
                    stems.append('eye_color')
                # A no-link software/default material is intentional unless it
                # is the explicit body/head material with its local color DDS.
                if link in (None,) + tuple(preview.NO_LINK) and not required:
                    continue
                problem = None
                for wanted in stems:
                    choices = [p for p in texture_dir.iterdir()
                               if p.is_file() and not p.is_symlink()
                               and p.suffix.casefold() == '.dds' and p.stem.casefold() == wanted]
                    if len(choices) > 1:
                        problem = 'More than one matching local color DDS'; break
                    if len(choices) == 1:
                        candidate = choices[0]
                        try:
                            with candidate.open('rb') as handle:
                                valid = handle.read(4) == b'DDS '
                        except OSError:
                            valid = False
                        if valid:
                            texture = candidate
                        else:
                            problem = 'Matching local picture is not a readable DDS'
                        break
                if texture is None:
                    if required or problem:
                        _diagnostics.append(dict(event, error=problem or 'Matching local color DDS is missing'))
                    continue
                method = 'unique material-relative DDS in the same model scope'
            info.update(file=str(texture), where='mod')
            result[key] = info
            _diagnostics.append(dict(event, status='recovered', path=str(texture), jmtl=str(material),
                                     declared_ref=link, shader=info.get('shader'), method=method))
        return result

    pictures._mykelovve_material_relative = True
    pictures._mykelovve_original = original
    preview.material_pictures = pictures


def _route_hair_mask(pixels, np):
    """Put a hair map's strand coverage where the viewer reads it (green).

    The viewer draws hair with transparency from the green channel and drops
    anything under 40%. Many 2K26 hair maps (``*_rai``) store the strands in
    red or blue instead, so the hair looked missing. Keep green when it looks
    like a strand mask; otherwise use the channel that does. Preview only: game
    files are never changed.
    """
    best, best_score = None, -1.0
    green = pixels[:, :, 1]
    # Short or sparse hair (a fringe, a beard) can cover only ~10% of its map;
    # a crisp, mostly black-or-white green channel is still the strand mask.
    if (float((green > 102).mean()) >= .05
            and float(((green < 26) | (green > 229)).mean()) >= .8):
        _diagnostics.append({"status": "hair_mask", "channel": "G"})
        return
    for channel in (1, 0, 2):  # green first: stock maps already use it
        values = pixels[:, :, channel]
        coverage = float((values > 102).mean())
        if not .15 <= coverage <= .9:
            continue
        contrast = float(((values < 26) | (values > 229)).mean())
        score = contrast + (.25 if channel == 1 else 0.0)
        if score > best_score:
            best, best_score = channel, score
    if best is not None and best != 1:
        pixels[:, :, 1] = pixels[:, :, best]
    _diagnostics.append({"status": "hair_mask", "channel": "RGB"[best] if best is not None else None})


def install(renderer=None):
    """Install before renderer() or build(); safe to call repeatedly."""
    if renderer is None:
        import gmf_preview as renderer
    original = renderer._decode_picture
    if getattr(original, "_mykelovve_resize_fallback", False):
        preview, _ = renderer.renderer()
        _install_material_relative_pictures(preview)
        return renderer

    def decode_picture(path, alpha=False):
        if Path(str(path)).stem.casefold().endswith("_rai"):
            # Hair maps: route the real strand channel into green for the viewer.
            try:
                return _fallback_picture(path, alpha, hair_mask=True)
            except (OSError, ValueError, struct.error, subprocess.TimeoutExpired, ImportError):
                pass
        try:
            picture = original(path, alpha)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            picture = None
        if picture:
            return picture
        try:
            picture = _fallback_picture(path, alpha)
            _diagnostics.append({"path": str(path), "status": "recovered", "method": "full decode then NumPy downsample"})
            return picture
        except (OSError, ValueError, struct.error, subprocess.TimeoutExpired) as error:
            _diagnostics.append({"path": str(path), "status": "failed", "error": str(error)})
            return None

    decode_picture._mykelovve_resize_fallback = True
    renderer._decode_picture = decode_picture
    preview, _ = renderer.renderer()
    _install_material_relative_pictures(preview)
    # The shipped version has no picture cache, but clear one if a future private
    # runtime adds it so a previously cached None cannot survive installation.
    page = sys.modules.get("gmf.preview_page")
    for function in (getattr(renderer, "_png_picture", None), getattr(page, "picture", None)):
        clear = getattr(function, "cache_clear", None)
        if clear:
            clear()
    return renderer


def _validate_png(url):
    if not isinstance(url, str) or not url.startswith("data:image/png;base64,"):
        raise ValueError("Texture is not an embedded PNG data URL")
    png = base64.b64decode(url.split(",", 1)[1], validate=True)
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("PNG signature is invalid")
    at, compressed, width, height, ended = 8, [], None, None, False
    while at + 12 <= len(png):
        size = struct.unpack_from(">I", png, at)[0]
        kind, data = png[at + 4:at + 8], png[at + 8:at + 8 + size]
        if at + size + 12 > len(png):
            raise ValueError("PNG chunk is truncated")
        crc = struct.unpack_from(">I", png, at + size + 8)[0]
        if zlib.crc32(kind + data) != crc:
            raise ValueError("PNG chunk CRC is invalid")
        if kind == b"IHDR":
            width, height, depth, colour, compression, filtering, interlace = struct.unpack(">IIBBBBB", data)
            if (depth, colour, compression, filtering, interlace) != (8, 6, 0, 0, 0):
                raise ValueError("Unexpected preview PNG pixel format")
            if not width or not height or max(width, height) > MAX_PREVIEW_SIDE:
                raise ValueError("PNG dimensions exceed the preview limit")
        elif kind == b"IDAT":
            compressed.append(data)
        elif kind == b"IEND":
            ended = True
            break
        at += size + 12
    if not ended or width is None:
        raise ValueError("PNG is incomplete")
    expected = (width * 4 + 1) * height
    decoder = zlib.decompressobj()
    pixels = decoder.decompress(b"".join(compressed), expected + 1)
    if len(pixels) != expected or not decoder.eof:
        raise ValueError("PNG pixel payload has the wrong size")
    result = {"width": width, "height": height, "png_bytes": len(png)}
    stride = width * 4 + 1
    # Both formatter PNG encoders use filter type 0. Other valid PNG filters
    # remain accepted; alpha statistics are simply omitted for those images.
    if all(pixels[row * stride] == 0 for row in range(height)):
        alpha = b"".join(pixels[row * stride + 4:(row + 1) * stride:4] for row in range(height))
        result.update(alpha_min=min(alpha), alpha_max=max(alpha), transparent_pixels=alpha.count(0),
                      opaque_pixels=alpha.count(255), partial_alpha_pixels=len(alpha) - alpha.count(0) - alpha.count(255),
                      # Really partly clear, ignoring compression noise near 0 and 255.
                      soft_alpha_pixels=sum(alpha.count(v) for v in range(16, 240)))
    return result


def inspect_preview(path):
    """Validate actual inline pictures and their mesh indices, not just JMTLs."""
    source = Path(path).read_text(encoding="utf-8")
    found = re.search(r'<script\s+id="data"\s+type="application/json">(.*?)</script>', source, re.S)
    if not found:
        raise ValueError("Preview HTML has no model payload")
    payload = json.loads(found.group(1))
    textures, invalid = [], []
    for index, url in enumerate(payload.get("textures", [])):
        try:
            textures.append(dict(index=index, **_validate_png(url)))
        except (ValueError, zlib.error, struct.error) as error:
            invalid.append({"index": index, "error": str(error)})
    textured, missing, missing_alpha, fallbacks = [], [], [], []
    for part in payload.get("parts", []):
        for group in part.get("groups", []):
            index = group.get("tex", -1)
            row = {"mesh": part.get("name"), "material": group.get("mat"),
                   "kind": group.get("kind"), "source": group.get("where"), "texture_index": index}
            if isinstance(index, int) and 0 <= index < len(payload.get("textures", [])):
                textured.append(row)
                texture = next((item for item in textures if item["index"] == index), {})
                if group.get("kind") == "lash" and texture.get("alpha_min") == 255:
                    invalid.append({**row, "error": "Eyelash picture has no transparency"})
            elif index != -1:
                invalid.append({**row, "error": "Mesh references an invalid texture index"})
            else:
                fallbacks.append(row)
                if group.get("where") == "mod" and group.get("kind") in ("skin", "gear", "cut"):
                    missing.append(row)
                if group.get("kind") in ("lash", "cut", "see"):
                    missing_alpha.append(row)
    events = diagnostics()
    binding_events = [event for event in events if event.get("kind") == "material_binding"]
    missing_skin = [row for row in fallbacks if str(row.get('material')).casefold() in ('body', 'head')]
    binding_failures = [event for event in binding_events if event.get('status') == 'unresolved'
                        and any(str(row.get('material')).casefold() == str(event.get('material')).casefold()
                                for row in fallbacks)]
    decoder_failures = [event for event in events if event.get("status") == "failed"]
    return {"embedded_pngs": len(textures), "textures": textures, "invalid_textures": invalid,
            "textured_groups": textured, "missing_mod_pictures": missing, "fallback_groups": fallbacks,
            "missing_alpha_pictures": missing_alpha,
            "material_binding_events": binding_events, "material_binding_failures": binding_failures,
            "missing_skin_pictures": missing_skin,
            "decoder_events": events, "decoder_failures": decoder_failures,
            "payload_valid": not invalid and not missing and not missing_alpha and not missing_skin
                             and not binding_failures and not decoder_failures}


def annotate_failures(path, report):
    """Show incomplete picture embedding in the page instead of silently gray."""
    failures = (report.get("missing_mod_pictures", []) + report.get("missing_alpha_pictures", [])
                + report.get("missing_skin_pictures", []))
    invalid = report.get("invalid_textures", [])
    decode_failures = report.get("decoder_failures", [])
    binding_failures = report.get("material_binding_failures", [])
    if not failures and not invalid and not decode_failures and not binding_failures:
        return
    materials = ", ".join(sorted({str(item.get("material")) for item in failures}))
    message = "Some preview pictures could not be embedded"
    if materials:
        message += ": " + materials
    if invalid:
        message += ". %d embedded image error(s)." % len(invalid)
    if decode_failures:
        message += ". %d texture decode failure(s); see the application log." % len(decode_failures)
    if binding_failures:
        message += ". Local color pictures are missing or ambiguous; see the application log."
    warning = '<p style="color:#ffc94a;font-weight:600">' + html.escape(message) + "</p>"
    target = Path(path)
    target.write_text(target.read_text(encoding="utf-8").replace('<div id="foot">', '<div id="foot">' + warning, 1), encoding="utf-8")


# The Mykelovve look (same as the Profile Editor): charcoal panels, red accent,
# Barlow type, and a lit studio backdrop behind the model. Only styling is
# added; the viewer's geometry, shaders and controls are untouched.
_MK_STYLE = """<style id="mk-style">
:root,:root[data-theme="light"]{--bg:#2b2d33;--panel:#202026;--line:#383841;--text:#f8f8fa;--dim:#b6b6c1;
--accent:#ff4a5a;--btn:#2a2a31;--btnon:#d9112b;--mkred:#d9112b}
html,body{font:15px/1.45 Barlow,"Segoe UI",system-ui,sans-serif;background:#141417}
#view{background:radial-gradient(ellipse 70% 75% at 50% 42%,#8d909b 0%,#5b5e68 38%,#33353c 72%,#1c1d22 100%)}
#view::after{content:"";position:absolute;left:0;right:0;bottom:0;height:3px;background:var(--mkred)}
h1{font:italic 800 18px/1.1 "Barlow Condensed","Arial Narrow",Impact,sans-serif;text-transform:uppercase;
letter-spacing:.2px;background:rgba(20,20,23,.82);border-color:transparent;backdrop-filter:blur(6px)}
.group{border:0;border-radius:8px;background:rgba(20,20,23,.82);backdrop-filter:blur(6px);gap:2px;padding:3px}
.group button{background:transparent;border:0;border-radius:6px;padding:8px 14px;font-weight:600;color:var(--text)}
.group button:hover{background:#34343c}
.group button.on{background:var(--mkred);color:#fff}
#help{background:rgba(20,20,23,.82);border:0;color:var(--dim);backdrop-filter:blur(6px)}
#side{background:#18181c;border-left:1px solid #26262c}
#side h2{font:italic 800 20px/1.1 "Barlow Condensed","Arial Narrow",Impact,sans-serif;text-transform:uppercase}
.item{background:#202026;margin-bottom:6px}
.item:hover{background:#2a2a31}
.item.on{border-color:var(--mkred);background:#2a2a31}
</style>"""

_MK_FONTS = ('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?'
             'family=Barlow:wght@400;600&family=Barlow+Condensed:ital,wght@1,800&display=swap">')


def restyle_page(path):
    """Give a built preview page the Mykelovve look. Safe to call twice.

    The backdrop is a CSS light behind a transparent canvas, so the model is
    drawn exactly as before. If the viewer code ever changes so that the
    canvas cannot be made transparent, only the colours change.
    """
    path = Path(path)
    source = path.read_text(encoding="utf-8")
    if 'id="mk-style"' in source:
        return False
    cut = source.find("</style>")
    if cut < 0:
        return False
    cut += len("</style>")
    source = source[:cut] + "\n" + _MK_FONTS + "\n" + _MK_STYLE + source[cut:]
    source = source.replace("gl.clearColor(bg[0], bg[1], bg[2], 1)", "gl.clearColor(0, 0, 0, 0)", 1)
    path.write_text(source, encoding="utf-8")
    return True


def fix_solid_see_through(path, partial_share=.05):
    """Draw 'see-through' cloth with solid or cut-out pictures as cut-outs.

    Some authors flag ordinary cloth as see-through in the material (Moxley's
    T-shirt and denim vest from the ASYLUM pack). The viewer draws those last
    without depth, so the back of the jacket showed through the front of a
    fully solid T-shirt. When the picture is solid, or only fully clear in
    places (frayed edges; values within 16 of solid or clear count as such,
    since compression leaves 250-254 in solid areas), the game shows it solid with clear holes: the
    viewer's cut-out drawing gives that with correct depth. Cloth whose
    picture really is partly clear (mesh, lace) is left see-through.
    """
    path = Path(path)
    source = path.read_text(encoding="utf-8")
    found = re.search(r'(<script\s+id="data"\s+type="application/json">)(.*?)(</script>)', source, re.S)
    if not found:
        return []
    payload = json.loads(found.group(2))
    stats = {}
    for index, url in enumerate(payload.get("textures", [])):
        try:
            stats[index] = _validate_png(url)
        except (ValueError, zlib.error, struct.error):
            pass
    changed = []
    for part in payload.get("parts", []):
        for group in part.get("groups", []):
            info = stats.get(group.get("tex", -1))
            if group.get("kind") != "see" or not info or "soft_alpha_pixels" not in info:
                continue
            total = info["width"] * info["height"]
            if info["soft_alpha_pixels"] <= partial_share * total:
                group["kind"] = "cut"
                changed.append({"mesh": part.get("name"), "material": group.get("mat")})
    if changed:
        text = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
        source = source[:found.start(2)] + text + source[found.end(2):]
        path.write_text(source, encoding="utf-8")
    return changed
