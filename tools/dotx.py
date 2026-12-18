"""Build a Word template from its template source, writing it to stdout.

README.md's *Building a Word template* gives the rules.
"""

import argparse
import dataclasses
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
from xml.sax.saxutils import escape

import cli
import design_colour
import design_render
import design_ttf
import tinycss2
import word_lang
import yaml

LOGO_PNG = "word/media/image1.png"
LOGO_SVG = "word/media/image2.svg"
LOGO_PNG_WIDTH = 1600

# Word's page, which translucent tokens are composited over, as Word draws text and
# borders opaque: the one colour a part may write as a literal without an exemption.
PAGE = "FFFFFF"

DOCUMENT = "word/document.xml"
GLOSSARY_DOCUMENT = "word/glossary/document.xml"
GLOSSARY_TWINS = ("styles.xml", "numbering.xml", "fontTable.xml")
# The parts a later layer adds its elements to, rather than replacing, and the elements
# a layer's root may hold, each of which the schema allows more than once.
MERGED = {
    "word/styles.xml": ("style",),
    "word/numbering.xml": ("abstractNum", "num"),
}

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
# A layer's word/document.xml whose body holds no w:sectPr of its own adds that body's
# content to the body below, before the w:sectPr ending it or else at its end, rather
# than replacing the part.
BODY = f"{W[1:]}body"
SECTION = f"{W[1:]}sectPr"
PARAGRAPH = f"{W[1:]}p"
# The w:spacing attributes a token can give: the character spacing in a w:rPr and the
# line in a w:pPr.
_SPACING = {"val": "rPr", "line": "pPr"}

# A custom property's name in CSS's name characters, its case significant.
_NAME = r"--[-0-9A-Za-z_\u0080-\U0010FFFF]+"
_TOKEN = re.compile(rf"\{{({_NAME})\}}")
# A start tag the XML parser has accepted, so each quote in it opens or closes a value.
_START_TAG = re.compile(rb"""<(?:[^"'>]|"[^"]*"|'[^']*')*>""")
# An element the XML parser has accepted holding no attribute and no content, then only
# whitespace.
_EMPTY_ELEMENT = re.compile(rb"<([^\s/>]+)\s*(?:/>|></\1\s*>)\s*")
_HEX = re.compile(r"[0-9A-Fa-f]{6}")
_SVG_SEPARATOR = re.compile(r"[ \t\r\n]*,[ \t\r\n]*|[ \t\r\n]+")
DCTERMS_MODIFIED = "{http://purl.org/dc/terms/}modified"
# The parts naming a template's language, each by the element whose attribute names it.
LANGUAGE_ELEMENTS = {
    "word/styles.xml": f"{W[1:]}lang",
    "word/settings.xml": f"{W[1:]}themeFontLang",
    "word/glossary/settings.xml": f"{W[1:]}themeFontLang",
}
DC_LANGUAGE = "http://purl.org/dc/elements/1.1/}language"
DC_TITLE = "http://purl.org/dc/elements/1.1/}title"
DEFAULT_LANGUAGE = [f"{W[1:]}{name}" for name in ("docDefaults", "rPrDefault", "rPr")]
# A DOCPROPERTY field's instruction, naming its property quoted or bare, which Word
# reads whatever its case.
DOCPROPERTY = re.compile(r'\s*DOCPROPERTY\s+(?:"([^"]*)"|([^\s"\\]+))', re.IGNORECASE)
# A field's general format switch, \*, and the name it gives.
FORMAT_SWITCH = re.compile(r"\\\*\s*([^\s\\]*)")
# The first character of each word, which Word's \* Caps and \* FirstCap upper-case.
_WORD_START = re.compile(r"(?<!\S)\S")
# An element's namespace prefix, with its colon, as written in its start tag.
_PREFIX = re.compile(rb"<((?:[^\s/>:]+:)?)")

# A template source's keys: those the build reads, taking a list or one value, then one
# value; then those lint alone reads, of which the switches take true or false.
LISTS = ("source", "tokens", "literal")
SINGLES = ("design-system", "logo", "fonts", "lang", "title")
LINT = ("check-fonts", "pandoc", "glyphs", "fields")
SWITCHES = ("pandoc", "glyphs", "fields")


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

    As CSS Color 5 (Working Draft of 16 November 2026, read 23 Nov 2026) has it: the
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


def leading(name: str, declared: dict[str, list]) -> float:
    """Line-height token ``name``, a plain number of em, followed through any var()."""
    owner, nodes = followed(name, token_value(name, declared), declared)
    if len(nodes) == 1 and nodes[0].type == "number":
        return float(nodes[0].value)
    raise BuildError(f"{owner} is {tinycss2.serialize(nodes)!r}, not a plain number")


