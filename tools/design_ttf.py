"""A TrueType font's tables, names, single lines and mapped characters, from its bytes.

Names are read from the Windows Unicode BMP US English records, platform 3, encoding 1
and language 0x409, the ones Word reads.
"""

import struct

FAMILY = 1
SUBFAMILY = 2
TYPOGRAPHIC_FAMILY = 16

_WINDOWS_ENGLISH = (3, 1, 0x409)


def tables(data: bytes) -> tuple[bytes, dict[bytes, bytes]]:
    """The font's sfnt version and each table's bytes, by tag."""
    version, count = struct.unpack_from(">4sH", data)
    found = {}
    for index in range(count):
        tag, _, offset, length = struct.unpack_from(">4sIII", data, 12 + 16 * index)
        found[tag] = data[offset : offset + length]
    return version, found


def single_lines(data: bytes) -> tuple[float, float, float]:
    """The face's single line in em by its hhea, OS/2 typo and OS/2 win metrics."""
    found = tables(data)[1]
    (units,) = struct.unpack_from(">H", found[b"head"], 18)
    ascender, descender, gap = struct.unpack_from(">3h", found[b"hhea"], 4)
    typo_ascender, typo_descender, typo_gap, win_ascent, win_descent = (
        struct.unpack_from(">3h2H", found[b"OS/2"], 68)
    )
    return (
        (ascender - descender + gap) / units,
        (typo_ascender - typo_descender + typo_gap) / units,
        (win_ascent + win_descent) / units,
    )


def names(data: bytes) -> dict[int, str]:
    """The font's Windows Unicode BMP US English name records, by name ID."""
    table = tables(data)[1][b"name"]
    _, count, strings = struct.unpack_from(">HHH", table)
    found = {}
    for index in range(count):
        *record, name_id, length, offset = struct.unpack_from(
            ">6H", table, 6 + 12 * index
        )
        if tuple(record) == _WINDOWS_ENGLISH:
            start = strings + offset
            found[name_id] = table[start : start + length].decode("utf-16-be")
    return found


def coverage(data: bytes) -> set[int]:
    """The code points the font maps to a glyph.

    They are read from the Windows Unicode full-repertoire subtable, format 12, where
    the font has one, else from the Windows Unicode BMP subtable, format 4.
    """
    table = tables(data)[1][b"cmap"]
    _, count = struct.unpack_from(">HH", table)
    subtables = {}
    for index in range(count):
        platform, encoding, offset = struct.unpack_from(">HHI", table, 4 + 8 * index)
        subtable = table[offset:]
        subtables[platform, encoding, struct.unpack_from(">H", subtable)[0]] = subtable
    if (3, 10, 12) in subtables:
        return _format_12(subtables[3, 10, 12])
    return _format_4(subtables[3, 1, 4])


def _format_12(table: bytes) -> set[int]:
    count = struct.unpack_from(">I", table, 12)[0]
    mapped = set()
    for index in range(count):
        start, end, glyph = struct.unpack_from(">3I", table, 16 + 12 * index)
        # Glyph 0 is .notdef, which a face draws for a character it lacks.
        mapped.update(
            code for offset, code in enumerate(range(start, end + 1)) if glyph + offset
        )
    return mapped


def _format_4(table: bytes) -> set[int]:
    count = struct.unpack_from(">H", table, 6)[0] // 2
    ends = struct.unpack_from(f">{count}H", table, 14)
    starts = struct.unpack_from(f">{count}H", table, 16 + 2 * count)
    deltas = struct.unpack_from(f">{count}h", table, 16 + 4 * count)
    offsets_at = 16 + 6 * count
    offsets = struct.unpack_from(f">{count}H", table, offsets_at)
    mapped = set()
    segments = zip(starts, ends, deltas, offsets, strict=True)
    for index, (start, end, delta, offset) in enumerate(segments):
        for code in range(start, end + 1):
            if offset:
                # The offset counts from the segment's own entry in the offsets.
                at = offsets_at + 2 * index + offset + 2 * (code - start)
                glyph = struct.unpack_from(">H", table, at)[0]
                glyph = (glyph + delta) % 0x10000 if glyph else 0
            else:
                glyph = (code + delta) % 0x10000
            # Glyph 0 is .notdef, which a face draws for a character it lacks.
            if glyph:
                mapped.add(code)
    return mapped
