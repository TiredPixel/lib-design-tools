"""Assemble a Word template from its parts and a design system, writing it to stdout.

README.md's *Building a Word template* gives the rules.
"""

import argparse
import datetime
import io
import itertools
import math
import pathlib
import re
import sys
import tempfile
import warnings
import xml.etree.ElementTree as ET
import zipfile
from xml.parsers import expat

import cli
import design_colour
import design_render
import tinycss2

LOGO_PNG = "word/media/image1.png"
LOGO_SVG = "word/media/image2.svg"
LOGO_PNG_WIDTH = 1600

# Word's page, which translucent tokens are composited over, as Word draws text and
# borders opaque: the one colour a part may write as a literal without an exemption.
PAGE = "FFFFFF"

GLOSSARY_DOCUMENT = "word/glossary/document.xml"
GLOSSARY_TWINS = ("styles.xml", "numbering.xml", "fontTable.xml")
# The parts a later layer adds its elements to, rather than replacing.
MERGED = ("word/styles.xml", "word/numbering.xml")

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# A custom property's name in CSS's name characters, its case significant.
_NAME = r"--[-0-9A-Za-z_\u0080-\U0010FFFF]+"
_TOKEN = re.compile(rf"\{{({_NAME})\}}")
# A start tag the XML parser has accepted, so each quote in it opens or closes a value.
_START_TAG = re.compile(rb"""<(?:[^"'>]|"[^"]*"|'[^']*')*>""")
_HEX = re.compile(r"[0-9A-Fa-f]{6}")
_SVG_SEPARATOR = re.compile(r"[ \t\r\n]*,[ \t\r\n]*|[ \t\r\n]+")
DCTERMS_MODIFIED = "{http://purl.org/dc/terms/}modified"


class BuildError(Exception):
    pass


def part_name(filename: str) -> str:
    """The package path a part's flattened filename stands for."""
    if filename == "-Content_Types-.xml":
        return "[Content_Types].xml"
    return filename.replace("__", "/")


def part_order(path: str) -> tuple[int, str]:
    """[Content_Types].xml, _rels, docProps, then every other part, each by path."""
    if path == "[Content_Types].xml":
        return 0, path
    for rank, prefix in enumerate(("_rels/", "docProps/"), 1):
        if path.startswith(prefix):
            return rank, path
    return 3, path


def stripped(nodes: list) -> list:
    """Component values without the white space at either end."""
    start, end = 0, len(nodes)
    while start < end and nodes[start].type == "whitespace":
        start += 1
    while end > start and nodes[end - 1].type == "whitespace":
        end -= 1
    return nodes[start:end]


def comma_separated(nodes: list) -> list[list]:
    """Component values split at their top-level commas, each stripped."""
    groups = [[]]
    for node in nodes:
        if node == ",":
            groups.append([])
        else:
            groups[-1].append(node)
    return [stripped(group) for group in groups]


def is_root(nodes: list) -> bool:
    """Whether a selector is :root."""
    return (
        len(nodes) == 2
        and nodes[0] == ":"
        and nodes[1].type == "ident"
        and nodes[1].lower_value == "root"
    )


def selects_root(prelude: list) -> bool:
    """Whether a rule's selector list holds :root.

    A semicolon after the previous rule's block, which CSS reads as the start of this
    prelude, is passed over.
    """
    selectors = itertools.dropwhile(
        lambda node: node.type == "whitespace" or node == ";", prelude
    )
    return any(is_root(s) for s in comma_separated(list(selectors)))


