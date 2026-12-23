"""Unreal pak files (version 10/11, UE 4.26 to 5): read a pak's index and write a new pak from the stored bytes of
files in other paks. A file's stored bytes (its entry header and its data, compressed or not) are copied unchanged:
nothing is ever decompressed, so Oodle needs no library. Only the index is rewritten."""
import functools
import hashlib
import struct

MAGIC = 0x5A6F12E1
FOOT = 221                  # key guid 16, encrypted 1, magic 4, version 4, index offset 8, index size 8, hash 20, 5 x 32 names
MOUNT = "../../../"
SEED = 0x4D485542           # path hash seed of MotorHub's pak: fixed, so the same mods give the same bytes
METHOD_BITS = 0x3F << 23    # an encoded entry's compression method (1-based index into the footer's names)
ENCRYPTED = "it's encrypted: MotorHub can't build it in"


def _fstr_read(b, i):
    n = struct.unpack_from("<i", b, i)[0]
    i += 4
    if n < 0:   # UTF-16
        return b[i:i - 2 * n].decode("utf-16-le").rstrip("\0"), i - 2 * n
    return b[i:i + n].decode("utf-8", "replace").rstrip("\0"), i + n


def _fstr(s):
    if s.isascii():
        d = s.encode() + b"\0"
        return struct.pack("<i", len(d)) + d
    d = s.encode("utf-16-le") + b"\0\0"
    return struct.pack("<i", -(len(d) // 2)) + d


def _fnv64(path, seed):
    h = (0xcbf29ce484222325 + seed) & 0xFFFFFFFFFFFFFFFF
    for c in path.lower().encode("utf-16-le"):
        h = ((h ^ c) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h


def _mount(m):
    """The mount point as a path prefix below the game's root: ../../../MotorTown/Content/ -> MotorTown/Content/."""
    m = m.replace("\\", "/")
    while m.startswith("../"):
        m = m[3:]
    return m.lstrip("/")


def _enc_len(b, i):
    """Length of the encoded entry at b[i], and where its offset field is (position in the entry, width)."""
    v = struct.unpack_from("<I", b, i)[0]
    j = i + 4
    if v & 0x3f == 0x3f:
        j += 4
    off32, usz32, sz32 = v >> 31 & 1, v >> 30 & 1, v >> 29 & 1
    method, blocks, enc = v >> 23 & 0x3f, v >> 6 & 0xffff, v >> 22 & 1
    opos, ow = j - i, 4 if off32 else 8
    j += ow
    j += 4 if usz32 else 8
    if method:
        j += 4 if sz32 else 8
    if blocks and not (blocks == 1 and not enc):
        j += 4 * blocks
    return j - i, opos, ow


def _part(f, at, n):
    """n bytes at `at`; ValueError when a damaged pak names a place outside the file."""
    f.seek(0, 2)
    if at + n > f.tell():
        raise ValueError("it is damaged or cut off")
    f.seek(at)
    return f.read(n)


def _damaged(fn):
    """A damaged pak's odd numbers and texts end as a ValueError, whatever they trip over."""
    @functools.wraps(fn)
    def run(path):
        try:
            return fn(path)
        except (struct.error, IndexError, OverflowError, UnicodeDecodeError) as e:
            raise ValueError(f"it is damaged ({e})") from None
    return run


def _foot(path):
    with open(path, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        if size < FOOT:
            raise ValueError("not a pak file")
        f.seek(size - FOOT)
        tail = f.read(FOOT)
    magic, version, off, n = struct.unpack_from("<IiQQ", tail, 17)
    if magic != MAGIC:
        raise ValueError("not a pak file of this engine version")
    if version not in (10, 11):
        raise ValueError(f"pak version {version} (only 10 and 11, UE 4.26 to 5)")
    if tail[16]:
        raise ValueError(ENCRYPTED)
    return tail, off, n


def _fdi(f, idx):
    """The full directory index: [(dir, name, entry location)]; and the mount point and where the encoded entries are."""
    mount, i = _fstr_read(idx, 0)
    i += 4 + 8                                     # entry count, path hash seed
    i += 4 + (8 + 8 + 20 if struct.unpack_from("<I", idx, i)[0] else 0)   # path hash index: not needed
    if not struct.unpack_from("<I", idx, i)[0]:
        raise ValueError("it has no full file list")
    fo, fs = struct.unpack_from("<QQ", idx, i + 4)
    i += 4 + 8 + 8 + 20
    b = _part(f, fo, fs)
    out, (dirs,), j = [], struct.unpack_from("<i", b, 0), 4
    for _ in range(dirs):
        d, j = _fstr_read(b, j)
        (n,) = struct.unpack_from("<i", b, j)
        j += 4
        for _ in range(n):
            name, j = _fstr_read(b, j)
            (loc,) = struct.unpack_from("<i", b, j)
            j += 4
            out.append((d, name, loc))
    return mount, i, out


@_damaged
def pak_files(path):
    """Every file in a pak, as paths like MotorTown/Content/X/Y.uasset. ValueError when the file list can't be read."""
    _, off, n = _foot(path)
    with open(path, "rb") as f:
        mount, _, files = _fdi(f, _part(f, off, n))
    m = _mount(mount)
    return [(m + d.lstrip("/") + name).lstrip("/") for d, name, _ in files]


@_damaged
def read(path):
    """A pak's files with what write() needs to copy them: full path, encoded entry, compression method, and where
    its stored bytes are. ValueError when the pak can't be copied this way."""
    tail, ioff, isz = _foot(path)
    methods = [tail[61 + 32 * k:93 + 32 * k].rstrip(b"\0").decode("ascii", "replace") for k in range(5)]
    while methods and not methods[-1]:
        methods.pop()
    with open(path, "rb") as f:
        idx = _part(f, ioff, isz)
        if hashlib.sha1(idx).digest() != tail[41:61]:
            raise ValueError("its index is damaged (checksum differs)")
        mount, i, listed = _fdi(f, idx)
    (esz,) = struct.unpack_from("<i", idx, i)
    encoded = idx[i + 4:i + 4 + esz]
    if struct.unpack_from("<i", idx, i + 4 + esz)[0]:
        raise ValueError("it has files whose entries MotorHub can't copy yet (not encoded)")
    m, files = _mount(mount), []
    for d, name, loc in listed:
        if loc < 0:
            raise ValueError("it has files whose entries MotorHub can't copy yet (not encoded)")
        ln, opos, ow = _enc_len(encoded, loc)
        e = encoded[loc:loc + ln]
        if struct.unpack_from("<I", e, 0)[0] >> 22 & 1:
            raise ValueError(ENCRYPTED)
        if (struct.unpack_from("<I", e, 0)[0] >> 23 & 0x3f) > len(methods):
            raise ValueError("a file names a compression method the pak doesn't list")
        off = struct.unpack_from("<I" if ow == 4 else "<Q", e, opos)[0]
        files.append({"path": (m + d.lstrip("/") + name).lstrip("/"), "enc": e, "opos": opos, "ow": ow,
                      "method": struct.unpack_from("<I", e, 0)[0] >> 23 & 0x3f, "methods": methods,
                      "src": path, "start": off})
    # stored bytes: from a file's start to the next file's (or the index)
    starts = sorted({f["start"] for f in files}) + [ioff]
    if len(starts) > 1 and starts[-2] > ioff:
        raise ValueError("it is damaged (a file starts past the end of the data)")
    nxt = dict(zip(starts, starts[1:]))
    for f in files:
        f["size"] = nxt[f["start"]] - f["start"]
    return {"mount": mount, "files": files, "methods": methods}


def write(out, files):
    """A new pak from files of read() (several paks may be mixed). Paths must be unique."""
    methods, entries, encoded, at = [], [], bytearray(), 0
    for f in files:
        if f["method"]:
            n = f["methods"][f["method"] - 1]
            if n not in methods:
                methods.append(n)
    if len(methods) > 5:
        raise ValueError(f"the mods use {len(methods)} compression methods; a pak can name 5")
    seen = set()
    for f in files:
        path = f["path"]
        if path.lower() in seen:
            raise ValueError(f"{path} is in the list twice")
        seen.add(path.lower())
        e = bytearray(f["enc"])
        if f["ow"] == 4 and at >= 1 << 32:
            raise ValueError("the built pak would be over 4 GB")   # shortcut: a 32-bit offset field isn't widened
        struct.pack_into("<I" if f["ow"] == 4 else "<Q", e, f["opos"], at)
        v = struct.unpack_from("<I", e, 0)[0] & ~METHOD_BITS
        if f["method"]:
            v |= (methods.index(f["methods"][f["method"] - 1]) + 1) << 23
        struct.pack_into("<I", e, 0, v)
        entries.append((path, len(encoded), f))
        encoded += e
        at += f["size"]
    dirs = {"/": []}                               # every parent folder too, empty, as UnrealPak lists them
    for path, loc, _ in entries:
        parts = path.split("/")
        for k in range(1, len(parts)):
            dirs.setdefault("/".join(parts[:k]) + "/", [])
        dirs["/".join(parts[:-1]) + "/" if len(parts) > 1 else "/"].append((parts[-1], loc))
    fdi = struct.pack("<i", len(dirs)) + b"".join(
        _fstr(d) + struct.pack("<i", len(ns)) + b"".join(_fstr(n) + struct.pack("<i", loc) for n, loc in ns)
        for d, ns in dirs.items())
    phi = struct.pack("<i", len(entries)) + b"".join(struct.pack("<Qi", _fnv64(p, SEED), loc) for p, loc, _ in entries) + \
        struct.pack("<i", 0)
    head = _fstr(MOUNT) + struct.pack("<iQ", len(entries), SEED)
    size = len(head) + 40 + 40 + 4 + len(encoded) + 4
    po = at + size
    fo = po + len(phi)
    idx = head + struct.pack("<IQQ", 1, po, len(phi)) + hashlib.sha1(phi).digest() + \
        struct.pack("<IQQ", 1, fo, len(fdi)) + hashlib.sha1(fdi).digest() + struct.pack("<i", len(encoded)) + \
        bytes(encoded) + struct.pack("<i", 0)
    names = b"".join(n.encode("ascii").ljust(32, b"\0") for n in methods).ljust(160, b"\0")
    foot = b"\0" * 17 + struct.pack("<IiQQ", MAGIC, 11, at, len(idx)) + hashlib.sha1(idx).digest() + names
    with open(out, "wb") as o:
        for _, _, f in entries:
            with open(f["src"], "rb") as s:
                s.seek(f["start"])
                b = s.read(f["size"])
            if len(b) != f["size"]:
                raise ValueError(f"{f['src']} changed while it was read")
            o.write(b)
        o.write(idx + phi + fdi + foot)


def make(out, files, method_names=()):
    """A pak of files given as {path: data or (data, method index)}, stored as they are. For tests: the data isn't
    really compressed, the method index only names a method."""
    tmp = []
    body = bytearray()
    for path, d in files.items():
        data, method = d if isinstance(d, tuple) else (d, 0)
        head = struct.pack("<QQQI", 0, len(data), len(data), method) + hashlib.sha1(data).digest() + b"\0" + struct.pack("<I", 0)
        v = 1 << 31 | 1 << 30 | 1 << 29 | method << 23
        enc = struct.pack("<II", v, len(body)) + struct.pack("<I", len(data)) + (struct.pack("<I", len(data)) if method else b"")
        tmp.append({"path": path, "enc": enc, "opos": 4, "ow": 4, "method": method, "methods": list(method_names),
                    "src": out + ".body", "start": len(body), "size": len(head) + len(data)})
        body += head + data
    with open(out + ".body", "wb") as f:
        f.write(body)
    try:
        write(out, tmp)
    finally:
        import os
        os.remove(out + ".body")
