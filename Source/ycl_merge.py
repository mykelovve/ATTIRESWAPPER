"""Merge cloth physics from a donor attire's .ycl into the base attire's .ycl.

A .ycl is a tree of blocks: u32 type, u32 header size, u32 total size, then
header fields, then either child blocks or raw data. The root holds physics
sections (type 5 cloth/wrap, type 27 bone-chain hair) and shared tables:
names (23), bones (25), colliders (1, groups of type 3/4), collision filters
(36) and filter group names (32).

The merge keeps the base's hair sections byte for byte, appends the donor's
clothing sections, and re-indexes only the header fields that point into the
shared tables (worked out from all 1,066 .ycl files shipped in the game's
discovery folders). Any section holding a block type outside the set seen in
cloth sections is refused rather than guessed at.
"""
import struct

SECTION_TYPES = (5, 27)
# Block types seen inside cloth (type 5) sections whose header fields hold
# no table index other than those patched below.
# 59 is an empty-slot marker (head: 0, the absent sibling's type).
CLOTH_TYPES = {5, 62, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 22, 26, 31, 33, 56, 59, 63}
NONE = 0xFFFFFFFF


class YclError(ValueError):
    pass


def _u(b, o):
    return struct.unpack_from('<I', b, o)[0]


def _tiles(b, start, end):
    o, kids = start, []
    while o < end:
        if end - o < 12:
            return None
        t, h, s = struct.unpack_from('<III', b, o)
        if h < 12 or h > 0x200 or s < h or o + s > end:
            return None
        kids.append(o)
        o += s
    return kids if o == end else None


def parse(b, o=0):
    t, h, s = struct.unpack_from('<III', b, o)
    if o + s > len(b) or h < 12 or s < h:
        raise YclError('bad block at %#x' % o)
    kids = _tiles(b, o + h, o + s) if s > h else None
    return {'off': o, 'type': t, 'hdr': h, 'size': s, 'kids': [parse(b, k) for k in kids or ()]}


def _walk(n):
    yield n
    for k in n['kids']:
        yield from _walk(k)


def _name(b, n):
    return b[n['off'] + n['hdr']:n['off'] + n['size']].split(b'\0')[0].decode('latin-1')


class Ycl:
    def __init__(self, data):
        self.b = bytes(data)
        self.root = parse(self.b)
        if self.root['size'] != len(self.b) or _u(self.b, 12) != len(self.root['kids']):
            raise YclError('root block does not cover the file')
        self.version = _u(self.b, 16)
        kids = self.root['kids']
        self.sections = [k for k in kids if k['type'] in SECTION_TYPES]
        one = lambda t: next((k for k in kids if k['type'] == t), None)
        self.names_blk, self.bones_blk, self.coll_blk, self.groups_blk = one(23), one(25), one(1), one(32)
        self.filters = [k for k in kids if k['type'] == 36]
        self.names = [_name(self.b, k) for k in self.names_blk['kids']] if self.names_blk else []
        self.bones = [_name(self.b, k) for k in self.bones_blk['kids']] if self.bones_blk else []
        self.groups = [_name(self.b, k) for k in self.groups_blk['kids']] if self.groups_blk else []
        self.colliders = [c for c in _walk(self.coll_blk) if c['type'] in (3, 4)] if self.coll_blk else []
        known = set(SECTION_TYPES) | {1, 23, 25, 32, 36}
        other = sorted({k['type'] for k in kids} - known)
        if other:
            raise YclError('unknown top-level block type(s) %s' % other)

    def raw(self, n):
        return self.b[n['off']:n['off'] + n['size']]

    def field(self, n, i):
        return _u(self.b, n['off'] + 12 + 4 * i)

    def section_name(self, s):
        i = self.field(s, 1)
        return self.names[i] if i < len(self.names) else None

    def section_cage(self, s):
        """Name of the cage a wrap/bone-chain section follows (its type 17 block)."""
        for n in _walk(s):
            if n['type'] == 17 and n['hdr'] == 32:
                i = self.field(n, 0)
                return self.names[i] if i < len(self.names) else None
        return None

    def vertex_count(self, s):
        """Render vertex count the section expects (its type 7 block)."""
        for n in _walk(s):
            if n['type'] == 7:
                return self.field(n, 1)
        return None


