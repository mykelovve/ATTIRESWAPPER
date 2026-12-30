"""WWE 2K26 draft attire merge, executed by an external Windows Blender.

Usage: blender --background --factory-startup --disable-autoexec
  --python-exit-code 1 --python swap_worker.py -- job.json

Source files are never edited. Exported models are visual drafts: the supplied
addon cannot retarget the two sources' external YCL/WDF solver payloads safely.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import traceback
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from swap_job import sha256, validate_job


def progress(fraction, step):
    print('SWAP_PROGRESS ' + json.dumps({'fraction': fraction, 'step': step}), flush=True)


def clean_mesh(name):
    return re.sub(r'\.\d{3,}$', '', name.split('!', 1)[0].split('$', 1)[0])


def _json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.writing')
    temporary.write_text(json.dumps(value, indent=2, default=str), encoding='utf-8')
    os.replace(temporary, path)


def _manifest(directory):
    return {p.relative_to(directory).as_posix(): sha256(p)
            for p in sorted(Path(directory).rglob('*')) if p.is_file()}


def _repair_missing_eyelash(base_directory, character_name, enabled=True):
    """Repair one absent eyelash texture binding on an OUTPUT copy only.

    Populated bindings, other shaders, custom materials, ambiguous paths and
    missing textures are deliberately left alone. No geometry/texture/MTLS is
    touched. The caller still verifies every other copied BaseModel byte.
    """
    if not enabled:
        return []
    from WWE2K_MDL.Blender.Extras.jmtl_resolver import extract_full_material_metadata
    from WWE2K_MDL.Serialize.jmtl_writer import write_jmtl
    base_directory = Path(base_directory)

    def unique(directory, name, is_directory=False):
        matches = [p for p in directory.iterdir() if p.name.casefold() == name.casefold()
                   and (p.is_dir() if is_directory else p.is_file())]
        return matches[0] if len(matches) == 1 else None

    materials = unique(base_directory, 'Materials', True)
    textures = unique(base_directory, 'Textures', True)
    if materials is None or textures is None:
        return []
    material = unique(materials, 'eyelash.jmtl')
    texture = unique(textures, 'eyelash_color.dds')
    if material is None or texture is None:
        return []
    before = material.read_bytes()
    metadata = extract_full_material_metadata(before)
    if not metadata or metadata.get('shader_byte') != 0x14:
        return []
    if metadata.get('color_map_hash') not in (None, 0, 0xFFFFFFFFFFFFFFFF):
        return []
    with texture.open('rb') as handle:
        header = handle.read(128)
    if len(header) != 128 or header[:4] != b'DDS ':
        return []
    texture_path = 'Characters/%s/%s/Textures/%s.tex' % (
        character_name, base_directory.name, texture.stem)
    wanted = _fnv(texture_path)
    after = write_jmtl(0x14, {'colorMap@ref': wanted})
    parsed = extract_full_material_metadata(after)
    if not parsed or parsed.get('shader_byte') != 0x14 or parsed.get('color_map_hash') != wanted:
        raise RuntimeError('Eyelash material repair did not round-trip its texture binding')
    material.write_bytes(after)
    return [{'relative_path': material.relative_to(base_directory).as_posix(),
             'reason': 'Missing eyelash color/alpha texture binding',
             'before_sha256': hashlib.sha256(before).hexdigest(),
             'after_sha256': hashlib.sha256(after).hexdigest(),
             'before_bytes': len(before), 'after_bytes': len(after),
             'texture_path': texture_path, 'texture_ref': wanted,
             'texture_sha256': sha256(texture), 'shader_byte': 0x14}]


def _old_attire_paint_plan(body, old_clothing, new_clothing, *, reach=3.0, touch=.6):
    """Where the base body skin may carry paint left for the old attire.

    Some bases have their old trunks painted onto the body picture (black
    under black trunks). When the new attire sits lower or is cut smaller,
    that paint shows as a band. This finds the body faces the old attire
    covered that the new attire leaves showing (in the ring or entrance),
    plus reference skin, as picture coordinates for _repaint_old_attire_skin.
    """
    import bmesh
    from mathutils.bvhtree import BVHTree

    def tree(objects):
        objects = [o for o in objects if o.data.polygons]
        if not objects:
            return None
        bm = bmesh.new()
        for o in objects:
            m = o.data.copy()
            m.transform(o.matrix_world)
            bm.from_mesh(m)
            bpy.data.meshes.remove(m)
        t = BVHTree.FromBMesh(bm)
        bm.free()
        return t

    import bpy
    uv_layer = body.data.uv_layers.active
    if uv_layer is None:
        return None
    flag = lambda o: int(o.mdl_properties.appearance_flag) & 3
    old = tree(old_clothing)
    ring = tree([o for o in new_clothing if flag(o) != 1])
    entrance = tree([o for o in new_clothing if flag(o) != 2])
    if old is None:
        return None
    world, rot = body.matrix_world, body.matrix_world.to_3x3()

    def covered(t, point, normal):
        if t is None:
            return False
        if t.ray_cast(point + normal * .05, normal, reach)[0] is not None:
            return True
        # Fabric right beside the skin counts only if it lies over it: skin
        # just past a waistband's edge is close to the fabric but shows.
        hit = t.find_nearest(point, touch)
        return hit[0] is not None and (hit[0] - point).dot(normal) > -.05

    under_old, showing = [], []
    for v in body.data.vertices:
        point, normal = world @ v.co, (rot @ v.normal).normalized()
        under_old.append(covered(old, point, normal))
        showing.append(not covered(ring, point, normal) or not covered(entrance, point, normal))
    # A garment edge can cross a face whose corners are all covered, so one
    # ring of neighbouring faces under the old attire comes along too.
    edge = set()
    for poly in body.data.polygons:
        verts = list(poly.vertices)
        if any(under_old[i] for i in verts) and any(showing[i] for i in verts):
            edge.update(verts)
    faces, skin = [], []
    for poly in body.data.polygons:
        verts = list(poly.vertices)
        uvs = [tuple(uv_layer.data[i].uv) for i in poly.loop_indices]
        if any(under_old[i] for i in verts) and any(i in edge for i in verts):
            faces.append(uvs)
        elif all(showing[i] and not under_old[i] for i in verts):
            skin.extend(uvs)
    return {'faces': faces, 'skin_uvs': skin[::7],
            'old_covered_vertices': sum(under_old),
            'old_covered_showing_vertices': sum(1 for a, b in zip(under_old, showing) if a and b)}


def _body_color_texture(base_directory, character_name):
    """The body's colour .dds in a BaseModel folder, found by its material binding."""
    from WWE2K_MDL.Blender.Extras.jmtl_resolver import extract_full_material_metadata
    base_directory = Path(base_directory)
    materials = [p for p in base_directory.iterdir() if p.is_dir() and p.name.casefold() == 'materials']
    textures = [p for p in base_directory.iterdir() if p.is_dir() and p.name.casefold() == 'textures']
    if len(materials) != 1 or len(textures) != 1:
        return None
    body = [p for p in materials[0].iterdir() if p.name.casefold() == 'body.jmtl']
    if len(body) != 1:
        return None
    meta = extract_full_material_metadata(body[0].read_bytes()) or {}
    wanted = meta.get('color_map_hash')
    for p in textures[0].iterdir():
        if p.is_file() and p.suffix.casefold() == '.dds' and wanted == _fnv(
                'Characters/%s/%s/Textures/%s.tex' % (character_name, base_directory.name, p.stem)):
            return p
    return None


def _repaint_old_attire_skin(base_directory, character_name, plan, *, dark=.45, grow=2, solid=24, reach_px=40):
    """Paint skin over old-attire paint the new attire leaves showing (OUTPUT copy).

    Only texels inside the faces the plan found, and only those much darker
    than the base's own visible skin, are refilled from the skin around
    them. Tattoos and everything else on the picture keep their bytes.
    """
    if not plan or not plan['faces'] or not plan['skin_uvs']:
        return []
    import numpy as np
    import dxt1
    texture = _body_color_texture(base_directory, character_name)
    if texture is None:
        return []
    before = texture.read_bytes()
    try:
        width, height, _, _ = dxt1.header(before)
    except dxt1.DdsError:
        return []
    img = dxt1.decode_level(before, 0).astype(np.float32)
    lum = img @ np.array([.299, .587, .114], np.float32)

    def pixel(uv):
        return (min(width - 1, max(0, int(uv[0] % 1.0 * width))),
                min(height - 1, max(0, int((1 - uv[1] % 1.0) * height))))

    skin_lum = float(np.median([lum[y, x] for x, y in map(pixel, plan['skin_uvs'])]))
    if skin_lum < 40:
        return []
    region = np.zeros((height, width), bool)
    for tri in plan['faces']:
        pts = np.array([(u % 1.0 * width, (1 - v % 1.0) * height) for u, v in tri], np.float32)
        x0, y0 = np.floor(pts.min(0)).astype(int) - grow
        x1, y1 = np.ceil(pts.max(0)).astype(int) + grow
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, width - 1), min(y1, height - 1)
        if x1 < x0 or y1 < y0 or x1 - x0 > width // 4 or y1 - y0 > height // 4:
            continue
        ys, xs = np.mgrid[y0:y1 + 1, x0:x1 + 1]
        px, py = xs + .5, ys + .5
        inside = np.zeros(xs.shape, bool)
        for k in range(1, len(pts) - 1):  # fan of triangles (quads and n-gons)
            a, b, c = pts[0], pts[k], pts[k + 1]
            d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(d) < 1e-9:
                continue
            l1 = ((b[1] - c[1]) * (px - c[0]) + (c[0] - b[0]) * (py - c[1])) / d
            l2 = ((c[1] - a[1]) * (px - c[0]) + (a[0] - c[0]) * (py - c[1])) / d
            e = grow / max(1.0, float(np.abs(pts).max()))  # tiny slack, grown below
            inside |= (l1 >= -e) & (l2 >= -e) & (1 - l1 - l2 >= -e)
        region[y0:y1 + 1, x0:x1 + 1] |= inside
    for _ in range(grow):  # reach the UV-island edge texels too
        r = region.copy()
        r[1:] |= region[:-1]; r[:-1] |= region[1:]; r[:, 1:] |= region[:, :-1]; r[:, :-1] |= region[:, 1:]
        region = r
    # Paint is solid: a whole patch of the picture is dark. Tattoo line work,
    # nipples and shading are not, so they are never seeds.
    dark_mask = lum < dark * skin_lum
    r = solid
    ii = np.pad(dark_mask.astype(np.int32), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    full = np.zeros_like(dark_mask)
    k = 2 * r + 1
    full[r:height - r, r:width - r] = (ii[k:, k:] - ii[:-k, k:] - ii[k:, :-k] + ii[:-k, :-k]) == k * k
    # Seeds are deep inside big paint; grow through connected dark texels
    # (out to the paint's edges), then keep only what lies in the faces.
    paint = full
    for _ in range(r + reach_px):
        p = paint.copy()
        p[1:] |= paint[:-1]; p[:-1] |= paint[1:]; p[:, 1:] |= paint[:, :-1]; p[:, :-1] |= paint[:, 1:]
        paint = p & dark_mask
    paint &= region
    if paint.sum() < 16:
        return []
    for _ in range(6):  # soft dark edges of the paint (block compression smears them)
        p = paint.copy()
        p[1:] |= paint[:-1]; p[:-1] |= paint[1:]; p[:, 1:] |= paint[:, :-1]; p[:, :-1] |= paint[:, 1:]
        paint = p & (region | paint) & (lum < .9 * skin_lum)
    ys, xs = np.nonzero(paint)
    m = 48
    y0, y1 = max(ys.min() - m, 0), min(ys.max() + m + 1, height)
    x0, x1 = max(xs.min() - m, 0), min(xs.max() + m + 1, width)
    crop = img[y0:y1, x0:x1]
    want = paint[y0:y1, x0:x1]
    # Fill from the skin of the same faces, not from whatever lies past the
    # UV island's edge (another part's picture would tint the seam).
    known = ~want & (lum[y0:y1, x0:x1] >= .9 * skin_lum) & region[y0:y1, x0:x1]
    if known.sum() < 64:
        known = ~want & (lum[y0:y1, x0:x1] >= dark * skin_lum)
    img[y0:y1, x0:x1] = dxt1.pull_push_fill(crop, known, want)
    after, blocks = dxt1.patch(before, img, paint)
    texture.write_bytes(after)
    return [{'kind': 'old_attire_paint', 'relative_path': texture.relative_to(base_directory).as_posix(),
             'reason': 'Body picture painted for the old attire, left showing by the new attire',
             'before_sha256': hashlib.sha256(before).hexdigest(),
             'after_sha256': hashlib.sha256(after).hexdigest(),
             'repainted_texels': int(paint.sum()), 'blocks_rewritten': int(blocks),
             'skin_luminance': round(skin_lum, 1),
             'old_covered_showing_vertices': plan['old_covered_showing_vertices']}]


def _verify_copied_base(source_base, output_base, original_hashes, repairs):
    """Allow only the explicitly audited missing-eyelash binding exception."""
    from WWE2K_MDL.Blender.Extras.jmtl_resolver import extract_full_material_metadata
    if _manifest(source_base) != original_hashes:
        raise RuntimeError('Source BaseModel files changed during the job')
    expected = dict(original_hashes)
    paints = [r for r in repairs if r.get('kind') == 'old_attire_paint']
    repairs = [r for r in repairs if r.get('kind') != 'old_attire_paint']
    if len(paints) > 1:
        raise RuntimeError('Only one body texture repaint is allowed')
    for paint in paints:
        path = paint['relative_path']
        if (not path.casefold().startswith('textures/') or not path.casefold().endswith('.dds')
                or expected.get(path) != paint['before_sha256']
                or sha256(Path(output_base) / path) != paint['after_sha256']):
            raise RuntimeError('Unapproved BaseModel texture change')
        expected[path] = paint['after_sha256']
    if len(repairs) > 1:
        raise RuntimeError('Only one output eyelash material repair is allowed')
    for repair in repairs:
        path = repair['relative_path']
        if path.casefold() != 'materials/eyelash.jmtl' or expected.get(path) != repair['before_sha256']:
            raise RuntimeError('Unapproved BaseModel preservation exception')
        metadata = extract_full_material_metadata((Path(output_base) / path).read_bytes())
        if not metadata or metadata.get('shader_byte') != 0x14 or metadata.get('color_map_hash') != repair['texture_ref']:
            raise RuntimeError('Output eyelash binding failed final verification')
        expected[path] = repair['after_sha256']
    actual = _manifest(output_base)
    if actual != expected:
        raise RuntimeError('BaseModel preservation failed outside the allowed eyelash material repair')
    return actual


def _shader(mat):
    value = mat.get('vc_2k26_shader_byte')
    if value is None:
        return None
    return int(value, 0) if isinstance(value, str) else int(value)


def _import_model(path, source):
    import bpy
    before = set(bpy.data.objects)
    result = bpy.ops.import_vcskinmodel.load(
        filepath=str(path), import_shape_keys=True, split_material_groups=False,
        load_textures=True, load_attachment_points=True, load_goto_points=True,
        auto_apply_hpl=False)
    if result != {'FINISHED'}:
        raise RuntimeError('Import failed: %s (%s)' % (path, result))
    objects = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in objects if o.type == 'MESH']
    rigs = [o for o in objects if o.type == 'ARMATURE']
    if not meshes or len(rigs) != 1:
        raise RuntimeError('%s needs exactly one rig and at least one mesh; found %s rigs'
                           % (path, len(rigs)))
    for obj in objects:
        obj['swap_source'] = source
    candidates = [c for c in rigs[0].users_collection if c.get('vcmodel_source_path')]
    if len(candidates) != 1:
        raise RuntimeError('Cannot identify a single source model collection for %s' % path)
    collection = candidates[0]
    order = {o: i for i, o in enumerate(collection.objects)}
    meshes.sort(key=lambda obj: order.get(obj, 10**9))
    return {'objects': objects, 'meshes': meshes, 'rig': rigs[0], 'collection': collection}


_FINGER_BONE = re.compile(r'^J_(?:Index|Middle|Ring|Pinky|Thumb)F\d', re.I)


def _hand_tape_sides(obj):
    """Hands ('L'/'R') a hand-tape mesh wraps, or an empty set if it is not one.

    Hand tape follows the wrist and the finger roots. Forearm wristbands
    (mostly elbow-twist bones) and rings (fingers only) do not count.
    """
    totals = {}
    for vertex in obj.data.vertices:
        for group in vertex.groups:
            name = obj.vertex_groups[group.group].name
            totals[name] = totals.get(name, 0.0) + group.weight
    total = sum(totals.values())
    if not total:
        return set()
    wrist = sum(w for n, w in totals.items() if n.casefold().startswith('j_wrist')) / total
    fingers = sum(w for n, w in totals.items() if _FINGER_BONE.match(n)) / total
    if wrist < .08 or wrist + fingers < .25:
        return set()
    sides = set()
    for name, weight in totals.items():
        if weight / total > .02 and (name.casefold().startswith('j_wrist') or _FINGER_BONE.match(name)):
            sides.add(name[-1].upper())
    return sides & {'L', 'R'}


def _classify_mesh(obj):
    """Hair shader covers scalp/beard; mixed material meshes need manual work."""
    name = clean_mesh(obj.data.name)
    # Facial hair counts as hair: M_Combinations is the usual beard mesh name.
    if re.match(r'^[MS]_(?:Combinations?|Beard|Facial_?Hair|Mo?ustache|Goatee|Sideburns?)(?:$|[_0-9])', name, re.IGNORECASE):
        return 'hair'
    by_name = bool(re.match(r'^[MS]_Hair(?:$|[_0-9])', name, re.IGNORECASE))
    shaders = []
    for material in obj.data.materials:
        if material is not None:
            shaders.append(_shader(material))
    known = [value for value in shaders if value is not None]
    hair = [value == 0x16 for value in known]
    if any(hair) and (not all(hair) or len(known) != len(shaders)):
        raise ValueError('Mesh %s mixes hair and other/unknown shader materials; split it explicitly first'
                         % obj.data.name)
    # A mesh named as hair with a gear shader is hair gear the author filed
    # with the hair (a hair tie, a bun wrap): it goes where the hair goes.
    if by_name or (known and all(hair)):
        return 'hair'
    if name.casefold() in {'m_body', 'm_head', 'm_head_caruncle', 'm_eye', 'm_teeth',
                           'm_tongue', 'm_mouthbag', 'm_transb_eyelash'}:
        raise ValueError('Attire contains BaseModel geometry %s; refuse to replace identity meshes' % name)
    # S_ is a simulation cage. Known hair cages use S_Hair above. Unknown
    # material-free cages are retained with donor clothing, not guessed away.
    return 'clothing'


def _body_counts(meshes):
    return {clean_mesh(o.data.name).casefold(): len(o.data.vertices) for o in meshes
            if clean_mesh(o.data.name).casefold() in ('m_body', 'm_head')}


def _donor_body_counts(job):
    """Vertex counts of the donor pack's own body/head, or None without a BaseModel.

    Imported into an empty scene and removed again, so the swap scene never
    holds two baseModels (the add-on looks bodies up by mesh name).
    """
    import bpy
    from model_layout import one_model
    folder = next((p for p in job['donor_character'].iterdir()
                   if p.is_dir() and p.name.casefold() == 'basemodel'), None)
    if folder is None:
        job['_donor_base_model_identity'] = None
        return None
    model_path = one_model(folder, base=True)
    # HPL uses pre-dedup native indices. Equal Blender counts or even equal
    # Blender geometry cannot establish that the native remap is identical.
    job['_donor_base_model_identity'] = {'sha256': sha256(model_path), 'path': str(model_path)}
    donor_base = _import_model(model_path, 'donor_base_model')
    counts = _body_counts(donor_base['meshes'])
    from mathutils.bvhtree import BVHTree
    verts, tris, open_vertices = [], [], set()
    for obj in donor_base['meshes']:
        if clean_mesh(obj.data.name).casefold() not in ('m_body', 'm_head'):
            continue
        offset = len(verts)
        verts.extend(obj.matrix_world @ v.co for v in obj.data.vertices)
        obj.data.calc_loop_triangles()
        tris.extend(tuple(offset + i for i in t.vertices) for t in obj.data.loop_triangles)
        edge_faces = {}
        for polygon in obj.data.polygons:
            for key in polygon.edge_keys:
                edge_faces[key] = edge_faces.get(key, 0) + 1
        open_vertices.update(offset + i for key, count in edge_faces.items() if count == 1 for i in key)
    job['_donor_body_tree'] = BVHTree.FromPolygons(verts, tris, all_triangles=True) if tris else None
    # Triangles on an open cut of the donor body (a commentary torso stub ends
    # at the chest): near those, inside/outside cannot be told from the normal.
    job['_donor_body_open_tris'] = {i for i, t in enumerate(tris) if any(v in open_vertices for v in t)}
    job['_donor_shown_tris'] = _donor_shown_tris(job, donor_base['meshes'])
    for obj in donor_base['objects']:
        bpy.data.objects.remove(obj, do_unlink=True)
    for mesh in list(bpy.data.meshes):
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    return counts



