"""Document tools for the model: plain functions on PyMuPDF, which opens PDF and EPUB alike, each
returning a JSON-serialisable dict. PyMuPDF lays an EPUB out as pages, so an EPUB's page numbers
hold only for this layout."""

import collections
import hashlib
import itertools
import math
import re
from collections.abc import Callable, Collection
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pymupdf

from pgnify import tesseract

if TYPE_CHECKING:
    from pgnify.paragraphs import Numbers

# The most page text one doc_text call gives, in characters, as its docstring says. Claude Code
# saves a tool result longer than about 50,000 characters to a file instead of passing it on,
# and a model with only these tools cannot read that file.
TEXT_LIMIT = 20_000
# The most pages one doc_text call reads by OCR, so that a call's board search and reading, a few
# seconds a page, stay within a minute or so, and none is spent on pages past the text limit.
OCR_PAGES = 10
# The longer side of the picture doc_page shows, in pixels: Anthropic's long-edge limit for older
# models, which scale a page down further, to about 900 by 1,340, and below Claude Code's 2,000;
# newer models, Sonnet 5.5 among them, take it whole. A book's whole page comes out at about 135
# to 220 dpi, a scan's figurines legible, and a box shows small print larger.
PAGE_PIXELS = 1568
# The most doc_page enlarges a small part of a page, in dots per inch.
MOST_DPI = 300
# A picture as page text marks it, with its id.
PICTURE_ID = r"[0-9a-f]{6}"
MARK = re.compile(rf"\[picture \d+: ({PICTURE_ID})\]")
# A move's square or capture, such as "f3", "xf2", "bd2" or "N1d2" without its piece, which a
# picture before it stands for.
SQUARE = r"(?:[a-h][1-8]?|[1-8])?[x\u00d7]?[a-h][1-8](?![A-Za-z0-9])"
# A picture, and the blanks that part it from a square or a capture on its line, if one follows.
_BEFORE_SQUARE = re.compile(MARK.pattern + rf"(?:([ \t]*)(?={SQUARE}))?")
# What a text ends with, or begins with, where a move may be split: a picture and the blanks after
# it, and the blanks before a square with the rest of its word.
ENDING = re.compile(MARK.pattern + r"[ \t]*$")
BEGINNING = re.compile(rf"[ \t]*({SQUARE}\S*)")
# What stands before the piece of a promotion, "e8=" or "e8": its picture is no move's piece.
_PROMOTING = re.compile(r"(?:=|[a-h][1-8])$")
# Between the lines of a PDF's text, which marks no paragraphs, where no picture is joined to a
# square: a space, kept until the figurines are written.
LINE = "\u2028"
# A soft hyphen, which only marks where a word may break.
SOFT_HYPHEN = "\u00ad"


def picture_id(data: bytes) -> str:
    """The six hex digits that name a picture, from its bytes: the same wherever it appears."""
    return hashlib.sha1(data).hexdigest()[:6]


def doc_info(path: str) -> dict[str, Any]:
    """Describe a PDF or EPUB: its page count, table of contents and metadata. Pages count from
    1; an EPUB's pages are those of PyMuPDF's layout, not the book's printed numbers.

    Returns page_count; toc, each entry with its level (1 for the top), title and the page it
    starts on; and metadata, such as format, title and author, where the file gives them. In an
    EPUB, an entry may also give paragraph: the number doc_text gives the paragraph it starts at
    on its page; the text above it on the page belongs to what comes before. An entry without
    paragraph may start anywhere on its page.
    """
    with pymupdf.open(path) as doc:
        entries = [
            {"level": level, "title": title, "page": page} for level, title, page in doc.get_toc()
        ]
        # PyMuPDF crashes walking the outline of an EPUB without contents.
        if entries and Path(path).suffix.lower() == ".epub":
            from pgnify.paragraphs import paragraph_at

            for entry, link in zip(entries, _links(doc.outline), strict=True):
                if link and (paragraph := paragraph_at(path, link, entry["page"])):
                    entry["paragraph"] = paragraph
        return {
            "page_count": doc.page_count,
            "toc": entries,
            "metadata": {key: value for key, value in doc.metadata.items() if value},
        }


