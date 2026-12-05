"""Tests of the numbers an EPUB's paragraphs have: paragraphs.py, and doc_text's text with them."""

import itertools
import re
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from support import (
    SPACED_ROW,
    TOUCHING_ROW,
    foot,
    narrow_epub,
    touching_row,
    unreadable,
    write_text_epub,
)

from pgnify import doc_tools, paragraphs
from pgnify.doc_tools import doc_info, doc_search, doc_text, lines_of, merged_lines
from pgnify.paragraphs import Continued, page_cuts, paragraph_at, paragraph_numbers
from pgnify.prose import book_prose

# The id doc_text gives the test book's one picture.
BOARD = "bb2db0"
MARKS = re.compile(r"^(?:¶\d+|\(continues ¶\d+ of page \d+\)) ", re.M)
DIAGRAMS = (
    '<p>Before.</p><div><img src="board.png" alt=""/><br/><a href="x">Back to the text</a></div>'
    '<p>&#160;</p><p> </p><div class="figcenter"><a href="y"><img src="board.png" alt="d"/></a>'
    "</div><p>After.</p>"
)


def _text(book: Path, page: int, **arguments: Any) -> str:
    return doc_text(str(book), page, **arguments)["pages"][0]["text"]


def test_each_block_that_begins_on_a_page_has_a_number_counted_from_1(primer: Path) -> None:
    # Page 9 begins inside paragraph 13 of page 8, then has a diagram and eight paragraphs.
    page = paragraph_numbers(str(primer))[9]
    assert list(page.lines.values()) == list(range(1, 10))
    assert page.first == 0 and page.continues == Continued(13, 8)
    with pymupdf.open(primer) as doc:
        lines = lines_of(doc, 9)
    assert lines[sorted(page.lines)[0]] == "[picture 1: ea8fc8]"
    assert lines[sorted(page.lines)[1]] == "White to move draws"


def test_a_self_closed_title_or_script_does_not_hide_the_rest_of_the_document() -> None:
    for hidden in ("<title/>", '<script src="x.js"/>'):
        markup = paragraphs._Blocks(lambda source: None)
        markup.feed(f"<html><head>{hidden}</head><body><p>One.</p><p>Two.</p></body></html>")
        markup.close()
        assert markup.starts == {0, 4} and "".join(markup.text) == "One.Two."


def test_a_block_that_holds_only_a_picture_is_a_paragraph_of_its_own(tmp_path: Path) -> None:
    book = write_text_epub(tmp_path / "diagrams.epub", DIAGRAMS)
    text = _text(book, 1)
    assert [(line.split() or [""])[0] for line in text.splitlines()] == [
        "¶1",
        "¶2",
        "¶3",
        "",
        "¶4",
        "¶5",
    ]
    assert re.fullmatch(r"¶4 \[picture 2: [0-9a-f]{6}\]", text.splitlines()[4])
    # A block with a picture and then text has the picture's line and the text's line.
    assert re.fullmatch(r"¶2 \[picture 1: [0-9a-f]{6}\]", text.splitlines()[1])
    assert text.splitlines()[2] == "¶3 Back to the text"
    # No number is left on a block that holds only white space.
    assert text.splitlines()[3].strip() == ""


def test_a_figurine_the_layout_draws_alone_on_a_line_of_a_paragraph_has_no_number(
    lone_picture: Path,
) -> None:
    page = paragraph_numbers(str(lone_picture))[1]
    with pymupdf.open(lone_picture) as doc:
        lines = lines_of(doc, 1)
    assert re.fullmatch(r"\[picture 2: [0-9a-f]{6}\]", lines[-1].strip())
    assert len(lines) - 1 not in page.lines
    # The same figurine printed again at the top of the next page begins no paragraph either.
    second = paragraph_numbers(str(lone_picture))[2]
    assert 0 not in second.lines
    assert second.continues == Continued(15, 1)