def _donor_shown_tris(job, meshes):
    """Donor body triangles the donor attire leaves showing, per look.

    Read from the donor attire's own hide-mask on the donor's own body (the
    only body in the scene at this point), in the same triangle order as the
    donor body tree. None when the donor has no usable hide-mask, so nothing
    is decided from it. A fabric point just under skin the donor showed was
    never visible on the donor (a trunks waistband tucked under the belly);
    under hidden skin it was what covered that spot (a snug tape edge).
    """
    try:
        from WWE2K_MDL.Serialize.hpl_roundtrip import extract_hpl_from_mcd, apply_hpl_to_basemodel
        hpl = extract_hpl_from_mcd(str(job['donor_attire']))
        if not hpl or len(hpl) <= 32:
            return None
        ok, _ = apply_hpl_to_basemodel(hpl)
        if not ok:
            return None
    except Exception as error:  # the masks are a refinement; never fail the swap
        print('Donor hide-mask not read: %s' % error)
        return None
    shown = {'HPL_Ring': set(), 'HPL_Entrance': set()}
    offset = 0
    for obj in meshes:
        if clean_mesh(obj.data.name).casefold() not in ('m_body', 'm_head'):
            continue
        for name, triangles in shown.items():
            group = obj.vertex_groups.get(name)
            hidden = {v.index for v in obj.data.vertices for g in v.groups
                      if group is not None and g.group == group.index and g.weight > 0}
            for k, t in enumerate(obj.data.loop_triangles):
                if not any(i in hidden for i in t.vertices):
                    triangles.add(offset + k)
        offset += len(obj.data.loop_triangles)
    if not any(len(t) < offset for t in shown.values()):
        return None  # the mask hides nothing: no sign of what the author meant
    return shown


def _apply_donor_hpl(job, base, donor_counts, warnings):
    """Hide the base body under the donor clothing with the donor's own HPL masks.

    HPL stores pre-dedup native body vertex indices, so masks are reused only
    for the exact same BaseModel file, including its native vertex remap. The
    groups are added to the scene reference copy; the BaseModel files are still
    copied byte for byte, and the exporter embeds the masks in the new attire.
    """
    from WWE2K_MDL.Serialize.hpl_roundtrip import extract_hpl_from_mcd, apply_hpl_to_basemodel
    base_counts = _body_counts(base['meshes'])
    result = {'applied': False, 'base_counts': base_counts, 'donor_counts': donor_counts}
    donor_identity = job.get('_donor_base_model_identity') or {}
    base_path = job.get('base_model')
    base_hash = sha256(base_path) if base_path is not None else None
    donor_hash = donor_identity.get('sha256')
    if donor_identity.get('path'):
        donor_hash = sha256(donor_identity['path'])
    result['body_identity_check'] = {'method': 'exact_base_model_sha256',
                                     'base_sha256': base_hash,
                                     'donor_sha256': donor_hash}
    if donor_counts is None:
        result['reason'] = 'The attire donor has no BaseModel to confirm its body matches the base'
    elif set(base_counts) != {'m_body', 'm_head'} or donor_counts != base_counts:
        result['reason'] = 'The donor body/head vertex counts differ from the base'
    elif (not base_hash or donor_hash != base_hash
          or donor_hash != donor_identity.get('sha256')):
        result['reason'] = ('The donor BaseModel is not byte-identical to the base; '
                            'matching vertex counts cannot prove native mask indices match')
    else:
        hpl = extract_hpl_from_mcd(str(job['donor_attire']))
        if not hpl or len(hpl) <= 32:
            result['reason'] = 'The donor attire has no body hide-mask (HPL) data'
        else:
            ok, message = apply_hpl_to_basemodel(hpl)
            result.update(applied=bool(ok), message=message, hpl_bytes=len(hpl))
            if not ok:
                result['reason'] = message
    return result



def _clothing_visibility(obj):
    """(ring, entrance) visibility from the importer's appearance flag."""
    flag = int(getattr(getattr(obj, 'mdl_properties', None), 'appearance_flag', 128) or 128)
    entrance_only, ring_only = bool(flag & 1), bool(flag & 2)
    return (not entrance_only, not ring_only)


def _fabric_behind(tree, occluder, p, n, limit=4.0):
    """True when clothing lies just behind skin point ``p`` (inward along -n)
    before the ray leaves the body. Fabric on the far side of a thin limb
    does not count: that skin is not poking through anything."""
    hit = tree.ray_cast(p - n * .01, -n, limit)
    if hit[0] is None:
        return False
    far_side = occluder.ray_cast(p - n * .05, -n, limit) if occluder is not None else (None, None, None, None)
    return far_side[0] is None or hit[3] < far_side[3]


def _fabric_at_skin(tree, p, n, reach=.3):
    """True when same-facing clothing touches skin point ``p`` (within ``reach`` cm).

    A shoe sole lying on the sole of the foot, a hair above or below it: the
    rays that look for fabric outside or behind the skin start a little off
    the skin and miss a surface that close, which left specks of the foot
    showing through Moxley's soles. Hiding such skin cannot open a hole,
    because the fabric is right there facing the same way.
    """
    location, face_normal, _, distance = tree.find_nearest(p, reach)
    return location is not None and face_normal is not None and face_normal.dot(n) > .5


def _skin_poking_out(tree, occluder, p, n, poke=15.0):
    """Skin straight out from a same-facing clothing surface that sits inside the body."""
    if _fabric_behind(tree, occluder, p, n):
        return True
    location, face_normal, _, distance = tree.find_nearest(p, poke)
    if location is None or face_normal is None or distance <= 1e-4:
        return False
    if face_normal.dot(n) <= .5 or ((p - location) / distance).dot(face_normal) <= .9:
        return False
    # The fabric must be inside this body part, not across a gap or limb.
    far_side = occluder.ray_cast(p - n * .05, -n, distance + 1.0) if occluder is not None else (None, None, None, None)
    return far_side[0] is None


def _view_directions(n, tangent, other):
    """49 outward view directions: the normal plus three rings at 30, 60 and 85 degrees."""
    import math
    yield n
    for tilt in (math.radians(30), math.radians(60), math.radians(85)):
        for k in range(16):
            a = 2 * math.pi * k / 16
            side = tangent * math.cos(a) + other * math.sin(a)
            yield (n * math.cos(tilt) + side * math.sin(tilt)).normalized()


def _mask_material_reason(material, image_cache):
    """Return why a material cannot conservatively hide underlying skin.

    This reads the actual opacity graph rather than treating a gear shader
    number as proof of opacity. Alpha-textured faces are included only when
    the complete loaded image alpha is opaque; complex/unknown graphs are
    skipped instead of interpreting transparent pixels as solid clothing.
    """
    if material is None:
        return 'missing_material'
    if material.get('vc_2k26_alpha', False) or clean_mesh(material.name).casefold().endswith('_alpha'):
        return 'explicit_alpha_material'
    if not material.use_nodes or material.node_tree is None:
        if material.get('vc_2k26_color_map_hash') is not None:
            return 'unloaded_color_image_opacity'
        return None if material.diffuse_color[3] >= .9999 else 'transparent_material'
    outputs = [n for n in material.node_tree.nodes
               if n.type == 'OUTPUT_MATERIAL' and getattr(n, 'is_active_output', True)]
    if len(outputs) != 1:
        return 'unverified_surface_graph'
    surface = outputs[0].inputs.get('Surface')
    if surface is None or len(surface.links) != 1:
        return 'unverified_surface_graph'
    shader = surface.links[0].from_node
    if shader.type == 'BSDF_TRANSPARENT':
        return 'transparent_shader'
    if shader.type != 'BSDF_PRINCIPLED':
        return 'unverified_surface_graph'
    color = shader.inputs.get('Base Color')
    if (material.get('vc_2k26_color_map_hash') is not None
            and (color is None or not color.is_linked)):
        return 'unloaded_color_image_opacity'
    alpha = shader.inputs.get('Alpha')
    if alpha is None:
        return 'unverified_alpha'
    if not alpha.is_linked:
        return None if alpha.default_value >= .9999 else 'transparent_material'
    if len(alpha.links) != 1:
        return 'unverified_alpha_graph'
    link = alpha.links[0]
    if link.from_node.type != 'TEX_IMAGE' or link.from_socket.name != 'Alpha':
        return 'unverified_alpha_graph'
    image = link.from_node.image
    if image is None or not image.has_data:
        return 'unloaded_alpha_image'
    if image.alpha_mode == 'NONE' or image.channels < 4:
        return None
    key = image.as_pointer()
    if key not in image_cache:
        pixels = image.pixels
        # 4096x4096 RGBA is the largest image scanned automatically. Slice in
        # bounded chunks so an opaque map does not allocate another full image.
        if len(pixels) > 64 * 1024 * 1024:
            image_cache[key] = 'alpha_image_exceeds_scan_limit'
        elif not len(pixels) or image.channels != 4:
            image_cache[key] = 'unverified_alpha_image'
        else:
            reason = None
            for start in range(0, len(pixels), 65536):
                values = pixels[start:min(start + 65536, len(pixels))]
                if any(not value >= .9999 for value in values[3::4]):
                    reason = 'transparent_alpha_image'
                    break
            image_cache[key] = reason
    return image_cache[key]



