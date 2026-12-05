"""Where an EPUB's paragraphs begin on the lines of its pages' text, and their numbers. An EPUB's
XHTML marks each paragraph, heading, item of a list and table cell as a block, and PyMuPDF lays
each block out from a new line, except that it may set a table's cells on one line. A line begins
a block where its text, white space aside, starts at a block's start in the spine's text: the line
is found there by its own text, so no paragraph is inferred from the layout, and a line that
cannot be found is left unmarked. Where a block begins inside a line, the line is cut there: the
text before ends a line, and the block begins one of its own, whether or not white space
separates them. The cuts are Numbers.cuts, which page_text takes, so that every reader of a page's
lines sees the same lines. The layout draws a list's marker, such as a bullet, that the XHTML does
not hold, so a line whose first short word cannot be found is looked for again without it. A block
that begins with a picture, as a block that holds only a picture does, has no text to find at its
start: a line of only picture marks begins one where the markup has such a block, at the place in
the text the line before ends. A picture begins a block when a line break, the block's end or
another picture follows it before any text. A picture inside a paragraph's text, such as a
figurine the layout draws on a line of its own or prints again at a page's end, begins none.

A line that continues a block, and is found where the line before it ends, has white space between
the two lines in the markup or has none: the layout breaks a line after a dash, or an ellipsis,
that the markup sets with no space. Numbers.spaced says which, for every such line but one that
begins with a picture's mark: white space before a picture and after it fall on the same offset of
the text.

Each page numbers the blocks that begin on it from 1, in order: the numbers doc_text shows and a
copy of a paragraph names. The numbers depend only on the book file and PyMuPDF's layout of it:
known pieces and the range of pages asked for do not change them."""

import bisect
import collections
import functools
import re
import zipfile
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from posixpath import dirname, join, normpath
from typing import NamedTuple
from urllib.parse import unquote

import pymupdf

from pgnify.doc_tools import MARK, SOFT_HYPHEN, _lines, cut_text, page_text, picture_id

# Elements a browser lays out as blocks, each from a new line, by default.
BLOCKS = frozenset(
    {
        *("address", "article", "aside", "blockquote", "body", "caption", "dd", "div", "dl"),
        *("dt", "figcaption", "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header"),
        *("hr", "li", "nav", "ol", "p", "pre", "section", "table", "td", "th", "tr", "ul"),
    }
)
HIDDEN = frozenset({"head", "script", "style", "title"})
# Elements that draw a picture: an image, and the image an SVG holds.
PICTURES = frozenset({"img", "image"})
# The attributes that name the file of a picture.
SOURCES = frozenset({"src", "href", "xlink:href"})
SPACE = re.compile(r"\s+")
# How far ahead in the spine's text a line is looked for, in characters: a short line only near
# where the line before it ended, so that the same few characters later on are not taken for it.
SHORT, NEAR, FAR = 12, 400, 20_000
# The longest first word of a line that may be a list's marker, as "•" or "12.".
MARKER = 3
# A line that holds nothing but the marks of pictures.
ONLY_PICTURES = re.compile(rf"\s*(?:{MARK.pattern}\s*)+")


class Continued(NamedTuple):
    """A paragraph by its number and the page it began on."""

    number: int
    page: int


class Numbers(NamedTuple):
    """The paragraphs of one page: lines, each line that begins a block, counted from 0, with its
    number; first, the index of the page's first line that is not blank; continues, where that
    line begins no block, the number and page of the last block that began before the page, or
    None; cuts, the lines of the layout, counted from 0, that are cut where a block begins
    inside them, each with the offsets in its text of the cuts; and spaced, for the lines the
    module's docstring names, whether white space stands between the line and the one before it in
    the markup. lines, first, continues and spaced index the lines after the cuts."""

    lines: dict[int, int]
    first: int | None
    continues: Continued | None
    cuts: dict[int, tuple[int, ...]]
    spaced: dict[int, bool]


class Layout(NamedTuple):
    """An EPUB's pages, as paragraph_numbers gives them, and the page and paragraph number of
    each of _markup's anchors."""

    pages: dict[int, Numbers]
    anchors: dict[str, tuple[int, int]]


def page_cuts(path: str) -> dict[int, dict[int, tuple[int, ...]]]:
    """For each page of the EPUB at path, counting from 1, Numbers.cuts, for page_text; empty for
    a PDF, and if the markup cannot be read."""
    if Path(path).suffix.lower() != ".epub":
        return {}
    return {page: numbers.cuts for page, numbers in paragraph_numbers(path).items()}