def collider_filter_field(c):
    return 11 if c['type'] == 4 else 10


def validate(data):
    """Check every table index in a .ycl is in range. Returns a list of problems."""
    y = Ycl(data)
    bad = []
    nn, nb, nf = len(y.names), len(y.bones), len(y.filters)
    for s in y.sections:
        if y.field(s, 1) >= nn:
            bad.append('section name index out of range')
        for n in _walk(s):
            if n['type'] == 6 and y.field(n, 2) >= nn or n['type'] == 8 and n['hdr'] == 32 and y.field(n, 1) >= nn:
                bad.append('type %d name index out of range' % n['type'])
            if n['type'] == 17 and n['hdr'] == 32 and y.field(n, 0) >= nn:
                bad.append('wrap cage index out of range')
            if n['type'] == 63 and nf and y.field(n, 0) not in range(nf) and y.field(n, 0) != NONE:
                bad.append('cloth collision filter out of range')
    for c in y.colliders:
        if y.field(c, 0) >= nn or y.field(c, 1) >= nb:
            bad.append('collider name/bone index out of range')
        if nf and y.field(c, collider_filter_field(c)) >= nf:
            bad.append('collider filter out of range')
    for f in y.filters:
        d = f['off'] + f['hdr']
        if f['size'] - f['hdr'] >= 8 and y.groups and max(_u(y.b, d), _u(y.b, d + 4)) >= len(y.groups):
            bad.append('filter group out of range')
    return bad


def _block(t, head_fields, body, hdr=None):
    head = b''.join(struct.pack('<I', v) for v in head_fields)
    hdr = hdr or 12 + len(head)
    head = head.ljust(hdr - 12, b'\0')
    return struct.pack('<III', t, hdr, hdr + len(body)) + head + body


