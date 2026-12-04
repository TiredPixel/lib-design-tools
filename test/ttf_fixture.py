"""TrueType files holding only the tables a test gives, as the font tools read them."""

from __future__ import annotations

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