def _links(item: pymupdf.Outline | None) -> list[str | None]:
    """The link of each entry of the outline from item on, in the order get_toc lists them."""
    links: list[str | None] = []
    while item:
        links.append(item.uri)
        links += _links(item.down)
        item = item.next
    return links


def doc_text(
    path: str,
    first_page: int,
    last_page: int | None = None,
    ocr: bool = False,
    out_dir: str | None = None,
    known: dict[str, str] | None = None,
    unsettled: dict[str, dict[str, list[str]]] | None = None,
) -> dict[str, Any]:
    """Extract the text of a page or a range of pages, both ends included, pages counting from 1.
    Each picture on a page appears in the text at its place, as [picture N: id], inside its line
    when it is part of one, numbered as doc_images numbers them; id, six hex digits, is the same
    wherever the same picture appears in the book. Some books print the pieces in their moves as
    pictures, which have no letter in the text: give a move printed as
    "2 [picture 1: 0ebed3] c3" to validate_moves and build_pgn as "2 [0ebed3]c3", and they read
    which piece the picture is from the moves. Take a picture's piece only from the book's key,
    given as pieces, or from the moves; do not work it out from its image.

    A picture whose piece is known is shown as its letter. A piece is known once it is given in
    pieces here or in build_pgn, or a game saved from this book read it from its moves. A picture
    before a square or a capture, on its line, is joined to it: "[picture 1: 0ebed3] f3!" is
    "Nf3!" and "[picture 2: 9f7cf6] xf2" is "Bxf2". In an EPUB the next line of its paragraph
    counts as its line. In a PDF, which marks no paragraphs, only its own line does. Any other
    known picture stands as a letter, as in "the B is". A picture whose piece is not known stays
    as it is, a diagram among them.

    In an EPUB, each line that begins a paragraph of the markup, headings, items of a list, table
    cells and diagrams among them, starts with that paragraph's number, such as ¶3, counted from 1
    on each page; build_pgn copies a paragraph by it. The number is not the book's text. Where
    the layout sets a paragraph on a line with the text before it, as the cells of a table's row,
    the paragraph begins a line of its own. A page that begins inside a paragraph starts with that
    paragraph's number on the page it began on, as (continues ¶7 of page 18): page 18's paragraph
    7. A line without a number goes on with the paragraph above it. A PDF has no numbers, and
    neither has an EPUB whose markup cannot be read. A scanned page's text, where it has any, is a
    machine reading that may differ from the page: doc_page shows the page as printed. One call
    gives at most 20,000 characters of text, or one longer page: a longer range is cut after the
    last whole page that fits, and next_page says where to continue.

    pieces, optional: the piece of each picture the book prints for a piece, as the book's key
    gives them, an object such as {"0ebed3": "N", "9f7cf6": "B"}: a picture's id as this text
    prints it, and K, Q, R, B or N. Give the pieces once, as soon as you have read the book's key,
    before any build. They are kept for the book once this call succeeds, and a later letter for a
    picture replaces an earlier one. From then on doc_text, doc_search and copies show those
    pictures as letters, and the tools take the letters. null for a picture withdraws the piece
    given for it, never a game's reading. A piece is refused, naming the game, where a saved game's
    moves settle the picture as another piece or the game was built with another piece: build that
    game again. A character is not a picture: those keys are for build_pgn's pieces.

    ocr, optional, for a PDF: true to read each page as printed with Tesseract, OCR that runs on
    this computer if it is installed, in place of the text layer: for a scanned page without
    text, or one whose text layer seems garbled. The reading is a machine reading of the page,
    never the book's text: Tesseract reads no figurines, evaluation marks or other chess signs,
    which come out as letters or other characters, or not at all, and it may misread or drop any
    word. Its lines come in the order Tesseract reads the page, column by column, with no paragraph
    numbers and no picture marks. Pages take a few seconds each, and one call reads at most 10.
    Where the diagram reader is installed, the boards it finds on a page are left out of the
    reading, so that their pieces are not read as letters, and listed as boards_left_out;
    read_diagram with the page reads them.

    Returns pages, each with its page number, its section (the table-of-contents entries it falls
    under, outermost first) and its text; and next_page, the first page of the range not given,
    or null when the whole range was. figurines gives the pieces shown as letters on these pages,
    {id: letter}; to correct one, give pieces again or build again the game that read it.
    figurines_unsettled gives the pictures left as marks because saved games read each as
    different pieces, {id: {piece: [games]}}; build again the game that read it wrongly. If the
    pieces could not be kept for the book, pieces_not_kept says why. without_text names the pages
    of a PDF that have pictures and no text layer, and how to read them. With ocr, ocr names the
    reading and each page gives boards_left_out, in points, where boards were left out.
    """
    last = first_page if last_page is None else last_page
    if last < first_page:
        raise ValueError(f"pages {first_page} to {last} run backwards")
    epub = Path(path).suffix.lower() == ".epub"
    if epub and ocr:
        raise ValueError("ocr is for a PDF's pages: doc_text gives an EPUB's own text without it")
    paragraphs: dict[int, Numbers] = {}
    if epub:
        from pgnify.paragraphs import paragraph_numbers

        paragraphs = paragraph_numbers(path)
    with pymupdf.open(path) as doc:
        _page(doc, last)  # Check the last page now: a range cut short never reaches it.
        toc = doc.get_toc()
        numbers = list(range(first_page, last + 1))
        reading = None
        if ocr:
            numbers = numbers[:OCR_PAGES]
            reading = _Reading(path, numbers, out_dir)
        pages: list[dict[str, Any]] = []
        size, textless = 0, []
        shown = _Shown(known or {}, unsettled or {})
        for number in numbers:
            page = _page(doc, number)
            if reading is not None:
                given = reading.of(page, number)
            else:
                found = paragraphs.get(number)
                text = page_text(page, found.cuts if found else None)
                given = {"text": shown.read(text, found, epub)}
                if not epub and not page.get_text("text").strip() and page.get_image_info():
                    textless.append(number)
            if pages and size + len(given["text"]) > TEXT_LIMIT:
                return _text_result(pages, number, reading, textless, shown)
            pages.append({"page": number, "section": _section(toc, number), **given})
            shown.keep()
            size += len(given["text"])
        following = numbers[-1] + 1
        return _text_result(
            pages, following if following <= last else None, reading, textless, shown
        )


