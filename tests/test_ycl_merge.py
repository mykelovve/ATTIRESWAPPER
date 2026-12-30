"""Physics (.ycl) merge: base hair kept byte for byte, donor clothing re-indexed."""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'Source'))
import ycl_merge as m  # noqa: E402

NONE = 0xFFFFFFFF


def blk(t, head, body=b'', hdr=None):
    raw = b''.join(struct.pack('<I', v) for v in head)
    hdr = hdr or 12 + len(raw)
    return struct.pack('<III', t, hdr, hdr + len(body)) + raw.ljust(hdr - 12, b'\0') + body


def name(s):
    return blk(24, [0], s.encode().ljust(16, b'\0'))


def cloth(name_idx, verts, filt=NONE, cage=None):
    """A cloth (cage) section, or a wrap section when cage is given."""
    t7 = blk(6, [1, 1, name_idx, 0, 0], blk(7, [0, verts, 0, 0, 0], b'\1\0\0\0' * 4))
    t8 = blk(8, [1, name_idx, verts, 0, 0], b'\2\0\0\0' * 4)
    if cage is None:
        inner = blk(10, [3], b'\0' * 12) + blk(59, [0, 11, 0, 0, 0]) + blk(63, [filt] + [0] * 26, b'\3' * 16)
    else:
        inner = blk(10, [3], b'\0' * 12) + blk(17, [cage, 8, verts, 4, 0], b'\4' * 16)
    t31 = blk(31, [1, NONE, 0, 0, 0], blk(9, [2], inner))
    return blk(5, [1, name_idx, verts, 1, 1, 1, 0, 0, 0], blk(62, [3, 0, verts, 0, 0], t7 + t8 + t31))


def collider(kind, name_idx, bone, filt):
    head = [name_idx, bone] + [0x41000000] * 8
    head += [filt, 0] if kind == 3 else [0, filt]
    return blk(kind, head + [0] * (25 - len(head)), hdr=0x70)


def ycl(sections, names, bones, colliders=(), filters=(), groups=(), version=0x1A0001):
    kids = list(sections)
    if colliders:
        caps = [c for c in colliders if c[0] == 4]
        boxes = [c for c in colliders if c[0] == 3]
        body = b''
        if caps:
            body += blk(2, [len(caps), 0, 4, 0, 0], b''.join(collider(*c) for c in caps))
        if boxes:
            body += blk(2, [len(boxes), 0, 3, 0, 0], b''.join(collider(*c) for c in boxes))
        kids.append(blk(1, [2 if caps and boxes else 1, NONE] + [0] * 11, body))
    kids.append(blk(23, [len(names), len(names), 0, 0, 0], b''.join(name(n) for n in names)))
    kids.append(blk(25, [len(bones), len(bones), 0, 0, 0], b''.join(name(n) for n in bones)))
    kids += [blk(36, [kind, 0, 1, 1, 0], struct.pack('<4I', d0, d1, 0, 0)) for kind, d0, d1 in filters]
    if groups:
        kids.append(blk(32, [len(groups), len(groups), 0, 0, 0], b''.join(name(g) for g in groups)))
    return blk(0, [len(kids), version, NONE, 0, 0], b''.join(kids))


BASE = ycl([cloth(0, 40), cloth(1, 50), blk(27, [1, 2, 12, 1, 0, 0, 0, 0, 0], blk(62, [1, 0, 12, 0, 0],
                                                                                   blk(28, [1], b'\0' * 4) + blk(31, [1, NONE, 0, 0, 0], blk(9, [1], blk(17, [0, 8, 12, 4, 0], b'\5' * 16)))))],
           ['S_Hair', 'S_Bottoms', 'dummy(S_Hair)', 'J_Head_Col'], ['Hair_b00', 'J_Head'],
           colliders=[(4, 3, 1, 0)], filters=[(0, 0, 0)], groups=['Local'])