def custom_properties(css: str, found: dict[str, list], ranked: set[str]) -> None:
    """Add the custom properties a stylesheet's root rules declare to FOUND, by name.

    RANKED holds the names declared with @layer or !important, both carrying those of
    earlier stylesheets. Values are kept as component values, since serialising a deeply
    nested one would reach the recursion limit. A rule in any at-rule but @layer applies
    only some of the time, so declares no base token.
    """

    def read(items: list, in_root: bool, in_layer: bool) -> None:
        for item in items:
            if item.type == "declaration":
                if in_root and item.name.startswith("--"):
                    is_ranked = in_layer or item.important
                    if item.name in found and (is_ranked or item.name in ranked):
                        raise BuildError(
                            f"{item.name} is declared more than once with @layer or "
                            "!important, whose order is not worked out"
                        )
                    if is_ranked:
                        ranked.add(item.name)
                    found[item.name] = stripped(item.value)
            elif item.type == "at-rule":
                if item.lower_at_keyword == "layer" and item.content is not None:
                    read(block(item.content), in_root, True)
            elif (
                item.type == "qualified-rule"
                and not in_root
                and selects_root(item.prelude)
            ):
                read(block(item.content), True, in_layer)

    def block(content: list) -> list:
        return tinycss2.parse_blocks_contents(
            content, skip_comments=True, skip_whitespace=True
        )

    read(
        tinycss2.parse_stylesheet(
            css.removeprefix("\ufeff"), skip_comments=True, skip_whitespace=True
        ),
        False,
        False,
    )


def tokens(token_files: list[pathlib.Path]) -> dict[str, list]:
    """Every token the template may name, by name, a later file's winning."""
    found = {}
    ranked = set()
    for path in token_files:
        custom_properties(path.read_bytes().decode(), found, ranked)
    return found


def var_reference(nodes: list) -> tuple[str, list | None] | None:
    """The token a value that is one var() names, and its fallback or None.

    None for any other value.
    """
    if len(nodes) != 1 or nodes[0].type != "function" or nodes[0].lower_name != "var":
        return None
    arguments = stripped(nodes[0].arguments)
    if not arguments or arguments[0].type != "ident":
        return None
    name = arguments[0].value
    rest = stripped(arguments[1:])
    if not name.startswith("--") or (rest and rest[0] != ","):
        return None
    return name, stripped(rest[1:]) if rest else None


def token_value(name: str, declared: dict[str, list]) -> list:
    """Token ``name``'s value, refusing a name that is no token."""
    if name not in declared:
        raise BuildError(f"{name} is not a design-system token")
    return declared[name]


def mix_terms(function) -> tuple[str, list[tuple[list, float | None]]] | None:
    """color-mix()'s colour space and its (colour, percentage) terms, else None.

    As CSS Color 5 (Working Draft of 16 November 2026, read 2026-11-23) has it: the
    space optional, Oklab by default, and one or more terms.
    """
    arguments = comma_separated(function.arguments)
    space = "oklab"
    head = arguments[0][0] if arguments[0] else None
    if head is not None and head.type == "ident" and head.lower_value == "in":
        space = tinycss2.serialize(stripped(arguments[0][1:])).lower()
        arguments = arguments[1:]
    if not arguments:
        return None
    terms = []
    for argument in arguments:
        nodes = [node for node in argument if node.type != "whitespace"]
        percentages = [node.value for node in nodes if node.type == "percentage"]
        colours = [node for node in nodes if node.type != "percentage"]
        if len(colours) != 1 or len(percentages) > 1:
            return None
        terms.append((colours, percentages[0] if percentages else None))
    return space, terms


def is_transparent(nodes: list) -> bool:
    return (
        len(nodes) == 1
        and nodes[0].type == "ident"
        and nodes[0].lower_value == "transparent"
    )


def mix_weights(percentages: list[float | None]) -> list[float]:
    """Each color-mix() term's percentage of the result, as CSS Color 5 sets it."""
    given = sum(p for p in percentages if p is not None)
    omitted = percentages.count(None)
    share = max(100 - given, 0) / omitted if omitted else 0
    return [
        share if p is None else p * 100 / given if given > 100 else p
        for p in percentages
    ]


def blend(inks: list[tuple[str, float]]) -> str:
    """Opaque inks, each at its percentage, with the page showing through the rest.

    Compositing is linear, so flattening each colour over the page before mixing gives
    what premultiplied sRGB mixing and then flattening would.
    """
    page = "#" + PAGE
    weights = [weight for _, weight in inks]
    rest = max(100 - sum(weights), 0)
    mixed = (
        math.floor(
            (sum(c * w for c, w in zip(values, weights, strict=True)) + g * rest) / 100
            + 0.5
        )
        for *values, g in zip(
            *(design_colour.channels(ink) for ink, _ in inks),
            design_colour.channels(page),
            strict=True,
        )
    )
    return "#" + "".join(f"{c:02X}" for c in mixed)


