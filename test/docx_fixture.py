"""The parts of a Word template, and of pandoc's DOCX, that tools/docx-finish reads.

Each builder gives the smallest part carrying what the finisher needs, its namespaces
declared, as text keyed by its package path, except ``template()``, which gives a whole
template that pandoc reads as its reference document.
"""

from __future__ import annotations

import io
import os
import pathlib
import struct
import zipfile
import zlib

GLOSSARY = "word/glossary/document.xml"
GLOSSARY_RELS = "word/glossary/_rels/document.xml.rels"

# The namespaces a WordprocessingML part's root declares, those pandoc's document
# declares that the parts here use.
NAMESPACES = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"'
)
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml"
RELATIONSHIPS = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"


def png() -> bytes:
    """A one-pixel PNG, which any reader decodes."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\x00\x00"))
        + chunk(b"IEND", b"")
    )


LOGO = png()
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"/>'

# A git-lfs pointer, as a checkout holds in place of a file whose content was never
# fetched, which tools/docx-render refuses as an image.
LFS = (
    b"version https://git-lfs.github.com/spec/v1\n"
    b"oid sha256:0000000000000000000000000000000000000000000000000000000000000000\n"
    b"size 1234\n"
)

LOGO_P = (
    '<w:p><w:r><w:drawing><wp:inline><wp:docPr id="1" name="logo"/>'
    '<pic:cNvPr id="1" name="logo"/><a:blip r:embed="rId1"/>'
    "</wp:inline></w:drawing></w:r></w:p>"
)


def svg_blip(embed: str) -> str:
    return (
        '<asvg:svgBlip xmlns:asvg="http://schemas.microsoft.com/office/drawing/2016/'
        f'SVG/main" r:embed="{embed}"/>'
    )


# The PNG's blip holding the SVG Word draws in its place, as a template's logo may.
SVG_LOGO_P = LOGO_P.replace(
    '<a:blip r:embed="rId1"/>',
    '<a:blip r:embed="rId1"><a:extLst>'
    '<a:ext uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}">'
    f"{svg_blip('rId2')}</a:ext></a:extLst></a:blip>",
)


CORE_STORE = "{6C3C8BC8-F283-45AE-878A-BAB7291924A1}"
DC = "http://purl.org/dc/elements/1.1/"
CP = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"


def data_binding(prop: str) -> str:
    """A control's binding to the core property `prop`, as Word writes one."""
    ns = "ns1" if prop == "category" else "ns0"
    return (
        f"<w:dataBinding w:prefixMappings=\"xmlns:ns0='{DC}' xmlns:ns1='{CP}'\" "
        f'w:xpath="/ns1:coreProperties[1]/{ns}:{prop}[1]" '
        f'w:storeItemID="{CORE_STORE}"/>'
    )


def control(style: str, prop: str, text: str, placeholder: bool = False) -> str:
    """A paragraph styled `style` holding a control bound to the core property `prop`.

    A placeholder control shows its text as Word shows a template's, in the placeholder
    state and style.
    """
    shown = "<w:showingPlcHdr/>" if placeholder else ""
    rpr = '<w:rPr><w:rStyle w:val="PlaceholderText"/></w:rPr>' if placeholder else ""
    return (
        f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr><w:sdt><w:sdtPr>'
        f'<w:alias w:val="{prop.capitalize()}"/>{shown}{data_binding(prop)}</w:sdtPr>'
        f'<w:sdtContent><w:r>{rpr}<w:t xml:space="preserve">{text}</w:t></w:r>'
        "</w:sdtContent></w:sdt></w:p>"
    )


RULE_P = '<w:p><w:pPr><w:pBdr><w:bottom w:val="single"/></w:pBdr></w:pPr></w:p>'
META_P = (
    '<w:p><w:pPr><w:pStyle w:val="Meta"/></w:pPr><w:r><w:t>Version </w:t></w:r></w:p>'
)
SECT_P = (
    '<w:p><w:pPr><w:sectPr><w:pgSz w:w="11906"/><w:titlePg/></w:sectPr></w:pPr></w:p>'
)

PARAS = {
    "logo": LOGO_P,
    "kicker": control("Label", "category", "[Category]", placeholder=True),
    "title": control("Title", "title", "[Title]", placeholder=True),
    "subtitle": control("Subtitle", "subject", "[Subject]", placeholder=True),
    "rule": RULE_P,
    "meta": META_P,
    "sect": SECT_P,
}


def cover_part(body: str, gallery: str = "coverPg") -> str:
    return (
        f'<w:docPart><w:docPartPr><w:category><w:gallery w:val="{gallery}"/>'
        f"</w:category></w:docPartPr><w:docPartBody>{body}</w:docPartBody>"
        "</w:docPart>"
    )