def single_line(fonts: pathlib.Path, family: str) -> float:
    """``family``'s single line in em, from its TrueType faces in ``fonts``.

    A multiple holds on every platform only where every table of every face gives the
    same line.
    """
    lines = set()
    for path in fonts.glob("*.ttf"):
        data = path.read_bytes()
        if design_ttf.names(data)[design_ttf.FAMILY] == family:
            lines.update(design_ttf.single_lines(data))
    if len(lines) > 1:
        raise BuildError(
            f"{family}'s fonts give single lines of {sorted(lines)} em, where a "
            "multiple needs one"
        )
    (line,) = lines
    return line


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


def inherited(
    styles: ET.Element,
    by_id: dict[str, ET.Element],
    style_id: str | None,
    conditions: tuple[str, ...],
    path: str,
) -> ET.Element | None:
    """The element at ``path`` style ``style_id``, or for None the defaults, takes.

    Conditional formatting of each type in ``conditions``, the first winning, along the
    basedOn chain wins over the chain's own properties, which win over the document
    defaults. None where none sets it.
    """
    chain = based_chain(by_id, by_id.get(style_id))
    holders = [
        conditional
        for condition in conditions
        for style in chain
        for conditional in style.iterfind(W + "tblStylePr")
        if conditional.get(W + "type") == condition
    ]
    holders += [*chain, *styles.iterfind(f"{W}docDefaults/*")]
    found = (holder.find(path) for holder in holders)
    return next((element for element in found if element is not None), None)


def basis(
    styles: ET.Element,
    by_id: dict[str, ET.Element],
    style_id: str | None,
    conditions: tuple[str, ...],
    attribute: str,
) -> int | str:
    """What a style's w:spacing ``attribute`` is worked out from, found by inherited().

    A multiple line, its w:lineRule auto or unset, takes the w:rFonts w:ascii face, and
    any other spacing the size in half-points.
    """
    where = styles, by_id, style_id, conditions
    rule = inherited(*where, f"{W}pPr/{W}spacing[@{W}lineRule]")
    if attribute == "line" and (rule is None or rule.get(W + "lineRule") == "auto"):
        return inherited(*where, f"{W}rPr/{W}rFonts[@{W}ascii]").get(W + "ascii")
    return int(inherited(*where, f"{W}rPr/{W}sz").get(W + "val"))


def shown(worked: int | str) -> str:
    """A size as w:sz names it, or a face."""
    return f"sz {worked}" if isinstance(worked, int) else worked


def token_basis(
    styles: ET.Element,
    by_id: dict[str, ET.Element],
    style_id: str | None,
    condition: str | None,
    token: str,
    attribute: str,
) -> int | str:
    """What the w:spacing ``attribute`` ``token`` is worked out from, as basis() has it.

    In conditional formatting of type ``condition``, else the style's own properties, or
    for None the document defaults'. It is refused where a cell the token reaches could
    take another, any two types being taken as able to share a cell.
    """
    conditions = () if condition is None else (condition,)
    own = basis(styles, by_id, style_id, conditions, attribute)
    if style_id is None or by_id[style_id].get(W + "type") != "table":
        return own
    spacing = f"{W}{_SPACING[attribute]}/{W}spacing[@{W}{attribute}]"
    kinds = {}
    for style in based_chain(by_id, by_id[style_id]):
        for conditional in style.iterfind(W + "tblStylePr"):
            kind = conditional.get(W + "type")
            spaced = conditional.find(spacing) is not None
            kinds[kind] = kinds.get(kind, False) or spaced
    for kind, spaced in kinds.items():
        if kind == condition or (condition is None and spaced):
            continue
        other = basis(styles, by_id, style_id, (kind, *conditions), attribute)
        if other == own:
            continue
        if condition is None:
            raise BuildError(
                f"{token} is worked out for {shown(own)}, but its {kind} formatting "
                f"takes {shown(other)} and no spacing of its own"
            )
        raise BuildError(
            f"{token} in its {condition} formatting is worked out for {shown(own)}, "
            f"but its {kind} formatting, which can share a cell with it, takes "
            f"{shown(other)}"
        )
    return own