def page_glued(path: str) -> dict[int, frozenset[int]]:
    """For each page of the EPUB at path, counting from 1, the lines, after the cuts, that the
    markup sets with no white space after the line before; empty for a PDF, and if the markup
    cannot be read."""
    if Path(path).suffix.lower() != ".epub":
        return {}
    return {
        page: frozenset(index for index, spaced in numbers.spaced.items() if not spaced)
        for page, numbers in paragraph_numbers(path).items()
    }


def paragraph_numbers(path: str) -> dict[int, Numbers]:
    """For each page of the EPUB at path, counting from 1, the numbers of its paragraphs, as
    Numbers gives them; empty if the markup cannot be read."""
    return _layout(path).pages


def paragraph_at(path: str, link: str, page: int) -> int | None:
    """The number of the paragraph on page that link names: a file of the EPUB, or a file, "#" and
    an id. None if it names none there."""
    found = _layout(path).anchors.get(unquote(link))
    return found[1] if found and found[0] == page else None


def _layout(path: str) -> Layout:
    file = Path(path).resolve()
    stat = file.stat()
    return _numbers(str(file), stat.st_mtime_ns, stat.st_size)


@functools.lru_cache(maxsize=4)
def _numbers(path: str, _mtime: int, _size: int) -> Layout:
    """paragraph_numbers and the anchors, kept for the file as it was when last changed."""
    try:
        text, starts, led, pictures, seen, anchors, spaces = _markup(path)
    except (KeyError, zipfile.BadZipFile):
        return Layout({}, {})
    found: dict[int, Numbers] = {}
    position = 0
    # Where each block that begins with a picture stands, with the picture's id.
    standing: dict[int, list[str | None]] = collections.defaultdict(list)
    for at, identifier in pictures:
        standing[at].append(identifier)
    ordered = sorted(starts)
    placed: dict[int, tuple[int, int]] = {}
    current: Continued | None = None
    # Where the line before ended in the spine's text, if it was found, across pages.
    ended: int | None = None
    with pymupdf.open(path) as doc:
        for page in doc:
            begun: set[int] = set()
            # For each line of text that begins a block, where the block begins in the spine's text.
            begins: dict[int, int] = {}
            spaced: dict[int, bool] = {}
            lines = _lines(page_text(page))
            # The lines of the layout that are cut, by their index before any cut, and how many
            # lines the cuts so far have made.
            cut: dict[int, tuple[int, ...]] = {}
            added = 0
            index = 0
            while index < len(lines):
                line = lines[index]
                if ONLY_PICTURES.fullmatch(line):
                    end = index
                    while end < len(lines) and ONLY_PICTURES.fullmatch(lines[end]):
                        end += 1
                    begun.update(_blocks_among(lines[index:end], standing[position], index, seen))
                    index = end
                    ended = None
                    continue
                parts = [line]
                if (at := _find(text, line, position)) is None:
                    # A blank line leaves the lines around it adjacent, as copies joins them.
                    if line.replace(SOFT_HYPHEN, "").strip():
                        ended = None
                else:
                    inside = _inside(ordered, at)
                    if cuts := _cuts(line, at, inside, led):
                        parts = cut_text(line, cuts)
                        lines[index : index + 1] = parts
                        cut[index - added] = tuple(cuts)
                        added += len(parts) - 1
                        # Each part after the first begins where a block does.
                        begun.update(range(index + 1, index + len(parts)))
                        begins.update(
                            zip(range(index + 1, index + len(parts)), inside, strict=True)
                        )
                    if at[0] in starts:
                        begun.add(index)
                        begins[index] = at[0]
                    elif ended == at[0] and not MARK.match(line.lstrip()):
                        spaced[index] = at[0] in spaces
                    position = ended = at[1]
                index += len(parts)
            first = next(
                (i for i, line in enumerate(lines) if line.replace(SOFT_HYPHEN, "").strip()), None
            )
            continues = current if first is not None and first not in begun else None
            if begun:
                current = Continued(len(begun), page.number + 1)
            numbered = {index: number for number, index in enumerate(sorted(begun), start=1)}
            found[page.number + 1] = Numbers(numbered, first, continues, cut, spaced)
            for index, start in begins.items():
                placed[start] = (page.number + 1, numbered[index])
    return Layout(found, {name: placed[at] for name, at in anchors.items() if at in placed})


