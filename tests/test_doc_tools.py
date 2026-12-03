import re
from pathlib import Path

import pymupdf
import pytest
from support import (
    EXERCISES_PAGE,
    PRIMER,
    PRIMER_PAGES,
    SENTENCE,
    TOUCHING_ROW,
    image_only,
    needs_tesseract,
    png,
    scanned_text,
    write_chapters_epub,
    write_epub,
    write_text_epub,
)

from pgnify.doc_tools import (
    MOST_DPI,
    PAGE_PIXELS,
    doc_images,
    doc_info,
    doc_page,
    doc_search,
    doc_text,
)

PICTURES = PRIMER / "OEBPS" / "images"
RETI = {"level": 2, "title": "1.2 The Réti Manoeuvre", "page": 8, "paragraph": 12}
CHAPTER_1 = "Chapter 1 The Square of the Pawn"
# PyMuPDF's layout of an EPUB page, in points.
EPUB_PAGE = (400, 600)


def test_doc_info_gives_an_epubs_pages_contents_and_metadata(primer: Path) -> None:
    info = doc_info(str(primer))
    assert info["page_count"] == PRIMER_PAGES
    assert RETI in info["toc"]
    assert f"¶12 {RETI['title']}" in doc_text(str(primer), 8)["pages"][0]["text"]
    assert info["metadata"]["title"] == "The Pocket Endgame Primer"
    assert info["metadata"]["author"] == "Hester Quill"


def test_doc_info_gives_a_pdfs_pages_contents_and_metadata(two_pages: Path) -> None:
    info = doc_info(str(two_pages))
    assert info["page_count"] == 2
    assert info["toc"] == [
        {"level": 1, "title": "Chapter 1 Opening", "page": 1},
        {"level": 1, "title": "Chapter 2 Endgame", "page": 2},
    ]
    assert info["metadata"]["title"] == "Two Pages"


def _line_of(book: Path, number: int) -> str:
    """The text of paragraph number on the first page of the book, without its number."""
    lines = doc_text(str(book), 1)["pages"][0]["text"].splitlines()
    return next(line.split(" ", 1)[1] for line in lines if line.startswith(f"¶{number} "))


def test_doc_info_gives_the_paragraph_where_an_epubs_entry_starts_partway_down_a_page(
    tmp_path: Path,
) -> None:
    body = (
        "<h1>Chapter One</h1><p>The first game ends here.</p><p>Its last note.</p>"
        '<h1 id="two">Chapter Two</h1><p>The second chapter begins.</p>'
    )
    book = write_chapters_epub(
        tmp_path / "shared.epub",
        {"text.xhtml": body},
        [("One", "text.xhtml"), ("Two", "text.xhtml#two")],
    )
    toc = doc_info(str(book))["toc"]
    assert [(entry["page"], entry["paragraph"]) for entry in toc] == [(1, 1), (1, 4)]
    assert _line_of(book, toc[1]["paragraph"]) == "Chapter Two"


def test_doc_info_gives_the_first_paragraph_of_a_file_an_entry_names_without_an_id(
    tmp_path: Path,
) -> None:
    chapters = {"one.xhtml": "<h1>One</h1><p>Text.</p>", "two.xhtml": "<h1>Two</h1><p>Text.</p>"}
    book = write_chapters_epub(
        tmp_path / "files.epub", chapters, [("One", "one.xhtml"), ("Two", "two.xhtml")]
    )
    toc = doc_info(str(book))["toc"]
    assert [(entry["page"], entry["paragraph"]) for entry in toc] == [(1, 1), (2, 1)]


def test_doc_info_gives_the_next_paragraph_for_an_id_on_an_element_without_text(
    tmp_path: Path,
) -> None:
    body = (
        '<p>Before.</p><p><span id="mark"></span></p><div><a id="anchor"/></div>'
        "<h2>Part Two</h2><p>After.</p>"
    )
    book = write_chapters_epub(
        tmp_path / "inline.epub",
        {"text.xhtml": body},
        [("Mark", "text.xhtml#mark"), ("Anchor", "text.xhtml#anchor")],
    )
    toc = doc_info(str(book))["toc"]
    assert [entry["paragraph"] for entry in toc] == [2, 2]
    assert _line_of(book, 2) == "Part Two"