def spacing_tags(
    source: bytes,
) -> list[tuple[int, int, str | None, str | None, str, str]]:
    """Each w:val or w:line of a w:spacing tag in styles.xml that is a ``{--name}``.

    A w:val counts as a tag's only attribute in a w:style, and a w:line in the w:pPr of
    a style, its w:tblStylePr or w:pPrDefault. As its value's (start byte, end byte),
    style id or None for w:pPrDefault, w:tblStylePr type or None, attribute and token
    name.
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
        if name != f"{W[1:]}spacing":
            return
        begin = parser.CurrentByteIndex
        end = _START_TAG.match(source, begin).end()

        def token(attribute: str) -> tuple[int, int, str] | None:
            match = _TOKEN.fullmatch(attributes.get(f"{W[1:]}{attribute}", ""))
            if match is None:
                return None
            # One written with a character reference is no placeholder.
            written = re.compile(
                rb":%b\s*=\s*([\"'])(%b)\1"
                % (attribute.encode(), re.escape(match.group(0).encode()))
            ).search(source, begin, end)
            if written is None:
                return None
            return *written.span(2), match.group(1)

        style_id = open_styles[-1] if open_styles else None
        in_style = style_id is not None and grandparent in (
            f"{W[1:]}style",
            f"{W[1:]}tblStylePr",
        )
        condition = None
        if grandparent == f"{W[1:]}tblStylePr":
            condition = grandparent_attributes.get(f"{W[1:]}type")
        tracking = token("val")
        if style_id is not None and len(attributes) == 1 and tracking is not None:
            start, stop, tracked = tracking
            # A paragraph's w:spacing takes no w:val, and a w:rPrChange's records
            # formatting since changed.
            if parent != f"{W[1:]}rPr" or not in_style:
                raise BuildError(
                    f"{style_id}: {{{tracked}}} is in a w:spacing outside the w:rPr "
                    "of a style or its w:tblStylePr"
                )
            found.append((start, stop, style_id, condition, "val", tracked))
        line = token("line")
        if (
            line is not None
            and parent == f"{W[1:]}pPr"
            and (in_style or grandparent == f"{W[1:]}pPrDefault")
        ):
            start, stop, lined = line
            found.append((start, stop, style_id, condition, "line", lined))

    def end_element(name: str) -> None:
        open_elements.pop()
        if name == f"{W[1:]}style":
            open_styles.pop()

    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    parser.Parse(source, True)
    return found


def spacing_source(
    by_id: dict[str, ET.Element], style_id: str, condition: str | None, attribute: str
) -> str | None:
    """The nearest style along ``style_id``'s chain setting the w:spacing ``attribute``.

    In conditional formatting of type ``condition``, or the style's own properties for
    None. None where no style sets it.
    """
    spacing = f"{W}{_SPACING[attribute]}/{W}spacing[@{W}{attribute}]"
    for style in based_chain(by_id, by_id[style_id]):
        if condition is None:
            holders = [style]
        else:
            holders = [
                conditional
                for conditional in style.iterfind(W + "tblStylePr")
                if conditional.get(W + "type") == condition
            ]
        if any(h.find(spacing) is not None for h in holders):
            return style.get(W + "styleId")
    return None


def check_inherited_spacing(
    styles: ET.Element,
    by_id: dict[str, ET.Element],
    spaced: dict[tuple[str | None, str | None, str], tuple[str, int | str]],
) -> None:
    """Refuse a style that inherits a spacing worked out for another size or face.

    ``spaced`` maps each (style id or None for w:pPrDefault, conditional formatting
    type, attribute) naming a token to the token and what it was worked out from, since
    Word inherits the twips, and the w:lineRule apart from them.
    """
    for derived, style in by_id.items():
        for (base, condition, attribute), (token, worked) in spaced.items():
            if derived == base or (
                spacing_source(by_id, derived, condition, attribute) != base
            ):
                continue
            # A character or numbering style takes no line.
            if base is None and style.get(W + "type") in ("character", "numbering"):
                continue
            if base is None:
                where = "w:pPrDefault"
            elif condition is None:
                where = base
            else:
                where = f"{base}'s {condition} formatting"
            try:
                own = token_basis(styles, by_id, derived, condition, token, attribute)
                if own != worked:
                    raise BuildError(
                        f"it takes {token} from {where}, worked out for "
                        f"{shown(worked)}, but has {shown(own)}, so needs the token "
                        "itself"
                    )
            except BuildError as error:
                raise BuildError(f"{derived}: {error}") from error


def resolve_spacing(
    styles: str, declared: dict[str, list], fonts: pathlib.Path | None
) -> str:
    """styles.xml with each ``{--name}`` character spacing and line in twips."""
    source = styles.encode()
    root = ET.fromstring(source)
    by_id = {
        style_id: style
        for style in root.iter(W + "style")
        if (style_id := style.get(W + "styleId")) is not None
    }
    lines = {}
    spaced = {}
    pieces = []
    position = 0
    for begin, end, style_id, condition, attribute, name in spacing_tags(source):
        token = f"{{{name}}}"
        try:
            worked = token_basis(root, by_id, style_id, condition, token, attribute)
            # Word's single line is 240 of a multiple, and a size in half-points is 10
            # twips an em.
            if attribute == "val":
                value = round(tracking_em(name, declared) * worked * 10)
            elif isinstance(worked, str):
                if worked not in lines:
                    lines[worked] = single_line(fonts, worked)
                value = round(leading(name, declared) / lines[worked] * 240)
            else:
                value = round(leading(name, declared) * worked * 10)
        except BuildError as error:
            owner = "w:pPrDefault" if style_id is None else style_id
            raise BuildError(f"{owner}: {error}") from error
        spaced[style_id, condition, attribute] = (token, worked)
        pieces += [source[position:begin], b"%d" % value]
        position = end
    check_inherited_spacing(root, by_id, spaced)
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
    path: str,
    part: str,
    declared: dict[str, list],
    literals: frozenset[str],
    fonts: pathlib.Path | None,
) -> str:
    """Source part ``path`` with every token resolved, writing only ``literals``."""
    refused = [c for c in literal_colours(part) if c.upper() not in literals]
    if refused:
        raise BuildError(f"{path} writes colour literals {refused}; name tokens")
    try:
        if path == "word/styles.xml":
            part = resolve_spacing(part, declared, fonts)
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
    part: bytes, within: str | None = None
) -> tuple[int | None, dict[str | None, str], int | None, list[tuple[str, int, int]]]:
    """A part's root, or its first child named ``within``, outlined.

    The outline is (start byte, the namespaces its start tag declares, content end,
    children). The content ends where the end tag starts, or at the ``/>`` of an empty
    element, as ``<w:numbering/>``. Each child is (tag, start byte, start byte of what
    follows). The start and end are None where the root holds no ``within``.
    """
    level = 1 if within is None else 2
    start = None
    inside = False
    empty = False
    namespaces = {}
    # Those declared by the start tag the parser reports next.
    pending = {}
    starts = []
    depth = 0
    parser = expat.ParserCreate(namespace_separator="}")

    def start_namespace(prefix: str | None, uri: str) -> None:
        pending[prefix] = uri

    def start_element(name: str, _attributes: dict[str, str]) -> None:
        nonlocal depth, start, inside, empty
        depth += 1
        if depth == level and start is None and within in (None, name):
            start = parser.CurrentByteIndex
            inside = True
            empty = _START_TAG.match(part, start)[0].endswith(b"/>")
            namespaces.update(pending)
        elif inside and depth == level + 1:
            starts.append((name, parser.CurrentByteIndex))
        pending.clear()

    def end_element(_name: str) -> None:
        nonlocal depth, inside
        if inside and depth == level:
            inside = False
            # An empty element ends after its /> rather than where an end tag starts.
            starts.append((None, parser.CurrentByteIndex - (2 if empty else 0)))
        depth -= 1

    parser.StartNamespaceDeclHandler = start_namespace
    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    parser.Parse(part, True)
    if start is None:
        return None, {}, None, []
    elements = [
        (tag, begin, after) for (tag, begin), (_, after) in itertools.pairwise(starts)
    ]
    return start, namespaces, starts[-1][1], elements


def check_declared(
    path: str, namespaces: dict[str | None, str], declared: dict[str | None, str]
) -> None:
    """Refuse a layer's root declaring what the root below's ``namespaces`` do not.

    So each prefix keeps its namespace.
    """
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


def check_holds(
    path: str, held: list[tuple[str, int, int]], allowed: list[str]
) -> None:
    """Refuse a layer's root holding children ``held`` other than ``allowed``."""
    others = sorted({tag for tag, _, _ in held} - set(allowed))
    if others:
        raise BuildError(
            f"{path}: a layer's root holds {', '.join(map(prefixed, others))}, where "
            f"a layer adds only {', '.join(map(prefixed, allowed))}"
        )