def _inside(ordered: list[int], at: tuple[int, int]) -> list[int]:
    """Where in the spine's text blocks begin inside a line found from at[0] to at[1], not at its
    start. ordered has where the blocks begin, in order."""
    return ordered[bisect.bisect_right(ordered, at[0]) : bisect.bisect_left(ordered, at[1])]


def _cuts(line: str, at: tuple[int, int], inside: list[int], led: set[int]) -> list[int]:
    """The offset in the line, found in the spine's text from at[0] to at[1], of each place in
    inside where a block begins. A block that a picture leads begins at the picture's mark, if
    that stands just before its text, white space aside."""
    if not inside:
        return []
    marked = {i for found in MARK.finditer(line) for i in range(found.start(), found.end())}
    # Where each character that the spine's text holds stands in the line.
    places = [
        i
        for i, char in enumerate(line)
        if i not in marked and not char.isspace() and char != SOFT_HYPHEN
    ]
    # A list marker the layout draws and the spine's text lacks comes first.
    skipped = len(places) - (at[1] - at[0])
    marks = {found.end(): found.start() for found in MARK.finditer(line)}
    offsets = []
    for start in inside:
        offset = places[skipped + start - at[0]]
        if start in led:
            offset = marks.get(len(line[:offset].rstrip()), offset)
        offsets.append(offset)
    return offsets


def _blocks_among(
    lines: list[str], here: list[str | None], first: int, seen: set[str]
) -> list[int]:
    """The indexes, counting from first, of those among the lines of pictures that stand together
    where the blocks that begin with the pictures of the ids here stand, which are used up. A line
    is a block's if one of its pictures is that of a block there. A block whose picture no line
    has, as PyMuPDF draws an SVG, is the last line with a picture that the book's markup does not
    hold, or the last line left. seen has the ids of the pictures the markup holds."""
    ids = [MARK.findall(line) for line in lines]
    found = [at for at, picture in enumerate(ids) if any(i in here for i in picture)]
    found = found[max(0, len(found) - len(here)) :]
    for at in found:
        here.remove(next(i for i in ids[at] if i in here))
    # The blocks left take the last lines with a picture the markup does not hold, then the last
    # of the other lines.
    unheld = [at for at, picture in enumerate(ids) if not any(i in seen for i in picture)]
    for candidates in (unheld, range(len(lines))):
        left = [at for at in candidates if at not in found]
        while here and left:
            found.append(left.pop())
            here.pop()
    return sorted(first + at for at in found)


def _find(text: str, line: str, position: int) -> tuple[int, int] | None:
    """Where the line's text, white space aside, is found in the spine's text from position on,
    as its start and end, or None."""
    plain = MARK.sub("", line)
    first, _, rest = plain.strip().partition(" ")
    for tried in [plain] + ([rest] if rest and len(first) <= MARKER else []):
        chars = SPACE.sub("", tried.replace(SOFT_HYPHEN, ""))
        if not chars:
            return None
        ahead = NEAR if len(chars) < SHORT else FAR
        start = text.find(chars, position, position + ahead + len(chars))
        if start >= 0:
            return start, start + len(chars)
    return None


class Markup(NamedTuple):
    """What an EPUB's markup says of its paragraphs."""

    text: str
    starts: set[int]
    led: set[int]
    pictures: list[tuple[int, str | None]]
    seen: set[str]
    anchors: dict[str, int]
    spaces: set[int]


def _markup(path: str) -> Markup:
    """The spine's text, without white space; where in it each block's text begins; which of those
    blocks a picture leads, standing before its text in the block; in order, where each block that
    begins with a picture stands, which is where the text after it begins, with the picture's id
    as page_text gives it, when the picture is in the book; the ids of all the pictures of the
    markup; where each spine file's first block and each id's block begin, as "file" and
    "file#id"; and the offsets in the text before which white space stood in the markup."""
    with zipfile.ZipFile(path) as book:
        container = book.read("META-INF/container.xml").decode("utf-8", errors="replace")
        if (package := re.search(r'full-path="([^"]+)"', container)) is None:
            raise KeyError("META-INF/container.xml names no package")
        opf = book.read(package[1]).decode("utf-8", errors="replace")
        items = {}
        for tag in re.findall(r"<item\b[^>]*>", opf):
            ident, href = re.search(r'\bid="([^"]+)"', tag), re.search(r'\bhref="([^"]+)"', tag)
            if ident and href:
                items[ident[1]] = href[1]
        text: list[str] = []
        starts: set[int] = set()
        led: set[int] = set()
        pictures: list[tuple[int, str | None]] = []
        seen: set[str] = set()
        anchors: dict[str, int] = {}
        spaces: set[int] = set()
        size = 0
        for idref in re.findall(r'<itemref\b[^>]*\bidref="([^"]+)"', opf):
            if idref not in items:
                continue
            name = normpath(join(dirname(package[1]), items[idref]))
            blocks = _Blocks(functools.partial(_identifier, book, dirname(name)))
            blocks.feed(book.read(name).decode("utf-8", errors="replace"))
            blocks.close()
            starts |= {size + start for start in blocks.starts}
            led |= {size + start for start in blocks.led}
            pictures += [(size + at, identifier) for at, identifier in blocks.pictures]
            seen |= blocks.seen
            spaces |= {size + at for at in blocks.spaces}
            if blocks.starts:
                anchors[name] = size + min(blocks.starts)
            anchors |= {f"{name}#{ident}": size + at for ident, at in blocks.ids.items()}
            text += blocks.text
            size += blocks.size
    return Markup("".join(text), starts, led, pictures, seen, anchors, spaces)