class _Shown:
    """The pictures doc_text writes as letters on the pages it gives, and those it leaves as
    pictures because the games saved read each as two pieces. known gives the pieces of the
    pictures, and unsettled the pictures that are left open, with the games behind their readings.
    The pictures it has written, and those it has left open, on the pages kept, are figurines and
    kept_open."""

    def __init__(self, known: dict[str, str], unsettled: dict[str, dict[str, list[str]]]):
        self.known, self.unsettled = known, unsettled
        self.figurines: dict[str, str] = {}
        self.kept_open: dict[str, dict[str, list[str]]] = {}
        self._page: tuple[dict[str, str], dict[str, dict[str, list[str]]]] = ({}, {})

    def read(self, text: str, numbers: "Numbers | None", across: bool) -> str:
        """A page's text as doc_text gives it: each line that begins a paragraph starts with its
        number, the first line of a page that begins inside a paragraph starts with the paragraph
        it continues, and the known pictures are letters. The pictures changed on the page count
        once keep says the page is given."""
        lines = _lines(text)
        used: dict[str, str] = {}
        given = "".join(
            _line_mark(numbers, group[0])
            + letter_pictures(" ".join(lines[index] for index in group), self.known, used)
            + "\n"
            for group in joined_lines(lines, numbers.lines if numbers else (), self.known, across)
        )
        found = {
            picture: self.unsettled[picture]
            for picture in MARK.findall(text)
            if picture in self.unsettled and picture not in self.known
        }
        self._page = (used, found)
        return given

    def keep(self) -> None:
        """Count the page last read as given."""
        self.figurines |= self._page[0]
        self.kept_open |= self._page[1]


def _line_mark(numbers: "Numbers | None", line: int) -> str:
    """What a page's text puts before the line, counted from 0, if the line begins a paragraph, or
    is the first of a page that begins inside one."""
    if numbers is None:
        return ""
    if line in numbers.lines:
        return f"\u00b6{numbers.lines[line]} "
    if numbers.continues and line == numbers.first:
        return f"(continues \u00b6{numbers.continues.number} of page {numbers.continues.page}) "
    return ""