def colour(name: str, declared: dict[str, list]) -> str:
    """Token ``name`` as an opaque RRGGBB, as Word writes a colour.

    Each token's ink is kept, so a mix naming one token twice along a chain takes linear
    time. ``transparent`` resolves to None, which a color-mix() can take and Word
    cannot.
    """
    inks = {}

    def token(target: str) -> str | None:
        if target not in inks:
            inks[target] = value(target, token_value(target, declared))
        return inks[target]

    def value(owner: str, nodes: list) -> str | None:
        if (reference := var_reference(nodes)) is not None:
            target, fallback = reference
            if target in declared or fallback is None:
                return token(target)
            return value(owner, fallback)
        if is_transparent(nodes):
            return None
        node = nodes[0] if len(nodes) == 1 else None
        if node is not None and node.type == "hash":
            flat = design_colour.flatten("#" + node.value, "#" + PAGE)
            return "#" + flat[1:].upper()
        terms = None
        if node is not None and node.type == "function":
            terms = mix_terms(node) if node.lower_name == "color-mix" else None
        if terms is not None:
            space, mixed = terms
            percentages = [percentage for _, percentage in mixed]
            for percentage in percentages:
                if percentage is not None and not 0 <= percentage <= 100:
                    raise BuildError(f"{owner}: {percentage}% is not an opacity")
            weighted = []
            for (colours, _), weight in zip(
                mixed, mix_weights(percentages), strict=True
            ):
                ink = value(owner, colours)
                if ink is not None:
                    weighted.append((ink, weight))
            # Mixed only with transparent, a colour is the same in any space.
            if len(weighted) <= 1 or space == "srgb":
                return blend(weighted)
            raise BuildError(
                f"{owner} mixes {len(weighted)} colours in {space}, and only a mix in "
                "srgb can be resolved"
            )
        raise BuildError(
            f"{owner} is {tinycss2.serialize(nodes)!r}, which is not a colour Word "
            "can take"
        )

    ink = token(name)
    if ink is None:
        raise BuildError(
            f"{name} is 'transparent', which is not a colour Word can take"
        )
    return ink[1:]


def followed(owner: str, nodes: list, declared: dict[str, list]) -> tuple[str, list]:
    """Token ``owner``'s value ``nodes`` followed through any var(), with its token."""
    if (reference := var_reference(nodes)) is not None:
        target, fallback = reference
        if target in declared or fallback is None:
            return followed(target, token_value(target, declared), declared)
        return followed(owner, fallback, declared)
    return owner, nodes


def tracking_em(name: str, declared: dict[str, list]) -> float:
    """Letter-spacing token ``name`` in em, followed through any var()."""
    owner, nodes = followed(name, token_value(name, declared), declared)
    node = nodes[0] if len(nodes) == 1 else None
    if node is not None and (
        (node.type == "dimension" and node.lower_unit == "em")
        or (node.type == "number" and node.value == 0)
    ):
        return float(node.value)
    raise BuildError(f"{owner} is {tinycss2.serialize(nodes)!r}, not a length in em")


def based_chain(
    by_id: dict[str, ET.Element], style: ET.Element | None
) -> list[ET.Element]:
    """``style`` and each style along its basedOn chain, up to any break or loop.

    A style inherits nothing from beyond either, which ooxml-check reports.
    """
    chain = []
    while style is not None and style not in chain:
        chain.append(style)
        based = style.find(W + "basedOn")
        name = None if based is None else based.get(W + "val")
        style = None if name is None else by_id.get(name)
    return chain


def style_size(styles: ET.Element, by_id: dict[str, ET.Element], style_id: str) -> int:
    """Style ``style_id``'s font size in half-points, inherited as Word does."""
    for style in based_chain(by_id, by_id[style_id]):
        size = style.find(f"{W}rPr/{W}sz")
        if size is not None:
            return int(size.get(W + "val"))
    size = styles.find(f"{W}docDefaults/{W}rPrDefault/{W}rPr/{W}sz")
    return int(size.get(W + "val"))