def test_doc_info_gives_the_paragraph_of_a_cell_the_layout_sets_on_a_line_with_another(
    tmp_path: Path,
) -> None:
    second = TOUCHING_ROW.replace('<td style="width:40%">', '<td id="second" style="width:40%">')
    book = write_chapters_epub(
        tmp_path / "cells.epub",
        {"text.xhtml": f"<p>Before.</p>{second}"},
        [("Second", "text.xhtml#second")],
    )
    [entry] = doc_info(str(book))["toc"]
    assert entry["paragraph"] == 3
    assert _line_of(book, 3).replace("\xa0", " ") == "Kt - B 5"


def test_doc_info_leaves_out_the_paragraph_of_an_entry_whose_place_is_not_found(
    tmp_path: Path,
) -> None:
    body = '<h1>One</h1><p>Some <b id="inside">words</b> of the text.</p><p>Next.</p>'
    book = write_chapters_epub(
        tmp_path / "lost.epub",
        {"text.xhtml": body},
        [("Unknown", "text.xhtml#nowhere"), ("Inside", "text.xhtml#inside"), ("One", "text.xhtml")],
    )
    toc = doc_info(str(book))["toc"]
    assert ["paragraph" in entry for entry in toc] == [False, False, True]
    assert [entry["page"] for entry in toc] == [1, 1, 1]


def test_doc_text_gives_an_epub_page_with_the_contents_entries_it_falls_under(primer: Path) -> None:
    pages = doc_text(str(primer), 9)["pages"]
    assert [page["page"] for page in pages] == [9]
    assert pages[0]["section"] == [CHAPTER_1, RETI["title"]]
    assert "1.Kg7! h4 2.Kf6 Kb6" in pages[0]["text"]


def test_doc_text_gives_each_page_of_a_pdf_range(two_pages: Path) -> None:
    pages = doc_text(str(two_pages), 1, 2)["pages"]
    assert [page["page"] for page in pages] == [1, 2]
    assert [page["section"] for page in pages] == [["Chapter 1 Opening"], ["Chapter 2 Endgame"]]
    assert "1. e4 e5 2. Nf3 Nc6" in pages[0]["text"]


def test_doc_text_cuts_a_long_range_after_the_last_whole_page_that_fits(long_pages: Path) -> None:
    result = doc_text(str(long_pages), 1, 12)
    given = sum(len(page["text"]) for page in result["pages"])
    following = len(doc_text(str(long_pages), result["next_page"])["pages"][0]["text"])
    assert [page["page"] for page in result["pages"]] == list(range(1, result["next_page"]))
    assert given <= 20_000 < given + following


def test_doc_text_continues_from_the_page_where_it_cut_a_range(long_pages: Path) -> None:
    first = doc_text(str(long_pages), 1, 12)
    rest = doc_text(str(long_pages), first["next_page"], 12)
    pages = [page["page"] for page in first["pages"] + rest["pages"]]
    assert pages == list(range(1, 13))
    assert rest["next_page"] is None


def test_doc_text_gives_no_next_page_when_the_whole_range_fits(primer: Path) -> None:
    assert doc_text(str(primer), 1, PRIMER_PAGES)["next_page"] is None


def test_doc_text_refuses_a_range_past_the_last_page_even_one_it_would_cut_short(
    long_pages: Path,
) -> None:
    with pytest.raises(ValueError, match="no page 99: pages run from 1 to 12"):
        doc_text(str(long_pages), 1, 99)


def test_doc_text_refuses_a_range_that_runs_backwards(primer: Path) -> None:
    with pytest.raises(ValueError, match="pages 10 to 5 run backwards"):
        doc_text(str(primer), 10, 5)


def test_doc_text_marks_each_picture_where_it_sits_in_an_epub_page(primer: Path) -> None:
    text = doc_text(str(primer), EXERCISES_PAGE)["pages"][0]["text"]
    order = ["Exercise 1", "[picture 1:", "White to move", "[picture 2:", "Exercise 2"]
    places = [text.index(part) for part in order]
    assert places == sorted(places)