class _Reading:
    """Tesseract's reading of the pages of a doc_text call, each with the boards the diagram
    reader finds on it left white, when the reader is installed."""

    def __init__(self, path: str, numbers: list[int], out_dir: str | None):
        from pgnify import diagram_tools

        self.engine = tesseract.version()
        # What the diagram reader lacks, if anything, so that no board is found.
        self.missing = diagram_tools.missing()
        self.boards: dict[int, list[pymupdf.Rect]] = {}
        self.blank: dict[int, list[pymupdf.Rect]] = {}
        if self.missing is None:
            assert out_dir is not None, "boards are found on pictures saved in out_dir"
            self.boards = diagram_tools.find_boards(path, numbers, out_dir)
            self.blank = {
                number: [diagram_tools.framed(board) for board in boards]
                for number, boards in self.boards.items()
            }

    def of(self, page: pymupdf.Page, number: int) -> dict[str, Any]:
        lines = tesseract.read(page, blank=self.blank.get(number, []))
        given: dict[str, Any] = {"text": "".join(line.text + "\n" for line in lines)}
        if self.missing is None:
            boards = self.boards.get(number, [])
            given["boards_left_out"] = [[round(value, 1) for value in box] for box in boards]
        return given

    def name(self) -> str:
        named = (
            f"{self.engine}, {tesseract.LANGUAGE}, at {tesseract.DPI} dpi: a machine reading of "
            "each page as printed, made on request, not the book's text layer"
        )
        if self.missing is not None:
            named += (
                f". No board is left out of it, since {self.missing}: a diagram's pieces may "
                "come out as letters"
            )
        return named


def _text_result(
    pages: list[dict[str, Any]],
    next_page: int | None,
    reading: _Reading | None,
    textless: list[int],
    shown: "_Shown",
) -> dict[str, Any]:
    result: dict[str, Any] = {"pages": pages, "next_page": next_page}
    given = {page["page"] for page in pages}
    if without := [number for number in textless if number in given]:
        result["without_text"] = (
            f"{_listed(without)} {'has' if len(without) == 1 else 'have'} no text layer, only "
            "pictures: doc_text with ocr reads a page with Tesseract, and doc_page shows it"
        )
    if reading is not None:
        result["ocr"] = reading.name()
    if shown.figurines:
        result["figurines"] = shown.figurines
    if shown.kept_open:
        result["figurines_unsettled"] = shown.kept_open
    return result


def _listed(numbers: list[int]) -> str:
    """Page numbers in words, such as "pages 5, 6 and 9"."""
    if len(numbers) == 1:
        return f"page {numbers[0]}"
    return f"pages {', '.join(map(str, numbers[:-1]))} and {numbers[-1]}"


def promotes(before: str) -> bool:
    """Whether a picture after the text before is the piece of a promotion, which no square that
    follows it belongs to: the text ends with "=" or a square."""
    return bool(_PROMOTING.search(before))


def letter_pictures(text: str, known: dict[str, str], applied: dict[str, str] | None = None) -> str:
    """The text with each picture whose piece is known, by its id, written as the piece's letter,
    joined to the square or the capture that follows it on its line, as a move, and otherwise
    standing alone, as the piece of a promotion does. A picture whose piece is not known stays as
    it is. The pictures changed are added to applied, with their letters."""

    def letter(found: re.Match[str]) -> str:
        piece = known.get(found[1])
        if piece is None:
            return found[0]
        if applied is not None:
            applied[found[1]] = piece
        blanks = found[2] if promotes(text[max(0, found.start() - 2) : found.start()]) else ""
        return piece + (blanks or "")

    return _BEFORE_SQUARE.sub(letter, text) if known else text


def joins_next_line(before: str, after: str, known: dict[str, str]) -> bool:
    """Whether a move is split over two lines: the line before ends with a picture whose piece is
    known, and the line after begins with a square or a capture."""
    ending = ENDING.search(before)
    return bool(
        ending
        and ending[1] in known
        and not promotes(before[: ending.start()])
        and BEGINNING.match(after)
    )