def conditional_formatting(
    by_id: dict[str, ET.Element], style_id: str
) -> tuple[dict[str, int], set[str]]:
    """Table style ``style_id``'s conditional formatting along its basedOn chain.

    As each type's size in half-points, from the nearest w:tblStylePr of that type
    setting one, and the types some w:tblStylePr gives a character spacing.
    """
    sizes = {}
    spaced = set()
    for style in based_chain(by_id, by_id[style_id]):
        for conditional in style.iterfind(W + "tblStylePr"):
            kind = conditional.get(W + "type")
            size = conditional.find(f"{W}rPr/{W}sz")
            if size is not None and kind not in sizes:
                sizes[kind] = int(size.get(W + "val"))
            if conditional.find(f"{W}rPr/{W}spacing") is not None:
                spaced.add(kind)
    return sizes, spaced


def token_size(
    styles: ET.Element,
    by_id: dict[str, ET.Element],
    style_id: str,
    condition: str | None,
    token: str,
) -> int:
    """The size in half-points the spacing ``token`` is worked out from.

    In conditional formatting of type ``condition`` it is that type's size, else the
    style's. It is refused where a cell the token reaches could take another size, any
    two types being taken as able to share a cell.
    """
    if condition is None and by_id[style_id].get(W + "type") != "table":
        return style_size(styles, by_id, style_id)
    sizes, spaced = conditional_formatting(by_id, style_id)
    if condition is None:
        whole = style_size(styles, by_id, style_id)
        for kind, size in sizes.items():
            if size != whole and kind not in spaced:
                raise BuildError(
                    f"{token} is worked out for sz {whole}, but its {kind} formatting "
                    "sets another size and no spacing of its own"
                )
        return whole
    if condition in sizes:
        size = sizes[condition]
    else:
        size = style_size(styles, by_id, style_id)
    for kind, other in sizes.items():
        if kind != condition and other != size:
            raise BuildError(
                f"{token} in its {condition} formatting is worked out for sz {size}, "
                f"but its {kind} formatting, which can share a cell with it, sets sz "
                f"{other}"
            )
    return size


def spacing_tags(source: bytes) -> list[tuple[int, int, str, str | None, str]]:
    """Each w:spacing tag in a w:style whose only attribute is a ``{--name}`` w:val.

    As its (start byte, end byte, style id, w:tblStylePr type or None, token name).
    """
    found = []
    open_styles = []
    open_elements = []
    parser = expat.ParserCreate(namespace_separator="}")

    def start_element(name: str, attributes: dict[str, str]) -> None:
        (grandparent, grandparent_attributes), (parent, _) = (
            [(None, {}), (None, {})] + open_elements
        )[-2:]
        open_elements.append((name, attributes))
        if name == f"{W[1:]}style":
            open_styles.append(attributes.get(f"{W[1:]}styleId"))
        elif name == f"{W[1:]}spacing" and open_styles and open_styles[-1] is not None:
            value = attributes.get(f"{W[1:]}val", "")
            if len(attributes) == 1 and (token := _TOKEN.fullmatch(value)):
                begin = parser.CurrentByteIndex
                end = _START_TAG.match(source, begin).end()
                # One written with a character reference is no placeholder.
                if token.group(0).encode() in source[begin:end]:
                    # A paragraph's w:spacing takes no w:val, and a w:rPrChange's
                    # records formatting since changed.
                    if parent != f"{W[1:]}rPr" or grandparent not in (
                        f"{W[1:]}style",
                        f"{W[1:]}tblStylePr",
                    ):
                        raise BuildError(
                            f"{open_styles[-1]}: {token.group(0)} is in a w:spacing "
                            "outside the w:rPr of a style or its w:tblStylePr"
                        )
                    condition = None
                    if grandparent == f"{W[1:]}tblStylePr":
                        condition = grandparent_attributes.get(f"{W[1:]}type")
                    found.append(
                        (begin, end, open_styles[-1], condition, token.group(1))
                    )

    def end_element(name: str) -> None:
        open_elements.pop()
        if name == f"{W[1:]}style":
            open_styles.pop()

    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    parser.Parse(source, True)
    return found


