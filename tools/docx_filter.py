"""The changes tools/docx-render makes to pandoc's JSON AST before the DOCX writer.

Code blocks lose their classes, so pandoc highlights none and the template's Source Code
style alone sets them. Under --character-styles, Strong and Emph become spans styled
Strong and Emphasis; pandoc gives a run only its innermost character style, so either
stays direct formatting beside a link, code or another styled span, the Strong taking
the style where bold and italic meet, as Word fakes a direct bold the face lacks, and a
note is styled apart from the text around its reference. Raw markup the writer drops
without a warning, any but openxml, is refused, but for html holding only comments and
whitespace.
"""

import re

STYLES = {"Strong": "Strong", "Emph": "Emphasis"}
# The inlines pandoc's DOCX writer gives a character style of their own.
STYLED = {"Strong", "Emph", "Link", "Code"}
# The styled inlines each may sit inside or around and still take its style.
BESIDE = {"Strong": frozenset({"Emph"}), "Emph": frozenset()}
RAW = {"RawBlock", "RawInline"}
# An HTML comment, ended as HTML5 and pandoc's reader end it, so <!--> and <!---> are
# whole comments and --!> ends one.
COMMENT = re.compile(r"<!--(?:-?>|.*?--!?>)", re.DOTALL)


def styled(tag, node):
    """Whether the element `node`, tagged `tag`, carries a character style."""
    if tag == "Span":
        return any(key == "custom-style" for key, _ in node["c"][0][2])
    return tag in STYLED


def dropped(raw_format, text):
    """Whether the DOCX writer drops raw `text` of `raw_format` that shows something."""
    comment = raw_format == "html" and not COMMENT.sub("", text).strip()
    return raw_format != "openxml" and not comment


def transform(document, character_styles):
    """Return `document` as the writer is to have it, and the raw markup it drops.

    The raw markup is checked last at each element, so it is what the writer is handed.
    """
    refused = []

    def walk(node, around):
        """`node` transformed, and the tag of each styled inline it is or holds.

        `around` holds the tag of each styled inline enclosing it. A dict is an element
        only where its "t" is a string, since metadata maps are keyed by the document's
        own names.
        """
        if isinstance(node, list):
            pairs = [walk(item, around) for item in node]
            return [n for n, _ in pairs], frozenset().union(*(h for _, h in pairs))
        if not isinstance(node, dict):
            return node, frozenset()
        tag = node.get("t")
        if not isinstance(tag, str):
            tag = None
        if tag == "Note":
            # Its text is styled as a story of its own, bearing on nothing around.
            return {k: walk(v, frozenset())[0] for k, v in node.items()}, frozenset()
        own = frozenset({tag}) if tag is not None and styled(tag, node) else frozenset()
        pairs = {key: walk(value, around | own) for key, value in node.items()}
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
        return node, own | held

    return walk(document, frozenset())[0], refused