def test_doc_text_marks_a_picture_on_a_pdf_page(two_pages: Path) -> None:
    text = doc_text(str(two_pages), 1)["pages"][0]["text"]
    assert text.index("1. e4 e5 2. Nf3 Nc6") < text.index("[picture 1:")


def test_doc_text_gives_a_picture_the_same_id_wherever_it_appears(repeated_pictures: Path) -> None:
    text = doc_text(str(repeated_pictures), 1)["pages"][0]["text"]
    marks = re.findall(r"\[picture (\d+): ([0-9a-f]{6})\]", text)
    assert [number for number, _ in marks] == ["1", "2", "3"]
    first, other, again = (picture for _, picture in marks)
    assert first == again
    assert first != other


def test_doc_text_marks_a_picture_inside_the_line_of_text_it_sits_in(inline_picture: Path) -> None:
    lines = doc_text(str(inline_picture), 1)["pages"][0]["text"].splitlines()
    assert re.fullmatch(r"2 \[picture 1: [0-9a-f]{6}\] c3", lines[0]), lines
    assert lines[1] == "White develops."
    assert re.fullmatch(r"\[picture 2: [0-9a-f]{6}\]", lines[2]), lines
    assert lines[3] == "After the diagram."


def test_doc_text_keeps_a_hyphen_that_ends_a_line_and_a_caption_as_laid_out(
    reflowed: Path,
) -> None:
    """The report reads these both ways when it compares comments with the book; the text the
    model is given stays as it is, but for the numbers of its paragraphs."""
    lines = [line for line in doc_text(str(reflowed), 1)["pages"][0]["text"].splitlines() if line]
    assert lines[:2] == [
        "\u00b61 White aims to win the e6-",
        "pawn by doubling rooks on the d-file.",
    ]
    assert re.fullmatch(r"\u00b64 \[picture 1: [0-9a-f]{6}\]", lines[5]), lines
    assert lines[6:8] == [
        "\u00b65 DIAGRAM 2. White to play",
        "\u00b66 trade the bishops and attack the weak pawn.",
    ]


KNIGHT = (
    "<h2>The Knight</h2>"
    "<p>The knight is the only piece that jumps, and it moves the same way in every position it "
    "reaches on the board.</p>"
    "<p>Amateurs distrust it because:</p>"
    "<ul><li>it forks their pieces;</li><li>they misuse it.</li></ul>"
    "<p>DIAGRAM 1. White to play<br/>Smith-Jones, London 1900</p>"
)
FIGURINE = '<img src="board.png" alt="N" style="width:8px;height:8px"/>'


def epub_text(tmp_path: Path, body: str) -> list[str]:
    """The text of each page doc_text gives for an EPUB of the body."""
    epub = str(write_text_epub(tmp_path / "book.epub", body))
    pages = doc_text(epub, 1, doc_info(epub)["page_count"])["pages"]
    return [page["text"] for page in pages]


def test_doc_text_numbers_each_paragraph_heading_and_list_item_of_an_epub(
    tmp_path: Path,
) -> None:
    (text,) = epub_text(tmp_path, KNIGHT)
    assert re.findall(r"^\u00b6(\d+) ", text, re.M) == ["1", "2", "3", "4", "5", "6"]
    blocks = [block.rstrip("\n") for block in re.split(r"^\u00b6\d+ ", text, flags=re.M)[1:]]
    assert blocks[:3] == [
        "The Knight",
        "The knight is the only piece that jumps, and it moves the same way\n"
        "in every position it reaches on the board.",
        "Amateurs distrust it because:",
    ]
    assert [block.split()[-1] for block in blocks[3:5]] == ["pieces;", "it."]
    # A line break within a paragraph has no number before it.
    assert blocks[5] == "DIAGRAM 1. White to play\nSmith-Jones, London 1900"