def spacing_source(
    by_id: dict[str, ET.Element], style_id: str, condition: str | None
) -> str | None:
    """The nearest style along ``style_id``'s chain setting the spacing it takes.

    In conditional formatting of type ``condition``, or the run properties for None.
    """
    for style in based_chain(by_id, by_id[style_id]):
        if condition is None:
            holders = [style]
        else:
            holders = [
                conditional
                for conditional in style.iterfind(W + "tblStylePr")
                if conditional.get(W + "type") == condition
            ]
        if any(h.find(f"{W}rPr/{W}spacing") is not None for h in holders):
            return style.get(W + "styleId")
    return None


def check_inherited_tracking(
    styles: ET.Element,
    by_id: dict[str, ET.Element],
    tracked: dict[tuple[str, str | None], tuple[str, int]],
) -> None:
    """Refuse a style that inherits tracking worked out for another size.

    ``tracked`` maps each (style id, conditional formatting type) naming a spacing token
    to the token and the size it was worked out from, since Word inherits the twips.
    """
    for derived in by_id:
        if derived is None:
            continue
        for (base, condition), (token, size) in tracked.items():
            if derived == base or spacing_source(by_id, derived, condition) != base:
                continue
            where = base if condition is None else f"{base}'s {condition} formatting"
            try:
                own = token_size(styles, by_id, derived, condition, token)
                if own != size:
                    raise BuildError(
                        f"it takes {token} from {where}, worked out for sz {size}, "
                        f"but has sz {own}, so needs the token itself"
                    )
            except BuildError as error:
                raise BuildError(f"{derived}: {error}") from error


def resolve_tracking(styles: str, declared: dict[str, list]) -> str:
    """styles.xml with each ``{--name}`` character spacing in twips."""
    source = styles.encode()
    root = ET.fromstring(source)
    by_id = {style.get(W + "styleId"): style for style in root.iter(W + "style")}
    tracked = {}
    pieces = []
    position = 0
    for begin, end, style_id, condition, name in spacing_tags(source):
        try:
            size = token_size(root, by_id, style_id, condition, f"{{{name}}}")
            tracked[style_id, condition] = (f"{{{name}}}", size)
            em = tracking_em(name, declared)
            twips = round(em * size * 10)
        except BuildError as error:
            raise BuildError(f"{style_id}: {error}") from error
        pieces.append(source[position:begin])
        pieces.append(source[begin:end].replace(f"{{{name}}}".encode(), b"%d" % twips))
        position = end
    check_inherited_tracking(root, by_id, tracked)
    pieces.append(source[position:])
    return b"".join(pieces).decode()


def literal_colours(part: str) -> list[str]:
    """The colour literals a source part writes, page white aside."""
    found = []
    for element in ET.fromstring(part.encode()).iter():
        tag = element.tag.rsplit("}", 1)[-1]
        for attribute, value in element.attrib.items():
            name = attribute.rsplit("}", 1)[-1]
            is_colour = name in ("color", "fill", "lastClr") or (
                name == "val" and tag in ("color", "srgbClr")
            )
            if is_colour and _HEX.fullmatch(value) and value.upper() != PAGE:
                found.append(value)
    return found


def resolve(
    path: str, part: str, declared: dict[str, list], literals: frozenset[str]
) -> str:
    """Source part ``path`` with every token resolved, writing only ``literals``."""
    refused = [c for c in literal_colours(part) if c.upper() not in literals]
    if refused:
        raise BuildError(f"{path} writes colour literals {refused}; name tokens")
    try:
        if path == "word/styles.xml":
            part = resolve_tracking(part, declared)
        return _TOKEN.sub(lambda token: colour(token.group(1), declared), part)
    except BuildError as error:
        raise BuildError(f"{path}: {error}") from error


def view_box(svg: str) -> tuple[float, float]:
    """The width and height of the first viewBox in an SVG."""
    root = ET.fromstring(svg.encode())
    box = next(
        (e.get("viewBox") for e in root.iter() if e.get("viewBox") is not None), None
    )
    if box is None:
        raise BuildError("the logo has no viewBox")
    _, _, width, height = map(float, _SVG_SEPARATOR.split(box.strip(" \t\r\n")))
    return width, height