DONOR = ycl([cloth(0, 30, filt=1), cloth(1, 20, filt=2), cloth(2, 300, cage=1)],
            ['S_Hair', 'S_Jacket', 'M_Jacket', 'J_Chest_Col', 'J_Hips_Col'], ['J_Hips', 'J_Chest'],
            colliders=[(4, 3, 1, 0), (3, 4, 0, 1)], filters=[(0, 0, 0), (1, 1, 0), (2, 0, 1)],
            groups=['Local', 'Jacket'], version=0x1A0002)


class YclMergeTest(unittest.TestCase):
    def merged(self, keep=('S_Hair',), take=('S_Jacket', 'M_Jacket')):
        return m.merge(BASE, DONOR, set(keep).__contains__, set(take).__contains__)

    def test_synthetic_files_are_valid(self):
        self.assertEqual(m.validate(BASE), [])
        self.assertEqual(m.validate(DONOR), [])

    def test_base_hair_kept_byte_for_byte_and_base_clothing_dropped(self):
        data, report = self.merged()
        base, out = m.Ycl(BASE), m.Ycl(data)
        self.assertEqual(report['kept_base'], ['S_Hair', 'dummy(S_Hair)'])
        self.assertEqual(report['dropped_base'], ['S_Bottoms'])
        self.assertEqual(out.raw(out.sections[0]), base.raw(base.sections[0]))
        self.assertEqual(out.raw(out.sections[1]), base.raw(base.sections[2]))
        self.assertEqual(out.version, 0x1A0001)

    def test_donor_clothing_reindexed(self):
        data, report = self.merged()
        out = m.Ycl(data)
        self.assertEqual(report['added_donor'], ['S_Jacket', 'M_Jacket'])
        self.assertEqual([out.section_name(s) for s in out.sections],
                         ['S_Hair', 'dummy(S_Hair)', 'S_Jacket', 'M_Jacket'])
        self.assertEqual(out.section_cage(out.sections[3]), 'S_Jacket')
        jacket = out.sections[2]
        self.assertEqual([out.field(n, 0) for n in m._walk(jacket) if n['type'] == 63], [1 + 2])
        for n in m._walk(jacket):
            if n['type'] == 6:
                self.assertEqual(out.names[out.field(n, 2)], 'S_Jacket')
            if n['type'] == 8:
                self.assertEqual(out.names[out.field(n, 1)], 'S_Jacket')
        self.assertEqual(m.validate(data), [])

    def test_colliders_filters_and_groups_combined(self):
        out = m.Ycl(self.merged()[0])
        self.assertEqual(len(out.colliders), 3)
        self.assertEqual(len(out.filters), 4)
        self.assertEqual(out.groups, ['Local', 'Jacket'])
        named = {out.names[out.field(c, 0)]: (out.bones[out.field(c, 1)],
                                              out.field(c, m.collider_filter_field(c))) for c in out.colliders}
        self.assertEqual(named['J_Chest_Col'], ('J_Chest', 0 + 1))
        self.assertEqual(named['J_Hips_Col'], ('J_Hips', 1 + 1))

    def test_donor_hair_never_added(self):
        data, report = self.merged(take=('S_Jacket', 'M_Jacket', 'S_Hair'))
        self.assertEqual(report['added_donor'], ['S_Jacket', 'M_Jacket'])

    def test_wrap_without_its_cage_is_skipped(self):
        with self.assertRaises(m.YclError):
            self.merged(take=('M_Jacket',))

    def test_unknown_block_type_refused(self):
        donor = DONOR.replace(struct.pack('<III', 59, 32, 32), struct.pack('<III', 45, 32, 32))
        with self.assertRaises(m.YclError):
            m.merge(BASE, donor, {'S_Hair'}.__contains__, {'S_Jacket', 'M_Jacket'}.__contains__)

    def test_mismatched_group_names_refused(self):
        donor = DONOR.replace(b'Local\0', b'Other\0')
        with self.assertRaises(m.YclError):
            m.merge(BASE, donor, {'S_Hair'}.__contains__, {'S_Jacket', 'M_Jacket'}.__contains__)


if __name__ == '__main__':
    unittest.main()
