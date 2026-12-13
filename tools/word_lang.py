"""Which of w:lang's attributes a language tag sets, as pandoc sets a document's."""


def attribute(tag: str) -> str:
    """The w:lang attribute pandoc 3.1.11's DOCX writer gives a document in `tag`.

    w:eastAsia for zh, jp and ko, w:bidi for he and ar, else w:val, by the tag's
    language subtag. pandoc tests jp, not Japanese's ja, so ja takes w:val.
    """
    language = tag.partition("-")[0].lower()
    if language in ("zh", "jp", "ko"):
        return "eastAsia"
    if language in ("he", "ar"):
        return "bidi"
    return "val"
