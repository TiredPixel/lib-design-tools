"""The changes tools/docx-render makes to pandoc's JSON AST before the DOCX writer.

Code blocks lose their classes, so pandoc highlights none and the template's Source Code
style alone sets them. Under --character-styles, Strong and Emph become spans styled
Strong and Emphasis; pandoc gives a run only its innermost character style, so either
stays direct formatting beside a link, code or another styled span, the Strong taking
the style where bold and italic meet, as Word fakes a direct bold the face lacks, and a
note is styled apart from the text around its reference. Inlines between <span lang="X">
and </span> in one inline list, or blocks between <div lang="X"> and </div> in one block
list, become a Span or Div in language X, which the writer gives each run as w:lang's
val alone, so Word checks the spelling in X of all but its East Asian and complex-script
text, whose languages, w:eastAsia and w:bidi, stay unset. Inlines between <span
custom-style="NAME"> and </span> in one inline list become a Span in the character style
NAME, which tools/docx-render requires the template to name; one holding a link, code or
another such span, whose own style would take its place, is refused. Paragraphs between
<div custom-style="NAME"> and </div> in the body's own block list become a Div in the
paragraph style NAME, which tools/docx-render requires the template to name; one holding
anything but paragraphs, or inside any other element, is refused. Each div tag stands on
a line of its own between blank lines, since pandoc reads the lines after one, up to a
blank line, as raw markup with it. Raw markup the writer drops without a warning, any
but openxml, is refused, but for html holding only comments and whitespace. A link to an
id no element carries is refused too, as pandoc writes it without a warning. Only the
DOCX ships, so a link to a Markdown document in the repository becomes its text, and one
to any other file in it is refused. Under --nbsp-digit-groups, a space or line break
between a group of one to three digits and one of three, as in 260 000, becomes a
no-break space, so Word keeps the number on one line. Under --smart, a quotation mark
smart sets directly after a digit, where no letter follows but a dimension's x or X,
becomes a prime, as in 5′10″ and 12″x10″, and two single ones a double prime; and a
double quotation it closes after feet and inches, as 5′10, is unpicked, its opening mark
kept as text.
"""

import re
import urllib.parse

STYLES = {"Strong": "Strong", "Emph": "Emphasis"}
# The inlines pandoc's DOCX writer gives a character style of their own.
STYLED = {"Strong", "Emph", "Link", "Code"}
# The styled inlines each may sit inside or around and still take its style.
BESIDE = {"Strong": frozenset({"Emph"}), "Emph": frozenset()}
# The styled inlines whose own style replaces that of a custom-style span around them.
OUTSTYLED = frozenset({"Link", "Code", "Span"})
RAW = {"RawBlock", "RawInline"}
# Where in its content each element with attributes holds them.
ATTRIBUTED = {"Header": 1} | dict.fromkeys(
    ("CodeBlock", "Div", "Table", "Figure", "Code", "Link", "Image", "Span"), 0
)
# An HTML comment, ended as HTML5 and pandoc's reader end it, so <!--> and <!---> are
# whole comments and --!> ends one.
COMMENT = re.compile(r"<!--(?:-?>|.*?--!?>)", re.DOTALL)
# The opening and closing tags of a passage in another language or a custom style, as
# pandoc's gfm reader gives each, and the element a pair of them makes.
PAIRS = {
    "RawInline": (
        re.compile(r'<span (lang|custom-style)="([^"]+)">'),
        "</span>",
        "Span",
    ),
    "RawBlock": (
        re.compile(r'<div (lang|custom-style)="([^"]+)">\n'),
        "</div>\n",
        "Div",
    ),
}

# Each end of a space between digit groups: the last group, of one to three digits, of
# the text before, and the first group, of three, of the text after.
GROUP_BEFORE = re.compile(r"(?<!\d)\d{1,3}\Z")
GROUP_AFTER = re.compile(r"\d{3}(?!\d)")
SPACES = {"Space", "SoftBreak"}
# A quotation mark smart sets directly after a digit where no letter follows, as for a
# measurement, and the prime that takes its place: ’ for a ', and “ for a " it pairs
# with none; and the ’’ it sets for two, as 5'', taking one double prime. A ’ typed
# there cannot be told from smart's; a ” in a Str was typed, as smart closes a quotation
# as a Quoted. An x or X no letter follows is a dimension's, as in 12"x10", so counts as
# no letter; × is none.
MEASURE = re.compile(
    r"(?<=\d)(?:\u2019\u2019|\u2019(?!\u2019)|\u201c)(?![^\W\d_xX]|[xX][^\W\d_])"
)
PRIMES = {"\u2019\u2019": "\u2033", "\u2019": "\u2032", "\u201c": "\u2033"}
# Feet and inches ending a double quotation, as pandoc reads "He is 5'10" tall": the
# mark it closes the quotation with is the inches'. One ending in any other digit, as
# "Mar 2018", keeps its marks, as a measurement's mark is unlikely there.
FEET_INCHES = re.compile(r"\d\u2019\d+\Z")