def joined_lines(
    lines: list[str], begun: Collection[int], known: dict[str, str], across: bool
) -> list[list[int]]:
    """The indexes of the lines in groups, each group the lines of one text: a line joins the one
    before it where joins_next_line says so, unless it begins a paragraph, as the lines in begun
    do. A PDF marks no paragraphs, so across is false for it and no line joins another: a letter
    left above a square does no harm, and a move made across two paragraphs would."""
    groups: list[list[int]] = []
    for index, line in enumerate(lines):
        if (
            groups
            and across
            and index not in begun
            and joins_next_line(lines[index - 1], line, known)
        ):
            groups[-1].append(index)
        else:
            groups.append([index])
    return groups


def doc_search(path: str, query: str, known: dict[str, str] | None = None) -> dict[str, Any]:
    """Find text in every page, ignoring case.

    Returns hits in page order, each with its page, its section (the table-of-contents entries
    it falls under, outermost first), its box on the page as [x0, y0, x1, y1] in points, and the
    line of text that holds it: in a PDF, the line of its text layer; in an EPUB, the line as
    doc_text gives it, cut as it cuts its lines, without the marks of pictures. A line that
    holds a picture whose piece is known is given, and searched, as doc_text shows it, the picture
    as its letter, so that "Nf3" finds the knight's move. Such a line is a hit once for each time
    it says the query, with the box of the whole line where the text layer does not find it.
    """
    if not query.strip():
        raise ValueError("the query is empty")
    with pymupdf.open(path) as doc:
        toc = doc.get_toc()
        hits = []
        epub = Path(path).suffix.lower() == ".epub"

        def numbers() -> "dict[int, Numbers]":
            from pgnify.paragraphs import paragraph_numbers

            return paragraph_numbers(path) if epub else {}

        def plain_lines(page: pymupdf.Page, number: int) -> list[tuple[pymupdf.Rect, str]]:
            """The lines a hit is in, as doc_search gives them."""
            if not epub:
                return boxed_lines(page)
            found = numbers().get(number)
            lines = [
                (rect, MARK.sub("", text))
                for rect, text in merged_lines(page, found.cuts if found else None)
            ]
            # A picture's own line holds no text for a hit to be in.
            return [(rect, text) for rect, text in lines if text.strip()]

        for page in doc:
            boxes = page.search_for(query)
            lines = plain_lines(page, page.number + 1) if boxes else []
            page_lines, groups = (
                _lettered_page(page, page.number + 1, query, known, epub, numbers)
                if known and page.get_image_info()
                else ([], [])
            )
            group_lines = [(rect, text) for _, rect, text in groups]
            # The hits of the text layer, in its order, each with the line of the page it is in; a
            # line that says the query more often, once its letters are written, has the hits it
            # makes put in its place.
            found = []
            held: collections.Counter[int] = collections.Counter()
            for box in boxes:
                where = _hit_line(box, query, page_lines)
                group = _hit_line(box, query, group_lines)
                plain = _hit_line(box, query, lines)
                lettered = groups[group][2] if group is not None else None
                line = lettered or (lines[plain][1] if plain is not None else "")
                if group is not None:
                    held[group] += 1
                found.append((where, box, line))
            for group, (first, rect, text) in enumerate(groups):
                extra = text.lower().count(query.lower()) - held[group]
                found += [(first, rect, text)] * max(0, extra)
            before = 0
            for index, (where, box, line) in enumerate(found):
                before = before if where is None else where
                found[index] = (before, box, line)
            found.sort(key=lambda hit: hit[0])
            hits += [
                {
                    "page": page.number + 1,
                    "section": _section(toc, page.number + 1),
                    "box": [round(value, 1) for value in box],
                    "line": line,
                }
                for _, box, line in found
            ]
        return {"hits": hits}