def template_parts(parts: list[str] | None = None, **paras: str) -> dict:
    """A template whose glossary holds `parts`, by default one cover of `paras`."""
    if parts is None:
        body = "".join({**PARAS, **paras}.values())
        parts = [cover_part(body)]
    return {
        "[Content_Types].xml": (
            f'<Types xmlns="{TYPES}"><Default Extension="png" ContentType="image/png"/>'
            '<Default Extension="svg" ContentType="image/svg+xml"/></Types>'
        ),
        "word/document.xml": (
            f"<w:document {NAMESPACES}><w:body><w:p/></w:body></w:document>"
        ),
        GLOSSARY: (
            f"<w:glossaryDocument {NAMESPACES}><w:docParts>{''.join(parts)}"
            "</w:docParts></w:glossaryDocument>"
        ),
        GLOSSARY_RELS: relationships(
            ("image", "../media/image1.png"), ("image", "../media/image2.svg")
        ),
        "word/media/image1.png": LOGO,
        "word/media/image2.svg": SVG,
    }


# No pgNumType, so its pages number on from the cover's.
SECT_BODY = '<w:sectPr><w:headerReference r:id="rId5" w:type="default"/></w:sectPr>'

H1 = '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>C</w:t></w:r></w:p>'
H2 = '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr></w:p>'


def titled(body: str) -> str:
    """pandoc's title block and table of contents, then `body` and the section."""
    return (
        '<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t>T</w:t></w:r></w:p>'
        f"<w:sdt><w:sdtContent>TOC</w:sdtContent></w:sdt>{body}{SECT_BODY}"
    )


# One of each shape the numPr has to be placed into: after keepNext, keepLines and
# pageBreakBefore, at the head of a pPr that opens on something later, and into a style
# with no pPr at all. Heading1 is the one left unnumbered.
STYLES = {
    "Heading1": (
        '<w:style w:styleId="Heading1" w:type="paragraph"><w:name w:val="heading 1"/>'
        "<w:pPr><w:keepNext/><w:pBdr><w:bottom/></w:pBdr></w:pPr></w:style>"
    ),
    "Heading2": (
        '<w:style w:styleId="Heading2" w:type="paragraph"><w:name w:val="heading 2"/>'
        '<w:pPr><w:spacing w:before="0"/></w:pPr></w:style>'
    ),
    "Heading3": (
        '<w:style w:styleId="Heading3" w:type="paragraph"><w:name w:val="heading 3"/>'
        "<w:rPr><w:b/></w:rPr></w:style>"
    ),
    "Heading1NewPage": (
        '<w:style w:type="paragraph" w:styleId="Heading1NewPage">'
        '<w:basedOn w:val="Heading1"/><w:pPr><w:keepNext /><w:keepLines/>'
        "<w:pageBreakBefore/>"
        '<w:outlineLvl w:val="0"/></w:pPr></w:style>'
    ),
}


def styles_xml(**styles: str) -> str:
    return f"<w:styles {NAMESPACES}>{''.join({**STYLES, **styles}.values())}</w:styles>"


def lvl(n: int, style: str) -> str:
    return f'<w:lvl w:ilvl="{n}"><w:pStyle w:val="{style}"/></w:lvl>'


def numbering_xml(link: str = "HeadingNumbers", levels: str | None = None) -> str:
    """A bullet list first, so the heading list is not simply the first one."""
    if levels is None:
        levels = lvl(0, "Heading1") + lvl(1, "Heading2") + lvl(2, "Heading3")
    return (
        f'<w:numbering {NAMESPACES}><w:abstractNum w:abstractNumId="0">'
        '<w:lvl w:ilvl="0"/>'
        '</w:abstractNum><w:abstractNum w:abstractNumId="2">'
        f'<w:styleLink w:val="{link}" />{levels}</w:abstractNum>'
        '<w:num w:numId="1"><w:abstractNumId w:val="0" /></w:num>'
        '<w:num w:numId="3"><w:abstractNumId w:val="2" /></w:num></w:numbering>'
    )


def field(instr: str, shown: str) -> str:
    return (
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText '
        f'xml:space="preserve"> {instr} </w:instrText></w:r>'
        f'<w:r><w:fldChar w:fldCharType="separate"/></w:r>{shown}'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    )