def custom_style(node):
    """The style the Span or Div `node` names, else None."""
    return next(
        (value for key, value in node["c"][0][2] if key == "custom-style"), None
    )


def styled(tag, node):
    """Whether the element `node`, tagged `tag`, carries a character style."""
    if tag == "Span":
        return custom_style(node) is not None
    return tag in STYLED


def custom_styles(node, tag):
    """The name of each style an element in `node` tagged `tag`, Span or Div, takes."""
    if isinstance(node, list):
        return set().union(*(custom_styles(item, tag) for item in node))
    if not isinstance(node, dict):
        return set()
    found = set().union(*(custom_styles(value, tag) for value in node.values()))
    if node.get("t") == tag and (style := custom_style(node)) is not None:
        found.add(style)
    return found


def dropped(raw_format, text):
    """Whether the DOCX writer drops raw `text` of `raw_format` that shows something."""
    comment = raw_format == "html" and not COMMENT.sub("", text).strip()
    return raw_format != "openxml" and not comment


def tagged(items):
    """`items` with each tag pair of PAIRS made a Span or Div of what it holds."""
    out, opened = [], []
    for item in items:
        kind = item.get("t") if isinstance(item, dict) else None
        if kind in PAIRS and item["c"][0] == "html":
            opening, closing, element = PAIRS[kind]
            text = item["c"][1]
            if text == closing and opened:
                start, key, value = opened.pop()
                attr = ["", [], [[key, value]]]
                out[start:] = [{"t": element, "c": [attr, out[start + 1 :]]}]
                continue
            if match := opening.fullmatch(text):
                opened.append((len(out), match[1], match[2]))
        out.append(item)
    return out


def grouped(items):
    """`items` with each space between digit groups a no-break space in one Str."""
    out, i = [], 0
    while i < len(items):
        item = items[i]
        if (
            isinstance(item, dict)
            and item.get("t") in SPACES
            and out
            and i + 1 < len(items)
            and out[-1].get("t") == "Str"
            and items[i + 1].get("t") == "Str"
            and GROUP_BEFORE.search(out[-1]["c"])
            and GROUP_AFTER.match(items[i + 1]["c"])
        ):
            out[-1] = {"t": "Str", "c": f"{out[-1]['c']}\u00a0{items[i + 1]['c']}"}
            i += 2
            continue
        out.append(item)
        i += 1
    return out


def primed(items):
    """`items` with each quotation mark smart sets for a measurement a prime.

    That is each mark MEASURE matches in a Str, and the closing mark of a double Quoted
    whose text ends in FEET_INCHES; the Quoted is unpicked, its opening mark written as
    text.
    """
    out = []
    for item in items:
        if isinstance(item, dict) and item.get("t") == "Quoted":
            quote, content = item["c"]
            last = content[-1]
            if (
                quote["t"] == "DoubleQuote"
                and last["t"] == "Str"
                and FEET_INCHES.search(last["c"])
            ):
                out += primed(
                    [
                        {"t": "Str", "c": "\u201c"},
                        *content[:-1],
                        {"t": "Str", "c": last["c"] + "\u2033"},
                    ]
                )
                continue
        if isinstance(item, dict) and item.get("t") == "Str":
            item = {"t": "Str", "c": MEASURE.sub(lambda m: PRIMES[m[0]], item["c"])}
        out.append(item)
    return out


def headers(node):
    """Each Header element in `node`, in document order."""
    if isinstance(node, list):
        for item in node:
            yield from headers(item)
    elif isinstance(node, dict):
        if node.get("t") == "Header":
            yield node
        for value in node.values():
            yield from headers(value)


def with_ids(document, plain):
    """`document` with each heading's id that of its heading in `plain`, returned.

    pandoc makes a heading's id of its text, which smart punctuation changes, as GitHub
    does not, so a link to a heading as GitHub shows it would point at nothing.
    """
    for header, plain_header in zip(headers(document), headers(plain), strict=True):
        header["c"][1][0] = plain_header["c"][1][0]
    return document