def doc_images(path: str, page: int, out_dir: str) -> dict[str, Any]:
    """Extract the pictures laid out on a page, such as diagrams, numbered in reading order as
    doc_text marks them.

    Returns the page, its section, and images in reading order, each with path, which
    read_diagram takes; box, where it sits on the page as [x0, y0, x1, y1] in points; and its
    width and height in pixels.
    """
    folder = Path(out_dir).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(path) as doc:
        blocks = [
            block for block in _page(doc, page).get_text("dict")["blocks"] if block["type"] == 1
        ]
        images = []
        for number, block in enumerate(blocks, start=1):
            file = folder / f"page{page}-{number}.{block['ext']}"
            file.write_bytes(block["image"])
            images.append(
                {
                    "path": str(file),
                    "box": [round(value, 1) for value in block["bbox"]],
                    "width": block["width"],
                    "height": block["height"],
                }
            )
        return {"page": page, "section": _section(doc.get_toc(), page), "images": images}


def doc_page(path: str, page: int, out_dir: str, box: list[float] | None = None) -> dict[str, Any]:
    """Show a page as it is printed, or a part of it, as a picture to look at and to give
    read_diagram. Use it where the page shows what doc_text does not: a scanned page, whose text
    is missing or is a machine reading that can garble moves and figurines, and a diagram that
    doc_images does not extract, such as one set in a chess font. Pages count from 1, as doc_text
    numbers them.

    box, optional: the part of the page to show, as [x0, y0, x1, y1] in points, the units of the
    boxes doc_search and doc_images give, to see small print larger: a box up to 376 points on
    its longer side is shown at 300 dpi, the most doc_page enlarges, and a larger box less. A box
    past the page's edges is cut to them. To read one diagram of a page that holds several, give
    read_diagram a box in this picture's pixels around it, or show the diagram's part of the page
    and give read_diagram that picture whole, as you must on a rotated page, whose picture is
    drawn turned.

    Returns the picture itself, and page; its section; box, the part shown, in points; and path,
    width and height, the picture as read_diagram takes it, whose box is in these pixels.
    """
    folder = Path(out_dir).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(path) as doc:
        shown = _page(doc, page)
        # doc_search and doc_images give boxes on the page as it lies unrotated, and a rotated
        # page is drawn turned: a box is taken in the first and turned with the page to draw.
        bounds = shown.rect * shown.derotation_matrix
        part = bounds if box is None else _part(box, bounds, page)
        clip = part * shown.rotation_matrix
        zoom = min(PAGE_PIXELS / max(clip.width, clip.height), MOST_DPI / 72)
        picture = shown.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, alpha=False)
        corners = "" if box is None else "-" + "-".join(str(round(value)) for value in part)
        file = folder / f"page{page}-shown{corners}.png"
        picture.save(file)
        return {
            "page": page,
            "section": _section(doc.get_toc(), page),
            "box": [round(value, 1) for value in part],
            "path": str(file),
            "width": picture.width,
            "height": picture.height,
        }


def page_text(page: pymupdf.Page, cuts: dict[int, tuple[int, ...]] | None = None) -> str:
    """The page's text in reading order, with each picture marked where it sits, by its number on
    the page and a digest of its bytes, the same wherever the same picture appears. A picture
    inside a line of text, as a piece printed in a move is, is marked inside the line. cuts, as
    paragraphs.Numbers gives them for an EPUB's page, cut lines where a block of the markup begins
    inside one."""
    return "".join(text + "\n" for _, text in merged_lines(page, cuts))


def _hit_line(box: pymupdf.Rect, query: str, lines: list[tuple[pymupdf.Rect, str]]) -> int | None:
    """The index of the line that holds a hit, among lines with their boxes. The hit's box can
    reach into the next part of a line cut apart, where its text is not, so the text settles it:
    among the lines whose box the hit's box overlaps and whose height holds the box's middle, the
    first whose text holds the query, ignoring case and the kinds of white space, taking one that
    holds the box's middle first. The height keeps a line above or below, whose box overlaps by a
    few points, from taking a hit that is on its own line. Where none does, as for a query that
    spans a cut, the line that holds the box's middle."""
    middle = (box.tl + box.br) / 2
    wanted = " ".join(query.lower().split())
    holding = [
        index
        for index, (rect, text) in enumerate(lines)
        if not (rect & box).is_empty
        and rect.y0 <= middle.y <= rect.y1
        and wanted in " ".join(text.lower().split())
    ]
    around = [index for index in holding if middle in lines[index][0]]
    if holding:
        return (around or holding)[0]
    return next((index for index, (rect, _) in enumerate(lines) if middle in rect), None)