def render_png(svg: pathlib.Path, width: int) -> bytes:
    """The SVG at ``width`` pixels, on a transparent ground, by headless Chromium."""
    view_width, view_height = view_box(svg.read_bytes().decode())
    height = round(width * view_height / view_width)
    with tempfile.TemporaryDirectory() as scratch:
        page = pathlib.Path(scratch) / "logo.html"
        page.write_text(
            "<!doctype html><style>*{margin:0}img{display:block}</style>"
            f'<img src="{svg.resolve().as_uri()}" width="{width}" height="{height}">',
            encoding="utf-8",
        )
        return design_render.screenshot(page.as_uri(), width, height)


def modified_date(core: str) -> datetime.date:
    """The date of docProps/core.xml's dcterms:modified, refused unless midnight UTC.

    Every zip entry is dated it, so the same parts give the same bytes.
    """
    value = next(ET.fromstring(core.encode()).iter(DCTERMS_MODIFIED)).text
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})T00:00:00Z", value)
    if match is None:
        raise BuildError(
            f"docProps/core.xml: dcterms:modified is {value}, not DATET00:00:00Z"
        )
    return datetime.date.fromisoformat(match[1])


def outline(
    part: bytes,
) -> tuple[int, dict[str | None, str], int, list[tuple[str, int, int]]]:
    """A part's root as (start byte, namespace declarations, content end, children).

    Its content ends where its end tag starts, or at the ``/>`` of an empty root, as
    ``<w:numbering/>``. Each child is (tag, start byte, start byte of what follows).
    """
    start = None
    namespaces = {}
    starts = []
    depth = 0
    parser = expat.ParserCreate(namespace_separator="}")

    def start_namespace(prefix: str | None, uri: str) -> None:
        if depth == 0:
            namespaces[prefix] = uri

    def start_element(name: str, _attributes: dict[str, str]) -> None:
        nonlocal depth, start
        depth += 1
        if depth == 1:
            start = parser.CurrentByteIndex
        elif depth == 2:
            starts.append((name, parser.CurrentByteIndex))

    def end_element(_name: str) -> None:
        nonlocal depth
        depth -= 1
        if depth == 0:
            end = parser.CurrentByteIndex
            starts.append((None, end if part.startswith(b"</", end) else end - 2))

    parser.StartNamespaceDeclHandler = start_namespace
    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    parser.Parse(part, True)
    elements = [
        (tag, begin, after) for (tag, begin), (_, after) in itertools.pairwise(starts)
    ]
    return start, namespaces, starts[-1][1], elements


def merged(path: str, below: bytes, layer: bytes) -> bytes:
    """Part ``below`` with each child of ``layer``'s root after the last of its kind.

    One of a kind not below goes at the end of the root. The layer's root may declare
    only what the root below does, so that each prefix keeps its namespace.
    """
    start, namespaces, end, elements = outline(below)
    _, declared, _, added = outline(layer)
    undeclared = [
        f"xmlns:{prefix}" if prefix else "xmlns"
        for prefix, uri in declared.items()
        if namespaces.get(prefix) != uri
    ]
    if undeclared:
        raise BuildError(
            f"{path}: a layer's root declares {', '.join(undeclared)} other than the "
            "root below"
        )
    if not below.startswith(b"</", end):
        name = re.match(rb"<([^\s/>]+)", below[start:])[1]
        below = b"%s></%s>%s" % (below[:end], name, below[end + 2 :])
        end += 1
    ends = {tag: after for tag, _, after in elements}
    insertions = sorted(
        ((ends.get(tag, end), layer[begin:after]) for tag, begin, after in added),
        key=lambda insertion: insertion[0],
    )
    pieces = []
    position = 0
    for at, element in insertions:
        pieces += [below[position:at], element]
        position = at
    pieces.append(below[position:])
    return b"".join(pieces)