def test_a_page_that_begins_inside_a_paragraph_names_the_page_it_began_on(tmp_path: Path) -> None:
    words = " ".join(f"word{number}" for number in range(700))
    book = write_text_epub(tmp_path / "long.epub", f"<p>One.</p><p>{words}</p><p>Two.</p>")
    count = doc_info(str(book))["page_count"]
    assert count >= 3
    assert _text(book, 1).startswith("¶1 One.\n¶2 word0 ")
    for page in (2, 3):
        assert _text(book, page).startswith("(continues ¶2 of page 1) ")
    # The last page numbers its own first block from 1.
    assert _text(book, count).endswith("\n¶1 Two.\n")


def test_numbers_are_the_same_with_or_without_pieces_known_and_in_any_range(
    lone_picture: Path,
) -> None:
    path = str(lone_picture)
    identifier = re.findall(r"\[picture \d+: ([0-9a-f]{6})\]", _text(lone_picture, 1))[0]

    alone = {page: doc_text(path, page)["pages"][0]["text"] for page in (1, 2, 3)}
    known = {
        page: doc_text(path, page, known={identifier: "R"})["pages"][0]["text"]
        for page in (1, 2, 3)
    }
    whole = {item["page"]: item["text"] for item in doc_text(path, 1, 3)["pages"]}
    for page in (1, 2, 3):
        assert (
            MARKS.findall(alone[page]) == MARKS.findall(known[page]) == MARKS.findall(whole[page])
        )
    assert MARKS.findall(alone[2])[0] == "(continues ¶15 of page 1) "
    # The pieces change the text itself.
    assert "Rc1" in known[2] and "Rc1" not in alone[2]