def _identifier(book: zipfile.ZipFile, folder: str, source: str) -> str | None:
    """The id of the picture the markup names by source, in a document in folder, as page_text
    gives it, or None if the book has no such file."""
    try:
        data = book.read(normpath(join(folder, unquote(source.split("#")[0]))))
    except KeyError:
        return None
    return picture_id(data)


class _Blocks(HTMLParser):
    """An XHTML document's text, without white space, the offsets where a block's text begins, the
    offsets among them where a picture stands before the block's text, and the offsets where a
    block that begins with a picture stands: one that a line break, the block's end or another
    picture follows before any text. ids gives, for each element's id, where its block begins, or
    the next block if the element holds no text; an id inside a block's text has none. spaces holds
    the offsets in the text before which the markup had white space."""

    def __init__(self, identify: Callable[[str], str | None]) -> None:
        super().__init__(convert_charrefs=True)
        self.identify = identify
        self.text: list[str] = []
        self.size = 0
        self.starts: set[int] = set()
        self.led: set[int] = set()
        self.pictures: list[tuple[int, str | None]] = []
        self.seen: set[str] = set()
        self.ids: dict[str, int] = {}
        self.spaces: set[int] = set()
        # The ids met since the last text, which name the block that begins with the next.
        self.waiting: list[str] = []
        # Whether a block has opened or closed since the last text.
        self.opened = True
        self.hidden = 0
        # Whether the open block has begun with a picture.
        self.pictured = False
        # That picture's place and id, until text, a line break, the block's end or another
        # picture says whether it begins the block.
        self.pending: tuple[int, str | None] | None = None

    def close(self) -> None:
        super().close()
        self._end_block()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in HIDDEN:
            self.hidden += 1
        elif tag in BLOCKS:
            self._end_block()
        elif tag in PICTURES:
            self._picture(attrs)
        elif tag == "br":
            self._begin_block()
            self.spaces.add(self.size)
        if not self.hidden and (ident := dict(attrs).get("id")):
            self.waiting.append(ident)

    def handle_endtag(self, tag: str) -> None:
        if tag in HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        elif tag in BLOCKS:
            self._end_block()

    def handle_data(self, data: str) -> None:
        if self.hidden:
            return
        words = SPACE.split(data.replace(SOFT_HYPHEN, ""))
        at = self.size
        for word in words[:-1]:
            at += len(word)
            self.spaces.add(at)
        chars = "".join(words)
        if not chars:
            return
        if self.opened:
            self.starts.add(self.size)
            for ident in self.waiting:
                self.ids.setdefault(ident, self.size)
            self.opened = False
            if self.pending is not None:
                self.led.add(self.size)
        # A picture before text is part of the block's text.
        self.pending = None
        self.waiting.clear()
        self.text.append(chars)
        self.size += len(chars)

    def _begin_block(self) -> None:
        """A picture that begins the block, if one is waiting, is the block's own."""
        if self.pending is not None:
            self.pictures.append(self.pending)
            self.pending = None

    def _end_block(self) -> None:
        self._begin_block()
        self.opened, self.pictured = True, False

    def _picture(self, attrs: list[tuple[str, str | None]]) -> None:
        if self.hidden:
            return
        source = next((value for name, value in attrs if name in SOURCES and value), None)
        identifier = self.identify(source) if source else None
        if identifier:
            self.seen.add(identifier)
        # A picture in a block that already holds text is part of that block.
        if not self.opened:
            return
        if self.pictured:
            self._begin_block()
        else:
            self.pictured, self.pending = True, (self.size, identifier)