def opened(part: bytes, start: int, end: int) -> tuple[bytes, int]:
    """``part`` with the element at ``start`` given an end tag, and its content end.

    Only an empty element, whose ``/>`` is at ``end``, changes.
    """
    if not part.startswith(b"/>", end):
        return part, end
    name = re.match(rb"<([^\s/>]+)", part[start:])[1]
    return b"%s></%s>%s" % (part[:end], name, part[end + 2 :]), end + 1


def inserted(part: bytes, insertions: list[tuple[int, bytes]]) -> bytes:
    """``part`` with each (byte, bytes) of ``insertions``, in byte order, put in."""
    pieces = []
    position = 0
    for at, piece in sorted(insertions, key=lambda insertion: insertion[0]):
        pieces += [part[position:at], piece]
        position = at
    pieces.append(part[position:])
    return b"".join(pieces)


def prefixed(tag: str) -> str:
    """An element's name from the parser, as w:name in WordprocessingML's namespace."""
    namespace, _, name = tag.rpartition("}")
    return f"w:{name}" if f"{{{namespace}}}" == W else f"{{{namespace}}}{name}"


def merged(path: str, below: bytes, layer: bytes) -> bytes:
    """Part ``below`` with each child of ``layer``'s root after the last of its kind.

    One of a kind not below goes at the end of the root. The layer's root may hold only
    the elements MERGED gives for ``path``, so none the schema allows once is doubled,
    and declare only what the root below does, so that each prefix keeps its namespace.
    """
    start, namespaces, end, elements = outline(below)
    _, declared, _, added = outline(layer)
    check_holds(path, added, [f"{W[1:]}{name}" for name in MERGED[path]])
    check_declared(path, namespaces, declared)
    below, end = opened(below, start, end)
    ends = {tag: after for tag, _, after in elements}
    return inserted(
        below, [(ends.get(tag, end), layer[begin:after]) for tag, begin, after in added]
    )


