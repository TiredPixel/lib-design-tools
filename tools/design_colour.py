"""Colour maths for checking a design: WCAG contrast, compositing, CIELAB and Delta-E.

Every colour is an opaque sRGB hex string, ``#RGB`` or ``#RRGGBB`` in either case; any
other string, an alpha form included, raises ValueError, since a translucent colour has
no contrast or Lab value until it is composited over a ground. ``flatten`` alone takes
the alpha forms, ``#RGBA`` and ``#RRGGBBAA``, and composites them.
"""

import math
import re

_HEX = re.compile(r"#([0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})")
_ALPHA_HEX = re.compile(r"#([0-9A-Fa-f]{4}|[0-9A-Fa-f]{8})")

# Linear sRGB to CIE XYZ, derived from the IEC 61966-2-1 primaries and D65.
SRGB_TO_XYZ = (
    (0.4124564, 0.3575761, 0.1804375),
    (0.2126729, 0.7151522, 0.0721750),
    (0.0193339, 0.1191920, 0.9503041),
)

# The CIE standard illuminant D65 white point, as the matrix above maps sRGB white, so
# that white is L* 100 and every grey has a* and b* of 0. The matrix's rounding puts
# its Y at 1.0000001, so the quoted (0.95047, 1, 1.08883) would give greys a hue.
D65 = tuple(sum(row) for row in SRGB_TO_XYZ)


def _long(digits: str) -> str:
    """3- or 4-digit hex DIGITS each doubled; 6- or 8-digit ones as given."""
    return "".join(digit * 2 for digit in digits) if len(digits) in (3, 4) else digits


def channels(hex_colour: str) -> tuple[int, int, int]:
    """The 8-bit (red, green, blue) of an opaque hex colour."""
    match = _HEX.fullmatch(hex_colour)
    if match is None:
        raise ValueError(f"{hex_colour!r} is not an opaque #RGB or #RRGGBB colour")
    digits = _long(match.group(1))
    red, green, blue = (int(digits[i : i + 2], 16) for i in (0, 2, 4))
    return red, green, blue


def linear(channel: int) -> float:
    """An 8-bit sRGB channel as linear light, per IEC 61966-2-1."""
    c = channel / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hex_colour: str) -> float:
    """WCAG 2 relative luminance."""
    r, g, b = (linear(c) for c in channels(hex_colour))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    """WCAG 2 contrast ratio between two colours, from 1 to 21."""
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def composite(colour: str, percent: float, ground: str) -> str:
    """COLOUR at PERCENT opacity over GROUND, as #RRGGBB.

    Mixed in sRGB, as CSS specifies, and rounded half up to 8 bits per channel. This is
    the specified value, not a rendered pixel: a browser that quantises the opacity
    first can draw a channel 1 away. The mix is formed over 100 before dividing, so a
    whole PERCENT whose mix lands on a half rounds up rather than taking float error.
    """
    if not 0 <= percent <= 100:
        raise ValueError(f"{percent}% is not an opacity")
    mixed = (
        math.floor((c * percent + g * (100 - percent)) / 100 + 0.5)
        for c, g in zip(channels(colour), channels(ground), strict=True)
    )
    return "#" + "".join(f"{c:02X}" for c in mixed)


def flatten(colour: str, ground: str) -> str:
    """COLOUR as the #RRGGBB it shows over the opaque GROUND.

    An opaque colour is returned as itself, a #RGB one expanded digit by digit; a
    #RGBA or #RRGGBBAA one is composited over GROUND at its alpha.
    """
    if _HEX.fullmatch(colour):
        return "#" + _long(colour[1:])
    if _ALPHA_HEX.fullmatch(colour) is None:
        raise ValueError(
            f"{colour!r} is not a #RGB, #RGBA, #RRGGBB or #RRGGBBAA colour"
        )
    digits = _long(colour[1:])
    return composite("#" + digits[:6], int(digits[6:], 16) / 255 * 100, ground)


def _f(t: float) -> float:
    delta = 6 / 29
    return t ** (1 / 3) if t > delta**3 else t / (3 * delta**2) + 4 / 29


def lab(hex_colour: str) -> tuple[float, float, float]:
    """CIELAB (L*, a*, b*) under D65."""
    rgb = [linear(c) for c in channels(hex_colour)]
    xyz = [sum(m * c for m, c in zip(row, rgb, strict=True)) for row in SRGB_TO_XYZ]
    fx, fy, fz = (_f(v / w) for v, w in zip(xyz, D65, strict=True))
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def delta_e(a: str, b: str) -> float:
    """CIE76 Delta-E*ab between two colours."""
    return math.dist(lab(a), lab(b))
