"""Synthetic test: easing keeps fabric the donor tucked under its own skin.

Run (Blender 4.3+):
  blender --background --factory-startup --python tests/blender_ease_test.py -- Source
Exits non-zero on failure. Needs no game files.

Donor body: sphere r=20 whose hide-mask shows the top half and hides the
bottom half. Base body: r=20.6 (nearly the same). A garment 0.3 cm under the
donor skin was never pushed out on the donor, so easing leaves it alone; its
top half (under shown skin) keeps the base skin over it. A garment outside
the donor skin but under the bigger base skin is still eased out.
"""
import sys
from pathlib import Path

import bpy
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(sys.argv[sys.argv.index('--') + 1]).resolve()))
import swap_worker as sw  # noqa: E402


def sphere(name, radius):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=radius, segments=48, ring_count=24)
    obj = bpy.context.active_object
    obj.name = obj.data.name = name
    return obj


def run():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    failures = []

    def check(condition, message):
        print(('PASS ' if condition else 'FAIL ') + message)
        if not condition:
            failures.append(message)

    donor = sphere('DonorBody', 20.0)
    donor.data.calc_loop_triangles()
    tris = list(donor.data.loop_triangles)
    verts = [donor.matrix_world @ v.co for v in donor.data.vertices]
    tree = BVHTree.FromPolygons(verts, [tuple(t.vertices) for t in tris], all_triangles=True)
    upper = {k for k, t in enumerate(tris) if t.center.z > 0}
    job = {'_donor_body_tree': tree, '_donor_body_open_tris': set(),
           '_donor_shown_tris': {'HPL_Ring': upper, 'HPL_Entrance': upper}}
    base = sphere('M_Body', 20.6)
    tucked_piece = sphere('M_Underwear', 19.7)
    loose_piece = sphere('M_Shirt', 20.3)
    bpy.data.objects.remove(donor, do_unlink=True)
    report = {}
    sw._mark_donor_hidden(job, [tucked_piece, loose_piece], report)

    count = len(tucked_piece.data.vertices)
    under = sw._UNDER_DONOR_SKIN[tucked_piece.name]
    shown = sw._UNDER_SHOWN_SKIN[tucked_piece.name]
    check(len(under) == count, 'every point of the tucked garment is under donor skin (%d/%d)' % (len(under), count))
    top = {v.index for v in tucked_piece.data.vertices if v.co.z > 1.0}
    bottom = {v.index for v in tucked_piece.data.vertices if v.co.z < -1.0}
    check(top <= shown, 'points under shown donor skin are recorded as tucked')
    check(not (bottom & shown), 'points under hidden donor skin still count as covering')
    check(not sw._DONOR_HIDDEN[tucked_piece.name], 'nothing is deeper than the 2 cm hidden-by-design depth')
    check(not sw._UNDER_DONOR_SKIN[loose_piece.name], 'the loose garment is outside donor skin')

    before = [v.co.copy() for v in tucked_piece.data.vertices]
    eased = sw._ease_out_shallow([base], tucked_piece)
    moved = max((v.co - b).length for v, b in zip(tucked_piece.data.vertices, before))
    check(moved < 1e-6, 'easing leaves fabric that was under donor skin in place (moved %.3f cm)' % moved)
    check(eased['eased_vertices'] == 0, 'no tucked vertex eased')

    eased = sw._ease_out_shallow([base], loose_piece)
    gaps = [row[0] for row in sw._skin_gaps([base], loose_piece) if row is not None]
    check(eased['eased_vertices'] > 0, 'fabric outside donor skin is still eased out of the bigger base body')
    check(min(gaps) > 0.0, 'eased garment clears the base skin (min gap %.2f cm)' % min(gaps))

    check(tucked_piece.name in sw._EASED and loose_piece.name in sw._EASED, 'eased garments are recorded')

    job_no_mask = dict(job, _donor_shown_tris=None)
    sw._mark_donor_hidden(job_no_mask, [tucked_piece], {})
    check(not sw._UNDER_SHOWN_SKIN[tucked_piece.name], 'without a donor hide-mask nothing is called tucked')

    print('RESULT %s (%d failures)' % ('OK' if not failures else 'FAILED', len(failures)))
    return not failures


if __name__ == '__main__':
    sys.exit(0 if run() else 1)