def adds_to_body(layer: bytes) -> bool:
    """Whether ``layer``, word/document.xml, has a body with no w:sectPr of its own."""
    start, _, _, children = outline(layer, BODY)
    return start is not None and all(tag != SECTION for tag, _, _ in children)


def body_added(below: bytes, layer: bytes) -> bytes:
    """word/document.xml ``below`` with the content of ``layer``'s body added.

    It goes before the w:sectPr ending the body below, or at that body's end where it
    has none, and runs from the layer body's first child to its end tag. Where a wholly
    empty paragraph, as <w:p/>, comes just before that point, as where a new document's
    text starts, it goes at that paragraph's start, and the paragraph is dropped only
    where the layer body's last child is a paragraph, so the body ends on a paragraph as
    Word saves it. The layer's root may hold only that one body, declaring only what the
    root below does, and the body, whose start tag is left behind, nothing.
    """
    _, namespaces, _, _ = outline(below)
    _, declared, _, held = outline(layer)
    check_holds(DOCUMENT, held, [BODY])
    if len(held) > 1:
        raise BuildError(f"{DOCUMENT}: a layer's root holds w:body more than once")
    check_declared(DOCUMENT, namespaces, declared)
    start, _, end, children = outline(below, BODY)
    if start is None:
        raise BuildError(f"{DOCUMENT}: a layer adds to a body the part below lacks")
    _, body_declared, layer_end, added = outline(layer, BODY)
    if body_declared:
        raise BuildError(
            f"{DOCUMENT}: a layer's w:body declares "
            f"{', '.join(f'xmlns:{p}' if p else 'xmlns' for p in body_declared)}, "
            "which only its root may"
        )
    if not added:
        return below
    below, end = opened(below, start, end)
    at = next((begin for tag, begin, _ in children if tag == SECTION), end)
    resume = at
    preceding = [child for child in children if child[1] < at]
    if preceding:
        tag, begin, after = preceding[-1]
        if tag == PARAGRAPH and _EMPTY_ELEMENT.fullmatch(below, begin, after):
            at = begin
            resume = after if added[-1][0] == PARAGRAPH else begin
    return below[:at] + layer[added[0][1] : layer_end] + below[resume:]


def set_language(path: str, source: bytes, tag: str) -> bytes:
    """Part ``path`` with ``tag`` in each place it names the template's language.

    That is the attribute word_lang gives ``tag`` in each w:lang of word/styles.xml, as
    pandoc sets a document's language, and in each settings part's w:themeFontLang, the
    document defaults' w:lang and every w:themeFontLang having to hold it, since Word
    would otherwise take a language of its own; and docProps/core.xml's dc:language,
    where there is one.
    """
    slot = word_lang.attribute(tag)
    element = LANGUAGE_ELEMENTS.get(path)
    if element is None and path != "docProps/core.xml":
        return source
    spans = []
    open_elements = []
    named_default = False
    parser = expat.ParserCreate(namespace_separator="}")

    def start_element(name: str, attributes: dict[str, str]) -> None:
        nonlocal named_default
        ancestors = open_elements[-3:]
        open_elements.append(name)
        begin = parser.CurrentByteIndex
        end = _START_TAG.match(source, begin).end()
        if name == DC_LANGUAGE:
            if source.startswith(b"/>", end - 2):
                raise BuildError(f"{path}: dc:language is empty")
            spans.append([end, None])
        elif name == element:
            if f"{W[1:]}{slot}" not in attributes:
                if path != "word/styles.xml":
                    raise BuildError(f"{path}: a w:themeFontLang has no w:{slot}")
                return
            written = re.compile(rb":%b\s*=\s*([\"'])(.*?)\1" % slot.encode()).search(
                source, begin, end
            )
            spans.append(list(written.span(2)))
            named_default = named_default or ancestors == DEFAULT_LANGUAGE

    def end_element(name: str) -> None:
        open_elements.pop()
        if name == DC_LANGUAGE:
            spans[-1][1] = parser.CurrentByteIndex

    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    parser.Parse(source, True)
    if path == "word/styles.xml" and not named_default:
        raise BuildError(f"{path}: the document defaults hold no w:lang with w:{slot}")
    if path != "word/styles.xml" and element is not None and not spans:
        raise BuildError(f"{path}: no w:themeFontLang")
    value = escape(tag, {'"': "&quot;", "'": "&apos;"}).encode()
    pieces = []
    position = 0
    for begin, end in spans:
        pieces += [source[position:begin], value]
        position = end
    pieces.append(source[position:])
    return b"".join(pieces)


