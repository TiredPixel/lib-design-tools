"""TrueType files holding only the tables a test gives, as the font tools read them."""

import struct


def font(table_bytes: dict[bytes, bytes]) -> bytes:
    """A TrueType file holding TABLE_BYTES, a tag to its bytes each."""
    header = struct.pack(">4sH6x", b"\x00\x01\x00\x00", len(table_bytes))
    offset = 12 + 16 * len(table_bytes)
    records = data = b""
    for tag, table in table_bytes.items():
        records += struct.pack(">4sIII", tag, 0, offset + len(data), len(table))
        data += table
    return header + records + data


def name_table(*records: tuple[int, int, int, int, str]) -> bytes:
    """A name table of RECORDS, each (platform, encoding, language, name ID, text)."""
    entries = strings = b""
    for platform, encoding, language, name_id, text in records:
        encoded = text.encode("utf-16-be")
        entries += struct.pack(
            ">6H", platform, encoding, language, name_id, len(encoded), len(strings)
        )
        strings += encoded
    return struct.pack(">3H", 0, len(records), 6 + len(entries)) + entries + strings


def cmap_table(*subtables: tuple[int, int, bytes]) -> bytes:
    """A cmap table of SUBTABLES, each (platform, encoding, subtable)."""
    records = data = b""
    for platform, encoding, subtable in subtables:
        offset = 4 + 8 * len(subtables) + len(data)
        records += struct.pack(">HHI", platform, encoding, offset)
        data += subtable
    return struct.pack(">HH", 0, len(subtables)) + records + data


def format_12(*groups: tuple[int, int, int]) -> bytes:
    """A format 12 cmap subtable of GROUPS, each (start, end, first glyph)."""
    data = b"".join(struct.pack(">3I", *group) for group in groups)
    return struct.pack(">HHIII", 12, 0, 16 + len(data), 0, len(groups)) + data


def format_4(*segments: tuple[int, int, int, list[int] | None]) -> bytes:
    """A format 4 cmap subtable of SEGMENTS, each (start, end, delta, glyphs).

    GLYPHS are the segment's entries in the glyph array, or None for a segment mapped by
    its delta alone.
    """
    count = len(segments)
    offsets = []
    array = []
    for index, (_, _, _, glyphs) in enumerate(segments):
        offsets.append(0 if glyphs is None else 2 * (count - index + len(array)))
        array += glyphs or []
    body = (
        struct.pack(f">{count}H", *(end for _, end, _, _ in segments))
        + b"\x00\x00"
        + struct.pack(f">{count}H", *(start for start, _, _, _ in segments))
        + struct.pack(f">{count}h", *(delta for _, _, delta, _ in segments))
        + struct.pack(f">{count}H", *offsets)
        + struct.pack(f">{len(array)}H", *array)
    )
    return struct.pack(">7H", 4, 14 + len(body), 0, 2 * count, 0, 0, 0) + body