def shown(text: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'


def header_xml(title: str | None = None) -> str:
    """A header naming the company, then, after a tab, the title."""
    if title is None:
        title = field('DOCPROPERTY "Title"', shown("Title"))
    company = field('DOCPROPERTY "Company"', shown("Example Ltd"))
    return f"<w:hdr {NAMESPACES}><w:p>{company}<w:r><w:tab/></w:r>{title}</w:p></w:hdr>"


# The core properties as pandoc writes them where its metadata names no author: an empty
# dc:creator, after the title.
CORE_XML = (
    f'<cp:coreProperties xmlns:cp="{CP}" xmlns:dc="{DC}" '
    'xmlns:dcterms="http://purl.org/dc/terms/" '
    'xmlns:dcmitype="http://purl.org/dc/dcmitype/" '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
    "<dc:title>T</dc:title><dc:creator /><cp:keywords />"
    '<dcterms:created xsi:type="dcterms:W3CDTF">2026-09-04T00:00:00Z</dcterms:created>'
    '<dcterms:modified xsi:type="dcterms:W3CDTF">2026-09-04T00:00:00Z'
    "</dcterms:modified></cp:coreProperties>"
)


def output_parts(
    body: str | None = None,
    styles: str | None = None,
    numbering: str | None = None,
    header: str | None = None,
    core: str | None = None,
) -> dict:
    """What pandoc writes: a title block, the TOC control, the body section."""
    if body is None:
        body = titled(H1 + H2)
    return {
        "[Content_Types].xml": f'<Types xmlns="{TYPES}"></Types>',
        "word/document.xml": (
            f"<w:document {NAMESPACES}><w:body>{body}</w:body></w:document>"
        ),
        "word/_rels/document.xml.rels": relationships(),
        "word/styles.xml": styles or styles_xml(),
        "word/numbering.xml": numbering or numbering_xml(),
        "word/header1.xml": header or header_xml(),
        "docProps/core.xml": core or CORE_XML,
    }


# A logo as Word lays one out, so the cover in the finished document is one Word draws.
DRAWING_LOGO_P = (
    '<w:p><w:r><w:drawing><wp:inline><wp:extent cx="914400" cy="228600"/>'
    '<wp:docPr id="1" name="logo"/><a:graphic>'
    '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
    '<pic:pic><pic:nvPicPr><pic:cNvPr id="1" name="logo"/><pic:cNvPicPr/>'
    '</pic:nvPicPr><pic:blipFill><a:blip r:embed="rId1"/><a:stretch><a:fillRect/>'
    '</a:stretch></pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/>'
    '<a:ext cx="914400" cy="228600"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/>'
    "</a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline>"
    "</w:drawing></w:r></w:p>"
)


def paragraph_style(style_id: str, name: str, extra: str = "") -> str:
    return (
        f'<w:style w:type="paragraph" w:styleId="{style_id}">'
        f'<w:name w:val="{name}"/>{extra}</w:style>'
    )


def relationships(*targets: tuple[str, str]) -> str:
    """A relationships part, numbering each (type, target) from rId1."""
    rels = "".join(
        f'<Relationship Id="rId{n}" Type="{OFFICE}/{kind}" Target="{target}"/>'
        for n, (kind, target) in enumerate(targets, 1)
    )
    return f'<Relationships xmlns="{RELATIONSHIPS}">{rels}</Relationships>'


# The styles a template adds to those pandoc reads: those tools/docx-finish needs, and
# TableNormal, which pandoc's default Table style is based on but its reference
# document leaves out.
TEMPLATE_STYLES = {
    "TableNormal": (
        '<w:style w:type="table" w:default="1" w:styleId="TableNormal">'
        '<w:name w:val="Normal Table"/></w:style>'
    ),
    "Heading1NewPage": paragraph_style(
        "Heading1NewPage",
        "Heading 1 New Page",
        '<w:basedOn w:val="Heading1"/><w:pPr><w:pageBreakBefore/></w:pPr>',
    ),
    "Label": paragraph_style("Label", "Label"),
    "Meta": paragraph_style("Meta", "Meta"),
    "HeadingNumbers": (
        '<w:style w:type="numbering" w:styleId="HeadingNumbers">'
        '<w:name w:val="Heading Numbers"/><w:pPr><w:numPr><w:numId w:val="7"/>'
        "</w:numPr></w:pPr></w:style>"
    ),
    **{
        style_id: paragraph_style(
            style_id,
            name,
            f'<w:pPr><w:numPr><w:ilvl w:val="{ilvl}"/><w:numId w:val="{num_id}"/>'
            "</w:numPr></w:pPr>",
        )
        for style_id, name, ilvl, num_id in (
            ("ListBullet", "List Bullet", 0, 2),
            ("ListBullet2", "List Bullet 2", 1, 2),
            ("ListNumber", "List Number", 0, 3),
        )
    },
}
# The lists the list styles take: bullets, and numbers that read "1." then "1.1.".
LISTS = "".join(
    f'<w:abstractNum w:abstractNumId="{abstract_id}">'
    + "".join(
        f'<w:lvl w:ilvl="{n}"><w:start w:val="1"/><w:numFmt w:val="{kind}"/>'
        f'<w:lvlText w:val="{text}"/><w:pPr><w:ind w:left="{360 * (n + 1)}" '
        'w:hanging="240"/></w:pPr></w:lvl>'
        for n, text in enumerate(texts)
    )
    + "</w:abstractNum>"
    for abstract_id, kind, texts in (
        (1, "bullet", ("•", "·")),
        (2, "decimal", ("%1.", "%1.%2.")),
    )
)


def template(styles: str) -> dict:
    """A whole Word template holding all tools/docx-finish needs, as pandoc reads it.

    Its styles are `styles`, a styles part holding those pandoc reads, such as its
    default reference document's, with TEMPLATE_STYLES added, and its font table
    declares the one face those name, Consolas, for pandoc's code. Its numbering numbers
    Heading1 and Heading2, and gives the list styles their bullets and numbers, and its
    header shows the Title property, its field storing no result, as a template's may.
    """
    styles = styles.replace(
        "</w:styles>", "".join(TEMPLATE_STYLES.values()) + "</w:styles>"
    )
    levels = "".join(
        f'<w:lvl w:ilvl="{n}"><w:start w:val="1"/><w:numFmt w:val="decimal"/>'
        f'<w:pStyle w:val="{style}"/><w:lvlText w:val="{text}"/></w:lvl>'
        for n, (style, text) in enumerate((("Heading1", "%1."), ("Heading2", "%1.%2.")))
    )
    title = field('DOCPROPERTY "Title"', "")
    cover = cover_part("".join({**PARAS, "logo": DRAWING_LOGO_P}.values()))
    xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    overrides = {
        "/word/document.xml": "template.main+xml",
        "/word/styles.xml": "styles+xml",
        "/word/numbering.xml": "numbering+xml",
        "/word/header1.xml": "header+xml",
        "/word/fontTable.xml": "fontTable+xml",
        "/word/glossary/document.xml": "document.glossary+xml",
    }
    return {
        "[Content_Types].xml": (
            f'<Types xmlns="{TYPES}"><Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" '
            'ContentType="application/xml"/><Default Extension="png" '
            'ContentType="image/png"/>'
            + "".join(
                f'<Override PartName="{part}" ContentType="{WORD}.{kind}"/>'
                for part, kind in overrides.items()
            )
            + "</Types>"
        ),
        "_rels/.rels": relationships(("officeDocument", "word/document.xml")),
        "word/_rels/document.xml.rels": relationships(
            ("styles", "styles.xml"),
            ("numbering", "numbering.xml"),
            ("header", "header1.xml"),
            ("glossaryDocument", "glossary/document.xml"),
            ("fontTable", "fontTable.xml"),
        ),
        "word/document.xml": (
            f"{xml}<w:document {NAMESPACES}><w:body><w:p/><w:sectPr>"
            '<w:headerReference w:type="default" r:id="rId3"/></w:sectPr></w:body>'
            "</w:document>"
        ),
        "word/styles.xml": styles,
        "word/numbering.xml": (
            f"{xml}<w:numbering {NAMESPACES}>{LISTS}"
            '<w:abstractNum w:abstractNumId="7">'
            f'<w:styleLink w:val="HeadingNumbers"/>{levels}</w:abstractNum>'
            '<w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>'
            '<w:num w:numId="3"><w:abstractNumId w:val="2"/></w:num>'
            '<w:num w:numId="7"><w:abstractNumId w:val="7"/></w:num></w:numbering>'
        ),
        "word/header1.xml": f"{xml}<w:hdr {NAMESPACES}><w:p>{title}</w:p></w:hdr>",
        "word/fontTable.xml": (
            f'{xml}<w:fonts {NAMESPACES}><w:font w:name="Consolas"/></w:fonts>'
        ),
        GLOSSARY: (
            f"{xml}<w:glossaryDocument {NAMESPACES}><w:docParts>{cover}</w:docParts>"
            "</w:glossaryDocument>"
        ),
        GLOSSARY_RELS: relationships(("image", "../media/image1.png")),
        "word/media/image1.png": LOGO,
    }


def zipped(parts: dict) -> bytes:
    """A .zip holding PARTS, a package path to its content each."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return buffer.getvalue()


def write(path: str | os.PathLike[str], parts: dict) -> None:
    pathlib.Path(path).write_bytes(zipped(parts))