def set_title(core: bytes, title: str) -> bytes:
    """docProps/core.xml ``core`` with ``title`` as its dc:title, which it must hold."""
    spans = []
    parser = expat.ParserCreate(namespace_separator="}")

    def start_element(name: str, _attributes: dict[str, str]) -> None:
        if name == DC_TITLE:
            end = _START_TAG.match(core, parser.CurrentByteIndex).end()
            if core.startswith(b"/>", end - 2):
                raise BuildError(
                    "docProps/core.xml: dc:title is self-closing, so has no content to "
                    "replace"
                )
            spans.append([end, None])

    def end_element(name: str) -> None:
        if name == DC_TITLE:
            spans[-1][1] = parser.CurrentByteIndex

    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    parser.Parse(core, True)
    if not spans:
        raise BuildError("docProps/core.xml: no dc:title")
    value = escape(title).encode()
    pieces = []
    position = 0
    for begin, end in spans:
        pieces += [core[position:begin], value]
        position = end
    pieces.append(core[position:])
    return b"".join(pieces)


@dataclasses.dataclass
class PropertyField:
    """A DOCPROPERTY field in a part: the property it names, as written, and its result.

    ``switches`` is the name each \\* switch after the property's name gives, as
    written, in order. ``texts`` is each w:t of its stored result, as its byte span and
    prefix, and ``shown`` their text. ``insert`` is where a run goes in a result holding
    no w:t, as the span it replaces and the bytes in its place, ``%b`` standing for the
    run, or None where no run can go, the field having no separator or one in its end's
    run. ``inside`` is the instruction of the innermost field whose stored result holds
    it, its whitespace collapsed, or None.
    """

    name: str
    prefix: bytes
    switches: list[str]
    shown: str = ""
    texts: list[tuple[int, int, bytes]] = dataclasses.field(default_factory=list)
    insert: tuple[int, int, bytes] | None = None
    inside: str | None = None


def property_field(instruction: str, prefix: bytes) -> PropertyField | None:
    """The field ``instruction`` gives, its elements' prefix ``prefix``, or None.

    None where it is no DOCPROPERTY field.
    """
    found = DOCPROPERTY.match(instruction)
    if found is None:
        return None
    name = found.group(2) if found.group(1) is None else found.group(1)
    return PropertyField(name, prefix, FORMAT_SWITCH.findall(instruction, found.end()))


def _upper_first(match: re.Match[str]) -> str:
    return match[0].upper()


# What each \* switch a field showing a property, as DOCPROPERTY, may take makes of the
# property's text, by the switch's name lowercased, as Word reads it whatever its case.
# MERGEFORMAT and CHARFORMAT set how a result is formatted, not its text.
FORMATS = {
    "upper": str.upper,
    "lower": str.lower,
    "caps": lambda text: _WORD_START.sub(_upper_first, text),
    "firstcap": lambda text: _WORD_START.sub(_upper_first, text, count=1),
    "mergeformat": lambda text: text,
    "charformat": lambda text: text,
}


def shown_text(switches: list[str], value: str) -> str:
    """The text a field shows once Word updates it, its \\* switches ``switches``.

    ``value`` is the text it shows, as its property's, before its switches apply in
    turn, and one FORMATS lacks fails, naming it, rather than a guess at its text being
    stored.
    """
    for switch in switches:
        format_text = FORMATS.get(switch.lower())
        if format_text is None:
            raise BuildError(f"unsupported switch \\* {switch}")
        value = format_text(value)
    return value