def _cut_out_alpha(material, cache):
    """Return the colour picture's alpha when it cuts holes in the cloth.

    Some garments carry whole sleeves or panels that the game never shows:
    the colour picture is clear there (Kyle Fletcher's jacket is a vest cut
    from a long-sleeved mesh). Only a picture whose alpha is almost all fully
    clear or fully solid counts, so a soft alpha used for something else
    never removes cloth. Returns (alpha rows, width, height) or None.
    """
    if material is None or not material.use_nodes or material.node_tree is None:
        return None
    key = material.as_pointer()
    if key in cache:
        return cache[key]
    cache[key] = None
    shaders = [n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED']
    color = shaders[0].inputs.get('Base Color') if len(shaders) == 1 else None
    if color is None or len(color.links) != 1 or color.links[0].from_node.type != 'TEX_IMAGE':
        return None
    image = color.links[0].from_node.image
    if image is None or image.channels != 4 or image.alpha_mode == 'NONE':
        return None
    import numpy as np
    width, height = image.size
    if not width or not height or width * height * 4 > 64 * 1024 * 1024:
        return None
    pixels = np.empty(width * height * 4, dtype=np.float32)
    try:
        image.pixels.foreach_get(pixels)  # reading loads a picture not yet in memory
    except (RuntimeError, ValueError):
        return None
    alpha = pixels[3::4].reshape(height, width)
    clear = float((alpha < .5).mean())
    soft = float(((alpha > 16 / 255) & (alpha < 239 / 255)).mean())
    if clear < .01 or soft > .05:
        return None
    cache[key] = (alpha, width, height)
    return cache[key]


def _generate_hpl(base, clothing, outward=2.5, inward=4.0, poke=15.0, *,
                  interior_meshes=(), diagnostics=None, _trees_out=None):
    """Hide base body vertices that the donor clothing covers, per ring/entrance.

    A body vertex is covered when the clothing surface lies within ``outward``
    cm along its outward normal, or within ``inward`` cm behind it. A mask
    vertex also requires every incident body triangle to pass edge, centroid
    and interior coverage probes, because HPL can hide a whole face when one
    vertex is masked. This is conservative sampled rest-pose coverage, not a
    proof for every pixel or animated pose. Groups modify only the scene copy.
    """
    from mathutils.bvhtree import BVHTree
    diagnostics = {} if diagnostics is None else diagnostics
    diagnostics.update(scope='sampled_rest_pose_triangle_coverage', skipped_objects=[],
                       skipped_material_faces=[], eligible_clothing_triangles=0,
                       limits=['Finite face probes do not prove every pixel or animated pose.',
                               'Transparent or unverified opacity faces do not hide skin.'])
    interior_meshes = {str(name).casefold() for name in interior_meshes}
    image_cache, material_cache, cutout_cache = {}, {}, {}
    sets = {'HPL_Ring': [], 'HPL_Entrance': []}
    for obj in clothing:
        name = clean_mesh(obj.data.name)
        if name.casefold().startswith('s_') or not obj.data.polygons:
            continue
        if ('mouthguard' in name.casefold() or 'mouth_guard' in name.casefold()
                or name.casefold() in interior_meshes):
            diagnostics['skipped_objects'].append({'mesh': name, 'reason': 'interior_accessory'})
            continue
        eligible, skipped = [], {}
        hidden_by_design = _DONOR_HIDDEN.get(obj.name, set())
        if obj.name in _EASED:
            # Eased, not fitted: the points tucked under shown donor skin are
            # still under the skin, and that skin must stay to hide them.
            hidden_by_design = hidden_by_design | _UNDER_SHOWN_SKIN.get(obj.name, set())
        obj.data.calc_loop_triangles()
        uv_layer = obj.data.uv_layers.active
        for triangle in obj.data.loop_triangles:
            if hidden_by_design and any(v in hidden_by_design for v in triangle.vertices):
                skipped['hidden_inside_donor_body'] = skipped.get('hidden_inside_donor_body', 0) + 1
                continue
            index = obj.data.polygons[triangle.polygon_index].material_index
            material = obj.data.materials[index] if index < len(obj.data.materials) else None
            key = material.as_pointer() if material is not None else None
            if key not in material_cache:
                material_cache[key] = _mask_material_reason(material, image_cache)
            reason = material_cache[key]
            cut = None if reason or uv_layer is None else _cut_out_alpha(material, cutout_cache)
            if cut is not None:
                alpha, width, height = cut
                corners = [uv_layer.data[loop].uv for loop in triangle.loops]
                points = corners + [sum(corners, corners[0] * 0) / 3]
                seen = sum(float(alpha[min(int((uv.y % 1) * height), height - 1),
                                       min(int((uv.x % 1) * width), width - 1)]) for uv in points)
                if seen / len(points) < .5:
                    reason = 'cut_out_by_picture'
            if reason:
                skipped[reason] = skipped.get(reason, 0) + 1
            else:
                eligible.append(tuple(triangle.vertices))
        diagnostics['skipped_material_faces'].extend(
            {'mesh': name, 'reason': reason, 'triangles': count}
            for reason, count in skipped.items())
        if not eligible:
            continue
        diagnostics['eligible_clothing_triangles'] += len(eligible)
        ring, entrance = _clothing_visibility(obj)
        if ring:
            sets['HPL_Ring'].append((obj, eligible))
        if entrance:
            sets['HPL_Entrance'].append((obj, eligible))
    trees = {}
    for name, objs in sets.items():
        verts, tris = [], []
        for obj, eligible in objs:
            offset = len(verts)
            verts.extend(obj.matrix_world @ v.co for v in obj.data.vertices)
            tris.extend(tuple(offset + i for i in triangle) for triangle in eligible)
        trees[name] = BVHTree.FromPolygons(verts, tris, all_triangles=True) if tris else None
    bodies = [o for o in base['meshes'] if clean_mesh(o.data.name).casefold() in ('m_body', 'm_head')]
    body_vertices, body_triangles = [], []
    for body in bodies:
        offset = len(body_vertices)
        body_vertices.extend(body.matrix_world @ v.co for v in body.data.vertices)
        body.data.calc_loop_triangles()
        body_triangles.extend(tuple(offset + i for i in triangle.vertices)
                              for triangle in body.data.loop_triangles)
    occluder = (BVHTree.FromPolygons(body_vertices, body_triangles, all_triangles=True)
                if body_triangles else None)
    if _trees_out is not None:
        _trees_out.update(trees)
        _trees_out['body'] = occluder
    result = {}
    for body in bodies:
        mesh = body.data
        is_body = clean_mesh(mesh.name).casefold() == 'm_body'
        # An authored-mask import can leave groups populated, including after
        # a partial import failure. Start both scenes empty so excluded or
        # uncovered skin cannot retain a stale hidden-vertex assignment.
        for name in sets:
            group = body.vertex_groups.get(name)
            if group is not None:
                group.remove(list(range(len(mesh.vertices))))
        normal_matrix = body.matrix_world.to_3x3().inverted().transposed()
        points = [body.matrix_world @ v.co for v in mesh.vertices]
        normals = [(normal_matrix @ v.normal).normalized() for v in mesh.vertices]
        neighbors = [[] for _ in mesh.vertices]
        for edge in mesh.edges:
            a, b = edge.vertices
            neighbors[a].append(b)
            neighbors[b].append(a)
        mesh.calc_loop_triangles()
        triangles = [tuple(triangle.vertices) for triangle in mesh.loop_triangles]
        incident = [[] for _ in mesh.vertices]
        for index, triangle in enumerate(triangles):
            for vertex in triangle:
                incident[vertex].append(index)
        counts = {}
        face_checks = {}
        for name, tree in trees.items():
            if tree is None:
                continue
            def covered_point(point, normal):
                if normal.length < .5:
                    return False
                normal = normal.normalized()
                hit = tree.ray_cast(point + normal * .01, normal, outward)[0]
                return (hit is not None
                        or _fabric_at_skin(tree, point, normal)
                        or _fabric_behind(tree, occluder, point, normal, inward)
                        or (is_body and _skin_poking_out(tree, occluder, point, normal, poke)))
            covered = set()
            for i, (p, n) in enumerate(zip(points, normals)):
                if covered_point(p, n):
                    covered.add(i)
            face_covered = []
            probes = ((.5, .5, 0), (.5, 0, .5), (0, .5, .5),
                      (1/3, 1/3, 1/3), (.6, .2, .2), (.2, .6, .2), (.2, .2, .6))
            for triangle in triangles:
                ok = all(vertex in covered for vertex in triangle)
                if ok:
                    a, b, c = triangle
                    for x, y, z in probes:
                        p = points[a]*x + points[b]*y + points[c]*z
                        n = normals[a]*x + normals[b]*y + normals[c]*z
                        if not covered_point(p, n):
                            ok = False
                            break
                face_covered.append(ok)
            masked = [i for i in covered if neighbors[i] and incident[i]
                      and all(j in covered for j in neighbors[i])
                      and all(face_covered[j] for j in incident[i])]
            if masked:
                group = body.vertex_groups.get(name) or body.vertex_groups.new(name=name)
                group.add(masked, 1.0, 'REPLACE')
            counts[name] = len(masked)
            face_checks[name] = {'vertex_hits': len(covered),
                                 'sampled_triangles_covered': sum(face_covered),
                                 'triangles': len(triangles)}
        result[clean_mesh(mesh.name)] = {'vertices': len(points), 'masked': counts,
                                         'face_coverage': face_checks}
    return result



def _prune_visible_masks(base, clothing, *, _coverage_trees=None):
    """Un-hide every masked body point that can be seen from outside.

    Applies to all masks, including a donor's own, so no mask opens a hole.
    Skin with clothing right behind it (poking through) stays hidden.
    """
    bodies = [o for o in base['meshes'] if clean_mesh(o.data.name).casefold() in ('m_body', 'm_head')]
    from mathutils.bvhtree import BVHTree

    def tree(objects):
        verts, tris = [], []
        for obj in objects:
            offset = len(verts)
            verts.extend(obj.matrix_world @ v.co for v in obj.data.vertices)
            obj.data.calc_loop_triangles()
            tris.extend(tuple(offset + i for i in t.vertices) for t in obj.data.loop_triangles)
        return BVHTree.FromPolygons(verts, tris, all_triangles=True) if tris else None

    occluder = _coverage_trees.get('body') if _coverage_trees is not None else tree(bodies)
    pruned = {}
    for mode, side in (('HPL_Ring', 0), ('HPL_Entrance', 1)):
        cloth = (_coverage_trees.get(mode) if _coverage_trees is not None else
                 tree([o for o in clothing if not clean_mesh(o.data.name).startswith('S_') and o.data.polygons
                       and _clothing_visibility(o)[side]]))
        for body in bodies:
            group = body.vertex_groups.get(mode)
            if group is None:
                continue
            members = [v.index for v in body.data.vertices if any(g.group == group.index for g in v.groups)]
            normal_matrix = body.matrix_world.to_3x3().inverted().transposed()
            drop = []
            for i in members:
                vertex = body.data.vertices[i]
                p = body.matrix_world @ vertex.co
                n = (normal_matrix @ vertex.normal).normalized()
                if n.length < .5:
                    continue
                if cloth is not None and (_fabric_at_skin(cloth, p, n) or _skin_poking_out(cloth, occluder, p, n)):
                    continue
                tangent = n.orthogonal().normalized()
                other = n.cross(tangent)
                start = p + n * .05
                for direction in _view_directions(n, tangent, other):
                    if ((cloth is None or cloth.ray_cast(start, direction, 60.0)[0] is None)
                            and (occluder is None or occluder.ray_cast(start, direction, 60.0)[0] is None)):
                        drop.append(i)
                        break
            if drop:
                group.remove(drop)
            pruned['%s %s' % (clean_mesh(body.data.name), mode)] = len(drop)
    return pruned


def _normalize_base_names(base, warnings):
    """Label the base body and head when the model's own mesh names are wrong.

    Some community base models name their meshes badly: Ace Austin's body,
    head and eye-corner meshes are all called M_Head; Austin Gunn's head is
    called M_Body. The importer names each object after its material, so
    'body:skinned' is the body and the bigger 'head:skinned' the head. In the
    scene, those get the M_Body / M_Head labels the swap works with (the base
    model files are copied untouched, never re-exported).

    The game finds a hide-mask's mesh by its real name, so a mask is written
    only when the real name is right and no other mesh shares it; the others
    are marked and left without a mask, like the base attire had them.
    """
    meshes = base['meshes']
    real = {o: clean_mesh(o.data.name) for o in meshes}
    counts = {}
    for name in real.values():
        counts[name.casefold()] = counts.get(name.casefold(), 0) + 1
    by_material = lambda prefix: [o for o in meshes if o.name.casefold().startswith(prefix)]
    bodies = [o for o in meshes if real[o].casefold() == 'm_body']
    heads = [o for o in meshes if real[o].casefold() == 'm_head']
    if len(bodies) == 1 and len(heads) == 1:
        return {'renamed': False}
    body = by_material('body:')
    head = sorted(by_material('head:'), key=lambda o: len(o.data.vertices), reverse=True)
    if len(body) != 1 or not head:
        return {'renamed': False, 'reason': 'body/head could not be told apart by material'}
    body, head = body[0], head[0]
    result = {'renamed': True, 'real_names': {}, 'masks_written_for': [], 'masks_skipped_for': []}
    for obj in meshes:
        if obj not in (body, head) and real[obj].casefold() in ('m_body', 'm_head'):
            obj.data.name = real[obj] + '_' + obj.name.split(':')[0] + '_not_body'
    for obj, label in ((body, 'M_Body'), (head, 'M_Head')):
        result['real_names'][label] = real[obj]
        obj.data.name = label
        if real[obj].casefold() == label.casefold() and counts[label.casefold()] == 1:
            result['masks_written_for'].append(label)
        else:
            obj['swap_mask_unsafe'] = True
            result['masks_skipped_for'].append(label)
    if result['masks_skipped_for']:
        warnings.append('The base model names its meshes wrongly (%s), so no skin hide-mask was written for %s. '
                        'The base attire had none either; check for skin poking through tight clothing.'
                        % (', '.join('%s is called %s' % (k, v) for k, v in result['real_names'].items()),
                           ' and '.join(result['masks_skipped_for'])))
    return result


def _body_hide_masks(job, base, clothing, donor_counts, warnings, *, fit_report=None):
    """Validate authored masks against fitted clothing, or generate new masks.

    Native index compatibility alone does not establish current coverage:
    fitting can move a strap, and donor head masks can belong to donor hair
    that the swap does not retain. Every final hidden vertex must therefore
    pass the same current-clothing coverage checks.
    """
    result = _apply_donor_hpl(job, base, donor_counts, warnings)
    authored = {}
    if result['applied']:
        for body in base['meshes']:
            if clean_mesh(body.data.name).casefold() not in ('m_body', 'm_head'):
                continue
            for name in ('HPL_Ring', 'HPL_Entrance'):
                group = body.vertex_groups.get(name)
                authored[(body, name)] = ({v.index for v in body.data.vertices
                                          if any(g.group == group.index and g.weight > 0
                                                 for g in v.groups)} if group else set())
    else:
        result['donor_masks_skipped'] = result.pop('reason', None)
    interior = [item['mesh'] for item in (fit_report or {}).get('objects', [])
                if item.get('status') == 'interior_item_unchanged']
    diagnostics = {}
    coverage_trees = {}
    result['generated'] = _generate_hpl(base, clothing, interior_meshes=interior,
                                       diagnostics=diagnostics, _trees_out=coverage_trees)
    result['generated_mask_diagnostics'] = diagnostics
    result['visible_points_unhidden'] = _prune_visible_masks(base, clothing,
                                                          _coverage_trees=coverage_trees)
    for body in base['meshes']:
        if body.get('swap_mask_unsafe'):
            # The game would apply this mask to whichever mesh has the real name.
            for name in ('HPL_Ring', 'HPL_Entrance'):
                group = body.vertex_groups.get(name)
                if group is not None:
                    body.vertex_groups.remove(group)
            result.setdefault('not_written_wrong_mesh_name', []).append(clean_mesh(body.data.name))
    for body in base['meshes']:
        if clean_mesh(body.data.name).casefold() not in ('m_body', 'm_head'):
            continue
        for name in ('HPL_Ring', 'HPL_Entrance'):
            group = body.vertex_groups.get(name)
            count = sum(any(g.group == group.index and g.weight > 0 for g in v.groups)
                        for v in body.data.vertices) if group else 0
            result['generated'][clean_mesh(body.data.name)]['masked'][name] = count
    if authored:
        validation = []
        for (body, name), original in authored.items():
            group = body.vertex_groups.get(name)
            covered = ({v.index for v in body.data.vertices
                        if any(g.group == group.index and g.weight > 0 for g in v.groups)}
                       if group else set())
            retained = original & covered
            validation.append({'mesh': clean_mesh(body.data.name), 'scene': name,
                               'authored_vertices': len(original),
                               'retained_vertices': len(retained),
                               'new_covered_vertices': len(covered - original),
                               'uncovered_authored_vertices_removed': len(original - retained)})
        result['authored_mask_coverage_validation'] = validation
        if any(v['uncovered_authored_vertices_removed'] for v in validation):
            warnings.append('Authored body masks were trimmed where the fitted clothing '
                            'does not safely cover the skin.')
    skipped = sum(item['triangles'] for item in diagnostics['skipped_material_faces']
                  if item['reason'] != 'cut_out_by_picture')
    if skipped:
        warnings.append('Body masking skipped %d clothing triangles with transparent or '
                        'unverified opacity; inspect those garments.' % skipped)
    result['applied'] = any(sum(v['masked'].values()) for v in result['generated'].values())
    if not result['applied']:
        warnings.append('No body hide-masks (HPL) could be made; skin may show through the clothing.')
    return result



def _rig_strands_to_chains(obj, armature, prefix, *, max_island=200, min_length=10.0, side=15.0,
                           anchor=.15, blend=.2):
    """Hang loose strands (tassels) of ``obj`` on the base rig's physics chains.

    Each strand is a small separate piece of the mesh. It takes the nearest
    chain on the same side (``prefix``_bNNN_00.._03, driven by the base .ycl):
    the top ``anchor`` of the strand keeps its own weights, the rest moves
    down the chain bones _01.._03, blending over ``blend`` of the length.
    """
    me = obj.data
    world, arm_world = obj.matrix_world, armature.matrix_world
    bones = armature.data.bones
    chains = []
    for bone in bones:
        if bone.name.startswith(prefix) and bone.name.endswith('_00'):
            stem = bone.name[:-3]
            links = [bones.get('%s_%02d' % (stem, k)) for k in range(4)]
            if all(links):
                chains.append((stem, arm_world @ links[0].head_local, arm_world @ links[3].tail_local))
    parent = list(range(len(me.vertices)))
    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for edge in me.edges:
        a, b = find(edge.vertices[0]), find(edge.vertices[1])
        if a != b:
            parent[a] = b
    islands = {}
    for v in me.vertices:
        islands.setdefault(find(v.index), []).append(v.index)
    groups = {}
    def group(name):
        if name not in groups:
            groups[name] = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
        return groups[name]
    strands, used = 0, set()
    for verts in islands.values():
        points = [world @ me.vertices[i].co for i in verts]
        top, bottom = max(points, key=lambda p: p.z), min(points, key=lambda p: p.z)
        mean_x = sum(p.x for p in points) / len(points)
        if len(verts) > max_island or top.z - bottom.z < min_length or abs(mean_x) < side:
            continue
        near = [c for c in chains if c[1].x * mean_x > 0]
        if not near:
            continue
        stem = min(near, key=lambda c: (c[1] - top).length + (c[2] - bottom).length)[0]
        used.add(stem)
        strands += 1
        for i, point in zip(verts, points):
            t = (top.z - point.z) / (top.z - bottom.z)
            keep = min(1.0, max(0.0, 1.0 - (t - anchor) / blend))
            if keep >= 1.0:
                continue
            vertex = me.vertices[i]
            own = sorted(((obj.vertex_groups[g.group].name, g.weight) for g in vertex.groups if g.weight > 0),
                         key=lambda kv: -kv[1])[:2]
            total = sum(w for _, w in own) or 1.0
            for g in list(vertex.groups):
                obj.vertex_groups[g.group].remove([i])
            for name, weight in own:
                if keep > 0:
                    group(name).add([i], keep * weight / total, 'REPLACE')
            s = min(2.0, max(0.0, (t - anchor) / (1.0 - anchor) * 2.0))
            k = min(int(s), 1)
            f = s - k
            group('%s_%02d' % (stem, 1 + k)).add([i], (1 - keep) * (1 - f), 'ADD')
            if f > 0:
                group('%s_%02d' % (stem, 2 + k)).add([i], (1 - keep) * f, 'ADD')
    return {'mesh': clean_mesh(me.name), 'chain_prefix': prefix, 'strands': strands, 'chains_used': len(used),
            'chains_available': len(chains)}


def _drop_undriven_clothing_cages(bundle, driven):
    """Keep v0.5.4's stray-cage repair scoped to donor clothing only."""
    import bpy
    dropped = []
    for obj in list(bundle['clothing']):
        cage = clean_mesh(obj.data.name)
        if cage.startswith('S_') and cage not in driven:
            bundle['clothing'].remove(obj)
            bundle['meshes'].remove(obj)
            dropped.append(cage)
            bpy.data.objects.remove(obj, do_unlink=True)
    return dropped


def _copy_attachments(source_collection, bundle):
    import bpy
    source = next((c for c in source_collection.children if c.name.startswith('Model APs')), None)
    if source is None:
        return [], {'objects': 0, 'skipped_missing_bones': []}
    collection = bpy.data.collections.new('Model APs Attire Swap')
    bundle['collection'].children.link(collection)
    copies, skipped = {}, []
    bones = set(bundle['armature'].data.bones.keys())
    for old in source.objects:
        # An attachment requiring an absent bone must not quietly bind elsewhere.
        required = {target.subtarget for constraint in old.constraints if constraint.type == 'ARMATURE'
                    for target in constraint.targets if target.subtarget}
        if required - bones:
            skipped.append({'attachment': old.name, 'bones': sorted(required - bones)})
            continue
        new = old.copy()
        new.data = old.data.copy() if old.data else None
        collection.objects.link(new)
        copies[old] = new
    for old, new in copies.items():
        if old.parent in copies:
            new.parent = copies[old.parent]
        elif old.parent and old.parent.type == 'ARMATURE':
            new.parent = bundle['armature']
        for constraint in new.constraints:
            if constraint.type == 'ARMATURE':
                for target in constraint.targets:
                    target.target = bundle['armature']
    return list(copies.values()), {'objects': len(copies), 'skipped_missing_bones': skipped}


def _material_signature(mat):
    images = sorted(Path(node.image.filepath).name.casefold()
                    for node in mat.node_tree.nodes if node.type == 'TEX_IMAGE' and node.image) if mat.node_tree else []
    # Imported materials can contain ID properties that aren't JSON serializable.
    metadata = {key: str(mat.get(key, '')) for key in
                ('vc_2k26_shader_byte', 'vc_2k26_template', 'vc_2k26_params')}
    return json.dumps({'metadata': metadata, 'images': images}, sort_keys=True)


def _canonicalize_materials(bundle, reference_objects):
    """The supplied exporter globally looks materials up by canonical slot name."""
    import bpy
    from merge_helpers import clean_material_name
    used = {}
    provenance = {}
    for obj in bundle['meshes']:
        role = 'base_hair' if obj in bundle['hair'] else 'donor_clothing'
        for slot in obj.material_slots:
            mat = slot.material
            if mat is None:
                continue
            key = clean_material_name(mat.name)
            folded = key.casefold()
            if folded in used and used[folded] is not mat:
                canonical = used[folded]
                signature_equal = _material_signature(canonical) == _material_signature(mat)
                inert_cage_placeholder = (folded == 'lambert1' and _shader(canonical) is None
                                           and _shader(mat) is None and signature_equal)
                if not inert_cage_placeholder and (provenance[folded] != role or not signature_equal):
                    raise ValueError('Different required materials share engine slot %s; rename in source first' % key)
                slot.material = canonical
            else:
                used[folded] = mat
                provenance[folded] = role
    # Reference materials may share a name; rename them so global lookup cannot
    # select a BaseModel/reference slot instead of the intended attire material.
    for folded, selected in used.items():
        key = clean_material_name(selected.name)
        for index, other in enumerate(list(bpy.data.materials)):
            if other is not selected and clean_material_name(other.name).casefold() == folded:
                other.name = key + '_SOURCE_REFERENCE_' + str(index)
        selected.name = key
    return [(mat, provenance[folded]) for folded, mat in used.items()]


def _fnv(value):
    result = 0xCBF29CE484222325
    for char in value.lower():
        result = ((result ^ (ord(char) & 255)) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return result


def _params(mat):
    value = mat.get('vc_2k26_params', '{}')
    if hasattr(value, 'to_dict'):
        value = value.to_dict()
    elif isinstance(value, str):
        value = json.loads(value or '{}')
    if not isinstance(value, dict):
        raise ValueError('Invalid material metadata on %s' % mat.name)
    return value


def _texture_directory(attire):
    return next((p for p in Path(attire).parent.iterdir()
                 if p.is_dir() and p.name.casefold() == 'textures'), None)


def _prepare_textures(job, target, materials):
    """Copy only required source textures and remap every known local hash.

    Unknown hashes remain unchanged: shaders also legitimately reference shared
    engine textures. No procedural hair maps or shader defaults are invented.
    """
    from merge_helpers import clean_material_name
    target.mkdir(parents=True, exist_ok=True)
    catalogs = {}
    for role, model, character in (
            ('base_hair', job['base_attire'], job['base_character']),
            ('donor_clothing', job['donor_attire'], job['donor_character'])):
        # Some donors keep their clothing textures in the character's
        # BaseModel/Textures (their materials point there). Search it after
        # the attire's own Textures folder; the attire's files win on a clash.
        folders = [(model.parent.name, _texture_directory(model))]
        if role == 'donor_clothing':
            base_folder = next((p for p in Path(character).iterdir()
                                if p.is_dir() and p.name.casefold() == 'basemodel'), None)
            if base_folder is not None and base_folder != model.parent:
                folders.append((base_folder.name, _texture_directory(base_folder / 'x')))
        names, hashes = {}, {}
        for folder_name, directory in folders:
            for path in ([p for p in directory.iterdir() if p.is_file()] if directory else []):
                names.setdefault(path.name.casefold(), path)
                relative = 'Characters/%s/%s/Textures/%s.tex' % (character.name, folder_name, path.stem)
                hashes.setdefault(_fnv(relative), path)
        catalogs[role] = (names, hashes)
    output_prefix = 'Characters/%s/%s/Textures/' % (job['base_character'].name, job['base_attire'].parent.name)
    copied, mapping_report = {}, []

    def copy_file(source):
        key = source.name.casefold()
        digest = sha256(source)
        if key in copied and copied[key]['sha256'] != digest:
            raise ValueError('Base hair and donor clothes require different textures named %s; refusing overwrite'
                             % source.name)
        destination = target / source.name
        if key not in copied:
            shutil.copy2(source, destination)
            copied[key] = {'source': str(source), 'filename': source.name, 'sha256': digest}
        return target / copied[key]['filename']

    for mat, role in materials:
        names, hashes = catalogs[role]
        params = _params(mat)
        local_refs = []
        expected_primary = {}

        def remap(value, key=''):
            if isinstance(value, dict):
                return {k: remap(v, k) for k, v in value.items()}
            if isinstance(value, list):
                return [remap(v, key) for v in value]
            if key.endswith('@ref') and isinstance(value, int) and value in hashes:
                source = hashes[value]
                copied_path = copy_file(source)
                replaced = _fnv(output_prefix + copied_path.stem + '.tex')
                local_refs.append({'field': key, 'source': value, 'output': replaced, 'texture': copied_path.name})
                return replaced
            return value

        params = remap(params)
        # Regular gear import stores only primary hashes outside params; use
        # those too when their actual source texture exists in this attire.
        for attribute, field in (('vc_2k26_color_map_hash', 'colorMap@ref'),
                                 ('vc_2k26_normal_map_hash', 'nrMap@ref')):
            value = mat.get(attribute)
            if value is not None:
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    continue
                if value in hashes:
                    params[field] = remap(value, field)
        bound = []
        if mat.node_tree:
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image:
                    filename = Path(node.image.filepath.replace('\\', '/')).name.casefold()
                    source = names.get(filename)
                    if source:
                        destination = copy_file(source)
                        node.image.filepath = str(destination)
                        bound.append(destination.name)
        # The importer may not load a BC7 image into Blender; metadata/prefix
        # copying still preserves these raw DDS files for the actual formatter.
        stem = clean_material_name(mat.name)
        stem = re.sub(r'(?i)_alpha$', '', stem).casefold()
        prefix_files = [p for p in names.values()
                        if p.stem.casefold() == stem or p.stem.casefold().startswith(stem + '_')]
        for source in prefix_files:
            copy_file(source)
        # Gear color hashes imported from external scope may be stale/unknown;
        # use the actual local texture when its unambiguous slot name exists.
        # Hair Type 1/2 computes color procedurally and must retain that schema.
        if _shader(mat) == 0x15 or (_shader(mat) == 0x16 and params.get('hairType') == 3):
            for field, suffix in (('colorMap@ref', '_color'), ('nrMap@ref', '_nrm')):
                matches = [p for p in prefix_files if p.stem.casefold() == stem + suffix]
                if len(matches) == 1:
                    params[field] = _fnv(output_prefix + copy_file(matches[0]).stem + '.tex')
                    expected_primary['color_map_hash' if field == 'colorMap@ref' else 'normal_map_hash'] = params[field]
        # A source texture identified by an existing hash is equally authoritative
        # when the texture filename does not follow the slot-name convention.
        for item in local_refs:
            if item['field'] in ('colorMap@ref', 'nrMap@ref', 'g_nrmMap@ref'):
                field = 'color_map_hash' if item['field'] == 'colorMap@ref' else 'normal_map_hash'
                expected_primary.setdefault(field, item['output'])
        mat['vc_2k26_params'] = json.dumps(params)
        mapping_report.append({'material': mat.name, 'role': role, 'shader': _shader(mat),
                               'remapped_local_refs': local_refs, 'image_bindings': bound,
                               'expected_primary_refs': expected_primary})
    output_hashes = {_fnv(output_prefix + Path(item['filename']).stem + '.tex'): item['filename']
                     for item in copied.values()}
    return {'textures': list(copied.values()), 'materials': mapping_report,
            'output_texture_hashes': output_hashes}


class _Tee(io.TextIOBase):
    def __init__(self, stream):
        self.stream, self.chunks = stream, []
    def write(self, value):
        self.chunks.append(value)
        self.stream.write(value)
        return len(value)
    def flush(self):
        self.stream.flush()


_DONOR_HIDDEN = {}
# Points just under donor skin that the donor attire left showing (its own
# hide-mask): never visible on the donor. Kept tucked where the garment is
# only eased (matching bodies), not fitted.
_UNDER_SHOWN_SKIN = {}
# How deep (cm, negative) each point a little under donor skin sat there.
_TUCK_DEPTH = {}
# Every point a little under donor skin: the donor's own body (and its mask)
# took care of it there, so easing never pushes it out.
_UNDER_DONOR_SKIN = {}
_EASED = set()


def _mark_donor_hidden(job, clothing, report, depth=2.0, tucked_depth=.15):
    """Record garment vertices that sit inside the DONOR's own body.

    Mod authors often tuck panels deep inside the body on purpose (e.g. the
    back of a racerback singlet), relying on the skin to hide them. Only
    vertices more than ``depth`` cm deep count: snug edges of tapes and
    bands sit just under the skin and must still cover it (MJF wrist tapes). Those parts must
    stay hidden on the new body too: they are never pushed out, and they never
    count as fabric that covers skin, so the skin over them is not masked.

    Shallower points (``tucked_depth`` to ``depth`` cm) are recorded apart
    when the donor's own hide-mask leaves the skin over them showing in every
    look the garment is worn: the author tucked them under the skin (Dalton
    Castle's black trunks waistband). The MJF tape edges sit under skin the
    donor hides, so they are not among them.
    """
    _DONOR_HIDDEN.clear()
    _UNDER_SHOWN_SKIN.clear()
    _TUCK_DEPTH.clear()
    _UNDER_DONOR_SKIN.clear()
    _EASED.clear()
    tree = job.get('_donor_body_tree')
    _DONOR_TREE['tree'] = tree
    summary, tucked_summary = {}, {}
    if tree is None:
        report['donor_hidden_parts'] = {'available': False}
        return
    open_tris = job.get('_donor_body_open_tris') or set()
    shown = job.get('_donor_shown_tris')
    for obj in clothing:
        hidden, tucked, under = set(), set(), set()
        depths = {}
        ring, entrance = _clothing_visibility(obj)
        looks = [shown[n] for n, seen in (('HPL_Ring', ring), ('HPL_Entrance', entrance)) if seen] if shown else []
        for vertex in obj.data.vertices:
            point = obj.matrix_world @ vertex.co
            location, normal, index, distance = tree.find_nearest(point)
            if location is None or normal is None:
                continue
            signed = (point - location).dot(normal.normalized())
            # Next to an open cut the nearest point is the cut's rim, off to
            # the side: a tucked panel sits straight behind the skin instead.
            if index in open_tris and -signed < .95 * distance:
                continue
            if signed < -depth:
                hidden.add(vertex.index)
            elif signed < -tucked_depth:
                under.add(vertex.index)
                depths[vertex.index] = signed
                if looks and all(index in t for t in looks):
                    tucked.add(vertex.index)
        _DONOR_HIDDEN[obj.name] = hidden
        _UNDER_SHOWN_SKIN[obj.name] = tucked
        _TUCK_DEPTH[obj.name] = depths
        _UNDER_DONOR_SKIN[obj.name] = under
        summary[clean_mesh(obj.data.name)] = len(hidden)
        if tucked:
            tucked_summary[clean_mesh(obj.data.name)] = len(tucked)
    report['donor_hidden_parts'] = {'available': True, 'vertices_hidden_by_donor_body': summary,
                                    'donor_mask_read': shown is not None,
                                    'vertices_under_shown_donor_skin': tucked_summary}


def _conform_tight_garments(body_parts, bundle, report, warnings, *, inside=25.0, float_gap=2.0,
                            clearance=.3, passes=4, iterations=80, deep=.05, deep_count=800):
    """Push deeply buried donor garments out to the base body, keeping their shape.

    Only garments with at least ``deep_count`` vertices more than ``deep`` cm
    under the skin are moved (e.g. a donor singlet on a bigger base body):
    masks cannot hide skin over fabric buried that deep without opening holes.
    Smaller pieces (tapes, pads, shoes) are left exactly as before.

    Donor gear is shaped for the donor's body: on a bigger base it sits inside
    (skin shows through), on a thinner base it floats (an oversized kneepad).
    Only two kinds of vertex get a target: vertices under the skin (pushed to
    ``clearance`` above it) and inner-surface vertices that float more than
    ``float_gap`` cm off the skin (pulled to ``float_gap``). Every other vertex
    follows through a smooth (harmonic) displacement field over the garment's
    edges, so thickness, layers, seams and outer shape are kept. Tight gear
    only; loose garments, physics cages, hair and interior items are left
    alone. Shape keys receive the same offsets.
    """
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    verts, tris = [], []
    for obj in body_parts:
        offset = len(verts)
        verts.extend(obj.matrix_world @ v.co for v in obj.data.vertices)
        obj.data.calc_loop_triangles()
        tris.extend(tuple(offset + i for i in t.vertices) for t in obj.data.loop_triangles)
    body = BVHTree.FromPolygons(verts, tris, all_triangles=True)

    def measure(obj):
        world = obj.matrix_world
        normal_matrix = world.to_3x3().inverted().transposed()
        rows = []
        for vertex in obj.data.vertices:
            point = world @ vertex.co
            location, normal, _, _ = body.find_nearest(point)
            if location is None:
                rows.append(None)
                continue
            normal = normal.normalized()
            rows.append((point, location, normal, (point - location).dot(normal),
                         (normal_matrix @ vertex.normal).normalized()))
        return rows

    results = []
    for obj in bundle['clothing']:
        name = clean_mesh(obj.data.name)
        folded = name.casefold()
        if folded.startswith('s_') or 'mouthguard' in folded or 'mouth_guard' in folded or not obj.data.polygons:
            continue
        rows = measure(obj)
        gaps = sorted(abs(r[3]) for r in rows if r is not None)
        if not gaps:
            continue
        median = gaps[len(gaps) // 2]
        in_band = sum(1 for r in rows if r is not None and -inside <= r[3] <= 8.0) / len(rows)
        if median > 5.0 or in_band < .9:
            results.append({'mesh': name, 'status': 'loose_left_alone', 'median_gap_cm': round(median, 2)})
            continue
        hidden_by_design = _DONOR_HIDDEN.get(obj.name, set())
        buried = sum(1 for i, r in enumerate(rows) if r is not None and r[3] < -deep and i not in hidden_by_design)
        if buried < deep_count:
            results.append({'mesh': name, 'status': 'not_buried_left_alone', 'deeply_buried_vertices': buried})
            continue
        neighbors = [[] for _ in rows]
        for edge in obj.data.edges:
            a, b = edge.vertices
            neighbors[a].append(b)
            neighbors[b].append(a)
        keys = obj.data.shape_keys.key_blocks if obj.data.shape_keys else ()
        under_before = sum(1 for r in rows if r is not None and r[3] < -.05)
        floating_before = sum(1 for r in rows if r is not None and r[3] > float_gap and r[4].dot(r[2]) < -.3)
        moved, largest, used = set(), 0.0, 0
        for used in range(1, passes + 1):
            targets = {}
            for i, row in enumerate(rows):
                if row is None:
                    continue
                point, location, normal, signed, vnormal = row
                if i in hidden_by_design:
                    targets[i] = Vector()  # tucked inside the donor's body by design
                elif -inside <= signed < -.05:
                    targets[i] = location + normal * clearance - point
                elif signed > 1.0:
                    # Already clear of the skin: pinned, so edges, hems and
                    # straps keep their place and only buried areas move.
                    targets[i] = Vector()
            if not targets:
                break
            field = [targets.get(i, Vector()) for i in range(len(rows))]
            for _ in range(iterations):
                field = [targets[i] if i in targets else
                         (sum((field[j] for j in neighbors[i]), Vector()) / len(neighbors[i]) if neighbors[i] else field[i])
                         for i in range(len(rows))]
            inverse = obj.matrix_world.inverted().to_3x3()
            step = 0.0
            for i, vertex in enumerate(obj.data.vertices):
                if field[i].length < 1e-5:
                    continue
                delta = inverse @ field[i]
                vertex.co = vertex.co + delta
                for key in keys:
                    key.data[i].co = key.data[i].co + delta
                moved.add(i)
                step = max(step, field[i].length)
            obj.data.update()
            largest = max(largest, step)
            rows = measure(obj)
            if step < .05:
                break
        under_after = sum(1 for r in rows if r is not None and r[3] < -.05)
        floating_after = sum(1 for r in rows if r is not None and r[3] > float_gap + .2 and r[4].dot(r[2]) < -.3)
        results.append({'mesh': name, 'status': 'conformed' if moved else 'already_fits',
                        'median_gap_cm': round(median, 2), 'moved_vertices': len(moved),
                        'largest_move_cm': round(largest, 2), 'passes': used,
                        'under_skin_before': under_before, 'under_skin_after': under_after,
                        'floating_before': floating_before, 'floating_after': floating_after})
    report['conform'] = results
    conformed = [r['mesh'] for r in results if r['status'] == 'conformed']
    if conformed:
        warnings.append('Pushed deeply buried donor gear out to the base body (shape kept): %s. Check it in the viewer and in game.'
                        % ', '.join(conformed))


def _skin_gaps(body_parts, obj):
    """Per-vertex signed gap (cm) of ``obj`` above the body skin, plus local positions."""
    from mathutils.bvhtree import BVHTree
    key = tuple(o.name for o in body_parts)
    if _SKIN_TREE.get('key') != key:
        verts, tris = [], []
        for part in body_parts:
            offset = len(verts)
            verts.extend(part.matrix_world @ v.co for v in part.data.vertices)
            part.data.calc_loop_triangles()
            tris.extend(tuple(offset + i for i in t.vertices) for t in part.data.loop_triangles)
        _SKIN_TREE.update(key=key, tree=BVHTree.FromPolygons(verts, tris, all_triangles=True))
    tree = _SKIN_TREE['tree']
    rows = []
    for vertex in obj.data.vertices:
        point = obj.matrix_world @ vertex.co
        location, normal, _, _ = tree.find_nearest(point)
        if location is None or normal is None:
            rows.append(None)
            continue
        normal = normal.normalized()
        rows.append(((point - location).dot(normal), normal, vertex.co.copy()))
    return rows


_SKIN_TREE = {}


def _settle_flare(body_parts, obj, before, slack=.6):
    """Undo fit pushes that left fabric floating well off the skin.

    Pushing a small garment (a hand tape) out of bigger knuckles can carry
    its edge far past the skin, so it flares into a cup. A vertex the fit
    moved may float at most ``slack`` cm further out than it sat on the
    donor's body; any extra is pulled straight back toward the skin.
    """
    after = _skin_gaps(body_parts, obj)
    keys = obj.data.shape_keys.key_blocks if obj.data.shape_keys else ()
    inverse = obj.matrix_world.inverted().to_3x3()
    settled = 0
    for i, vertex in enumerate(obj.data.vertices):
        old, new = before[i], after[i]
        if old is None or new is None or (vertex.co - old[2]).length < .05:
            continue
        cap = max(old[0], 0.0) + slack
        if new[0] <= cap:
            continue
        delta = inverse @ (-new[1] * (new[0] - cap))
        vertex.co = vertex.co + delta
        for key in keys:
            key.data[i].co = key.data[i].co + delta
        settled += 1
    if settled:
        obj.data.update()
    return settled


_DONOR_TREE = {}


def _mold_from_donor(body_parts, obj, before, *, near=(-2.0, 3.0), floor=.12, smooth=6, iterations=60):
    """Mold the donor's piece onto the new body, keeping its fit.

    Each vertex within ``near`` cm of the donor's skin keeps the spot it
    covers and its distance off the skin: it is placed at the matching spot
    of the new body, the same distance out (at least ``floor`` cm). Points
    farther away (loose fabric) or tucked deep inside follow their
    neighbours through a smooth field, so the piece keeps its shape. The
    offsets are smoothed over the mesh so edges stay straight. Shape keys
    receive the same offsets.
    """
    from mathutils import Vector
    donor = _DONOR_TREE.get('tree')
    if donor is None:
        return {'applied': False, 'reason': 'donor body unavailable'}
    keys = obj.data.shape_keys.key_blocks if obj.data.shape_keys else ()
    for i, vertex in enumerate(obj.data.vertices):
        if before[i] is None:
            continue
        delta = before[i][2] - vertex.co
        if delta.length > 1e-7:
            vertex.co = vertex.co + delta
            for key in keys:
                key.data[i].co = key.data[i].co + delta
    obj.data.update()
    _skin_gaps(body_parts, obj)  # builds the new-body tree
    body = _SKIN_TREE['tree']
    world = obj.matrix_world
    targets = {}
    for i, vertex in enumerate(obj.data.vertices):
        point = world @ vertex.co
        location, normal, _, _ = donor.find_nearest(point)
        if location is None or normal is None:
            continue
        normal = normal.normalized()
        gap = (point - location).dot(normal)
        if not near[0] <= gap <= near[1]:
            continue
        spot, spot_normal, _, _ = body.find_nearest(location)
        if spot is None or spot_normal is None:
            continue
        # Keep the tangential offset too, so seams and wraps keep their place.
        tangent = (point - location) - normal * gap
        targets[i] = spot + tangent + spot_normal.normalized() * max(gap, floor) - point
    if not targets:
        return {'applied': False, 'reason': 'nothing near the donor body'}
    neighbors = [[] for _ in obj.data.vertices]
    for edge in obj.data.edges:
        a, b = edge.vertices
        neighbors[a].append(b)
        neighbors[b].append(a)
    count = len(obj.data.vertices)
    # Smooth the molded offsets a little (removes zigzag between nearby
    # points that map to different spots), then fill the rest harmonically.
    field = [targets.get(i, Vector()) for i in range(count)]
    for _ in range(smooth):
        field = [(field[i] + sum((field[j] for j in neighbors[i] if j in targets), Vector()))
                 / (1 + sum(1 for j in neighbors[i] if j in targets)) if i in targets else field[i]
                 for i in range(count)]
    fixed = {i: field[i] for i in targets}
    for _ in range(iterations):
        field = [fixed[i] if i in fixed else
                 (sum((field[j] for j in neighbors[i]), Vector()) / len(neighbors[i]) if neighbors[i] else field[i])
                 for i in range(count)]
    inverse = world.inverted().to_3x3()
    largest = 0.0
    for i, vertex in enumerate(obj.data.vertices):
        if field[i].length < 1e-6:
            continue
        delta = inverse @ field[i]
        vertex.co = vertex.co + delta
        for key in keys:
            key.data[i].co = key.data[i].co + delta
        largest = max(largest, field[i].length)
    obj.data.update()
    rows = _skin_gaps(body_parts, obj)
    # Bigger knuckles or muscles can still poke through: lift those points
    # just above the skin; points already clear stay, the rest follow.
    for _ in range(4):
        push = {}
        for i, row in enumerate(rows):
            if row is None or (before[i] is not None and before[i][0] < near[0]):
                continue
            if row[0] < floor - .04:
                push[i] = row[1] * (floor - row[0])
            elif row[0] > floor + .3:
                push[i] = Vector()
        if not any(v.length > 1e-5 for v in push.values()):
            break
        field = [push.get(i, Vector()) for i in range(count)]
        for _ in range(iterations):
            field = [push[i] if i in push else
                     (sum((field[j] for j in neighbors[i]), Vector()) / len(neighbors[i]) if neighbors[i] else field[i])
                     for i in range(count)]
        for i, vertex in enumerate(obj.data.vertices):
            if field[i].length < 1e-6:
                continue
            delta = inverse @ field[i]
            vertex.co = vertex.co + delta
            for key in keys:
                key.data[i].co = key.data[i].co + delta
        obj.data.update()
        rows = _skin_gaps(body_parts, obj)
    final = [r[0] for r in rows if r is not None]
    return {'applied': True, 'molded_vertices': len(targets), 'largest_move_cm': round(largest, 2),
            'under_skin_after': sum(1 for g in final if g < -.05),
            'max_gap_cm': round(max(final), 2) if final else None}


def _smooth_refit(body_parts, obj, before, clearance, *, pin=1.0, passes=4, iterations=60):
    """Refit a small garment with one smooth displacement field.

    Starts again from the donor shape (``before``). Vertices under the skin
    get a target ``clearance`` above it, vertices more than ``pin`` cm clear
    stay put, and every other vertex follows a harmonic (averaged) field over
    the mesh edges, so edges stay straight and the piece keeps its shape.
    Shape keys receive the same offsets.
    """
    from mathutils import Vector
    keys = obj.data.shape_keys.key_blocks if obj.data.shape_keys else ()
    for i, vertex in enumerate(obj.data.vertices):
        if before[i] is None:
            continue
        delta = before[i][2] - vertex.co
        if delta.length > 1e-7:
            vertex.co = vertex.co + delta
            for key in keys:
                key.data[i].co = key.data[i].co + delta
    obj.data.update()
    neighbors = [[] for _ in obj.data.vertices]
    for edge in obj.data.edges:
        a, b = edge.vertices
        neighbors[a].append(b)
        neighbors[b].append(a)
    inverse = obj.matrix_world.inverted().to_3x3()
    largest, rows = 0.0, before
    for _ in range(passes):
        targets = {}
        for i, row in enumerate(rows):
            if row is None:
                continue
            gap, normal = row[0], row[1]
            if before[i] is not None and before[i][0] < -2.0:
                targets[i] = Vector()  # tucked deep inside on purpose
            elif gap < clearance - .02:
                targets[i] = normal * (clearance - gap)
            elif gap > pin:
                targets[i] = Vector()
        if not any(t.length > 1e-5 for t in targets.values()):
            break
        field = [targets.get(i, Vector()) for i in range(len(rows))]
        for _ in range(iterations):
            field = [targets[i] if i in targets else
                     (sum((field[j] for j in neighbors[i]), Vector()) / len(neighbors[i]) if neighbors[i] else field[i])
                     for i in range(len(rows))]
        step = 0.0
        for i, vertex in enumerate(obj.data.vertices):
            if field[i].length < 1e-5:
                continue
            delta = inverse @ field[i]
            vertex.co = vertex.co + delta
            for key in keys:
                key.data[i].co = key.data[i].co + delta
            step = max(step, field[i].length)
        obj.data.update()
        largest = max(largest, step)
        rows = _skin_gaps(body_parts, obj)
        if step < .03:
            break
    final = [r[0] for r in rows if r is not None]
    return {'largest_move_cm': round(largest, 2),
            'under_skin_after': sum(1 for g in final if g < 0),
            'max_gap_cm': round(max(final), 2) if final else None}


_LOWER_WORDS = ('bottom', 'underwear', 'trunk', 'tight', 'pant', 'short', 'brief', 'jean', 'legging')


def _smooth_lower_moves(body_parts, clothing, before, *, radius=2.5, passes=10, clear=.3):
    """Blend fit moves across trunks, pants and tights so no strip pinches.

    Fitting moves each point on its own to suit the base skin. Where the
    base body is shaped differently (a seat that hangs lower), a strip of
    points is pushed well past the fabric beside it and the fabric shows a
    crease the donor never had. The moves (not the shape, so every donor
    detail is kept) are averaged over the fabric within ``radius`` cm, a
    few times, so the fabric around such a strip follows it smoothly. A
    point that would come closer than ``clear`` cm to the skin (and closer
    than the fit left it) keeps its fitted move and holds the others.
    """
    from mathutils import Vector
    from mathutils.kdtree import KDTree
    results = []
    for obj in clothing:
        name = clean_mesh(obj.data.name)
        if (name.startswith('S_') or obj.name not in before or _obj_is_mask(obj)
                or not any(w in name.casefold() for w in _LOWER_WORDS)):
            continue
        world = obj.matrix_world
        start = before[obj.name]
        if len(start) != len(obj.data.vertices) or not start:
            continue
        fitted = [world @ v.co for v in obj.data.vertices]
        moved = [f - a for f, a in zip(fitted, start)]
        if max(m.length for m in moved) < .05:
            continue
        gaps_fit = _skin_gaps(body_parts, obj)
        tree = _SKIN_TREE['tree']

        def allowed(i, move):
            row = gaps_fit[i]
            if row is None:
                return True
            target = start[i] + move
            location, normal, _, _ = tree.find_nearest(target)
            if location is None:
                return True
            return (target - location).dot(normal.normalized()) >= min(row[0], clear)

        kd = KDTree(len(start))
        for i, point in enumerate(start):
            kd.insert(point, i)
        kd.balance()
        groups = [[j for _, j, _ in kd.find_range(point, radius)] or [i] for i, point in enumerate(start)]
        held = set()
        for _ in range(passes):
            means = [sum((moved[j] for j in g), Vector()) / len(g) for g in groups]
            nxt = list(moved)
            for i in range(len(start)):
                if i in held or (means[i] - moved[i]).length < .01:
                    continue
                if allowed(i, means[i]):
                    nxt[i] = means[i]
                else:
                    held.add(i)
                    nxt[i] = fitted[i] - start[i]
            moved = nxt
        inverse = world.inverted().to_3x3()
        keys = obj.data.shape_keys.key_blocks[1:] if obj.data.shape_keys else ()
        changed, largest = 0, 0.0
        for i, vertex in enumerate(obj.data.vertices):
            delta = start[i] + moved[i] - fitted[i]
            if delta.length < .02:
                continue
            local = inverse @ delta
            vertex.co = vertex.co + local
            for key in keys:
                key.data[i].co = key.data[i].co + local
            changed += 1
            largest = max(largest, delta.length)
        obj.data.update()
        results.append({'mesh': name, 'blended_vertices': changed, 'largest_change_cm': round(largest, 2),
                        'held_by_skin': len(held)})
    return results


def _layer_snapshot(clothing):
    """World positions of every garment before fitting (donor layering)."""
    return {obj.name: [obj.matrix_world @ v.co for v in obj.data.vertices]
            for obj in clothing if not clean_mesh(obj.data.name).startswith('S_')}


def _keep_layers(clothing, before, *, contact=2.0, share=.85, min_contact=30, radius=3.0, fade=4.0):
    """Keep a piece worn over another piece on the donor over it.

    Fitting moves each garment out of the body on its own, so an inner layer
    pushed out of a bigger neck (a jacket collar) can come out through the
    outer layer (a scarf). The inner piece keeps its fit. Each outer vertex
    takes the average move of the inner fabric within ``radius`` cm of it
    (measured on the donor, by distance, so two-sided fabric is no problem)
    when that is larger than its own move, fading back to its own move over
    ``fade`` cm. The two layers then move together, as on the donor. Only
    clear layering counts (most touching points outside); pairs that each
    look worn over the other (kneepad and boot top) are left alone. Shape
    keys get the same offsets.
    """
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    from mathutils.kdtree import KDTree
    pieces = [o for o in clothing if o.name in before]
    if len(pieces) < 2:
        return []
    trees = {}
    for o in pieces:
        o.data.calc_loop_triangles()
        trees[o.name] = BVHTree.FromPolygons(before[o.name], [tuple(t.vertices) for t in o.data.loop_triangles],
                                             all_triangles=True)

    def worn_over(outer, inner):
        outside = inside = 0
        for point in before[outer.name]:
            loc, normal, _, _ = trees[inner.name].find_nearest(point, contact)
            if loc is None or normal is None:
                continue
            if (point - loc).dot(normal.normalized()) > -.05:
                outside += 1
            else:
                inside += 1
        return outside >= min_contact and outside >= share * (outside + inside)

    over = {(a.name, b.name): (a, b) for a in pieces for b in pieces if a is not b and worn_over(a, b)}
    results = []
    for (a_name, b_name), (outer, inner) in over.items():
        if (b_name, a_name) in over:
            continue  # each looks worn over the other: unclear, leave both
        inner_world = inner.matrix_world
        inner_moves = [inner_world @ v.co - before[b_name][i] for i, v in enumerate(inner.data.vertices)]
        kd = KDTree(len(inner_moves))
        for i, point in enumerate(before[b_name]):
            kd.insert(point, i)
        kd.balance()
        world = outer.matrix_world
        own = [world @ v.co - before[a_name][i] for i, v in enumerate(outer.data.vertices)]
        follow = {}
        for i, point in enumerate(before[a_name]):
            found = kd.find_range(point, radius)
            if not found:
                continue
            total, weight = Vector(), 0.0
            for _, j, dist in found:
                w = 1.0 - dist / radius
                total += inner_moves[j] * w
                weight += w
            if weight > 0:
                move = total / weight
                if move.length > own[i].length + .02:
                    follow[i] = move
        if not follow:
            continue
        # Fade to the outer piece's own fit away from the inner piece.
        near = KDTree(len(follow))
        for i in follow:
            near.insert(before[a_name][i], i)
        near.balance()
        keys = outer.data.shape_keys.key_blocks if outer.data.shape_keys else ()
        inverse = world.inverted().to_3x3()
        largest, moved = 0.0, 0
        for i, vertex in enumerate(outer.data.vertices):
            if i in follow:
                target = follow[i]
            else:
                hit = near.find(before[a_name][i])
                if hit[1] is None or hit[2] >= fade:
                    continue
                w = 1.0 - hit[2] / fade
                w = w * w * (3 - 2 * w)
                target = own[i] + (follow[hit[1]] - own[i]) * w
            change = target - own[i]
            if change.length < 1e-5:
                continue
            delta = inverse @ change
            vertex.co = vertex.co + delta
            for key in keys:
                key.data[i].co = key.data[i].co + delta
            largest = max(largest, change.length)
            moved += 1
        outer.data.update()
        results.append({'mesh': clean_mesh(outer.data.name), 'follows': clean_mesh(inner.data.name),
                        'following_vertices': len(follow), 'moved_vertices': moved,
                        'largest_change_cm': round(largest, 2)})
    for (a_name, b_name), (outer, inner) in over.items():
        if (b_name, a_name) in over:
            continue
        lifted = _lift_over(outer, inner, before, trees[b_name], contact)
        if lifted:
            for row in results:
                if row['mesh'] == clean_mesh(outer.data.name) and row['follows'] == clean_mesh(inner.data.name):
                    row.update(lifted)
                    break
            else:
                results.append(dict({'mesh': clean_mesh(outer.data.name), 'follows': clean_mesh(inner.data.name)}, **lifted))
    return results


def _lift_over(outer, inner, before, donor_inner, contact, *, clearance=.12, max_push=3.0, full=1.0, fade=4.0):
    """Lift outer fabric still under the inner piece after following it.

    Following averages the inner piece's moves, so where the inner piece
    was pushed out a lot (a shirt over a bigger belly) the outer piece (the
    jacket front) can stay under it. Every outer vertex that was outside the
    inner piece on the donor and is now inside it (or touching) goes back
    out to its donor gap, at most 0.3 cm and at least ``clearance``.
    Vertices that were under it on the donor (design) are left alone.
    """
    from mathutils.bvhtree import BVHTree
    body = _SKIN_TREE.get('tree')

    def away_from_body(point, normal):
        # Two-sided fabric (a folded shirt cuff, a sleeve lining) has faces
        # pointing at the body; a lift along those would push the outer
        # piece in, into the inner one. Only lift away from the body.
        if body is None:
            return True
        loc, body_normal, _, _ = body.find_nearest(point)
        return loc is None or body_normal is None or normal.dot(body_normal.normalized()) > .3

    inner.data.calc_loop_triangles()
    now = BVHTree.FromPolygons([inner.matrix_world @ v.co for v in inner.data.vertices],
                               [tuple(t.vertices) for t in inner.data.loop_triangles], all_triangles=True)
    world = outer.matrix_world
    points = [world @ v.co for v in outer.data.vertices]
    push = {}
    for i, point in enumerate(points):
        loc0, n0, _, _ = donor_inner.find_nearest(before[outer.name][i], contact)
        if loc0 is None or n0 is None:
            continue
        was = (before[outer.name][i] - loc0).dot(n0.normalized())
        if was <= -.05:
            continue
        loc, normal, _, _ = now.find_nearest(point, contact)
        if loc is None or normal is None:
            continue
        normal = normal.normalized()
        gap = (point - loc).dot(normal)
        want = max(clearance, min(was, .3))
        if gap < want - .02 and away_from_body(point, normal):
            push[i] = normal * min(want - gap, max_push)
    # The other way round: inner points that were under the outer piece on
    # the donor and now come up through the middle of an outer face (a shirt
    # cuff through a sleeve that fitting moved). Lift that face's corners.
    outer.data.calc_loop_triangles()
    tris = [tuple(t.vertices) for t in outer.data.loop_triangles]
    over_now = BVHTree.FromPolygons(points, tris, all_triangles=True)
    over_then = BVHTree.FromPolygons(before[outer.name], tris, all_triangles=True)
    inner_world = inner.matrix_world
    inner_now = [inner_world @ v.co for v in inner.data.vertices]
    inner_then = before[inner.name]
    # Corners and points across each inner face: a big shirt face under a
    # fine sleeve can come through in its middle with all corners under.
    weights = [(1, 0, 0), (0, 1, 0), (0, 0, 1), (1 / 3, 1 / 3, 1 / 3), (.5, .5, 0), (0, .5, .5), (.5, 0, .5),
               (2 / 3, 1 / 6, 1 / 6), (1 / 6, 2 / 3, 1 / 6), (1 / 6, 1 / 6, 2 / 3)]
    samples = []
    for t in inner.data.loop_triangles:
        a, b, c = t.vertices
        if max(a, b, c) >= len(inner_then):
            continue
        for wa, wb, wc in weights:
            samples.append((inner_then[a] * wa + inner_then[b] * wb + inner_then[c] * wc,
                            inner_now[a] * wa + inner_now[b] * wb + inner_now[c] * wc))
    for then, point in samples:
        loc0, n0, _, _ = over_then.find_nearest(then, contact)
        if loc0 is None or n0 is None or (then - loc0).dot(n0.normalized()) > -.03:
            continue
        loc, normal, tri, _ = over_now.find_nearest(point, contact)
        if loc is None or normal is None:
            continue
        normal = normal.normalized()
        need = (point - loc).dot(normal) + clearance
        if need <= .02 or not away_from_body(point, normal):
            continue
        lift = normal * min(need, max_push)
        for i in tris[tri]:
            if i not in push or push[i].length < lift.length:
                push[i] = lift
    if not push:
        return {}
    largest, moved = _spread_push(outer, points, push, full, fade)
    return {'lifted_over_vertices': len(push), 'lift_moved_vertices': moved, 'largest_lift_cm': round(largest, 2)}


def _relift_layers(clothing, before, layering, contact=2.0):
    """Run the lift again for every layered pair after the jacket smoothing,
    which averages moves and can pull a lifted front back under the shirt."""
    from mathutils.bvhtree import BVHTree
    by_mesh = {clean_mesh(o.data.name): o for o in clothing if o.name in before}
    results = []
    for row in layering or ():
        outer, inner = by_mesh.get(row['mesh']), by_mesh.get(row['follows'])
        if outer is None or inner is None:
            continue
        inner.data.calc_loop_triangles()
        donor_inner = BVHTree.FromPolygons(before[inner.name], [tuple(t.vertices) for t in inner.data.loop_triangles],
                                           all_triangles=True)
        lifted = _lift_over(outer, inner, before, donor_inner, contact)
        if lifted:
            results.append(dict({'mesh': row['mesh'], 'follows': row['follows']}, **lifted))
    return results


def _spread_push(obj, points, push, full, fade):
    """Apply per-vertex pushes, spread by distance with a smooth falloff.

    Every vertex takes the largest nearby push, fully within ``full`` cm and
    fading to nothing at ``fade`` cm, so two-sided fabric moves together and
    no ridge shows. Shape keys get the same offsets.
    """
    from mathutils.kdtree import KDTree
    lifted = KDTree(len(push))
    for i in push:
        lifted.insert(points[i], i)
    lifted.balance()
    field = {}
    for i, point in enumerate(points):
        best = None
        for _, j, dist in lifted.find_range(point, fade):
            weight = 1.0 if dist <= full else max(0.0, (fade - dist) / (fade - full))
            weight = weight * weight * (3 - 2 * weight)
            candidate = push[j] * weight
            if best is None or candidate.length > best.length:
                best = candidate
        if best is not None and best.length > 1e-6:
            field[i] = best
    keys = obj.data.shape_keys.key_blocks if obj.data.shape_keys else ()
    inverse = obj.matrix_world.inverted().to_3x3()
    largest = 0.0
    for i, move in field.items():
        delta = inverse @ move
        vertex = obj.data.vertices[i]
        vertex.co = vertex.co + delta
        for key in keys:
            key.data[i].co = key.data[i].co + delta
        largest = max(largest, move.length)
    obj.data.update()
    return largest, len(field)


def _smooth_moves(clothing, before, nearby, body_parts, *, radius=2.5, iterations=6, spike=.15, edge_iterations=12):
    """Even out a jacket's moves where it meets other pieces.

    Works on how far each vertex moved from its donor position, not on the
    shape, so every donor detail is kept. Only jackets/coats, and only near
    the kept base tape (8 cm) or a piece worn over the jacket (the scarf,
    4 cm): cuffs and collar. Never pulls fabric closer to the body than
    its fit left it, so no skin comes through. First every vertex there takes the average move
    of all jacket vertices within ``radius`` cm (by distance, so a collar's
    outer shell and lining move together, no lining shows); then any vertex
    still sticking out from its edge neighbours by more than ``spike`` cm is
    pulled toward them, so nothing sticks up.
    """
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    from mathutils.kdtree import KDTree
    results = []
    if not nearby:
        return results
    for obj in clothing:
        name = clean_mesh(obj.data.name)
        if not name.casefold().startswith('m_jacket') or obj.name not in before:
            continue
        others = [(o, d) for o, d in nearby if o is not obj]
        if not others:
            continue
        world = obj.matrix_world
        start = before[obj.name]
        moved = [world @ v.co - start[i] for i, v in enumerate(obj.data.vertices)]
        region = set()
        for piece, near in others:
            piece.data.calc_loop_triangles()
            close = BVHTree.FromPolygons([piece.matrix_world @ v.co for v in piece.data.vertices],
                                         [tuple(tri.vertices) for tri in piece.data.loop_triangles], all_triangles=True)
            region |= {i for i, v in enumerate(obj.data.vertices) if close.find_nearest(world @ v.co, near)[0] is not None}
        region = sorted(region)
        fitted_gaps = _skin_gaps(body_parts, obj)
        if not region:
            continue
        kd = KDTree(len(start))
        for i, point in enumerate(start):
            kd.insert(point, i)
        kd.balance()
        groups = {i: [j for _, j, _ in kd.find_range(start[i], radius)] for i in region}
        for _ in range(iterations):
            moved = list(moved) if False else moved
            nxt = list(moved)
            for i in region:
                found = groups[i]
                nxt[i] = sum((moved[j] for j in found), Vector()) / len(found)
            moved = nxt
        neighbors = [[] for _ in obj.data.vertices]
        for edge in obj.data.edges:
            a, b = edge.vertices
            neighbors[a].append(b)
            neighbors[b].append(a)
        inside = set(region)
        for _ in range(edge_iterations):
            nxt = list(moved)
            for i in region:
                ns = neighbors[i]
                if not ns:
                    continue
                mean = sum((moved[j] for j in ns), Vector()) / len(ns)
                if (moved[i] - mean).length > spike:
                    nxt[i] = (moved[i] + mean) * .5
            moved = nxt
        keys = obj.data.shape_keys.key_blocks if obj.data.shape_keys else ()
        inverse = world.inverted().to_3x3()
        largest, count = 0.0, 0
        body = _SKIN_TREE['tree']
        for i in inside:
            vertex = obj.data.vertices[i]
            target = start[i] + moved[i]
            row = fitted_gaps[i]
            if row is not None:
                loc, normal, _, _ = body.find_nearest(target)
                if loc is not None and normal is not None:
                    normal = normal.normalized()
                    gap = (target - loc).dot(normal)
                    floor = min(row[0], 1.0)
                    if gap < floor:
                        target = target + normal * (floor - gap)  # never closer than its fit
            change = target - world @ vertex.co
            if change.length < 1e-5:
                continue
            delta = inverse @ change
            vertex.co = vertex.co + delta
            for key in keys:
                key.data[i].co = key.data[i].co + delta
            largest = max(largest, change.length)
            count += 1
        obj.data.update()
        results.append({'mesh': name, 'smoothed_vertices': count, 'largest_change_cm': round(largest, 2)})
    return results


def _cover_kept_pieces(clothing, kept, *, contact=2.0, clearance=.15, max_push=3.0, full=1.5, fade=6.0):
    """Lift donor fabric that the kept base hand tape pokes through.

    The base tape replaces the donor's thinner tape, so a jacket cuff that
    covered the donor tape can end up inside the bulkier base tape. Cuff
    vertices inside (or touching) the tape need a lift just outside it.
    The lift is spread by distance, not along mesh edges, so a cuff's outer
    shell and inner lining (separate layers) move together and no lining
    ring shows: every vertex takes the largest nearby lift, fully within
    ``full`` cm and fading to nothing at ``fade`` cm. Shape keys get the same
    offsets.
    """
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    from mathutils.kdtree import KDTree
    if not kept:
        return []
    verts, tris = [], []
    for obj in kept:
        offset = len(verts)
        verts.extend(obj.matrix_world @ v.co for v in obj.data.vertices)
        obj.data.calc_loop_triangles()
        tris.extend(tuple(offset + i for i in t.vertices) for t in obj.data.loop_triangles)
    tape = BVHTree.FromPolygons(verts, tris, all_triangles=True)
    results = []
    for obj in clothing:
        if clean_mesh(obj.data.name).startswith('S_'):
            continue
        world = obj.matrix_world
        points = [world @ v.co for v in obj.data.vertices]
        push = {}
        for i, point in enumerate(points):
            loc, normal, _, _ = tape.find_nearest(point, contact)
            if loc is None or normal is None:
                continue
            normal = normal.normalized()
            gap = (point - loc).dot(normal)
            if gap < clearance:
                push[i] = normal * min(clearance - gap, max_push)
        if not push:
            continue
        largest, moved = _spread_push(obj, points, push, full, fade)
        results.append({'mesh': clean_mesh(obj.data.name), 'lifted_vertices': len(push),
                        'moved_vertices': moved, 'largest_move_cm': round(largest, 2)})
    return results


def _even_fit_push(obj, start, *, radius=5.0, iterations=4):
    """Even out a partial fit's push on a big shirt or pants.

    The capped per-point fit pushes some vertices the full limit and their
    neighbours nothing, which reads as lumps over a muscular chest. Each
    vertex instead takes the average push of the donor-shape vertices within
    ``radius`` cm, a few times over; only the push is averaged, so donor
    detail is kept. The caller fits again afterwards to clear the skin.
    """
    from mathutils import Vector
    from mathutils.kdtree import KDTree
    world = obj.matrix_world
    moved = [world @ v.co - start[i] for i, v in enumerate(obj.data.vertices)]
    if not any(m.length > 1e-6 for m in moved):
        return {'evened_vertices': 0}
    kd = KDTree(len(start))
    for i, point in enumerate(start):
        kd.insert(point, i)
    kd.balance()
    groups = [[j for _, j, _ in kd.find_range(point, radius)] for point in start]
    for _ in range(iterations):
        moved = [sum((moved[j] for j in group), Vector()) / len(group) for group in groups]
    inverse = world.inverted()
    keys = obj.data.shape_keys.key_blocks if obj.data.shape_keys else ()
    changed = 0
    for i, vertex in enumerate(obj.data.vertices):
        target = inverse @ (start[i] + moved[i])
        delta = target - vertex.co
        if delta.length <= 1e-7:
            continue
        vertex.co = target
        for key in keys:
            key.data[i].co = key.data[i].co + delta
        changed += 1
    obj.data.update()
    return {'evened_vertices': changed, 'radius_cm': radius,
            'largest_push_cm': round(max(m.length for m in moved), 2)}


def _keep_deep_spots(obj, start, before, limit, *, radius=4.0, fade=5.0):
    """Leave a big shirt or pants in its donor shape where the body is too deep to fit.

    When the base body is much bigger than the donor's (a muscular chest,
    thick calves), the donor fabric sits deeper inside it than the fit may
    move (``limit``). The capped fit then pushes those spots only part way:
    the fabric stays under the skin anyway, but now with lumps and knee
    creases. There the push is undone: vertices within ``radius`` cm of a
    spot deeper than ``limit`` go back to the donor shape, fading back to
    the fitted shape over ``fade`` cm. The skin poking through right in
    front of the fabric is hidden by the body hide-masks, which the swap
    builds after fitting. Shallow spots (hips, waist) keep their fit.
    """
    from mathutils.kdtree import KDTree
    seeds = [i for i, row in enumerate(before) if row is not None and row[0] < -limit]
    if not seeds:
        return {'deep_vertices': 0, 'restored_vertices': 0}
    kd = KDTree(len(seeds))
    for k, i in enumerate(seeds):
        kd.insert(start[i], k)
    kd.balance()
    world = obj.matrix_world
    inverse = world.inverted()
    keys = obj.data.shape_keys.key_blocks if obj.data.shape_keys else ()
    restored = 0
    for i, vertex in enumerate(obj.data.vertices):
        _, _, distance = kd.find(start[i])
        if distance is None or distance >= radius + fade:
            continue
        weight = 1.0 if distance <= radius else 1.0 - (distance - radius) / fade
        weight = weight * weight * (3 - 2 * weight)
        current = world @ vertex.co
        target = inverse @ (current + (start[i] - current) * weight)
        delta = target - vertex.co
        if delta.length <= 1e-7:
            continue
        vertex.co = target
        for key in keys:
            key.data[i].co = key.data[i].co + delta
        restored += 1
    obj.data.update()
    return {'deep_vertices': len(seeds), 'restored_vertices': restored,
            'radius_cm': radius, 'fade_cm': fade}


def _retuck(body_parts, obj):
    """Keep fabric the donor tucked under its skin as deep under the base skin.

    A trunks or underwear waistband often ends a few millimetres under the
    belly, so its dark inner edge never shows. Easing leaves those points
    where they were on the donor body; on a base belly shaped a little
    differently they can end up just above the skin as a dark line. Each is
    moved straight in until it is as deep under the base skin as it was
    under the donor's. Points already deeper are left alone.
    """
    depths = _TUCK_DEPTH.get(obj.name) or {}
    if not depths:
        return {'vertices': 0}
    rows = _skin_gaps(body_parts, obj)
    inverse = obj.matrix_world.inverted().to_3x3()
    keys = obj.data.shape_keys.key_blocks if obj.data.shape_keys else ()
    moved, largest = 0, 0.0
    for i, donor_depth in depths.items():
        row = rows[i] if i < len(rows) else None
        if row is None or row[0] <= donor_depth:
            continue
        delta = inverse @ (row[1] * (donor_depth - row[0]))
        obj.data.vertices[i].co = obj.data.vertices[i].co + delta
        for key in keys:
            key.data[i].co = key.data[i].co + delta
        moved += 1
        largest = max(largest, row[0] - donor_depth)
    obj.data.update()
    return {'vertices': moved, 'largest_cm': round(largest, 2)}


def _ease_out_shallow(body_parts, obj, *, depth=9.0, clearance=.4, radius=6.0, rounds=6):
    """Close small holes in an unfitted garment without making it hug the body.

    Where the base body comes through the donor fabric by less than ``depth``
    cm (waist sides, sleeve hems), the fabric is eased out to ``clearance``
    above the skin. Each vertex takes the largest needed push within
    ``radius`` cm, faded with smoothstep, so the fabric lifts as one broad
    gentle bulge instead of following abs and pecs. Deeper spots and points
    tucked inside the donor body by design are left alone. So are points just under donor
    skin the donor attire left showing (a trunks waistband tucked under the
    belly): the donor never showed them, so neither does the swap.
    And points a little under donor skin the donor did hide (a crotch seam):
    the base body is masked there in the same way, so pushing them out only
    makes a bulge.
    """
    from mathutils import Vector
    from mathutils.kdtree import KDTree
    tucked = _DONOR_HIDDEN.get(obj.name, set()) | _UNDER_DONOR_SKIN.get(obj.name, set())
    _EASED.add(obj.name)
    world = obj.matrix_world
    inverse = world.inverted()
    keys = obj.data.shape_keys.key_blocks if obj.data.shape_keys else ()
    count = len(obj.data.vertices)
    total = [Vector() for _ in range(count)]
    history = []
    for _ in range(rounds):
        rows = _skin_gaps(body_parts, obj)
        need = {i: (clearance - row[0], row[1]) for i, row in enumerate(rows)
                if row is not None and i not in tucked and -depth < row[0] < clearance}
        history.append(len(need))
        if not need:
            break
        points = [world @ v.co for v in obj.data.vertices]
        kd = KDTree(len(need))
        for k, i in enumerate(need):
            kd.insert(points[i], i)
        kd.balance()
        pushes = []
        for j in range(count):
            best = Vector()
            if j not in tucked:
                for _, i, distance in kd.find_range(points[j], radius):
                    weight = 1.0 - distance / radius
                    weight = weight * weight * (3 - 2 * weight)
                    push = need[i][1] * (need[i][0] * weight)
                    if push.length > best.length:
                        best = push
            pushes.append(best)
        # Average the push over close neighbours so the lift has no ridges;
        # later rounds top up anything this leaves short.
        if any(p.length > 1e-6 for p in pushes):
            near = KDTree(count)
            for j, point in enumerate(points):
                near.insert(point, j)
            near.balance()
            groups = [[k for _, k, _ in near.find_range(point, radius * .5)] for point in points]
            for _ in range(2):
                pushes = [sum((pushes[k] for k in group), Vector()) / len(group) for group in groups]
        for j, vertex in enumerate(obj.data.vertices):
            best = pushes[j]
            if j in tucked or best.length <= 1e-6:
                continue
            delta = (inverse.to_3x3() @ best)
            vertex.co = vertex.co + delta
            for key in keys:
                key.data[j].co = key.data[j].co + delta
            total[j] += best
        obj.data.update()
    return {'status': 'unfitted_by_choice_eased', 'shallow_points_per_round': history,
            'eased_vertices': sum(1 for t in total if t.length > 1e-6),
            'largest_ease_cm': round(max((t.length for t in total), default=0.0), 2),
            'depth_cm': depth, 'radius_cm': radius}


def _hug_garment(body_parts, obj, *, cover=(), gap=.35, reach=15.0, iterations=80, cover_reach=8.0):
    """Pull a loose garment in until it hugs the base body (owner's choice).

    Some authors model tights a couple of centimetres off the skin with a
    flared waistband (EDW's Gunn tights). The inner layer, the fabric with no
    other fabric between it and the skin, is pulled straight in to ``gap`` cm
    above the skin; outer layers (a folded band, piping) follow through a
    smooth field over the mesh, so the fabric keeps its thickness. Fabric
    further than ``reach`` cm out (a hanging tassel) and fabric under the skin
    are left where they are, and so is fabric under another garment in
    ``cover`` (tights inside boots): the boots were fitted over that fabric.
    """
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    verts, tris = [], []
    for part in body_parts:
        offset = len(verts)
        verts.extend(part.matrix_world @ v.co for v in part.data.vertices)
        part.data.calc_loop_triangles()
        tris.extend(tuple(offset + i for i in t.vertices) for t in part.data.loop_triangles)
    body = BVHTree.FromPolygons(verts, tris, all_triangles=True)
    world = obj.matrix_world
    points = [world @ v.co for v in obj.data.vertices]
    obj.data.calc_loop_triangles()
    cloth = BVHTree.FromPolygons(points, [tuple(t.vertices) for t in obj.data.loop_triangles], all_triangles=True)
    over = None
    cover_verts, cover_tris = [], []
    for part in cover:
        offset = len(cover_verts)
        cover_verts.extend(part.matrix_world @ v.co for v in part.data.vertices)
        part.data.calc_loop_triangles()
        cover_tris.extend(tuple(offset + i for i in t.vertices) for t in part.data.loop_triangles)
    if cover_tris:
        over = BVHTree.FromPolygons(cover_verts, cover_tris, all_triangles=True)
    targets, pinned, covered = {}, 0, 0
    for i, point in enumerate(points):
        location, normal, _, _ = body.find_nearest(point)
        if location is None:
            continue
        normal = normal.normalized()
        signed = (point - location).dot(normal)
        if signed <= gap or signed > reach:
            targets[i] = Vector()
            pinned += 1
            continue
        if over is not None and over.ray_cast(point + normal * .02, normal, cover_reach)[0] is not None:
            targets[i] = Vector()
            covered += 1
            continue
        # Another layer of this garment between here and the skin: an outer layer.
        if cloth.ray_cast(point - normal * .05, -normal, signed - gap)[0] is not None:
            continue
        targets[i] = -normal * (signed - gap)
    neighbors = [[] for _ in points]
    for edge in obj.data.edges:
        a, b = edge.vertices
        neighbors[a].append(b)
        neighbors[b].append(a)
    field = [targets.get(i, Vector()) for i in range(len(points))]
    for _ in range(iterations):
        field = [targets[i] if i in targets else
                 (sum((field[j] for j in neighbors[i]), Vector()) / len(neighbors[i]) if neighbors[i] else field[i])
                 for i in range(len(points))]
    inverse = world.inverted().to_3x3()
    keys = obj.data.shape_keys.key_blocks if obj.data.shape_keys else ()
    moved, largest = 0, 0.0
    for i, vertex in enumerate(obj.data.vertices):
        if field[i].length < 1e-4:
            continue
        delta = inverse @ field[i]
        vertex.co = vertex.co + delta
        for key in keys:
            key.data[i].co = key.data[i].co + delta
        moved += 1
        largest = max(largest, field[i].length)
    obj.data.update()
    # Pulling in can sink fabric under the skin where the body curves (the
    # crotch, the hip bone): lift those spots back out to the gap, blending
    # the lift into the fabric around them.
    lifted = 0
    for _ in range(4):
        lift = {}
        for i, v in enumerate(obj.data.vertices):
            point = world @ v.co
            location, normal, _, _ = body.find_nearest(point)
            if location is None:
                continue
            normal = normal.normalized()
            signed = (point - location).dot(normal)
            if -reach < signed < gap * .6:
                lift[i] = location + normal * gap - point
        if not lift:
            break
        field = [lift.get(i, Vector()) for i in range(len(points))]
        for _ in range(6):
            field = [lift[i] if i in lift else
                     (sum((field[j] for j in neighbors[i]), Vector()) / len(neighbors[i]) * .8 if neighbors[i] else field[i])
                     for i in range(len(points))]
        for i, vertex in enumerate(obj.data.vertices):
            if field[i].length < 1e-4:
                continue
            delta = inverse @ field[i]
            vertex.co = vertex.co + delta
            for key in keys:
                key.data[i].co = key.data[i].co + delta
        obj.data.update()
        lifted += len(lift)
    under = 0
    for v in obj.data.vertices:
        location, normal, _, _ = body.find_nearest(world @ v.co)
        if location is not None and ((world @ v.co) - location).dot(normal.normalized()) < 0:
            under += 1
    return {'status': 'hugged', 'gap_cm': gap, 'moved_vertices': moved, 'left_under_cover': covered,
            'largest_move_cm': round(largest, 2), 'lifted_back_out': lifted,
            'vertices_under_skin_after': under}


def _fit(body_parts, bundle, enabled, report, warnings, *, unfitted=()):
    if not enabled:
        report['fit'] = {'enabled': False, 'objects': []}
        return
    from fit_helpers import FitLimitError
    from garment_fit import fit_garments
    fits = []
    total = len(bundle['clothing'])
    # Some bases are only an upper body (the legs came with the old attire).
    # Fitting a garment against skin that is not there drags it toward the
    # nearest skin there is: boots end up pushed out of shape.
    skin_floor = min((min((part.matrix_world @ v.co).z for v in part.data.vertices)
                      for part in body_parts if part.data.vertices), default=None)
    for index, obj in enumerate(bundle['clothing']):
        name = clean_mesh(obj.data.name)
        progress(.49 + .20 * index / max(total, 1), 'Checking clothing fit: ' + name)
        if name.startswith('S_'):
            fits.append({'mesh': name, 'status': 'simulation_cage_unchanged'})
            continue
        if skin_floor is not None and obj.data.vertices:
            below = sum(1 for v in obj.data.vertices if (obj.matrix_world @ v.co).z < skin_floor - 2.0)
            if below > .5 * len(obj.data.vertices):
                fits.append({'mesh': name, 'status': 'no_base_skin_here_unchanged',
                             'base_skin_starts_cm': round(skin_floor, 1),
                             'vertices_below': below})
                continue
        if 'mouthguard' in name.casefold() or 'mouth_guard' in name.casefold():
            # Sits inside the mouth by design (the masks skip it too): any
            # push against the face skin only moves it out of the mouth.
            fits.append({'mesh': name, 'status': 'interior_item_unchanged'})
            continue
        if name.casefold() in {str(n).casefold() for n in unfitted}:
            # Owner's choice: keep the donor shape (e.g. a smooth shirt over a
            # more muscular body); the body hide-masks cover the skin under it.
            # Only shallow spots where the skin would show through are eased out.
            fits.append(dict(mesh=name, **_ease_out_shallow(body_parts, obj)))
            continue
        try:
            if name.casefold().startswith(('m_jacket', 'm_tights')):
                options = dict(clearance=.5, max_displacement=3.7,
                               surface_iterations=8, surface_clearance=.2)
            elif 'wrist' in name.casefold():
                options = dict(clearance=.3, max_displacement=2,
                               surface_iterations=20, surface_clearance=.2)
            else:
                options = dict(clearance=.22, max_displacement=2,
                               surface_iterations=20, surface_clearance=.12)
            saved = _positions(obj)
            before = _skin_gaps(body_parts, obj)
            start = [obj.matrix_world @ v.co for v in obj.data.vertices]
            item = fit_garments(body_parts, [obj], **options)
            detail = item['objects'][0]
            if not name.casefold().startswith(('m_jacket', 'm_tights')):
                settled = _settle_flare(body_parts, obj, before)
                item['flare_settled_vertices'] = settled
                if settled >= .02 * len(obj.data.vertices):
                    # The per-point fit crumpled this piece (a hand tape over
                    # bigger knuckles): mold the donor piece onto the new body.
                    # A few flared points (an elbow pad edge) only get pulled back.
                    item['mold'] = _mold_from_donor(body_parts, obj, before)
                    if not item['mold'].get('applied'):
                        item['smooth_refit'] = _smooth_refit(body_parts, obj, before, options['clearance'])
            if detail['interior_item']:
                # Mouthguards and linings sit inside the body by design.
                status = 'interior_item_unchanged'
            elif detail['fully_resolved']:
                status = 'applied'
            else:
                # Every vertex stayed within the same travel limit; the ones
                # that would need more were left for manual review.
                status = 'applied_partial'
                gentle = _gentle_refit(body_parts, obj, saved)
                if gentle:
                    fits.append(dict(mesh=name, **gentle))
                    continue
                folded = name.casefold()
                if (len(obj.data.vertices) >= 1000
                        and not folded.startswith(('m_jacket', 'm_tights'))
                        and not any(k in folded for k in ('wrist', 'shoe', 'boot', 'tape'))):
                    deep = sum(1 for row in before
                               if row is not None and row[0] < -options['max_displacement'])
                    if deep >= .03 * len(before):
                        # A whole area is too deep to fit (calves inside pant
                        # legs): keep the donor shape there, masks hide the skin.
                        item['kept_deep_spots'] = _keep_deep_spots(
                            obj, start, before, options['max_displacement'])
                    else:
                        # A few deep points (pecs, belly): fit and even out in
                        # turns so the fabric settles into a smooth shell.
                        rounds = []
                        for radius in (5.0, 4.0, 3.0, 2.0):
                            rounds.append(_even_fit_push(obj, start, radius=radius))
                            detail = fit_garments(body_parts, [obj], **options)['objects'][0]
                            rounds[-1]['inside_after_refit'] = detail['unresolved_inside_vertices']
                        item['even_push'] = rounds
                warnings.append(
                    'Automatic fit moved %s within its %.1f cm limit; %d vertices and %d sampled '
                    'surface points remain inside the body (deepest %.1f cm). Inspect it.'
                    % (name, options['max_displacement'], detail['unresolved_inside_vertices'],
                       detail['unresolved_surface_samples'], detail['deepest_remaining_penetration_cm']))
            if status == 'applied':
                gentle = _gentle_refit(body_parts, obj, saved)
                if gentle:
                    fits.append(dict(mesh=name, **gentle))
                    continue
            fits.append({'mesh': name, 'status': status, 'report': item})
        except (FitLimitError, ValueError) as error:
            # The helper computes proposals atomically, so failed garments are
            # unchanged. A failed safe fit cannot justify larger guessed edits.
            fits.append({'mesh': name, 'status': 'unchanged_unsafe_fit', 'reason': str(error),
                         'report': getattr(error, 'report', None)})
            warnings.append('Automatic fit left %s unchanged: %s' % (name, error))
    report['fit'] = {'enabled': True, 'rest_pose_only': True, 'objects': fits}


def _restore_base_hair_materials(job, attire, report):
    """Ship the base attire's own .jmtl for every preserved hair material.

    The exporter regenerates hair materials from a template and drops their
    flow/root (``*_flow``, ``*_rai``) texture references, which makes hair
    invisible or see-through in game. Preserved hair keeps the base character
    and base attire folder names, so the original material's texture hashes
    still resolve. Each original is used only when its shader matches the
    generated file and every local texture it references is shipped.
    """
    from WWE2K_MDL.Blender.Extras.jmtl_resolver import extract_full_material_metadata
    from merge_helpers import clean_material_name
    source_dir = next((p for p in job['base_attire'].parent.iterdir()
                       if p.is_dir() and p.name.casefold() == 'materials'), None)
    output_dir = attire / 'Materials'
    if source_dir is None or not output_dir.is_dir():
        return []
    hair = {clean_material_name(entry['material']).casefold()
            for entry in report['textures']['materials'] if entry['role'] == 'base_hair'}
    originals = {}
    for path in source_dir.glob('*.jmtl'):
        originals.setdefault(path.stem.casefold(), []).append(path)
    prefix = 'Characters/%s/%s/Textures/' % (job['base_character'].name, job['base_attire'].parent.name)
    source_textures = _texture_directory(job['base_attire'])
    local = ({_fnv(prefix + p.stem + '.tex'): p for p in source_textures.iterdir() if p.is_file()}
             if source_textures else {})
    target_textures = attire / 'Textures'
    restored = []
    for generated_path in sorted(output_dir.glob('*.jmtl')):
        key = generated_path.stem.casefold()
        if key not in hair or len(originals.get(key, [])) != 1:
            continue
        original = originals[key][0].read_bytes()
        generated = generated_path.read_bytes()
        before = extract_full_material_metadata(original)
        after = extract_full_material_metadata(generated)
        if not before or not after or before.get('shader_byte') != after.get('shader_byte'):
            continue
        refs = {struct.unpack_from('<Q', original, i)[0] for i in range(len(original) - 7)}
        textures = sorted({local[value].name for value in refs if value in local})
        for name in textures:
            destination = target_textures / name
            if not destination.is_file():
                target_textures.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_textures / name, destination)
            elif sha256(destination) != sha256(source_textures / name):
                raise ValueError('Hair texture %s differs from the base attire copy' % name)
        generated_path.write_bytes(original)
        restored.append({'material': generated_path.name, 'source': str(originals[key][0]),
                         'generated_bytes': len(generated), 'restored_bytes': len(original),
                         'sha256': hashlib.sha256(original).hexdigest(), 'textures': textures})
    return restored


def _borrow_base_clothing_materials(job, attire, report):
    """Use the base attire's own cloth settings for donor clothing with no material.

    When the donor pack ships no .jmtl for a garment, the exporter writes a
    bare template (no shine/roughness parameters), which reads as sheer in game.
    The base attire's same-named material references the same texture hashes
    (same character, attire folder and file stem), so it is used as is, still
    pointing at the donor's textures. Only when the shader and both primary maps
    match and every local texture it names is shipped in the output.
    """
    from WWE2K_MDL.Blender.Extras.jmtl_resolver import extract_full_material_metadata
    from merge_helpers import clean_material_name

    def material_dir(folder):
        return next((p for p in folder.iterdir() if p.is_dir() and p.name.casefold() == 'materials'), None)

    base_dir = material_dir(job['base_attire'].parent)
    output_dir = attire / 'Materials'
    if base_dir is None or not output_dir.is_dir():
        return []
    donor_names = set()
    donor_root = Path(job['donor_character'])
    for folder in [job['donor_attire'].parent] + [p for p in donor_root.iterdir() if p.is_dir()]:
        found = material_dir(folder)
        if found is not None:
            donor_names.update(p.stem.casefold() for p in found.glob('*.jmtl'))
    clothing = {clean_material_name(entry['material']).casefold()
                for entry in report['textures']['materials'] if entry['role'] == 'donor_clothing'}
    originals = {}
    for path in base_dir.glob('*.jmtl'):
        originals.setdefault(path.stem.casefold(), []).append(path)
    base_textures = _texture_directory(job['base_attire'])
    prefix = 'Characters/%s/%s/Textures/' % (job['base_character'].name, job['base_attire'].parent.name)
    base_local = ({_fnv(prefix + p.stem + '.tex') for p in base_textures.iterdir() if p.is_file()}
                  if base_textures else set())
    shipped = {_fnv(prefix + p.stem + '.tex') for p in (attire / 'Textures').iterdir()
               if p.is_file()} if (attire / 'Textures').is_dir() else set()
    borrowed = []
    for generated_path in sorted(output_dir.glob('*.jmtl')):
        key = generated_path.stem.casefold()
        if key not in clothing or key in donor_names or len(originals.get(key, [])) != 1:
            continue
        original = originals[key][0].read_bytes()
        generated = generated_path.read_bytes()
        before = extract_full_material_metadata(original)
        after = extract_full_material_metadata(generated)
        if not before or not after or any(before.get(k) != after.get(k) for k in
                                          ('shader_byte', 'color_map_hash', 'normal_map_hash')):
            continue
        refs = {struct.unpack_from('<Q', original, i)[0] for i in range(len(original) - 7)}
        if any(value in base_local and value not in shipped for value in refs):
            continue
        generated_path.write_bytes(original)
        borrowed.append({'material': generated_path.name, 'source': str(originals[key][0]),
                         'generated_bytes': len(generated), 'borrowed_bytes': len(original)})
    return borrowed


def _restore_donor_clothing_materials(job, attire, report):
    """Ship the donor's own .jmtl for donor clothing, pointed at the new folder.

    The exporter rewrites clothing materials from a template: the author's
    shine, roughness, cut-out and two-sided settings are replaced by defaults,
    so cloth reads differently in game (Moxley's shoes looked see-through and
    his shirt hem the wrong shade). Texture references are a hash of the
    texture's path, ``Characters/<char>/<attire>/Textures/<stem>.tex``, so the
    donor's file is kept byte for byte with only its local texture hashes
    swapped for the new path. Used only when the shader matches and both
    primary maps then equal the ones the export verified; otherwise the
    generated file stays.
    """
    from WWE2K_MDL.Blender.Extras.jmtl_resolver import extract_full_material_metadata
    from merge_helpers import clean_material_name
    donor_attire_dir = job['donor_attire'].parent
    source_dir = next((p for p in donor_attire_dir.iterdir()
                       if p.is_dir() and p.name.casefold() == 'materials'), None)
    output_dir = attire / 'Materials'
    donor_textures = _texture_directory(job['donor_attire'])
    if source_dir is None or donor_textures is None or not output_dir.is_dir():
        return []
    wanted = {clean_material_name(entry['material']).casefold(): entry.get('expected_primary_refs') or {}
              for entry in report['textures']['materials'] if entry['role'] == 'donor_clothing'}
    originals = {}
    for path in source_dir.glob('*.jmtl'):
        originals.setdefault(path.stem.casefold(), []).append(path)
    old_prefix = 'Characters/%s/%s/Textures/' % (Path(job['donor_character']).name, donor_attire_dir.name)
    new_prefix = 'Characters/%s/%s/Textures/' % (job['base_character'].name, attire.name)
    shipped = {p.stem.casefold() for p in (attire / 'Textures').iterdir() if p.is_file()} \
        if (attire / 'Textures').is_dir() else set()
    remap = {_fnv(old_prefix + p.stem + '.tex'): _fnv(new_prefix + p.stem + '.tex')
             for p in donor_textures.iterdir() if p.is_file() and p.stem.casefold() in shipped}
    restored = []
    for generated_path in sorted(output_dir.glob('*.jmtl')):
        key = generated_path.stem.casefold()
        if key not in wanted or len(originals.get(key, [])) != 1:
            continue
        original = originals[key][0].read_bytes()
        generated = generated_path.read_bytes()
        data, swapped = original, 0
        for old, new in remap.items():
            needle = struct.pack('<Q', old)
            count = data.count(needle)
            if count:
                data = data.replace(needle, struct.pack('<Q', new))
                swapped += count
        before = extract_full_material_metadata(data)
        after = extract_full_material_metadata(generated)
        if not before or not after or before.get('shader_byte') != after.get('shader_byte'):
            continue
        refs = wanted[key]
        if not refs or any(before.get(field) != value for field, value in refs.items()):
            continue
        generated_path.write_bytes(data)
        restored.append({'material': generated_path.name, 'source': str(originals[key][0]),
                         'generated_bytes': len(generated), 'restored_bytes': len(data),
                         'texture_refs_repointed': swapped})
    return restored


def _validate_exported_material_refs(attire, report):
    """Verify exported local primary maps resolve; reject stale known refs."""
    from WWE2K_MDL.Blender.Extras.jmtl_resolver import extract_full_material_metadata
    material_dir = attire / 'Materials'
    values = []
    expected = {}
    by_material = {entry['material'].casefold(): entry.get('expected_primary_refs', {})
                   for entry in report['textures']['materials']}
    for entry in report['textures']['materials']:
        for item in entry['remapped_local_refs']:
            expected[item['source']] = item['output']
    for path in material_dir.glob('*.jmtl'):
        data = path.read_bytes()
        # Remaining *known* source-local refs are never safe to ship. Only patch
        # unique u64 occurrences and keep byte size / FlatBuffer layout intact.
        patched = []
        for old, new in expected.items():
            if old == new:
                continue
            needle, replacement = struct.pack('<Q', old), struct.pack('<Q', new)
            count = data.count(needle)
            if count > 1:
                raise ValueError('Ambiguous repeated stale texture hash in %s' % path.name)
            if count == 1:
                data = data.replace(needle, replacement)
                patched.append({'from': old, 'to': new})
        if patched:
            path.write_bytes(data)
        metadata = extract_full_material_metadata(data)
        if metadata is None:
            raise RuntimeError('Cannot read generated material %s' % path.name)
        # Node extraction can override explicit params with a stale imported
        # image-name hash. Verify the serialized primary field against the actual
        # copied texture, then replace its unique u64 without changing layout.
        for field, wanted in by_material.get(path.stem.casefold(), {}).items():
            actual = metadata.get(field)
            if actual == wanted:
                continue
            if actual in (None, 0, 0xFFFFFFFFFFFFFFFF):
                raise ValueError('Generated %s omitted required local %s' % (path.name, field))
            needle = struct.pack('<Q', actual)
            if data.count(needle) != 1:
                raise ValueError('Cannot uniquely correct %s in %s' % (field, path.name))
            data = data.replace(needle, struct.pack('<Q', wanted))
            patched.append({'field': field, 'from': actual, 'to': wanted})
        if patched:
            path.write_bytes(data)
            metadata = extract_full_material_metadata(data)
        hashes = {int(key): value for key, value in report['textures']['output_texture_hashes'].items()}
        resolution = {}
        for field in ('color_map_hash', 'normal_map_hash'):
            value = (metadata or {}).get(field)
            if value not in (None, 0, 0xFFFFFFFFFFFFFFFF):
                resolution[field] = {'hash': value, 'texture': hashes.get(value),
                                     'local_file_resolves': value in hashes}
        values.append({'file': path.name, 'corrected_stale_local_refs': patched,
                       'metadata': metadata, 'primary_ref_resolution': resolution})
    if not values:
        raise RuntimeError('The addon did not generate any 2K26 material files')
    report['exported_materials'] = values


# Piece names seen in owners' models: M_Mask, M_mask, M_Mask_Entrance,
# M_Undermask; M_L_Wrist, M_Rwrist, M_R_Wristband, M_l_elbow, M_L_A_Acce (2K's
# arm accessory). A mask saved as a head accessory (M_H_Acce) is only
# recognisable by its material name, so material names are checked too.
_MASK_PIECE = re.compile(r'^[MS]_(?:[A-Za-z]+_)?(?:under)?mask(?:$|[_0-9])', re.IGNORECASE)
_MASK_MATERIAL = re.compile(r'(?:^|_)(?:under)?mask(?:$|[_0-9])', re.IGNORECASE)
_ARM_PIECE = re.compile(r'^[MS]_(?:.*(?:wrist|elbow|arm_?band|forearm|arm_?sleeve)|[LR]_A_Acce(?:$|[_0-9]))', re.IGNORECASE)
_ARM_MATERIAL = re.compile(r'(?:wrist|elbow|arm_?band|forearm|arm_?sleeve|(?:^|_)[LR]_A_Acce(?:$|[_0-9]))', re.IGNORECASE)


def _materials_of(obj):
    return [clean_mesh(m.name) for m in obj.data.materials if m is not None]


def _is_mask(name, materials=()):
    return bool(_MASK_PIECE.match(name) or (name.upper().startswith('M_')
                and any(_MASK_MATERIAL.search(m) for m in materials)))


def _is_arm_gear(name, materials=()):
    return bool(_ARM_PIECE.match(name) or (name.upper().startswith('M_')
                and any(_ARM_MATERIAL.search(m) for m in materials)))


def _obj_is_mask(obj):
    return _is_mask(clean_mesh(obj.data.name), _materials_of(obj))


def _piece(value):
    """A piece map value: an appearance flag, or (flag, material names)."""
    return (int(value), ()) if isinstance(value, int) else (int(value[0]), tuple(value[1]))


def _pieces_text(pieces):
    shown = []
    for name in sorted(pieces):
        if name.upper().startswith('M_'):
            materials = _piece(pieces[name])[1]
            shown.append(name + (' [material %s]' % ', '.join(materials) if materials else ''))
    return ' (its pieces: %s)' % '; '.join(shown) if shown else ' (it has no clothing pieces)'


def _keep_from_base(job, base_names, donor_names, warnings):
    """Turn the owner's "keep from base" choices into exact piece names.

    ``base_names`` / ``donor_names`` map clean clothing mesh names to their
    appearance flag, or to (flag, material names). Mesh and material names are
    both checked before a piece is reported missing. Returns (base pieces to keep, donor pieces to leave out,
    pieces to show in ring and entrance, entrance tops kept). A physics cage
    (S_X) always follows its visible piece (M_X).
    """
    keep, drop, both, tops = set(), set(), set(), set()
    base = {n: _piece(v) for n, v in base_names.items()}
    donor = {n: _piece(v) for n, v in donor_names.items()}
    mask = lambda pieces, n: _is_mask(n, pieces[n][1])
    arm = lambda pieces, n: _is_arm_gear(n, pieces[n][1])
    if job.get('keep_base_mask'):
        masks = {n for n in base if mask(base, n)}
        if masks:
            keep |= masks
            drop |= {n for n in donor if mask(donor, n)}
            if job.get('mask_in_ring'):
                both |= masks
        else:
            warnings.append('The base attire has no mask to keep' + _pieces_text(base_names) + '.')
    if job.get('keep_base_arm_gear'):
        gear = {n for n in base if arm(base, n)}
        if gear:
            keep |= gear
            drop |= {n for n in donor if arm(donor, n)}
        else:
            warnings.append("The base attire has no wristbands or elbow pads to keep; the donor's are used"
                            + _pieces_text(base_names) + '.')
    if job.get('keep_base_entrance_top'):
        tops = {n for n, (flag, _) in base.items()
                if flag & 1 and n.upper().startswith('M_') and not mask(base, n) and not arm(base, n)}
        if tops:
            keep |= tops
            drop |= {n for n, (flag, _) in donor.items() if flag & 1 and not mask(donor, n)}
        else:
            warnings.append('The base attire has no entrance jacket or hoodie to keep' + _pieces_text(base_names) + '.')
    keep |= {n for n in base_names if n.upper().startswith('S_') and 'M_' + n[2:] in keep}
    drop |= {n for n in donor_names if n.upper().startswith('S_') and 'M_' + n[2:] in drop}
    return keep, drop, both, tops


def _keep_mask_head_hide(job, base, masks, warnings):
    """Hide the head under a kept base mask with the base attire's own mask data.

    The mask and the head are both unchanged, so the points the base attire
    hides under it (ears, scalp) are still right. Points further than 3 cm from
    the mask belong to something else (a hood) and are left visible.
    """
    from mathutils.bvhtree import BVHTree
    from WWE2K_MDL.Serialize.hpl_roundtrip import extract_hpl_from_mcd, apply_hpl_to_basemodel
    hpl = extract_hpl_from_mcd(str(job['base_attire']))
    if not hpl or len(hpl) <= 32:
        return {'applied': False, 'reason': 'The base attire has no body hide-mask data'}
    names = ('HPL_Ring', 'HPL_Entrance')
    bodies = [o for o in base['meshes'] if clean_mesh(o.data.name).casefold() in ('m_body', 'm_head')]

    def read(obj, name):
        group = obj.vertex_groups.get(name)
        return {v.index: g.weight for v in obj.data.vertices for g in v.groups
                if group and g.group == group.index and g.weight > 0}

    def clear():
        for obj in bodies:
            for group in list(obj.vertex_groups):
                if group.name.startswith('HPL_'):
                    obj.vertex_groups.remove(group)

    saved = {(o, n): read(o, n) for o in bodies for n in names}
    clear()
    ok, message = apply_hpl_to_basemodel(hpl)
    own = {(o, n): read(o, n) for o in bodies for n in names} if ok else {}
    clear()
    verts, polygons = [], []
    for mask in masks:
        offset = len(verts)
        verts.extend(mask.matrix_world @ v.co for v in mask.data.vertices)
        polygons.extend([offset + i for i in p.vertices] for p in mask.data.polygons)
    tree = BVHTree.FromPolygons(verts, polygons)
    in_ring = all(not int(m.mdl_properties.appearance_flag) & 1 for m in masks)
    counts = {}
    for (obj, name), weights in saved.items():
        weights = dict(weights)
        if clean_mesh(obj.data.name).casefold() == 'm_head':
            source = dict(own.get((obj, name), {}))
            if name == 'HPL_Ring' and in_ring:
                source.update(own.get((obj, 'HPL_Entrance'), {}))
            added = {i: w for i, w in source.items()
                     if tree.find_nearest(obj.matrix_world @ obj.data.vertices[i].co, 3.0)[0] is not None}
            counts[name] = len(added)
            weights.update(added)
        if weights:
            group = obj.vertex_groups.new(name=name)
            for index, weight in weights.items():
                group.add([index], weight, 'REPLACE')
    if not ok:
        warnings.append('The base mask could not reuse its own head hide-mask: %s' % message)
    return {'applied': bool(ok), 'message': message, 'head_points': counts}


def _wear_under_base_top(bundle, tops, report, *, overlap=16.0, min_faces=15):
    """Keep donor tops from coming through a kept base entrance hoodie.

    The hoodie was made for the base's bare chest. A donor singlet that comes
    through it is shown only in the ring; in the entrance a copy of just its
    lowest part (below ``overlap`` cm above the hoodie's hem) stays on, so
    low-cut tights leave no skin showing. Neither piece is bent.
    """
    import bmesh
    from mathutils.bvhtree import BVHTree
    verts, polygons = [], []
    for top in tops:
        offset = len(verts)
        verts.extend(top.matrix_world @ v.co for v in top.data.vertices)
        polygons.extend([offset + i for i in p.vertices] for p in top.data.polygons)
    if not polygons:
        return
    tree = BVHTree.FromPolygons(verts, polygons)
    hem, high = min(v.z for v in verts), max(v.z for v in verts)
    results = []
    for obj in list(bundle['clothing']):
        name = clean_mesh(obj.data.name)
        flag = int(obj.mdl_properties.appearance_flag)
        if name.startswith('S_') or flag & 3:
            continue
        rotation = obj.matrix_world.to_3x3()
        through = 0
        for polygon in obj.data.polygons:
            center = obj.matrix_world @ polygon.center
            if not hem + 1 < center.z < high:
                continue
            normal = (rotation @ polygon.normal).normalized()
            if tree.ray_cast(center + normal * .01, normal, 12.0)[0] is not None:
                continue
            if tree.ray_cast(center - normal * .01, -normal, 4.0)[0] is not None:
                through += 1
        if through < min_faces:
            continue
        item = {'mesh': name, 'faces_through_top': through, 'shown': 'ring only'}
        # Alternate states (straps down, flag 256) never need the lower copy.
        if not flag & 256 and not obj.data.shape_keys:
            lower = obj.copy()
            lower.data = obj.data.copy()
            lower.name = obj.name + '.low'
            lower.data.name = name + '_Lower'
            for collection in obj.users_collection:
                collection.objects.link(lower)
            for holder in (lower, lower.data):
                for key in ('vcmodel_vertex_remap', 'VC_TBN_HASH'):
                    if key in holder:
                        del holder[key]
            mesh = bmesh.new()
            mesh.from_mesh(lower.data)
            above = [f for f in mesh.faces
                     if min((lower.matrix_world @ v.co).z for v in f.verts) > hem + overlap]
            bmesh.ops.delete(mesh, geom=above, context='FACES')
            mesh.to_mesh(lower.data)
            mesh.free()
            if lower.data.polygons:
                lower.mdl_properties.appearance_flag = flag | 1
                bundle['clothing'].append(lower)
                if lower not in bundle['meshes']:
                    bundle['meshes'].append(lower)
                item['entrance_lower_vertices'] = len(lower.data.vertices)
            else:
                import bpy
                bpy.data.objects.remove(lower, do_unlink=True)
        obj.mdl_properties.appearance_flag = flag | 2
        results.append(item)
    report['worn_under_base_top'] = results


def _positions(obj):
    blocks = obj.data.shape_keys.key_blocks if obj.data.shape_keys else ()
    return [v.co.copy() for v in obj.data.vertices], [[p.co.copy() for p in k.data] for k in blocks]


def _restore_positions(obj, saved):
    for vertex, old in zip(obj.data.vertices, saved[0]):
        vertex.co = old
    for block, points in zip(obj.data.shape_keys.key_blocks if obj.data.shape_keys else (), saved[1]):
        for point, old in zip(block.data, points):
            point.co = old
    obj.data.update()


def _gentle_refit(body_parts, obj, saved, *, alike=.7, stretch=.7):
    """Undo a fit that bent a garment although both bodies are nearly the same.

    Boot tops, tucked tights and kneepads already sit right when the donor and
    base skins match there (median distance within ``alike`` cm). A per-point
    fit that still stretches an edge by more than ``stretch`` cm is damage (a
    bulging ankle): go back to the donor shape and only ease skin out.
    """
    name = clean_mesh(obj.data.name).casefold()
    tree = _DONOR_TREE.get('tree')
    if tree is None or any(k in name for k in ('wrist', 'tape', 'hand', 'glove')):
        return None
    final = [obj.matrix_world @ v.co for v in obj.data.vertices]
    start = [obj.matrix_world @ co for co in saved[0]]
    worst = max((abs((final[a] - final[b]).length - (start[a] - start[b]).length)
                 for a, b in (e.vertices for e in obj.data.edges)), default=0.0)
    if worst <= stretch:
        return None
    fitted = _positions(obj)
    _restore_positions(obj, saved)
    differences = []
    _skin_gaps(body_parts, obj)  # makes sure the base skin tree is this body's
    for point in start:
        skin = _SKIN_TREE['tree'].find_nearest(point)[0]
        other = tree.find_nearest(skin)[0] if skin is not None else None
        if other is not None:
            differences.append((skin - other).length)
    differences.sort()
    median = differences[len(differences) // 2] if differences else 1e9
    if median > alike:
        _restore_positions(obj, fitted)
        print('Kept the fitted shape of %s: bodies differ by %.2f cm there, stretch %.2f cm' % (name, median, worst))
        return None
    eased = _ease_out_shallow(body_parts, obj)
    eased['retucked'] = _retuck(body_parts, obj)
    eased.update(status='eased_matching_bodies', undone_edge_stretch_cm=round(worst, 2),
                 median_body_difference_cm=round(median, 2))
    return eased


def _tights_under_socks(clothing, before, report):
    """Where socks or boots cover gently fitted tights, keep the donor's own spacing."""
    eased = {r['mesh'] for r in (report.get('fit') or {}).get('objects', [])
             if r.get('status') == 'eased_matching_bodies'}
    covers = [o for o in clothing if re.match(r'^M_.*(?:sock|shoe|boot)', clean_mesh(o.data.name), re.IGNORECASE)]
    if not covers:
        return
    top = max((o.matrix_world @ v.co).z for o in covers for v in o.data.vertices)
    done = []
    for obj in clothing:
        name = clean_mesh(obj.data.name)
        if name not in eased or not re.match(r'^M_.*(?:tights|pants)', name, re.IGNORECASE) or obj.name not in before:
            continue
        inverse, count = obj.matrix_world.inverted(), 0
        blocks = obj.data.shape_keys.key_blocks if obj.data.shape_keys else ()
        for vertex, old in zip(obj.data.vertices, before[obj.name]):
            back = max(0.0, min(1.0, (top - 1.1 - old.z) / 3.0))
            if back:
                move = (inverse @ old - vertex.co) * back
                vertex.co = vertex.co + move
                for block in blocks:
                    block.data[vertex.index].co = block.data[vertex.index].co + move
                count += 1
        obj.data.update()
        done.append({'mesh': name, 'vertices': count, 'below_cm': round(top - 1.1, 1)})
    report['tights_under_socks'] = done


def run(config):
    import bpy
    progress(.01, 'Checking source models')
    job = validate_job(config)
    output = job['output_dir']
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = output.with_name('.' + output.name + '.staging-' + uuid.uuid4().hex[:10])
    stage.mkdir()
    source_hashes = {k: sha256(job[k]) for k in ('base_model', 'base_attire', 'donor_attire')}
    report = {'draft': True, 'source_models': {k: str(job[k]) for k in source_hashes},
              'source_model_sha256': source_hashes, 'versions': job['versions']}
    warnings = ['DRAFT: Hair and clothing physics require external YCL retargeting and an in-game test.',
                'No source YCL or WDF was copied. The 3D preview shows poses, not physics simulation.',
                'Automatic clothing fitting checks sampled rest-pose geometry; animated clipping is unverified.']
    try:
        sys.path.insert(0, str(job['helpers_dir']))
        sys.path.insert(0, str(job['addon_dir'].parent))
        import WWE2K_MDL
        WWE2K_MDL.register()
        import merge_helpers as mh
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete(use_global=False)
        progress(.05, 'Checking the donor body for hide-masks')
        donor_body_counts = _donor_body_counts(job)
        progress(.08, 'Importing base body and face')
        base = _import_model(job['base_model'], 'base_model')
        report['base_mesh_names'] = _normalize_base_names(base, warnings)
        progress(.20, 'Importing preserved hair')
        original_attire = _import_model(job['base_attire'], 'base_attire')
        progress(.32, 'Importing donor clothing')
        donor = _import_model(job['donor_attire'], 'donor_attire')
        base_classes = {o: _classify_mesh(o) for o in original_attire['meshes']}
        donor_classes = {o: _classify_mesh(o) for o in donor['meshes']}
        hair = [o for o in original_attire['meshes'] if base_classes[o] == 'hair']
        clothing = [o for o in donor['meshes'] if donor_classes[o] == 'clothing']
        # Owner's per-piece choices: leave a donor piece out, or show an
        # entrance-only / ring-only piece in both modes.
        flag_of = lambda o: int(o.mdl_properties.appearance_flag)
        wanted, unwanted, shown, top_names = _keep_from_base(
            job, {clean_mesh(o.data.name): (flag_of(o), _materials_of(o))
                  for o in original_attire['meshes'] if base_classes[o] == 'clothing'},
            {clean_mesh(o.data.name): (flag_of(o), _materials_of(o)) for o in clothing}, warnings)
        drop = {str(n).casefold() for n in job.get('drop_donor_parts', ())} | {n.casefold() for n in unwanted}
        both = {str(n).casefold() for n in job.get('ring_and_entrance_parts', ())} | {n.casefold() for n in shown}
        report['dropped_donor_parts'] = [clean_mesh(o.data.name) for o in clothing
                                         if clean_mesh(o.data.name).casefold() in drop]
        clothing = [o for o in clothing if clean_mesh(o.data.name).casefold() not in drop]
        report['shown_in_ring_and_entrance'] = []
        for o in clothing:
            flag = int(o.mdl_properties.appearance_flag)
            if clean_mesh(o.data.name).casefold() in both and flag & 3:
                o.mdl_properties.appearance_flag = flag & ~3
                report['shown_in_ring_and_entrance'].append(clean_mesh(o.data.name))
        if not clothing:
            raise ValueError('No donor clothing was identified')
        # Hand tape: the base model's own tape is made for these hands, so it
        # replaces the donor's when both wrap the same hands (owner's choice).
        base_tapes = [o for o in original_attire['meshes'] if base_classes[o] == 'clothing' and _hand_tape_sides(o)]
        donor_tapes = [o for o in clothing if _hand_tape_sides(o)]
        base_sides = set().union(*(_hand_tape_sides(o) for o in base_tapes)) if base_tapes else set()
        donor_sides = set().union(*(_hand_tape_sides(o) for o in donor_tapes)) if donor_tapes else set()
        tape_mats = {m.name.split(':')[0].split('.')[0].casefold() for o in base_tapes for m in o.data.materials if m}
        other_mats = {m.name.split(':')[0].split('.')[0].casefold()
                      for o in clothing + hair if o not in donor_tapes for m in o.data.materials if m}
        if (job.get('use_base_hand_tape', False) and base_tapes and donor_tapes and base_sides == donor_sides
                and not (tape_mats & other_mats)):
            clothing = [o for o in clothing if o not in donor_tapes]
            report['hand_tape'] = {'source': 'base', 'base': [clean_mesh(o.data.name) for o in base_tapes],
                                   'replaced_donor': [clean_mesh(o.data.name) for o in donor_tapes],
                                   'hands': sorted(base_sides)}
        else:
            base_tapes = []
            report['hand_tape'] = {'source': 'donor', 'donor': [clean_mesh(o.data.name) for o in donor_tapes],
                                   'base_sides': sorted(base_sides), 'donor_sides': sorted(donor_sides)}
        # Owner's choice: keep some base pieces (e.g. boots with their fringe
        # and physics cage) exactly as they are on the base attire.
        keep_names = {str(n).casefold() for n in job.get('keep_base_parts', ())} | {n.casefold() for n in wanted}
        kept_base = [o for o in original_attire['meshes'] if o not in hair and o not in base_tapes
                     and clean_mesh(o.data.name).casefold() in keep_names]
        report['kept_base_parts'] = [clean_mesh(o.data.name) for o in kept_base]
        base_tapes = base_tapes + kept_base
        if not hair:
            # Bald, or the hair is painted on the head picture: both stay with
            # the untouched BaseModel. Name head pieces so none vanish silently.
            left = sorted({clean_mesh(o.data.name) for o in original_attire['meshes'] if o not in base_tapes
                           and o.data.vertices and min((o.matrix_world @ v.co).z for v in o.data.vertices) > 165})
            warnings.append('The base attire has no hair or beard piece (bald or painted on), so none was added.'
                            + (' Head pieces left out: %s.' % ', '.join(left) if left else ''))
        # Some characters (short or painted-on hair) have no J_Hair bones. The
        # export rig is a copy of the base attire rig, so nothing needs grafting.
        report['base_rig_has_hair_bones'] = 'J_Hair' in original_attire['rig'].data.bones
        report['selection'] = {'base_hair': [o.data.name for o in hair],
                               'donor_clothing': [o.data.name for o in clothing],
                               'excluded_donor_hair': [o.data.name for o in donor['meshes']
                                                       if donor_classes[o] == 'hair']}
        progress(.43, 'Combining clothing with the base rig')
        bundle = mh.make_export_bundle(original_attire['rig'], original_attire['rig'], hair + base_tapes, clothing,
                                       str(job['donor_attire']), name='ATTIRE_SWAP_EXPORT',
                                       donor_collection=donor['collection'])
        report['initial_export_validation'] = mh.validate_export_bundle(bundle)
        report['hair_geometry'] = []
        for source, target in zip(hair + base_tapes, bundle['hair']):
            delta = max(((source.matrix_world @ a.co) - (target.matrix_world @ b.co)).length
                        for a, b in zip(source.data.vertices, target.data.vertices))
            report['hair_geometry'].append({'mesh': clean_mesh(source.data.name),
                                            'vertices': len(source.data.vertices), 'max_world_change': delta})
            if delta > 1e-5:
                raise RuntimeError('Preserved base hair geometry changed')
        bodies = [o for o in base['meshes'] if clean_mesh(o.data.name).casefold() == 'm_body']
        if len(bodies) != 1:
            raise ValueError('Expected exactly one base M_Body mesh for clothing fit')
        progress(.49, 'Fitting clothing without changing the body')
        heads = [o for o in base['meshes'] if clean_mesh(o.data.name).casefold() == 'm_head']
        if len(heads) != 1:
            raise ValueError('Expected exactly one base M_Head for the combined garment collider')
        _mark_donor_hidden(job, bundle['clothing'], report)
        layers_before = _layer_snapshot(bundle['clothing'])
        if job['fit_clothing']:
            _conform_tight_garments([bodies[0], heads[0]], bundle, report, warnings)
        _fit([bodies[0], heads[0]], bundle, job['fit_clothing'], report, warnings,
             unfitted=job.get('unfitted_parts', ()))
        hug = {str(n).casefold() for n in job.get('hug_parts', ())}
        if hug:
            report['hugged'] = [dict(mesh=clean_mesh(o.data.name), **_hug_garment(
            [bodies[0], heads[0]], o, reach=float(job.get('hug_reach_cm') or 15.0),
            cover=[c for c in bundle['clothing'] if c is not o and any(
                t in clean_mesh(c.data.name).casefold() for t in ('shoe', 'boot', 'sock', 'knee', 'shin'))]))
                                for o in bundle['clothing'] if clean_mesh(o.data.name).casefold() in hug]
        if job['fit_clothing']:
            report['lower_smoothed'] = _smooth_lower_moves([bodies[0], heads[0]], bundle['clothing'], layers_before)
            report['layering'] = _keep_layers(bundle['clothing'], layers_before)
            report['over_base_tape'] = _cover_kept_pieces(
                bundle['clothing'], [o for o in bundle['hair'][len(hair):]
                                     if not clean_mesh(o.data.name).startswith('S_')
                                     and not flag_of(o) & 1 and not _obj_is_mask(o)])
            report['smoothed_moves'] = _smooth_moves(
                bundle['clothing'], layers_before,
                [(o, 8.0) for o in bundle['hair'][len(hair):] if not flag_of(o) & 1]
                + [(o, 4.0) for o in bundle['clothing']
                   if any(r['mesh'] == clean_mesh(o.data.name) for r in report['layering'])],
                [bodies[0], heads[0]])
            report['layers_relifted'] = _relift_layers(bundle['clothing'], layers_before, report['layering'])
        if job['fit_clothing']:
            _tights_under_socks(bundle['clothing'], layers_before, report)
        for obj in bundle['meshes']:
            flag = int(obj.mdl_properties.appearance_flag)
            if clean_mesh(obj.data.name).casefold() in both and flag & 3:
                obj.mdl_properties.appearance_flag = flag & ~3
                if clean_mesh(obj.data.name) not in report['shown_in_ring_and_entrance']:
                    report['shown_in_ring_and_entrance'].append(clean_mesh(obj.data.name))
        top_names = {n.casefold() for n in top_names}
        base_tops = [o for o in bundle['hair'][len(hair):] if clean_mesh(o.data.name).casefold() in top_names]
        if base_tops:
            _wear_under_base_top(bundle, base_tops, report)
        report['strands_on_physics_chains'] = [
            _rig_strands_to_chains(obj, bundle['armature'], prefix)
            for obj in bundle['clothing'] for mesh, prefix in (job.get('strand_chains') or {}).items()
            if clean_mesh(obj.data.name).casefold() == str(mesh).casefold()]
        paint_plan = None
        if job.get('repaint_old_attire_skin', True):
            paint_plan = _old_attire_paint_plan(
                bodies[0],
                # Paint is left for ring gear; nobody paints skin under a robe.
                [o for o in original_attire['meshes'] if base_classes[o] == 'clothing' and flag_of(o) & 3 != 1
                 and not clean_mesh(o.data.name).startswith('S_') and not _obj_is_mask(o)],
                [o for o in bundle['clothing'] + bundle['hair'][len(hair):]
                 if not clean_mesh(o.data.name).startswith('S_') and not _obj_is_mask(o)])
        attachments, report['attachments'] = _copy_attachments(donor['collection'], bundle)
        skipped = report['attachments']['skipped_missing_bones']
        if skipped:
            # Usually attachment points on the donor's own hair bones; the swap
            # keeps the base hair, so they are left out rather than rebound.
            warnings.append("Left out %d donor attachment point(s) tied to bones the base does not have (%s), "
                            "usually the donor's own hair: %s." % (
                                len(skipped), ', '.join(sorted({b for s in skipped for b in s['bones']})),
                                ', '.join(re.sub(r'[.][0-9]+$', '', s['attachment']) for s in skipped)))
        keep = set(bundle['meshes'] + [bundle['armature']] + base['objects'] + attachments)
        for obj in list(bpy.data.objects):
            if obj not in keep:
                bpy.data.objects.remove(obj, do_unlink=True)
        for mesh in list(bpy.data.meshes):
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        for mat in list(bpy.data.materials):
            if mat.users == 0:
                bpy.data.materials.remove(mat)
        materials = _canonicalize_materials(bundle, base['objects'])
        # Legacy HPL masks belong to the replaced attire. Remove annotation
        # groups on the imported reference copy only; original BaseModel is copied.
        for obj in base['meshes']:
            for group in list(obj.vertex_groups):
                if group.name.startswith('HPL_'):
                    obj.vertex_groups.remove(group)
        # The base hand tape was made for this hand and leaves the knuckles
        # open: it never hides skin (hiding it opened holes at the knuckles).
        kept_tapes = bundle['hair'][len(hair):]
        report['body_hide_masks'] = _body_hide_masks(job, base, bundle['clothing'], donor_body_counts,
                                                     warnings, fit_report=report.get('fit'))
        base_masks = [o for o in kept_tapes if _obj_is_mask(o)
                      and not clean_mesh(o.data.name).startswith('S_')]
        if base_masks:
            report['kept_mask_head_hide'] = _keep_mask_head_hide(job, base, base_masks, warnings)
        character = stage / 'Characters' / job['base_character'].name
        attire = character / job['base_attire'].parent.name
        attire.mkdir(parents=True)
        source_base = job['base_model'].parent
        original_hashes = _manifest(source_base)
        shutil.copytree(source_base, character / source_base.name)
        report['base_model_sha256'] = original_hashes
        report['base_material_repairs'] = _repair_missing_eyelash(
            character / source_base.name, job['base_character'].name, job['repair_eyelash'])
        report['base_material_repairs'] += _repaint_old_attire_skin(
            character / source_base.name, job['base_character'].name, paint_plan)
        for paint in report['base_material_repairs']:
            if paint.get('kind') == 'old_attire_paint':
                warnings.append('The base body picture had the old attire painted on (%d texels showing past the '
                                'new attire); they were painted over with the skin around them in the output copy '
                                'only (%s).' % (paint['repainted_texels'], paint['relative_path']))
        report['textures'] = _prepare_textures(job, attire / 'Textures', materials)
        # Adapt donor raw hair template when available, using only base colliders.
        # This still does not create a working YCL or claim physics are repaired.
        hywa = job['donor_attire'].with_suffix('.hair_ywa')
        hcyw = job['donor_attire'].with_suffix('.hair_corr_ywa')
        if hywa.is_file() and hcyw.is_file():
            template = stage / '_review' / 'physics-template'
            report['physics_template'] = mh.prepare_hair_physics_directory(
                template, job['base_model'], hywa, hcyw, basename='HairTemplate')
            report['physics_settings'] = mh.configure_hair_physics_swap(template, basename='HairTemplate')
        else:
            bpy.context.scene.vcmodel_physics_swap.enabled = False
            report['physics_template'] = {'enabled': False, 'reason': 'Complete donor hair sidecars unavailable'}
            warnings.append('Donor hair template sidecars were unavailable; no hair solver retarget was attempted.')
        base_ycl_files = [p for p in job['base_attire'].parent.iterdir() if p.is_file()
                          and p.suffix.casefold() == '.ycl' and p.stem.casefold() == job['base_attire'].stem.casefold()]
        driven = ({m.decode() for m in re.findall(rb'S_[A-Za-z0-9_]+', base_ycl_files[0].read_bytes())}
                  if len(base_ycl_files) == 1 else set())
        # Attire physics must come with the attire. When the base attire has
        # no physics file and the donor's only drives clothing that is kept
        # (no donor hair cage), the donor's file is shipped unchanged.
        donor_ycl = None
        if not base_ycl_files:
            found = [p for p in job['donor_attire'].parent.iterdir() if p.is_file()
                     and p.suffix.casefold() == '.ycl' and p.stem.casefold() == job['donor_attire'].stem.casefold()]
            if len(found) == 1:
                cages = {m.decode() for m in re.findall(rb'S_[A-Za-z0-9_]+', found[0].read_bytes())}
                hair_cages = {n for n in report['selection']['excluded_donor_hair'] if clean_mesh(n).startswith('S_')}
                hair_cages = {clean_mesh(n) for n in hair_cages} | {c for c in cages if c.casefold().startswith('s_hair')}
                if cages and not (cages & hair_cages):
                    donor_ycl, driven = found[0], cages
                else:
                    report['donor_ycl_not_used'] = 'it also drives donor hair: %s' % ', '.join(sorted(cages & hair_cages))
        # Both attires have physics: keep the base hair sections byte for byte
        # and add the donor clothing sections whose meshes made it into the
        # swap with the vertex counts the physics expects.
        merged_ycl = None
        donor_found = [p for p in job['donor_attire'].parent.iterdir() if p.is_file()
                       and p.suffix.casefold() == '.ycl' and p.stem.casefold() == job['donor_attire'].stem.casefold()]
        if len(base_ycl_files) == 1 and len(donor_found) == 1 and job['donor_attire'] != job['base_attire']:
            import ycl_merge
            base_names = {clean_mesh(o.data.name) for o in bundle['hair']}
            counts = {}
            for o in bundle['clothing']:
                counts.setdefault(clean_mesh(o.data.name), set()).add(len(o.data.vertices))
            donor_y = ycl_merge.Ycl(donor_found[0].read_bytes())
            expected = {donor_y.section_name(s): donor_y.vertex_count(s) for s in donor_y.sections}
            mismatched = sorted(n for n in counts if n not in base_names and n in expected
                                and expected[n] is not None and counts[n] != {expected[n]})
            try:
                data, merge_report = ycl_merge.merge(
                    base_ycl_files[0].read_bytes(), donor_found[0].read_bytes(),
                    lambda n: n in base_names,
                    lambda n: n in counts and n not in base_names and n not in mismatched)
                merge_report['vertex_count_mismatch'] = mismatched
                merged_ycl = (data, merge_report, donor_found[0])
                driven = {ycl_merge.Ycl(data).section_name(s) for s in ycl_merge.Ycl(data).sections}
                report['physics_merge'] = merge_report
            except ycl_merge.YclError as exc:
                report['physics_merge'] = {'status': 'not merged', 'reason': str(exc), 'vertex_count_mismatch': mismatched}
        dropped = _drop_undriven_clothing_cages(bundle, driven)
        report['dropped_undriven_cages'] = dropped
        if dropped:
            warnings.append('Left out donor physics cage(s) %s: the outgoing .ycl does not drive them, so they '
                            'would show as black meshes in game. That clothing is static.' % ', '.join(dropped))
        report['export_validation'] = mh.validate_export_bundle(bundle)
        progress(.74, 'Exporting WWE 2K26 draft')
        mh.select_export_bundle(bundle)
        exported_mcd = attire / (job['base_attire'].stem + '.mcd')
        tee = _Tee(sys.stdout)
        with contextlib.redirect_stdout(tee):
            result = bpy.ops.export_vcskinmodel.save(
                filepath=str(exported_mcd), compile_target='option_vcexport_26', generate_mtls=True,
                overwrite_existing_jmtls=True, export_hpl=False, export_atpts=True,
                export_gtpts=False, preserve_normals=True, preserve_tangents=True,
                use_vertex_remap=True, generate_ctg=False)
        report['export_log'] = ''.join(tee.chunks)
        if result != {'FINISHED'} or not exported_mcd.is_file():
            raise RuntimeError('MCD draft export failed: %s' % result)
        # Addon may use the canonical Attire name rather than requested ID name.
        target_mtls = exported_mcd.with_suffix('.mtls')
        if not target_mtls.is_file():
            candidates = list(attire.glob('*.mtls'))
            if len(candidates) != 1:
                raise RuntimeError('Cannot identify generated MTLS library')
            candidates[0].rename(target_mtls)
        report['restored_base_hair_materials'] = _restore_base_hair_materials(job, attire, report)
        report['borrowed_base_clothing_materials'] = _borrow_base_clothing_materials(job, attire, report)
        report['restored_donor_clothing_materials'] = _restore_donor_clothing_materials(job, attire, report)
        _validate_exported_material_refs(attire, report)
        unresolved_refs = [(entry['file'], field) for entry in report['exported_materials']
                           for field, value in entry['primary_ref_resolution'].items()
                           if not value['local_file_resolves']]
        if unresolved_refs:
            warnings.append('Primary material maps with no copied local DDS (may be engine shared maps): %s'
                            % ', '.join('%s:%s' % item for item in unresolved_refs))
        # The base hair is shipped unchanged, so its own YCL physics is carried
        # over byte for byte (never edited). Clothing cages in it belong to the
        # base attire; when the donor's clothing differs, test it in game.
        base_ycl = [p for p in job['base_attire'].parent.iterdir() if p.is_file()
                    and p.suffix.casefold() == '.ycl' and p.stem.casefold() == job['base_attire'].stem.casefold()]
        ycl_copy = None
        if merged_ycl is not None:
            data, merge_report, donor_src = merged_ycl
            target_ycl = exported_mcd.with_suffix('.ycl')
            target_ycl.write_bytes(data)
            if target_ycl.read_bytes() != data:
                raise RuntimeError('Merged YCL could not be verified')
            ycl_copy = {'source': str(base_ycl[0]), 'donor_source': str(donor_src), 'file': target_ycl.name,
                        'sha256': sha256(target_ycl), 'from': 'merged: base hair + donor clothing',
                        'kept_base': merge_report['kept_base'], 'added_donor': merge_report['added_donor']}
            warnings[1] = ('Physics file merged: base hair physics (%s) kept unchanged and the donor attire\'s '
                           'clothing physics (%s) added. Check it in game.'
                           % (', '.join(merge_report['kept_base']) or 'none', ', '.join(merge_report['added_donor'])))
            skipped = merge_report['skipped_donor'] + [{'section': n, 'reason': 'vertex count differs'}
                                                      for n in merge_report['vertex_count_mismatch']]
            if skipped:
                warnings.append('Donor physics not carried over: %s.' % '; '.join(
                    '%s (%s)' % (x['section'], x['reason']) for x in skipped))
        elif donor_ycl is not None:
            target_ycl = exported_mcd.with_suffix('.ycl')
            shutil.copy2(donor_ycl, target_ycl)
            if sha256(target_ycl) != sha256(donor_ycl):
                raise RuntimeError('Donor YCL copy could not be verified')
            ycl_copy = {'source': str(donor_ycl), 'file': target_ycl.name, 'sha256': sha256(target_ycl),
                        'from': 'donor attire', 'drives': sorted(driven)}
            warnings[1] = ('The base attire has no physics file; the donor attire\'s physics file (%s) was copied '
                           'unchanged so its clothing moves. Check it in game.' % ', '.join(sorted(driven)))
        elif len(base_ycl) == 1:
            target_ycl = exported_mcd.with_suffix('.ycl')
            shutil.copy2(base_ycl[0], target_ycl)
            if sha256(target_ycl) != sha256(base_ycl[0]):
                raise RuntimeError('Base YCL copy could not be verified')
            ycl_copy = {'source': str(base_ycl[0]), 'file': target_ycl.name, 'sha256': sha256(target_ycl)}
            warnings[1] = ('Base hair physics (YCL) was copied unchanged from the base attire. '
                           'The 3D preview shows poses, not physics simulation.')
            if job['donor_attire'] != job['base_attire']:
                warnings.append('The copied base YCL also describes the base attire\'s own clothing; '
                                'check donor clothing physics in game.')
        else:
            warnings[1] = ('The base attire has no YCL to carry over; no physics file was added. '
                           'The 3D preview shows poses, not physics simulation.')
        data = exported_mcd.read_bytes()
        report['physics'] = {'status': 'unverified/static_draft', 'ycl_created': False,
                             'base_ycl_copied': ycl_copy,
                             'wdf_copied': False,
                             'embedded_stream_markers_present': {tag: tag.encode('ascii') in data
                                                                for tag in ('HYWA', 'HCYW', 'OYWA', 'OCYW')},
                             'exporter_messages': [line for line in report['export_log'].splitlines()
                                                   if any(term in line.casefold() for term in
                                                          ('dropped stale', 'static', 'physics', 'oob'))]}
        report['output_base_model_sha256'] = _verify_copied_base(
            source_base, character / source_base.name, original_hashes, report['base_material_repairs'])
        report['base_model_preservation'] = {
            'byte_identical': not report['base_material_repairs'],
            'geometry_and_textures_byte_identical': True,
            'allowed_changed_paths': [item['relative_path'] for item in report['base_material_repairs']]}
        if any(sha256(job[key]) != digest for key, digest in source_hashes.items()):
            raise RuntimeError('Source model files changed during the job')
        progress(.90, 'Saving review project and verification report')
        for obj in bundle['meshes']:
            obj.hide_render = clean_mesh(obj.data.name).startswith('S_') or obj.mdl_properties.appearance_flag == 129
            obj['swap_role'] = ('Base hand tape' if obj in kept_tapes else
                                'Preserved base hair' if obj in bundle['hair'] else 'Donor clothing')
        for image in bpy.data.images:
            if image.source == 'FILE':
                try:
                    relative = Path(image.filepath).relative_to(stage)
                    image.filepath = str(output / relative)
                except ValueError:
                    pass
            if image.has_data and image.source == 'FILE':
                try:
                    image.pack()
                except RuntimeError:
                    pass
        if hasattr(bpy.context.scene, 'vcmodel_physics_swap') and hywa.is_file() and hcyw.is_file():
            bpy.context.scene.vcmodel_physics_swap.donor_directory = str(output / '_review' / 'physics-template')
        blend = stage / 'AttireSwap_Draft.blend'
        bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True)
        report['warnings'] = warnings
        _json(stage / 'swap-report.json', report)
        kinds = {r.get('kind', 'eyelash') for r in report['base_material_repairs']}
        base_note = ('BaseModel geometry preserved; changed in the output copy only (see report): %s.' % ', '.join(
            sorted({'eyelash': 'eyelash material binding repaired',
                    'old_attire_paint': 'old attire paint on the body picture covered with skin'}[k] for k in kinds))
                     if kinds else 'BaseModel copied byte-for-byte.')
        (stage / 'DRAFT_NOT_GAME_READY.txt').write_text(
            'WWE 2K26 ATTIRE SWAP — VISUAL DRAFT\n\n' + '\n'.join(warnings) +
            '\n\n' + base_note + ' Base hair/scalp/beard geometry preserved.\n'
            'YCL/WDF solver retargeting and in-game validation are still required.\n', encoding='utf-8')
        # Final publication is one directory rename; source paths are never used
        # as export targets, and a cancelled job leaves only a staging directory.
        if output.exists():
            if any(output.iterdir()):
                raise FileExistsError('Output became nonempty while job was running')
            output.rmdir()
        stage.rename(output)
        result = {'success': True, 'draft': True, 'output_root': str(output),
                  'output_character': str(output / character.relative_to(stage)),
                  'output_attire': job['base_attire'].parent.name,
                  'output_model': str(output / exported_mcd.relative_to(stage)),
                  'blend_path': str(output / blend.relative_to(stage)),
                  'report_path': str(output / 'swap-report.json'), 'warnings': warnings,
                  'base_material_repairs': report['base_material_repairs'],
                  'physics_status': 'unverified/static_draft'}
        _json(output / 'swap-result.json', result)
        progress(1.0, 'Draft swap ready for 3D review')
        return result
    except BaseException as error:
        report['warnings'] = warnings
        report['failure_traceback'] = traceback.format_exc()
        _json(stage / 'swap-report.json', report)
        error.partial_output = str(stage)
        raise


def main():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    path = args[0] if args else os.environ.get('SWAP_JOB_PATH')
    if not path:
        raise ValueError('Supply a job JSON after Blender -- separator')
    config = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    explicit_result = config.get('result_path')
    result_path = Path(explicit_result or (Path(config['output_dir']) / 'swap-result.json'))
    if result_path.exists():
        raise FileExistsError('Refusing to overwrite an existing result file: %s' % result_path)
    try:
        result = run(config)
    except BaseException as error:
        result = {'success': False, 'draft': True, 'error': str(error),
                  'traceback': traceback.format_exc(), 'physics_status': 'unverified/static_draft',
                  'partial_output': getattr(error, 'partial_output', None)}
        # A rejected, already-populated destination must stay untouched even
        # when the caller did not supply a separate result_path.
        if not explicit_result and result_path.parent.exists() and any(result_path.parent.iterdir()):
            result_path = Path(path).with_name(Path(path).stem + '-failed-result.json')
            if result_path.exists():
                result_path = result_path.with_name(result_path.stem + '-' + uuid.uuid4().hex[:8] + '.json')
        _json(result_path, result)
        print('SWAP_RESULT ' + json.dumps(result), flush=True)
        raise
    _json(result_path, result)
    print('SWAP_RESULT ' + json.dumps(result), flush=True)


if __name__ == '__main__':
    main()