def test_a_pdf_and_an_epub_whose_markup_cannot_be_read_have_no_numbers(
    two_pages: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "¶" not in _text(two_pages, 1) + _text(two_pages, 2)
    book = write_text_epub(tmp_path / "unreadable.epub", "<p>Some words here.</p>")

    monkeypatch.setattr(paragraphs, "_markup", unreadable)
    assert paragraph_numbers(str(book)) == {}
    assert page_cuts(str(book)) == {}
    assert _text(book, 1) == "Some words here.\n"


def test_the_paragraph_of_an_entry_is_given_only_on_the_page_where_it_begins(
    tmp_path: Path,
) -> None:
    body = '<h1>One</h1><p>Text.</p><h1 id="two">Two</h1><p>More text.</p>'
    book = write_text_epub(tmp_path / "pages.epub", body)
    assert paragraph_at(str(book), "OEBPS/text.xhtml#two", 1) == 3
    assert paragraph_at(str(book), "OEBPS/text.xhtml#two", 2) is None


def test_the_lines_doc_text_numbers_are_the_lines_that_begin_a_block(primer: Path) -> None:
    numbers = paragraph_numbers(str(primer))
    with pymupdf.open(primer) as doc:
        for page in range(1, doc.page_count + 1):
            lines = lines_of(doc, page, numbers[page].cuts)
            numbered = [
                line.split(" ", 1)[1]
                for line in _text(primer, page).splitlines()
                if re.match(r"\u00b6\d+ ", line)
            ]
            assert numbered == [lines[index] for index in sorted(numbers[page].lines)]


def test_a_picture_begins_a_block_only_before_a_line_break_the_blocks_end_or_another_picture(
    tmp_path: Path,
) -> None:
    made = itertools.count()

    def blocks(body: str) -> list[tuple[int, str | None]]:
        book = write_text_epub(tmp_path / f"blocks{next(made)}.epub", body)
        return paragraphs._markup(str(book)).pictures

    image = '<img src="board.png" alt="N"/>'
    assert blocks(f"<p>Before.</p><div>{image}</div><p>After.</p>") == [(7, BOARD)]
    assert blocks(f"<p>Before.</p><div>{image}<br/><a>Back</a></div>") == [(7, BOARD)]
    assert blocks(f"<p>Before.</p><p>{image}{image} c1 and more.</p>") == [(7, BOARD)]
    # A picture then text, in the same line of the markup, is part of the paragraph's text.
    assert blocks(f"<p>Before.</p><p>{image} c1 and more.</p>") == []
    assert blocks(f"<p>Before.</p><p>{image}<span> c1</span> and more.</p>") == []
    # And a picture after text begins nothing.
    assert blocks(f"<p>Before {image}</p><p>After.</p>") == []


def test_a_figurine_the_layout_prints_at_the_foot_of_a_page_begins_no_block(tmp_path: Path) -> None:
    figurine = '<img src="board.png" alt="R"/>'

    def body(lines: int) -> str:
        prose = "".join(
            f"<p>Line {n} of the plain prose that fills the page up.</p>" for n in range(lines)
        )
        after = "".join(f"<p>Next {n} text of the following page.</p>" for n in range(60))
        return (
            f"{prose}<p>Soon White may continue by 10.</p>"
            f"<p>{figurine} c1 and after that the knight can head for d2.</p>{after}"
        )

    book = foot(tmp_path, range(10, 18), body)
    with pymupdf.open(book) as doc:
        last = len(lines_of(doc, 1)) - 1
    numbers = paragraph_numbers(str(book))
    # The figurine at the foot is the layout's: the paragraph that begins with it begins on page 2.
    assert last not in numbers[1].lines
    assert 0 in numbers[2].lines and numbers[2].continues is None
    assert not re.search(r"^¶\d+ \[picture \d+: [0-9a-f]{6}\]$", _text(book, 1), re.M)


def test_a_diagram_after_the_figurine_that_ends_a_paragraph_is_a_paragraph_of_its_own(
    tmp_path: Path,
) -> None:
    def body(extra: int) -> str:
        words = " ".join(["word"] * (8 + extra))
        return (
            f'<p>{words} the move is <img src="board.png" alt="R"/></p>'
            '<div><img src="board.png" alt="D"/></div><p>After it.</p>'
        )

    for extra in range(40):
        book = write_text_epub(tmp_path / f"edge{extra}.epub", body(extra))
        with pymupdf.open(book) as doc:
            text = lines_of(doc, 1)
        if len(text) >= 3 and all(line.startswith("[picture") for line in text[-3:-1]):
            break
    else:
        raise AssertionError("no layout puts the figurine alone on a line before the diagram")
    numbers = paragraph_numbers(str(book))[1].lines
    figurine, diagram = len(text) - 3, len(text) - 2
    assert figurine not in numbers and numbers[diagram] == 2
    assert numbers[len(text) - 1] == 3


def test_lines_of_pictures_are_matched_to_the_blocks_that_begin_with_a_picture_by_the_picture() -> (
    None
):
    def blocks(lines: list[str], here: list[str | None], first: int) -> list[int]:
        return paragraphs._blocks_among(lines, here, first, {"aaaaaa", "bbbbbb"})

    both = ["[picture 1: aaaaaa]", "[picture 2: bbbbbb]"]
    # A diagram, then a figurine the layout prints at the foot for the next paragraph.
    assert blocks(both, ["aaaaaa"], 10) == [10]
    # A figurine that ends a paragraph, then a diagram.
    assert blocks(both[::-1], ["aaaaaa"], 10) == [11]
    # Where the pictures are the same, the last lines are the blocks'.
    same = ["[picture 1: aaaaaa]", "[picture 2: aaaaaa]", "[picture 3: aaaaaa]"]
    assert blocks(same, ["aaaaaa", "aaaaaa"], 0) == [1, 2]
    assert blocks(same, ["aaaaaa"], 0) == [2]
    # A block whose picture no line has, as an SVG's, is the last line with a picture the markup
    # does not hold, else the last line; where no line is left it is none.
    unseen = ["[picture 1: aaaaaa]", "[picture 2: dddddd]", "[picture 3: aaaaaa]"]
    assert blocks(unseen, ["cccccc"], 0) == [1]
    assert blocks(both, ["cccccc"], 0) == [1]
    assert blocks(both[:1], ["cccccc", "cccccc"], 0) == [0]
    assert blocks(both, [None], 0) == [1]
    here: list[str | None] = ["aaaaaa", "bbbbbb"]
    assert blocks(both, here, 0) == [0, 1] and here == []


def test_cells_the_layout_sets_on_one_line_each_begin_a_line_with_a_number_of_their_own(
    tmp_path: Path,
) -> None:
    book = write_text_epub(
        tmp_path / "row.epub", f"<p>Before.</p>{TOUCHING_ROW}{SPACED_ROW}<p>After.</p>"
    )
    with pymupdf.open(book) as doc:
        laid_out = lines_of(doc, 1)
    # The layout runs the cells together, touching and then a space apart.
    assert laid_out == [
        "Before.",
        "26.\xa0Kt\xa0x\xa0QKt\xa0-\xa0B\xa05",
        "9.\xa0B\xa0-\xa0Q\xa03 Kt\xa0x\xa0B",
        "After.",
    ]
    assert _text(book, 1).replace("\xa0", " ") == (
        "¶1 Before.\n¶2 26. Kt x Q\n¶3 Kt - B 5\n¶4 9. B - Q 3\n¶5 Kt x B\n¶6 After.\n"
    )
    numbers = paragraph_numbers(str(book))[1]
    assert numbers.cuts == {1: (10,), 2: (11,)}
    assert numbers.lines == {0: 1, 1: 2, 2: 3, 3: 4, 4: 5, 5: 6}
    with pymupdf.open(book) as doc:
        assert lines_of(doc, 1, numbers.cuts)[2] == "Kt\xa0-\xa0B\xa05"
    assert page_cuts(str(book)) == {1: numbers.cuts}


def test_the_prose_of_a_book_reads_cells_cut_apart_as_doc_text_gives_them(tmp_path: Path) -> None:
    book = write_text_epub(tmp_path / "row.epub", TOUCHING_ROW)
    assert book_prose(book).readings == (" Kt x Q Kt B ",)


def test_the_prose_of_a_book_joins_a_line_break_after_a_dash_as_the_markup_has_it(
    tmp_path: Path,
) -> None:
    for sign, joint in (("\u2014", "-"), (" \u2014 ", " ")):
        words = f"Black resigns at once{sign}White wins the pawn."
        book = narrow_epub(tmp_path / "dash.epub", words)
        with pymupdf.open(book) as doc:
            assert lines_of(doc, 1)[0].endswith("\u2014")
        assert book_prose(book).readings == (f" Black resigns at once{joint}White wins the pawn ",)


def test_a_hit_on_a_page_with_cut_lines_joins_its_lines_by_the_paragraphs_doc_text_gives(
    tmp_path: Path,
) -> None:
    # The line after the figurine goes on with its paragraph, so the move is joined there.
    figurine = '<img src="board.png" alt="N"/>'
    book = write_text_epub(
        tmp_path / "joined.epub", f"{TOUCHING_ROW}<p>Then {figurine}<br/>f3 follows.</p>"
    )
    known = {BOARD: "N"}
    assert _text(book, 1, known=known).endswith("\n¶3 Then Nf3 follows.\n")
    (hit,) = doc_search(str(book), "Nf3", known)["hits"]
    assert hit["line"] == "Then Nf3 follows."


def test_a_hit_on_a_cut_cell_gives_the_cell_as_its_line(tmp_path: Path) -> None:
    book = write_text_epub(tmp_path / "row.epub", f"<p>Before.</p>{TOUCHING_ROW}")
    with pymupdf.open(book) as doc:
        assert "26.\xa0Kt\xa0x\xa0QKt\xa0-\xa0B\xa05" in lines_of(doc, 1)
    for query, cell in (("Kt - B 5", "Kt - B 5"), ("26.", "26. Kt x Q"), ("Q", "26. Kt x Q")):
        hits = [hit for hit in doc_search(str(book), query)["hits"] if hit["line"] != "Before."]
        assert [hit["line"].replace("\xa0", " ") for hit in hits] == [cell]
    # The box of a hit is the text's own, wherever the cut falls among the characters.
    (hit,) = doc_search(str(book), "Kt - B 5")["hits"]
    (first,) = doc_search(str(book), "26.")["hits"]
    assert first["box"][2] <= hit["box"][0]


FIGURE = '<img src="board.png" alt="N" style="height:1em"/>'


@pytest.mark.parametrize(
    ("body", "cells"),
    [
        (
            f'<table style="width:30%"><tr><td style="width:50%"> 2. {FIGURE}f3</td>'
            f'<td style="width:40%">{FIGURE}c6</td></tr></table>',
            ["2. Nf3", "Nc6"],
        ),
        (
            f"<table><tr><td>2</td><td>{FIGURE}f3</td><td>{FIGURE}c6</td></tr></table>",
            ["2", "Nf3", "Nc6"],
        ),
    ],
)
def test_a_cell_that_begins_with_a_figurine_is_cut_before_it_and_keeps_its_square(
    tmp_path: Path, body: str, cells: list[str]
) -> None:
    book = write_text_epub(tmp_path / "figures.epub", f"<p>Before.</p>{body}<p>After.</p>")
    with pymupdf.open(book) as doc:
        # The layout runs the cells together, a figurine in each, on one line.
        assert len(lines_of(doc, 1)) == 3
    expected = ["Before.", *cells, "After."]
    lines = _text(book, 1, known={BOARD: "N"}).splitlines()
    assert lines == [f"¶{number} {cell}" for number, cell in enumerate(expected, start=1)]
    # Where the pieces are not known, each mark stays with the square it is before.
    marked = _text(book, 1).splitlines()
    pictures = itertools.count(1)
    for number, cell in enumerate(expected, start=1):
        mark = f"[picture {next(pictures)}: {BOARD}]" if "N" in cell else ""
        assert marked[number - 1] == f"¶{number} " + cell.replace("N", mark)


def test_the_parts_of_a_cut_line_have_the_boxes_of_their_own_characters(tmp_path: Path) -> None:
    book = write_text_epub(tmp_path / "wide.epub", touching_row("W W W W", "i i i i"))
    numbers = paragraph_numbers(str(book))[1]
    with pymupdf.open(book) as doc:
        (whole,) = merged_lines(doc[0])
        first, second = merged_lines(doc[0], numbers.cuts)
        fourth = doc[0].search_for("W")[-1]
        # Shared in proportion to their characters, the first part would end before the fourth W,
        # which is wide, begins.
        proportional = whole[0].x0 + whole[0].width * len(first[1]) / len(whole[1])
        assert proportional < fourth.x0
        assert (fourth.tl + fourth.br) / 2 in first[0]
        assert first[0].x1 == second[0].x0
    lines = [hit["line"].replace("\xa0", " ") for hit in doc_search(str(book), "W")["hits"]]
    assert lines == ["W W W W"] * 4
    assert [hit["line"] for hit in doc_search(str(book), "i")["hits"]] == [second[1]] * 4


def test_a_hit_on_the_end_of_a_phrase_broken_across_lines_does_not_take_the_line_below(
    tmp_path: Path,
) -> None:
    lines = [
        "Then the knight takes the open",
        "file and holds it for a while.",
        "It is the only open file.",
    ]
    book = write_text_epub(tmp_path / "broken.epub", f"<p>{'<br/>'.join(lines)}</p>")
    with pymupdf.open(book) as doc:
        assert lines_of(doc, 1) == lines
        boxes = doc[0].search_for("open file")
        # The layout's boxes of neighbouring lines overlap, so that a box on the second line also
        # overlaps the third, which holds the whole phrase.
        assert len(boxes) == 3 and boxes[1].intersects(doc[0].search_for("It is")[0])
    hits = doc_search(str(book), "open file")["hits"]
    assert [hit["line"] for hit in hits] == lines


def test_a_hit_whose_box_reaches_into_the_cell_beside_it_gets_the_cell_that_holds_its_text(
    tmp_path: Path,
) -> None:
    book = write_text_epub(tmp_path / "row.epub", touching_row("14. W x W", "Q - B 5"))
    with pymupdf.open(book) as doc:
        parts = merged_lines(doc[0], paragraph_numbers(str(book))[1].cuts)
    first, second = parts
    # A box on the last W that ends beyond the first part, with its middle in the second.
    box = pymupdf.Rect(first[0].x1 - 1, first[0].y0, first[0].x1 + 3, first[0].y1)
    assert (box.tl + box.br) / 2 in second[0]
    assert doc_tools._hit_line(box, "W", parts) == 0
    assert doc_tools._hit_line(box, "Q", parts) == 1