def property_fields(source: bytes) -> list[PropertyField]:
    """Each DOCPROPERTY field in the part ``source``, simple or complex, or nested.

    A complex field's instruction is each w:instrText of its own before its separator,
    and its stored result each w:t between its separator and its end, a field nested in
    it included, as a simple field's is each w:t it holds. A field nested in another's
    instruction is not inside it, its result being part of that instruction.
    """
    found = []
    # Each complex field open, as its instruction's text, its field once its separator
    # is reached, and the start of the separator's run, None until then.
    complex_open = []
    # Each field open whose stored result is being read, innermost last, as its
    # instruction and its field, None where it is no DOCPROPERTY field: a complex one
    # from its separator to its end and a simple one throughout.
    results = []
    # The last run's start, the w:instrText being read and the w:t being read.
    state = {"run": 0, "instruction": None, "text": None}
    parser = expat.ParserCreate(namespace_separator="}")

    def opened(instruction: str, prefix: bytes) -> PropertyField | None:
        field = property_field(instruction, prefix)
        if field is not None and results:
            field.inside = " ".join(results[-1][0].split())
        return field

    def start_element(name: str, attributes: dict[str, str]) -> None:
        begin = parser.CurrentByteIndex
        end = _START_TAG.match(source, begin).end()
        empty = source.startswith(b"/>", end - 2)
        prefix = _PREFIX.match(source, begin).group(1)
        if name == f"{W[1:]}r":
            state["run"] = begin
        elif name == f"{W[1:]}fldChar":
            kind = attributes.get(f"{W[1:]}fldCharType")
            if kind == "begin":
                complex_open.append([[], None, None])
            elif kind == "separate" and complex_open and complex_open[-1][2] is None:
                field = complex_open[-1]
                instruction = "".join(field[0])
                field[1:] = opened(instruction, prefix), state["run"]
                results.append((instruction, field[1]))
            elif kind == "end" and complex_open:
                instruction, field, separator = complex_open.pop()
                if separator is None:
                    field = opened("".join(instruction), prefix)
                else:
                    results.pop()
                    # A run put before the end's would come before the separator where
                    # one run holds both.
                    if field is not None and state["run"] != separator:
                        field.insert = state["run"], state["run"], b"%b"
                if field is not None:
                    found.append(field)
        elif (
            name == f"{W[1:]}instrText" and complex_open and complex_open[-1][2] is None
        ):
            state["instruction"] = complex_open[-1][0]
        elif name == f"{W[1:]}t":
            state["text"] = begin, end if empty else None, prefix, []
        elif name == f"{W[1:]}fldSimple":
            instruction = attributes.get(f"{W[1:]}instr", "")
            field = opened(instruction, prefix)
            if field is not None and empty:
                field.insert = end - 2, end, b">%b</" + prefix + b"fldSimple>"
            results.append((instruction, field))

    def end_element(name: str) -> None:
        if name == f"{W[1:]}instrText":
            state["instruction"] = None
        elif name == f"{W[1:]}t":
            begin, end, prefix, chunks = state["text"]
            state["text"] = None
            if end is None:
                end = source.index(b">", parser.CurrentByteIndex) + 1
            for field in (f for _, f in results if f is not None):
                field.texts.append((begin, end, prefix))
                field.shown += "".join(chunks)
        elif name == f"{W[1:]}fldSimple":
            field = results.pop()[1]
            if field is not None:
                if field.insert is None:
                    at = parser.CurrentByteIndex
                    field.insert = at, at, b"%b"
                found.append(field)

    def character_data(data: str) -> None:
        if state["instruction"] is not None:
            state["instruction"].append(data)
        if state["text"] is not None:
            state["text"][3].append(data)

    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    parser.CharacterDataHandler = character_data
    parser.Parse(source, True)
    return found


def fill_fields(path: str, part: bytes, name: str, value: str) -> bytes:
    """``part``, at ``path``, its DOCPROPERTY fields naming ``name`` storing ``value``.

    Each such field stores the text shown_text makes of ``value``, failing the build
    where that fails. The first w:t of its result takes the text and any other is
    emptied; a result holding none takes a run of its own before its end's; and a field
    with neither, having no separator or one in its end's run, fails the build. So does
    any DOCPROPERTY field inside another field's stored result, whatever it names, as
    its text is the outer field's too, which filling either would overwrite.
    """
    edits = []
    for field in property_fields(part):
        if field.inside is not None:
            raise BuildError(
                f"{path}: DOCPROPERTY {field.name}: unsupported inside the stored "
                f"result of {{ {field.inside} }}"
            )
        if field.name.lower() != name.lower():
            continue
        try:
            wanted = shown_text(field.switches, value)
        except BuildError as error:
            raise BuildError(f"{path}: DOCPROPERTY {field.name}: {error}") from None
        if field.shown == wanted:
            continue
        text = escape(wanted).encode()
        if field.texts:
            (begin, end, prefix), *rest = field.texts
            shown = b'<%bt xml:space="preserve">%b</%bt>' % (prefix, text, prefix)
            edits.append((begin, end, shown))
            edits += [(b, e, b"<%bt/>" % p) for b, e, p in rest]
        elif field.insert is None:
            raise BuildError(
                f"{path}: a DOCPROPERTY {field.name} field has no stored result to "
                "fill, needing a separator in a run before its end's"
            )
        else:
            begin, end, around = field.insert
            p = field.prefix
            run = b'<%br><%bt xml:space="preserve">%b</%bt></%br>' % (p, p, text, p, p)
            edits.append((begin, end, around % run))
    pieces = []
    position = 0
    for begin, end, replacement in sorted(edits):
        pieces += [part[position:begin], replacement]
        position = end
    pieces.append(part[position:])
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
            elif path == DOCUMENT and path in found and adds_to_body(part):
                part = body_added(found[path], part)
            found[path] = part
    return found