def test_doc_text_shows_whether_an_epub_page_goes_on_with_a_paragraph(tmp_path: Path) -> None:
    sentences = " ".join(f"Sentence {number} of a long paragraph." for number in range(200))
    pages = epub_text(tmp_path, f"<p>{sentences}</p><p>A new paragraph after it.</p>")
    assert len(pages) > 2
    assert pages[0].startswith("\u00b61 Sentence 0 ")
    # A page that begins inside a paragraph begins with its number and the page it begins on,
    # even where that is two pages back.
    assert all(page.startswith("(continues \u00b61 of page 1) ") for page in pages[1:])
    # Numbers count from 1 on each page.
    assert pages[-1].endswith("\n\u00b61 A new paragraph after it.\n")


def test_doc_text_begins_a_paragraph_at_a_figurine_that_opens_it_not_at_one_inside_it(
    tmp_path: Path,
) -> None:
    body = f"<p>{FIGURINE}f3 develops a piece.</p><p>After 1 e4 e5 2 {FIGURINE}f3 hits e5.</p>"
    (text,) = epub_text(tmp_path, body)
    picture = r"\[picture \d: [0-9a-f]{6}\]"
    assert re.fullmatch(
        rf"\u00b61 {picture}f3 develops a piece\.\n\u00b62 After 1 e4 e5 2 {picture}f3 hits e5\.\n",
        text,
    ), text


def test_doc_text_adds_no_empty_line_to_a_pdf(two_pages: Path) -> None:
    for page in doc_text(str(two_pages), 1, 2)["pages"]:
        assert not page["text"].startswith("\n") and "\n\n" not in page["text"]


def test_doc_search_finds_text_in_an_epub_with_its_page_box_and_line(primer: Path) -> None:
    hits = doc_search(str(primer), "Kxc6")["hits"]
    assert [(hit["page"], hit["section"]) for hit in hits] == [(9, [CHAPTER_1, RETI["title"]])]
    assert hits[0]["line"] == "3.Ke5! Kxc6 4.Kf4 h3 5.Kg3 h2 6.Kxh2"
    x0, y0, x1, y1 = hits[0]["box"]
    width, height = EPUB_PAGE
    assert 0 < x0 < x1 < width and 0 < y0 < y1 < height


def test_doc_search_finds_text_in_a_pdf(two_pages: Path) -> None:
    hits = doc_search(str(two_pages), "Exercise 1")["hits"]
    assert [(hit["page"], hit["section"]) for hit in hits] == [(2, ["Chapter 2 Endgame"])]
    assert hits[0]["line"] == "Exercise 1: White to move"


def test_doc_search_refuses_an_empty_query(primer: Path) -> None:
    with pytest.raises(ValueError, match="the query is empty"):
        doc_search(str(primer), " ")


def test_doc_images_extracts_the_pictures_on_an_epub_page_byte_for_byte(
    primer: Path, tmp_path: Path
) -> None:
    images = doc_images(str(primer), EXERCISES_PAGE, str(tmp_path / "images"))["images"]
    assert [Path(image["path"]).read_bytes() for image in images] == [
        (PICTURES / "exercise1.gif").read_bytes(),
        (PICTURES / "exercise2.png").read_bytes(),
    ]


def test_doc_images_extracts_a_pdf_pages_picture_with_its_box(
    two_pages: Path, tmp_path: Path
) -> None:
    images = doc_images(str(two_pages), 1, str(tmp_path))["images"]
    assert [image["box"] for image in images] == [[40.0, 120.0, 200.0, 280.0]]
    assert (images[0]["width"], images[0]["height"]) == (32, 32)
    assert pymupdf.Pixmap(images[0]["path"]).width == 32