def _lettered_page(
    page: pymupdf.Page,
    number: int,
    query: str,
    known: dict[str, str],
    epub: bool,
    numbers: "Callable[[], dict[int, Numbers]]",
) -> tuple[list[tuple[pymupdf.Rect, str]], list[tuple[int, pymupdf.Rect, str]]]:
    """The page's lines with their boxes, and its lines that hold a picture whose piece is known, as
    _lettered_lines gives them, if one says the query; else nothing. Laying a page out is not cheap,
    nor is finding an EPUB's paragraphs, so two cheaper tests come first. The page's text, without
    blanks and the pieces' letters, must say the query. And some line must say it with every line
    joined that could be, which says it at least as often as the real lines do. Only then are the
    paragraphs found and the lines made."""
    if _without_letters(query) not in _without_letters(page.get_text("text")):
        return [], []
    groups = _lettered_lines(page, known, frozenset(), epub)[1]
    if not any(query.lower() in text.lower() for _, _, text in groups):
        return [], []
    found = numbers().get(number)
    begun = frozenset(found.lines) if found else frozenset()
    return _lettered_lines(page, known, begun, epub, found.cuts if found else None)


def _without_letters(text: str) -> str:
    """The text in lower case, without blanks or the letters of the pieces: what a line says
    whether or not its figurines are written as letters."""
    return "".join(char for char in text.lower() if not char.isspace() and char not in "kqrbn")


def _lettered_lines(
    page: pymupdf.Page,
    known: dict[str, str],
    begun: frozenset[int],
    across: bool,
    cuts: dict[int, tuple[int, ...]] | None = None,
) -> tuple[list[tuple[pymupdf.Rect, str]], list[tuple[int, pymupdf.Rect, str]]]:
    """The page's lines with their boxes, and the lines, as doc_text shows them with the known
    pictures as letters, that hold one: each with the number of its first line and its box. The
    lines are cut by cuts, as page_text cuts them."""
    lines = merged_lines(page, cuts)
    shown = []
    for group in joined_lines([text for _, text in lines], begun, known, across):
        raw = " ".join(lines[index][1] for index in group)
        lettered = letter_pictures(raw, known)
        if lettered != raw:
            box = lines[group[0]][0]
            for index in group[1:]:
                box = box | lines[index][0]
            shown.append((group[0], box, lettered))
    return lines, shown


def merged_lines(
    page: pymupdf.Page, cuts: dict[int, tuple[int, ...]] | None = None
) -> list[tuple[pymupdf.Rect, str]]:
    """The lines of page_text, each with its box in points: a picture is joined to the line it
    continues, and its box is part of the line's. A line that cuts names, by its index among the
    lines before they are cut, is cut at the offsets in its text, and the parts' boxes are drawn
    from the boxes of their own characters."""
    lines: list[tuple[pymupdf.Rect, str]] = []
    # The horizontal extent of each character of each line, where a line is to be cut.
    edges: list[list[tuple[float, float]]] = []
    pictures, last, after_picture = 0, None, False
    for block in page.get_text("rawdict" if cuts else "dict")["blocks"]:
        if block["type"] == 1:
            pictures += 1
            mark = f"[picture {pictures}: {picture_id(block['image'])}]"
            extent = [(block["bbox"][0], block["bbox"][2])] * len(mark)
            items = [(block["bbox"], mark, True, extent)]
        elif cuts:
            items = []
            for line in block["lines"]:
                chars = [char for span in line["spans"] for char in span["chars"]]
                text = "".join(char["c"] for char in chars)
                extent = [(char["bbox"][0], char["bbox"][2]) for char in chars]
                items.append((line["bbox"], text, False, extent))
        else:
            items = [(line["bbox"], _line_text(line), False, []) for line in block["lines"]]
        for box, text, picture, extent in items:
            if last is not None and (picture or after_picture) and _continues(last, box):
                before, joined = lines[-1]
                lines[-1] = (before | pymupdf.Rect(box), joined + text)
                edges[-1] += extent
            else:
                lines.append((pymupdf.Rect(box), text))
                edges.append(extent)
            last, after_picture = box, picture
    return _cut(lines, edges, cuts) if cuts else lines