def parts(
    layers: list[pathlib.Path],
    declared: dict[str, list],
    literals: dict[str, frozenset[str]],
    logo: tuple[bytes, bytes] | None,
    fonts: pathlib.Path | None,
    lang: str | None,
    title: str | None,
) -> dict[str, bytes]:
    """Every part of the package, by path, in package order, ``logo`` as (SVG, PNG).

    ``fonts`` is the directory of TrueType files a multiple line's face is read from,
    ``lang`` the language tag the parts name and ``title`` docProps/core.xml's dc:title
    and, as each shows it, the stored result of each DOCPROPERTY Title field, each where
    given, the title set once tokens are resolved, so a {--name} in it stays text.
    """
    built = {}
    written_literals = {}
    for path, source in sources(layers).items():
        part = (source if lang is None else set_language(path, source, lang)).decode()
        written_literals[path] = {c.upper() for c in literal_colours(part)}
        allowed = literals.get(path, frozenset())
        built[path] = resolve(path, part, declared, allowed, fonts).encode()
    # Refused like an unused suppression, so a stale one cannot hide a later literal.
    unused = [
        f"{path}={hex_colour}"
        for path, allowed in sorted(literals.items())
        for hex_colour in sorted(allowed - written_literals.get(path, set()))
    ]
    if unused:
        raise BuildError(f"unused literal {', '.join(unused)}")
    if title is not None:
        built["docProps/core.xml"] = set_title(built["docProps/core.xml"], title)
        for path, part in built.items():
            if path.startswith("word/") and path.endswith(".xml"):
                built[path] = fill_fields(path, part, "Title", title)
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


@dataclasses.dataclass
class Settings:
    """A template source's build settings, each path as written."""

    design_system: pathlib.Path
    tokens: list[str]
    source: list[pathlib.Path]
    logo: str | None
    fonts: str | None
    lang: str | None
    title: str | None
    literal: list[tuple[str, str]]


def settings(path: pathlib.Path) -> Settings:
    """The template source at `path`, each value the text written.

    A null or an empty list is absent, and a key of LISTS takes a list or one value.
    """
    with path.open(encoding="utf-8") as f:
        data = yaml.load(f, Loader=cli.Sidecar)
    if not isinstance(data, dict):
        raise BuildError(f"{path}: not a YAML mapping")
    keys = {}
    for key, value in data.items():
        if key not in (*LISTS, *SINGLES, *LINT):
            raise BuildError(f"{path}: {key}: no such key")
        if value is None or value == []:
            continue
        values = value if key in LISTS and isinstance(value, list) else [value]
        for item in values:
            if not isinstance(item, str):
                raise BuildError(f"{path}: {key}: {item!r} is not text")
        keys[key] = values if key in LISTS else value
    for key in ("design-system", "tokens", "source"):
        if key not in keys:
            raise BuildError(f"{path}: no {key}")
    for key in SWITCHES:
        if keys.get(key, "true") not in ("true", "false"):
            raise BuildError(f"{path}: {key}: {keys[key]}, not one of true, false")
    literals = []
    for value in keys.get("literal", []):
        part, separator, hex_colour = value.partition("=")
        if not separator or not _HEX.fullmatch(hex_colour):
            raise BuildError(f"{path}: literal: {value!r} is not PART=RRGGBB")
        literals.append((part, hex_colour.upper()))
    return Settings(
        design_system=pathlib.Path(keys["design-system"]),
        tokens=keys["tokens"],
        source=[pathlib.Path(folder) for folder in keys["source"]],
        logo=keys.get("logo"),
        fonts=keys.get("fonts"),
        lang=keys.get("lang"),
        title=keys.get("title"),
        literal=literals,
    )


def arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        formatter_class=cli.UsageFormatter,
        prog="build-dotx",
        description="Assemble a Word template from its parts and a design system, as "
        "its template source gives.",
    )
    parser.add_argument(
        "sidecar",
        metavar="NAME.dotx.yml",
        type=pathlib.Path,
        help="the template source, its paths read from the working directory",
    )
    return parser.parse_args(argv)


def build(options: Settings) -> bytes:
    """The template's bytes."""
    declared = tokens([options.design_system / path for path in options.tokens])
    literals = {}
    for path, hex_colour in options.literal:
        literals[path] = literals.get(path, frozenset()) | {hex_colour}
    logo = None
    if options.logo is not None:
        svg = options.design_system / options.logo
        logo = svg.read_bytes(), render_png(svg, LOGO_PNG_WIDTH)
    fonts = None
    if options.fonts is not None:
        fonts = options.design_system / options.fonts
    built = parts(
        options.source, declared, literals, logo, fonts, options.lang, options.title
    )
    date = modified_date(built["docProps/core.xml"].decode())
    return package(built, date)


def main(argv: list[str]) -> None:
    # Strict as the shell scripts are: a warning stops the run.
    warnings.simplefilter("error")

    sidecar = arguments(argv).sidecar
    try:
        template = build(settings(sidecar))
    except (BuildError, design_render.RenderError) as error:
        sys.exit(f"build-dotx: {error}")
    sys.stdout.buffer.write(template)


if __name__ == "__main__":
    main(sys.argv[1:])