@pytest.mark.parametrize("lines_before", [0, 30, 46], ids=["top", "middle", "no-room-left"])
def test_doc_images_gives_a_diagram_sized_by_its_height_whole(
    tmp_path: Path, lines_before: int
) -> None:
    """Calibre styles some books' diagrams as height: 100%; width: auto. Before PyMuPDF 2.0 such
    a picture was squeezed into the room left on its page."""
    line = '<p style="margin:0pt; border:0pt; height:1em"> </p>'
    files = {
        "META-INF/container.xml": (PRIMER / "META-INF" / "container.xml").read_bytes(),
        "OEBPS/content.opf": (
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" '
            'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:title>Diagrams</dc:title><dc:identifier id="id">pgnify-test</dc:identifier>'
            "<dc:language>en</dc:language></metadata><manifest>"
            '<item id="text" href="text.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="style" href="style.css" media-type="text/css"/>'
            '<item id="board" href="board.png" media-type="image/png"/></manifest>'
            '<spine><itemref idref="text"/></spine></package>'
        ),
        "OEBPS/style.css": (
            ".diagram { display: block; text-align: center }\n"
            ".board { height: 100%; width: auto }\n"
        ),
        "OEBPS/text.xhtml": (
            '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head>'
            '<link rel="stylesheet" href="style.css" type="text/css"/></head><body>'
            f'{line * lines_before}<div class="diagram"><img src="board.png" alt="images" '
            'class="board"/></div></body></html>'
        ),
        "OEBPS/board.png": png(345, 293, 200),
    }
    epub = write_epub(tmp_path / "diagrams.epub", files)
    pages = doc_info(str(epub))["page_count"]
    (picture,) = [
        picture
        for page in range(1, pages + 1)
        for picture in doc_images(str(epub), page, str(tmp_path / "out"))["images"]
    ]
    _, top, _, bottom = picture["box"]
    assert (picture["width"], picture["height"]) == (345, 293)
    assert bottom - top > 250  # laid out whole, not squeezed to a few points


def test_doc_page_shows_a_whole_page_with_its_longer_side_at_the_api_limit(
    two_pages: Path, tmp_path: Path
) -> None:
    shown = doc_page(str(two_pages), 1, str(tmp_path))
    assert shown["page"] == 1
    assert shown["box"] == [0.0, 0.0, 400.0, 600.0]
    # PyMuPDF rounds the page's edges outward to whole pixels.
    assert shown["height"] == PAGE_PIXELS
    assert abs(shown["width"] - 400 * PAGE_PIXELS / 600) < 1
    picture = pymupdf.Pixmap(shown["path"])
    assert (picture.width, picture.height) == (shown["width"], shown["height"])


def test_doc_page_numbers_pages_and_names_sections_as_doc_text_does(
    two_pages: Path, tmp_path: Path
) -> None:
    for page in (1, 2):
        (text,) = doc_text(str(two_pages), page)["pages"]
        shown = doc_page(str(two_pages), page, str(tmp_path))
        assert (shown["page"], shown["section"]) == (text["page"], text["section"])


def test_doc_page_shows_the_page_as_printed_where_a_box_puts_it(
    two_pages: Path, tmp_path: Path
) -> None:
    # The first page's picture is grey 128 from (40, 120) to (200, 280), on a white page.
    whole = pymupdf.Pixmap(doc_page(str(two_pages), 1, str(tmp_path))["path"])
    scale = PAGE_PIXELS / 600
    assert whole.pixel(round(120 * scale), round(200 * scale)) == (128, 128, 128)
    assert whole.pixel(round(300 * scale), round(500 * scale)) == (255, 255, 255)
    shown = doc_page(str(two_pages), 1, str(tmp_path), [40, 120, 200, 280])
    part = pymupdf.Pixmap(shown["path"])
    corners = [(1, 1), (part.width - 2, 1), (1, part.height - 2), (part.width - 2, part.height - 2)]
    assert {part.pixel(x, y) for x, y in corners} == {(128, 128, 128)}


def test_doc_page_enlarges_a_small_part_to_300_dpi_at_most_and_cuts_a_box_to_the_page(
    two_pages: Path, tmp_path: Path
) -> None:
    shown = doc_page(str(two_pages), 1, str(tmp_path), [40, 120, 200, 280])
    assert shown["box"] == [40.0, 120.0, 200.0, 280.0]
    assert all(abs(shown[side] - 160 * MOST_DPI / 72) < 2 for side in ("width", "height"))
    past = doc_page(str(two_pages), 1, str(tmp_path), [-50, -50, 100, 100])
    assert past["box"] == [0.0, 0.0, 100.0, 100.0]
    assert Path(shown["path"]).name != Path(past["path"]).name