def sources(layers: list[pathlib.Path]) -> dict[str, bytes]:
    """Each source part, by path, a later layer's replacing or merging into the last."""
    found = {}
    for layer in layers:
        for file in sorted(layer.iterdir()):
            path = part_name(file.name)
            for twin in GLOSSARY_TWINS:
                if path == f"word/glossary/{twin}":
                    raise BuildError(f"{path} is built from word/{twin}")
            part = file.read_bytes()
            if path in MERGED and path in found:
                part = merged(path, found[path], part)
            found[path] = part
    return found


def parts(
    layers: list[pathlib.Path],
    declared: dict[str, list],
    literals: dict[str, frozenset[str]],
    logo: tuple[bytes, bytes] | None,
) -> dict[str, bytes]:
    """Every part of the package, by path, in package order, ``logo`` as (SVG, PNG)."""
    built = {}
    written_literals = {}
    for path, source in sources(layers).items():
        part = source.decode()
        written_literals[path] = {c.upper() for c in literal_colours(part)}
        allowed = literals.get(path, frozenset())
        built[path] = resolve(path, part, declared, allowed).encode()
    # Refused like an unused suppression, so a stale one cannot hide a later literal.
    unused = [
        f"{path}={hex_colour}"
        for path, allowed in sorted(literals.items())
        for hex_colour in sorted(allowed - written_literals.get(path, set()))
    ]
    if unused:
        raise BuildError(f"unused --literal {', '.join(unused)}")
    if GLOSSARY_DOCUMENT in built:
        for twin in GLOSSARY_TWINS:
            built[f"word/glossary/{twin}"] = built[f"word/{twin}"]
    if logo is not None:
        built[LOGO_SVG], built[LOGO_PNG] = logo
    return dict(sorted(built.items(), key=lambda item: part_order(item[0])))


def package(built: dict[str, bytes], date: datetime.date) -> bytes:
    """A stored zip of ``built`` in its order, every entry dated ``date``."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        for path, data in built.items():
            entry = zipfile.ZipInfo(path, date.timetuple()[:6])
            entry.create_system = 0
            archive.writestr(entry, data)
    return buffer.getvalue()


def literal(value: str) -> tuple[str, str]:
    """A --literal PART=RRGGBB as its part and colour."""
    path, separator, hex_colour = value.partition("=")
    if not separator or not _HEX.fullmatch(hex_colour):
        raise argparse.ArgumentTypeError(f"{value!r} is not PART=RRGGBB")
    return path, hex_colour.upper()


def arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        formatter_class=cli.UsageFormatter,
        prog="build-dotx",
        description="Assemble a Word template from its parts and a design system.",
    )
    parser.add_argument(
        "--source",
        action="append",
        type=pathlib.Path,
        help="a directory of the template's parts, once per layer from the base, src "
        "by default",
    )
    parser.add_argument("--design-system", type=pathlib.Path, required=True)
    parser.add_argument(
        "--tokens",
        action="append",
        required=True,
        help="a token stylesheet in the design system, a later one's tokens winning",
    )
    parser.add_argument("--logo", help="the logo's SVG in the design system")
    parser.add_argument(
        "--literal",
        action="append",
        default=[],
        type=literal,
        help="a colour PART may write as a literal, as PART=RRGGBB",
    )
    return parser.parse_args(argv)


def build(options: argparse.Namespace) -> bytes:
    """The template's bytes."""
    declared = tokens([options.design_system / path for path in options.tokens])
    literals = {}
    for path, hex_colour in options.literal:
        literals[path] = literals.get(path, frozenset()) | {hex_colour}
    logo = None
    if options.logo is not None:
        svg = options.design_system / options.logo
        logo = svg.read_bytes(), render_png(svg, LOGO_PNG_WIDTH)
    layers = options.source or [pathlib.Path("src")]
    built = parts(layers, declared, literals, logo)
    date = modified_date(built["docProps/core.xml"].decode())
    return package(built, date)


def main(argv: list[str]) -> None:
    # Strict as the shell scripts are: a warning stops the run.
    warnings.simplefilter("error")

    options = arguments(argv)
    try:
        template = build(options)
    except (BuildError, design_render.RenderError) as error:
        sys.exit(f"build-dotx: {error}")
    sys.stdout.buffer.write(template)


if __name__ == "__main__":
    main(sys.argv[1:])