def local(target):
    """Whether the link target `target` is a path in the repository, as `a/b.md`.

    A path opening with a slash is the repository root's, as GitHub reads it.
    """
    url = urllib.parse.urlsplit(target)
    return not (url.scheme or url.netloc) and bool(url.path)


def transform(document, character_styles, nbsp_digit_groups=False, smart=False):
    """Return `document` as the writer is to have it, and what it is to refuse or note.

    That is the raw markup the writer drops, checked last at each element so it is what
    the writer is handed; the target of each link to an id nothing in the document
    carries; for each Span whose character style a link, code or styled span it holds
    outstyles, that style and the inline's tag; for each Div in a paragraph style that
    holds other than paragraphs or stands inside another element, that style, "holding"
    or "inside", and the other element's tag; the target of each link to a Markdown
    document in the repository, made its text; and the target of each link to any other
    file in it. Under `nbsp_digit_groups`, each space between digit groups is a no-break
    space, and under `smart`, which pandoc read it with, each quotation mark it set for
    a measurement is a prime.
    """
    refused, ids, targets, outstyled = [], set(), [], []
    misplaced, unlinked, files = [], [], []

    def walk(node, around, within):
        """`node` transformed, and the tag of each styled inline it is or holds.

        `around` holds the tag of each styled inline enclosing it, and `within` that of
        the innermost element enclosing it, None in the body's own list. A dict is an
        element only where its "t" is a string, since metadata maps are keyed by the
        document's own names.
        """
        if isinstance(node, list):
            items = tagged(node)
            if smart:
                items = primed(items)
            if nbsp_digit_groups:
                items = grouped(items)
            pairs = [walk(item, around, within) for item in items]
            return [n for n, _ in pairs], frozenset().union(*(h for _, h in pairs))
        if not isinstance(node, dict):
            return node, frozenset()
        tag = node.get("t")
        if not isinstance(tag, str):
            tag = None
        if tag in ATTRIBUTED and (identifier := node["c"][ATTRIBUTED[tag]][0]):
            ids.add(identifier)
        if tag == "Link":
            target = node["c"][2][0]
            if target.startswith("#"):
                # A browser decodes a fragment; Word matches a bookmark as written.
                target = node["c"][2][0] = "#" + urllib.parse.unquote(target[1:])
                targets.append(target)
            elif local(target):
                if not urllib.parse.urlsplit(target).path.endswith(".md"):
                    files.append(target)
                else:
                    unlinked.append(target)
                    node = {"t": "Span", "c": [["", [], []], node["c"][1]]}
                    tag = "Span"
        if tag == "Note":
            # Its text is styled as a story of its own, bearing on nothing around.
            return {
                k: walk(v, frozenset(), tag)[0] for k, v in node.items()
            }, frozenset()
        if tag == "Image":
            # pandoc writes its alt text as the descr attribute, not as runs.
            return {k: walk(v, around, tag)[0] for k, v in node.items()}, frozenset()
        own = frozenset({tag}) if tag is not None and styled(tag, node) else frozenset()
        enclosing = within if tag is None else tag
        pairs = {
            key: walk(value, around | own, enclosing) for key, value in node.items()
        }
        node = {key: n for key, (n, _) in pairs.items()}
        held = frozenset().union(*(h for _, h in pairs.values()))
        if tag == "CodeBlock":
            (identifier, _, attributes), code = node["c"]
            node["c"] = [[identifier, [], attributes], code]
        elif character_styles and tag in STYLES and not (around | held) - BESIDE[tag]:
            attr = ["", [], [["custom-style", STYLES[tag]]]]
            node = {"t": "Span", "c": [attr, node["c"]]}
        elif tag in RAW and dropped(*node["c"]):
            refused.append(tuple(node["c"]))
        elif tag == "Span" and own:
            style = custom_style(node)
            outstyled.extend((style, inner) for inner in sorted(held & OUTSTYLED))
        elif tag == "Div" and (style := custom_style(node)) is not None:
            if within is not None:
                misplaced.append((style, "inside", within))
            blocks = {block["t"] for block in node["c"][1]} - {"Para"}
            misplaced.extend((style, "holding", block) for block in sorted(blocks))
        return node, own | held

    document = walk(document, frozenset(), None)[0]
    return (
        document,
        refused,
        [target for target in targets if target[1:] not in ids],
        outstyled,
        misplaced,
        unlinked,
        files,
    )