def _list_block(y, blk, items, t):
    """Rebuild a list table (names/bones/groups), keeping its header layout."""
    if blk is None:
        return _block(t, [len(items), len(items), 0, 0, 0], b''.join(items))
    old = len(blk['kids'])
    fields = [y.field(blk, i) for i in range((blk['hdr'] - 12) // 4)]
    fields = [len(items) if v == old and i < 3 else v for i, v in enumerate(fields)]
    return _block(t, fields, b''.join(items), blk['hdr'])


def _patched(y, n, patches):
    """Raw bytes of block n with (absolute offset -> u32) patches applied."""
    out = bytearray(y.raw(n))
    for off, val in patches.items():
        struct.pack_into('<I', out, off - n['off'], val)
    return bytes(out)


def merge(base_data, donor_data, keep_base, take_donor):
    """Return (merged bytes, report).

    keep_base(name) says which base sections to keep (base hair);
    take_donor(name) which donor sections to add (kept donor clothing).
    Bone-chain (type 27) sections are only ever kept from the base.
    """
    base, donor = Ycl(base_data), Ycl(donor_data)
    report = {'kept_base': [], 'dropped_base': [], 'added_donor': [], 'skipped_donor': []}

    kept = []
    for s in base.sections:
        name = base.section_name(s)
        owner = base.section_cage(s) if s['type'] == 27 else name
        (kept.append(s) or report['kept_base'].append(name)) if keep_base(owner or '') else report['dropped_base'].append(name)

    added = []
    for s in donor.sections:
        name = donor.section_name(s)
        if s['type'] != 5 or not take_donor(name or ''):
            continue
        if name in report['kept_base']:
            report['skipped_donor'].append({'section': name, 'reason': 'the base keeps its own %s physics' % name})
            continue
        types = {n['type'] for n in _walk(s)}
        if types - CLOTH_TYPES:
            report['skipped_donor'].append({'section': name, 'reason': 'unknown block types %s' % sorted(types - CLOTH_TYPES)})
            continue
        # A second type 31 in cloth carries an id like 218001 (N*1000+1, not a
        # table index) over a collision-only variant: empty markers + one 63.
        if any(n['type'] == 31 and donor.field(n, 1) != NONE and
               {k['type'] for c in n['kids'] for k in c['kids']} - {59, 63} for n in _walk(s)):
            report['skipped_donor'].append({'section': name, 'reason': 'unrecognised reference in type 31'})
            continue
        added.append(s)
    # A wrap section is only useful with its cage, and a cage only with what it drives.
    names_added = {donor.section_name(s) for s in added}
    for s in list(added):
        cage = donor.section_cage(s)
        if cage is not None and cage not in names_added:
            added.remove(s)
            report['skipped_donor'].append({'section': donor.section_name(s), 'reason': 'its cage %s is not added' % cage})
    if not added:
        raise YclError('no donor clothing physics to add')

    # Group names: the donor's list must extend the base's (or one is empty),
    # so filter group indices need no remapping.
    if base.groups and donor.groups and donor.groups[:len(base.groups)] != base.groups[:len(donor.groups)]:
        raise YclError('collision group names differ: %s vs %s' % (base.groups, donor.groups))
    groups_src = donor if len(donor.groups) > len(base.groups) else base

    name_off, bone_off = len(base.names), len(base.bones)
    filt_off = len(base.filters) if donor.filters else 0

    sections = [base.raw(s) for s in kept]
    for s in added:
        p = {}
        for n in _walk(s):
            fo = n['off'] + 12
            if n['type'] == 5:
                p[fo + 4] = _u(donor.b, fo + 4) + name_off
            elif n['type'] == 6:
                p[fo + 8] = _u(donor.b, fo + 8) + name_off
            elif n['type'] == 8 and n['hdr'] == 32:
                p[fo + 4] = _u(donor.b, fo + 4) + name_off
            elif n['type'] == 17 and n['hdr'] == 32:
                p[fo] = _u(donor.b, fo) + name_off
            elif n['type'] == 63 and _u(donor.b, fo) != NONE:
                p[fo] = _u(donor.b, fo) + filt_off
        sections.append(_patched(donor, s, p))
        report['added_donor'].append(donor.section_name(s))

    def collider(y, c, remap):
        fo = c['off'] + 12
        if not remap:
            return y.raw(c)
        p = {fo: _u(y.b, fo) + name_off, fo + 4: _u(y.b, fo + 4) + bone_off}
        ff = fo + 4 * collider_filter_field(c)
        if filt_off or donor.filters:
            p[ff] = _u(y.b, ff) + filt_off
        return _patched(y, c, p)

    tables = []
    if base.coll_blk or donor.coll_blk:
        groups = {}
        order = []
        for y, remap in ((base, False), (donor, True)):
            if not y.coll_blk:
                continue
            for g in y.coll_blk['kids']:
                kind = y.field(g, 2)
                if kind not in groups:
                    groups[kind] = (g, y, [])
                    order.append(kind)
                groups[kind][2].extend(collider(y, c, remap) for c in g['kids'])
        body = b''
        for kind in order:
            g, y, items = groups[kind]
            fields = [y.field(g, i) for i in range((g['hdr'] - 12) // 4)]
            fields[0] = len(items)
            body += _block(g['type'], fields, b''.join(items), g['hdr'])
        src = base if base.coll_blk else donor
        fields = [src.field(src.coll_blk, i) for i in range((src.coll_blk['hdr'] - 12) // 4)]
        fields[0] = len(order)
        tables.append(_block(1, fields, body, src.coll_blk['hdr']))
    names = [base.raw(k) for k in base.names_blk['kids']] + [donor.raw(k) for k in donor.names_blk['kids']]
    tables.append(_list_block(base, base.names_blk, names, 23))
    bones = ([base.raw(k) for k in base.bones_blk['kids']] if base.bones_blk else []) + \
            ([donor.raw(k) for k in donor.bones_blk['kids']] if donor.bones_blk else [])
    if base.bones_blk or donor.bones_blk:
        src = base if base.bones_blk else donor
        tables.append(_list_block(src, src.bones_blk, bones, 25))
    tables += [base.raw(f) for f in base.filters] + [donor.raw(f) for f in donor.filters]
    if groups_src.groups_blk:
        tables.append(groups_src.raw(groups_src.groups_blk))

    kids = sections + tables
    head = [len(kids)] + [base.field(base.root, i) for i in range(1, (base.root['hdr'] - 12) // 4)]
    out = _block(base.root['type'], head, b''.join(kids), base.root['hdr'])
    problems = validate(out)
    if problems:
        raise YclError('merged file failed validation: %s' % sorted(set(problems)))
    report['sections'] = len(sections)
    report['colliders'] = len(Ycl(out).colliders)
    return out, report