def test_doc_page_shows_a_box_at_300_dpi_up_to_the_size_its_description_gives(
    two_pages: Path, tmp_path: Path
) -> None:
    # The description tells a model how large a box may be and still be shown at 300 dpi.
    assert "376 points" in (doc_page.__doc__ or "") and int(PAGE_PIXELS * 72 / MOST_DPI) == 376
    within = doc_page(str(two_pages), 1, str(tmp_path), [0, 0, 376, 100])
    assert abs(within["width"] - 376 * MOST_DPI / 72) < 2
    beyond = doc_page(str(two_pages), 1, str(tmp_path), [0, 0, 390, 100])
    assert beyond["width"] == PAGE_PIXELS < 390 * MOST_DPI / 72


def test_doc_page_shows_an_epub_page_as_its_layout_has_it(primer: Path, tmp_path: Path) -> None:
    shown = doc_page(str(primer), EXERCISES_PAGE, str(tmp_path))
    assert shown["box"] == [0.0, 0.0, *map(float, EPUB_PAGE)]
    assert shown["height"] == PAGE_PIXELS
    # The page's first diagram, where doc_images places it, is drawn there.
    x0, y0, x1, y1 = doc_images(str(primer), EXERCISES_PAGE, str(tmp_path))["images"][0]["box"]
    part = doc_page(str(primer), EXERCISES_PAGE, str(tmp_path), [x0, y0, x1, y1])
    picture = pymupdf.Pixmap(part["path"])
    pixels = [
        picture.pixel(x, y) for x in range(0, picture.width, 4) for y in range(0, picture.height, 4)
    ]
    assert sum(min(colour) < 128 for colour in pixels) > len(pixels) // 20


@pytest.mark.parametrize(
    ("page", "box", "message"),
    [
        (0, None, "no page 0: pages run from 1 to 2"),
        (3, None, "no page 3: pages run from 1 to 2"),
        (1, [40, 120, 200], "box must be"),
        (1, [200, 280, 40, 120], "runs backwards"),
        (1, [40, 120, 40, 280], "runs backwards"),
        (1, [500, 700, 600, 800], "lies outside page 1, which is 400 by 600 points"),
        (1, [float("nan"), 0, 100, 100], "four numbers"),
        (1, [0, 0, float("inf"), 100], "four numbers"),
    ],
)
def test_doc_page_refuses_a_page_the_book_lacks_and_a_box_that_shows_nothing(
    two_pages: Path, tmp_path: Path, page: int, box: list[float] | None, message: str
) -> None:
    with pytest.raises(ValueError, match=re.escape(message)):
        doc_page(str(two_pages), page, str(tmp_path), box)
    assert not list(tmp_path.rglob("*.png"))


