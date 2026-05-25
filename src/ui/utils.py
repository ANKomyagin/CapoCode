import re

from pylatexenc.latex2text import LatexNodes2Text

_CONVERTER = LatexNodes2Text()

_LATEX_PATTERNS = [
    re.compile(r"\$\$(.+?)\$\$", re.DOTALL),
    re.compile(r"\\\[(.+?)\\\]", re.DOTALL),
    re.compile(r"\\\((.+?)\\\)", re.DOTALL),
    re.compile(r"(?<!\$)\$(?!\$)([^\$\n]+?)\$(?!\$)"),
]


def _convert_latex_fragment(latex: str) -> str:
    try:
        return _CONVERTER.latex_to_text(latex)
    except Exception:
        return latex


def _looks_like_markdown(text: str) -> bool:
    return bool(re.search(r"^#|\*\*|```|\[.+\]\(|^\s*[-*]\s", text, re.MULTILINE))


def latex_to_unicode(text: str) -> str:
    """Конвертирует LaTeX-формулы в Unicode для отображения в терминале."""
    if not text:
        return text

    result = text
    for pattern in _LATEX_PATTERNS:
        result = pattern.sub(lambda m: _convert_latex_fragment(m.group(1)), result)

    if result == text and "\\" in text and not _looks_like_markdown(text):
        try:
            return _CONVERTER.latex_to_text(text)
        except Exception:
            pass

    return result