def _cut(
    lines: list[tuple[pymupdf.Rect, str]],
    edges: list[list[tuple[float, float]]],
    cuts: dict[int, tuple[int, ...]],
) -> list[tuple[pymupdf.Rect, str]]:
    """The lines with each one that cuts names cut at those offsets in its text. A part's box is
    drawn from its own characters' boxes: the parts share the line's box from left to right, each
    cut halfway between the last character of the part before it and the first of the part after,
    which edges gives for each character of each line."""
    cut: list[tuple[pymupdf.Rect, str]] = []
    for index, (box, text) in enumerate(lines):
        offsets = cuts.get(index, ())
        xs = [box.x0]
        for at in offsets:
            # The part before ends at its last character that is not white space.
            kept = len(text[:at].rstrip())
            xs.append((edges[index][kept - 1][1] + edges[index][at][0]) / 2)
        xs.append(box.x1)
        for (left, right), part in zip(
            itertools.pairwise(xs), cut_text(text, offsets), strict=True
        ):
            cut.append((pymupdf.Rect(left, box.y0, right, box.y1), part))
    return cut


def cut_text(text: str, offsets: Collection[int]) -> list[str]:
    """The text cut at the offsets, in order, each part but the last without the white space that
    ended it."""
    bounds = [0, *offsets, len(text)]
    parts = [text[before:after] for before, after in itertools.pairwise(bounds)]
    return [*(part.rstrip() for part in parts[:-1]), parts[-1]]


def lines_of(
    doc: pymupdf.Document, number: int, cuts: dict[int, tuple[int, ...]] | None = None
) -> list[str]:
    """The lines of a page of the open document, as doc_text gives them, cut by cuts as page_text
    cuts them."""
    return _lines(page_text(_page(doc, number), cuts))


def _lines(text: str) -> list[str]:
    return text.removesuffix("\n").split("\n") if text else []


def _line_text(line: dict[str, Any]) -> str:
    return "".join(span["text"] for span in line["spans"])


def _continues(before: tuple[float, ...], after: tuple[float, ...]) -> bool:
    """Whether the box after continues the line of the box before: to its right, allowing a
    point of overlap, and sharing some of its height."""
    return after[0] >= before[2] - 1 and min(before[3], after[3]) > max(before[1], after[1])


def _page(doc: pymupdf.Document, number: int) -> pymupdf.Page:
    if not 1 <= number <= doc.page_count:
        raise ValueError(f"no page {number}: pages run from 1 to {doc.page_count}")
    return doc[number - 1]


def _part(box: list[float], page: pymupdf.Rect, number: int) -> pymupdf.Rect:
    """The part of the page that box names, cut to the page's edges; ValueError for a box that
    is not four numbers, that runs backwards or that lies outside the page."""
    if len(box) != 4 or not all(math.isfinite(value) for value in box):
        raise ValueError(f"box must be [x0, y0, x1, y1], four numbers, not {box}")
    x0, y0, x1, y1 = box
    if x0 >= x1 or y0 >= y1:
        raise ValueError(f"box {box} runs backwards: give [x0, y0, x1, y1] with x0 < x1, y0 < y1")
    part = pymupdf.Rect(box) & page
    if part.is_empty:
        raise ValueError(
            f"box {box} lies outside page {number}, which is {page.width:g} by {page.height:g} "
            "points"
        )
    return part


def _section(toc: list[list[Any]], number: int) -> list[str]:
    """The titles of the table-of-contents entries that page `number` falls under: at each level,
    the last entry starting on or before it."""
    section: list[str] = []
    for level, title, page in toc:
        if 1 <= page <= number:
            section = [*section[: level - 1], title]
    return section


def boxed_lines(page: pymupdf.Page) -> list[tuple[pymupdf.Rect, str]]:
    """The lines of the page's text layer, each with its box in points."""
    return [
        (pymupdf.Rect(line["bbox"]), _line_text(line))
        for block in page.get_text("dict")["blocks"]
        for line in block.get("lines", [])
    ]