def test_doc_page_takes_a_box_as_doc_search_gives_it_on_a_rotated_page(tmp_path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    page.insert_text((40, 60), "Knight to f3", fontsize=14)
    page.set_rotation(90)
    book = tmp_path / "rotated.pdf"
    doc.save(book)
    (hit,) = doc_search(str(book), "Knight")["hits"]
    x0, y0, x1, y1 = hit["box"]
    shown = doc_page(str(book), 1, str(tmp_path), [x0 - 2, y0 - 2, x1 + 2, y1 + 2])
    assert shown["box"] == [round(v, 1) for v in (x0 - 2, y0 - 2, x1 + 2, y1 + 2)]
    part = pymupdf.Pixmap(shown["path"])
    pixels = [part.pixel(x, y) for x in range(part.width) for y in range(part.height)]
    # The word, turned with the page: a fair share of the part is ink.
    assert sum(min(colour) < 128 for colour in pixels) > len(pixels) // 20
    whole = doc_page(str(book), 1, str(tmp_path))
    assert whole["box"] == [0.0, 0.0, 400.0, 600.0]
    # Drawn turned, as a reader sees it: its longer side across.
    assert whole["width"] == PAGE_PIXELS > whole["height"]


# Two columns of a page, each a paragraph.
LEFT = [
    "White begins with the",
    "pawn to the fourth rank",
    "and Black answers in",
    "kind, so that both sides",
    "have a stake in the",
    "centre from the start",
    "of the game as it goes.",
]
RIGHT = [
    "Then the knights come",
    "out to their natural",
    "squares, where they",
    "defend the pawns and",
    "watch the centre, and",
    "the bishops follow on",
    "the next few moves.",
]


def test_doc_text_names_the_pages_of_a_pdf_that_have_no_text_layer(tmp_path: Path) -> None:
    result = doc_text(str(image_only(tmp_path)), 1, 2)
    assert result["without_text"].startswith("pages 1 and 2 have no text layer, only pictures")
    assert "ocr" in result["without_text"]
    assert "ocr" not in result


def test_doc_text_names_no_page_without_text_in_a_typeset_book(two_pages: Path) -> None:
    assert "without_text" not in doc_text(str(two_pages), 1, 2)


def test_doc_text_names_no_blank_page_as_one_without_text(tmp_path: Path) -> None:
    doc = pymupdf.open()
    doc.new_page()
    doc.save(tmp_path / "blank.pdf")
    assert "without_text" not in doc_text(str(tmp_path / "blank.pdf"), 1)


def test_doc_text_reads_no_epub_by_ocr(primer: Path) -> None:
    with pytest.raises(ValueError, match="ocr is for a PDF's pages"):
        doc_text(str(primer), 1, ocr=True)


@needs_tesseract
def test_doc_text_with_ocr_reads_a_scanned_page_and_names_the_reading(tmp_path: Path) -> None:
    result = doc_text(str(scanned_text(tmp_path, [[SENTENCE]])), 1, ocr=True, out_dir=str(tmp_path))
    (page,) = result["pages"]
    assert page["text"] == SENTENCE + "\n"
    assert result["ocr"].startswith("tesseract ")
    assert "a machine reading of each page as printed, made on request" in result["ocr"]
    assert "without_text" not in result


@needs_tesseract
def test_doc_text_with_ocr_reads_the_page_as_printed_not_its_text_layer(tmp_path: Path) -> None:
    book = str(scanned_text(tmp_path, [[SENTENCE]], hidden="A different sentence entirely."))
    assert "A different sentence entirely." in doc_text(book, 1)["pages"][0]["text"]
    assert doc_text(book, 1, ocr=True, out_dir=str(tmp_path))["pages"][0]["text"] == SENTENCE + "\n"


@needs_tesseract
def test_doc_text_with_ocr_reads_two_columns_one_after_the_other(tmp_path: Path) -> None:
    book = str(scanned_text(tmp_path, [LEFT, RIGHT]))
    (page,) = doc_text(book, 1, ocr=True, out_dir=str(tmp_path))["pages"]
    assert page["text"] == "\n".join(LEFT + RIGHT) + "\n"


@needs_tesseract
def test_doc_text_with_ocr_reads_pages_in_order_ten_at_most_and_says_where_to_go_on(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("pgnify.diagram_tools.missing", lambda: "the reader is not installed")
    book = pymupdf.open()
    for name, column in (("left", LEFT), ("right", RIGHT)):
        (tmp_path / name).mkdir()
        with pymupdf.open(scanned_text(tmp_path / name, [column])) as scan:
            book.insert_pdf(scan)
    book.save(tmp_path / "two-scans.pdf")
    path = str(tmp_path / "two-scans.pdf")
    result = doc_text(path, 1, 2, ocr=True)
    assert [page["text"] for page in result["pages"]] == [
        "\n".join(LEFT) + "\n",
        "\n".join(RIGHT) + "\n",
    ]
    assert result["next_page"] is None
    monkeypatch.setattr("pgnify.doc_tools.OCR_PAGES", 1)
    result = doc_text(path, 1, 2, ocr=True)
    assert [page["page"] for page in result["pages"]] == [1]
    assert result["next_page"] == 2


@needs_tesseract
def test_doc_text_with_ocr_says_no_board_is_left_out_without_the_diagram_reader(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("pgnify.diagram_tools.missing", lambda: "the reader is not installed")
    result = doc_text(str(scanned_text(tmp_path, [[SENTENCE]])), 1, ocr=True)
    assert "No board is left out of it, since the reader is not installed" in result["ocr"]
    assert "boards_left_out" not in result["pages"][0]
