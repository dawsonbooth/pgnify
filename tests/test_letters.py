"""Tests of figurines shown and taken as letters once their pieces are known."""

import json
import re
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from mcp.types import CallToolResult, TextContent
from support import call_tools, png, write_text_epub

from pgnify import chess_tools, doc_tools
from pgnify.chess_tools import read_games, record_pieces
from pgnify.copies import CopyingGameSpec, _Pages, build_pgn, copy_passage
from pgnify.doc_tools import doc_search, doc_text, joined_lines, letter_pictures, lines_of


def _identifier(book: Path) -> str:
    """The id of the figurine in the book's first move, "2 [picture 1: id] c3"."""
    (identifier,) = re.findall(
        r"\[picture 1: ([0-9a-f]{6})\]", doc_text(str(book), 1)["pages"][0]["text"]
    )
    return identifier


def _diagram(book: Path) -> str:
    """The id of the diagram, the book's second picture."""
    (identifier,) = re.findall(
        r"\[picture 2: ([0-9a-f]{6})\]", doc_text(str(book), 1)["pages"][0]["text"]
    )
    return identifier


def _call(book: Path, folder: Path, tool: str, arguments: dict[str, Any]) -> CallToolResult:
    """A fresh session's call of a tool."""
    (result,) = call_tools(book, folder, [(tool, arguments)])
    return result


def _text(book: Path, folder: Path, **arguments: Any) -> dict[str, Any]:
    """A fresh session's doc_text of the book's first page."""
    result = _call(book, folder, "doc_text", {"first_page": 1, **arguments})
    assert not result.is_error, result.content
    assert result.structured_content is not None
    return result.structured_content


def _line(book: Path, folder: Path) -> str:
    """The first line of the book's first page, as doc_text shows it."""
    return _text(book, folder)["pages"][0]["text"].splitlines()[0]


def _said(result: CallToolResult) -> str:
    assert result.is_error
    (content,) = result.content
    assert isinstance(content, TextContent)
    return content.text


def _record(folder: Path) -> dict[str, Any]:
    (record,) = (folder / ".pgnify" / "books").glob("*/pictures.json")
    return json.loads(record.read_text(encoding="utf-8"))


def _moves(*sans: str) -> dict[str, Any]:
    return {"moves": [{"san": san} for san in sans]}


def test_a_picture_before_a_square_or_a_capture_is_a_letter_joined_to_it_as_a_move() -> None:
    known = {"0ebed3": "N", "9f7cf6": "B"}
    text = "2 [picture 1: 0ebed3] f3! and 5 [picture 2: 9f7cf6] xf2, then [picture 3: 0ebed3]bd2."
    applied: dict[str, str] = {}
    assert letter_pictures(text, known, applied) == "2 Nf3! and 5 Bxf2, then Nbd2."
    assert applied == known


def test_a_picture_that_stands_apart_from_a_square_is_a_letter_on_its_own() -> None:
    known = {"9f7cf6": "B"}
    assert letter_pictures("the [picture 4: 9f7cf6] is out", known) == "the B is out"
    # A picture that ends a line is joined to the next line's square by joined_lines, not here.
    assert letter_pictures("the [picture 4: 9f7cf6]\nf3", known) == "the B\nf3"


def test_a_picture_whose_piece_is_not_known_stays_as_it_is() -> None:
    text = "2 [picture 1: 0ebed3] f3 and [picture 2: 111111]."
    assert letter_pictures(text, {"9f7cf6": "B"}) == text
    assert letter_pictures(text, {}) == text


def test_doc_text_shows_known_pieces_as_letters_and_names_them(inline_picture: Path) -> None:
    identifier = _identifier(inline_picture)
    shown = doc_text(str(inline_picture), 1, known={identifier: "N"})
    text = shown["pages"][0]["text"]
    assert text.startswith("2 Nc3\nWhite develops.\n[picture 2: ")  # the diagram stays a picture
    assert shown["figurines"] == {identifier: "N"}
    assert "figurines_unsettled" not in shown


def test_doc_text_changes_nothing_before_a_piece_is_known(inline_picture: Path) -> None:
    shown = doc_text(str(inline_picture), 1)
    assert shown["pages"][0]["text"].startswith(f"2 [picture 1: {_identifier(inline_picture)}] c3")
    assert "figurines" not in shown and "figurines_unsettled" not in shown
    assert doc_text(str(inline_picture), 1, known={}, unsettled={}) == shown


def test_a_hit_gives_the_line_as_doc_text_shows_it_where_it_holds_a_known_picture(
    inline_picture: Path,
) -> None:
    identifier = _identifier(inline_picture)
    (before,) = doc_search(str(inline_picture), "c3")["hits"]
    (after,) = doc_search(str(inline_picture), "c3", {identifier: "N"})["hits"]
    assert before["line"] == " c3" and after["line"] == "2 Nc3"
    assert {key: after[key] for key in ("page", "box")} == {
        key: before[key] for key in ("page", "box")
    }
    # A line without the picture is as it was.
    assert doc_search(str(inline_picture), "develops", {identifier: "N"}) == doc_search(
        str(inline_picture), "develops"
    )


def test_a_query_finds_the_move_as_doc_text_shows_it(inline_picture: Path) -> None:
    identifier = _identifier(inline_picture)
    assert doc_search(str(inline_picture), "Nc3")["hits"] == []
    (hit,) = doc_search(str(inline_picture), "nc3", {identifier: "N"})["hits"]
    assert hit["line"] == "2 Nc3" and hit["page"] == 1
    # Where the text layer finds it too, it is one hit.
    assert len(doc_search(str(inline_picture), "c3", {identifier: "N"})["hits"]) == 1


def test_pieces_given_to_doc_text_are_shown_by_doc_text_and_doc_search_in_a_later_session(
    inline_picture: Path, tmp_path: Path
) -> None:
    identifier = _identifier(inline_picture)
    assert _line(inline_picture, tmp_path) == f"2 [picture 1: {identifier}] c3"
    given = _text(inline_picture, tmp_path, pieces={identifier: "N"})
    assert given["pages"][0]["text"].startswith("2 Nc3\n")
    assert given["figurines"] == {identifier: "N"}
    # A second session on the book is told nothing, and shows letters.
    assert _line(inline_picture, tmp_path) == "2 Nc3"
    found = _call(inline_picture, tmp_path, "doc_search", {"query": "Nc3"}).structured_content
    assert found is not None and [hit["line"] for hit in found["hits"]] == ["2 Nc3"]


def test_a_later_pieces_replaces_an_earlier_one(inline_picture: Path, tmp_path: Path) -> None:
    identifier = _identifier(inline_picture)
    _text(inline_picture, tmp_path, pieces={identifier: "N"})
    again = _text(inline_picture, tmp_path, pieces={identifier: "B"})
    assert again["pages"][0]["text"].startswith("2 Bc3\n")
    assert again["figurines"] == {identifier: "B"}
    assert _line(inline_picture, tmp_path) == "2 Bc3"


def test_null_withdraws_a_piece_given_for_a_picture(inline_picture: Path, tmp_path: Path) -> None:
    identifier = _identifier(inline_picture)
    _text(inline_picture, tmp_path, pieces={identifier: "N"})
    withdrawn = _text(inline_picture, tmp_path, pieces={identifier: None})
    assert withdrawn["pages"][0]["text"].startswith(f"2 [picture 1: {identifier}] c3")
    assert "figurines" not in withdrawn
    assert _line(inline_picture, tmp_path).startswith("2 [picture 1:")
    assert _record(tmp_path) == {"@given": {}}
    # In a build too. The moves settle this piece, so the game still reads it.
    spec = _moves("e4", "e5", f"[{identifier}]c3")
    built = _call(
        inline_picture,
        tmp_path,
        "build_pgn",
        {"spec": spec, "name": "g", "pieces": {identifier: "N"}},
    )
    assert built.structured_content is not None and built.structured_content["ok"] is True
    assert _record(tmp_path) == {"@given": {identifier: "N"}, "g": {identifier: "N"}}
    again = _call(
        inline_picture,
        tmp_path,
        "build_pgn",
        {"spec": spec, "name": "g", "pieces": {identifier: None}},
    )
    assert again.structured_content is not None and again.structured_content["ok"] is True
    assert _record(tmp_path) == {"@given": {}, "g": {identifier: "N"}}
    # Only a picture's piece can be withdrawn.
    refused = _call(inline_picture, tmp_path, "doc_text", {"first_page": 1, "pieces": {"♘": None}})
    assert "only a picture's piece can be withdrawn" in _said(refused)


def test_a_doc_text_that_fails_keeps_none_of_its_pieces(
    inline_picture: Path, tmp_path: Path
) -> None:
    identifier = _identifier(inline_picture)
    failed = _call(
        inline_picture, tmp_path, "doc_text", {"first_page": 9, "pieces": {identifier: "B"}}
    )
    assert failed.is_error
    assert _line(inline_picture, tmp_path).startswith("2 [picture 1:")
    assert not list((tmp_path / ".pgnify" / "books").glob("*/pictures.json"))


def test_doc_text_refuses_a_character_key_and_says_whose_it_is(
    inline_picture: Path, tmp_path: Path
) -> None:
    refused = _call(inline_picture, tmp_path, "doc_text", {"first_page": 1, "pieces": {"♘": "N"}})
    assert "characters are for build_pgn's pieces" in _said(refused)


def test_a_diagram_given_a_piece_by_mistake_can_be_forgotten(
    inline_picture: Path, tmp_path: Path
) -> None:
    diagram = _diagram(inline_picture)
    mistaken = _text(inline_picture, tmp_path, pieces={diagram: "N"})
    assert f"[picture 2: {diagram}]" not in mistaken["pages"][0]["text"]
    fixed = _text(inline_picture, tmp_path, pieces={diagram: None})
    assert f"[picture 2: {diagram}]" in fixed["pages"][0]["text"]


def test_a_build_keeps_for_the_book_only_the_pieces_its_moves_and_comments_used(
    inline_picture: Path, tmp_path: Path
) -> None:
    identifier, diagram = _identifier(inline_picture), _diagram(inline_picture)
    spec = _moves("e4", "e5", f"[{identifier}]c3")
    refused = _call(
        inline_picture,
        tmp_path,
        "build_pgn",
        {"spec": _moves("e4", f"[{identifier}]c8"), "pieces": {identifier: "R"}},
    )
    assert refused.structured_content is not None and refused.structured_content["ok"] is False
    assert _line(inline_picture, tmp_path).startswith("2 [picture 1:")
    # An ok build with no name keeps the piece its move used, not the one nothing used.
    built = _call(
        inline_picture,
        tmp_path,
        "build_pgn",
        {"spec": spec, "pieces": {identifier: "N", diagram: "B"}},
    )
    assert built.structured_content is not None and built.structured_content["ok"] is True
    assert _record(tmp_path) == {"@given": {identifier: "N"}}
    assert _line(inline_picture, tmp_path) == "2 Nc3"


def test_a_picture_a_game_read_from_its_moves_is_a_letter_in_a_later_session(
    inline_picture: Path, tmp_path: Path
) -> None:
    identifier = _identifier(inline_picture)
    _call(
        inline_picture,
        tmp_path,
        "build_pgn",
        {"spec": _moves("e4", "e5", f"[{identifier}]c3"), "name": "g"},
    )
    assert _line(inline_picture, tmp_path) == "2 Nc3"


def test_a_picture_the_record_reads_two_ways_stays_a_picture_and_is_named(
    inline_picture: Path, tmp_path: Path
) -> None:
    identifier = _identifier(inline_picture)
    _call(inline_picture, tmp_path, "build_pgn", {"spec": _moves("e4"), "name": "g"})
    (folder,) = (tmp_path / ".pgnify" / "books").glob("*")
    (folder / "pictures.json").write_text(
        json.dumps({"a": {identifier: "N"}, "b": {identifier: "B"}}), encoding="utf-8"
    )
    shown = _text(inline_picture, tmp_path)
    assert shown["pages"][0]["text"].startswith(f"2 [picture 1: {identifier}] c3")
    assert shown["figurines_unsettled"] == {identifier: {"N": ["a"], "B": ["b"]}}
    assert "figurines" not in shown


def test_a_piece_given_against_what_a_saved_games_moves_read_is_refused_naming_the_game(
    inline_picture: Path, tmp_path: Path
) -> None:
    identifier = _identifier(inline_picture)
    spec = _moves("e4", "e5", f"[{identifier}]c3")
    _call(inline_picture, tmp_path, "build_pgn", {"spec": spec, "name": "g"})
    before = _record(tmp_path)
    refused = _call(
        inline_picture, tmp_path, "doc_text", {"first_page": 1, "pieces": {identifier: "B"}}
    )
    assert "the moves of game 'g' read it as N: give N, or build that game again" in _said(refused)
    other = _call(
        inline_picture,
        tmp_path,
        "build_pgn",
        {"spec": spec, "name": "h", "pieces": {identifier: "B"}},
    )
    assert "gives the picture" in _said(other) and "the moves of game 'g'" in _said(other)
    assert _record(tmp_path) == before
    # The game itself may be built again with the piece it means.
    again = _call(
        inline_picture,
        tmp_path,
        "build_pgn",
        {"spec": _moves("e4", "e5", f"[{identifier}]c4"), "name": "g", "pieces": {identifier: "B"}},
    )
    assert again.structured_content is not None and again.structured_content["ok"] is True


def test_a_build_that_fails_on_a_piece_given_earlier_says_so_and_how_to_change_it(
    inline_picture: Path, tmp_path: Path
) -> None:
    identifier = _identifier(inline_picture)
    _text(inline_picture, tmp_path, pieces={identifier: "B"})
    failed = _call(
        inline_picture,
        tmp_path,
        "build_pgn",
        {"spec": _moves("e4", "e5", f"[{identifier}]c3"), "name": "g"},
    )
    assert failed.structured_content is not None and failed.structured_content["ok"] is False
    message = failed.structured_content["errors"][0]["message"]
    assert (
        f"the picture {identifier} as B is kept for this book from pieces given earlier" in message
    )
    assert "null to withdraw it" in message
    fixed = _call(
        inline_picture,
        tmp_path,
        "build_pgn",
        {
            "spec": _moves("e4", "e5", f"[{identifier}]c3"),
            "name": "g",
            "pieces": {identifier: "N"},
        },
    )
    assert fixed.structured_content is not None and fixed.structured_content["ok"] is True


def test_a_build_whose_pieces_cannot_be_kept_still_returns_its_result(
    inline_picture: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    identifier = _identifier(inline_picture)

    def full(*arguments: Any, **keywords: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("pgnify.chess_tools.record_pieces", full)
    result = build_pgn(
        {"moves": _moves("e4", "e5", f"[{identifier}]c3")["moves"]},
        figurines=str(tmp_path / "pictures.json"),
        pieces={identifier: "N"},
    )
    assert result["ok"] is True
    assert result["pieces_not_kept"] == "the pieces could not be kept for the book: disk full"


def _copied(book: Path, copy: dict[str, Any], pieces: dict[str, str]) -> str:
    result = build_pgn({"comment": [copy]}, book=str(book), pieces=pieces)
    assert result["ok"] is True, result["errors"]
    return read_games(result["pgn"])[0].comment


def test_a_copy_may_quote_the_text_with_its_letters_or_with_the_pictures_mark(
    inline_picture: Path,
) -> None:
    identifier = _identifier(inline_picture)
    pieces = {identifier: "N"}
    mark = f"[picture 1: {identifier}]"
    lettered = {"page": 1, "from": "2 Nc3", "to": "develops."}
    marked = {"page": 1, "from": f"2 {mark} c3", "to": "develops."}
    assert _copied(inline_picture, lettered, pieces) == "2 Nc3 White develops."
    assert _copied(inline_picture, marked, pieces) == "2 Nc3 White develops."
    # A fix may quote the mark or the letters too.
    for printed in (f"{mark} c3", "Nc3"):
        fixed = {**lettered, "fix": [[printed, "Nc4"]]}
        assert _copied(inline_picture, fixed, pieces) == "2 Nc4 White develops."


def test_a_copy_error_shows_the_text_around_it_with_letters(inline_picture: Path) -> None:
    identifier = _identifier(inline_picture)
    with (
        _Pages(str(inline_picture), {identifier: "N"}) as pages,
        pytest.raises(ValueError) as error,
    ):
        copy_passage(pages, {"page": 1, "from": "2 Nc4", "to": "develops."})
    assert "2 Nc3 White develops." in str(error.value)
    assert "[picture 1" not in str(error.value)


def test_a_copy_leaves_a_picture_whose_piece_is_not_known_as_a_mark(inline_picture: Path) -> None:
    with _Pages(str(inline_picture)) as pages:
        passage = copy_passage(pages, {"page": 1, "from": "2", "to": "c3"})[0]
    assert passage == f"2 [picture 1: {_identifier(inline_picture)}] c3"
    assert doc_tools.letter_pictures(passage, {}) == passage


IMAGE = '<img src="board.png" alt="Q"/>'
BROKEN = (
    f"<p>Black plays dxe5 {IMAGE}<br/>a5+ 7 Kd1 and then 19 {IMAGE}<br/>xe3 (or 19 Kf1).</p>"
    f"<p>Next {IMAGE}</p><p>f3 starts a paragraph.</p>"
)


@pytest.fixture
def broken(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """An EPUB whose lines end with a figurine, the move's square or capture beginning the next
    line, as Logical Chess sets "dxe5 Q" and "a5+": two of them in a paragraph, and a figurine at
    the end of a paragraph before one that begins with a square."""
    book = write_text_epub(tmp_path / "broken.epub", BROKEN)
    text = doc_text(str(book), 1)["pages"][0]["text"]
    assert "[picture 1: " in text and "]\na5+" in text and "]\nxe3" in text
    return book, dict.fromkeys(re.findall(r"\[picture \d+: ([0-9a-f]{6})\]", text), "Q")


def test_a_figurine_ending_a_line_is_joined_to_the_square_that_begins_the_next_in_its_paragraph(
    broken: tuple[Path, dict[str, str]],
) -> None:
    book, known = broken
    text = doc_text(str(book), 1, known=known)["pages"][0]["text"]
    assert "Black plays dxe5 Qa5+ 7 Kd1 and then 19 Qxe3 (or 19 Kf1)." in text
    # Not across a paragraph's number: a paragraph that ends with a figurine stays apart from the
    # next.
    assert "\n\u00b62 Next Q\n\u00b63 f3 starts a paragraph." in text


def test_a_hit_and_a_copy_show_the_joined_move_as_doc_text_does(
    broken: tuple[Path, dict[str, str]],
) -> None:
    book, known = broken
    for query in ("Kd1", "Kf1", "Qxe3"):
        (hit,) = doc_search(str(book), query, known)["hits"]
        assert hit["line"] == "Black plays dxe5 Qa5+ 7 Kd1 and then 19 Qxe3 (or 19 Kf1)."
    with _Pages(str(book), known) as pages:
        copied = copy_passage(pages, {"page": 1, "from": "dxe5 Qa5+", "to": "Qxe3"})[0]
        marked = copy_passage(pages, {"page": 1, "from": "dxe5", "to": "19 Qxe3"})[0]
        paragraph = copy_passage(pages, {"page": 1, "from": "Next", "to": "paragraph."})[0]
    assert copied == "dxe5 Qa5+ 7 Kd1 and then 19 Qxe3"
    assert marked == "dxe5 Qa5+ 7 Kd1 and then 19 Qxe3"
    assert paragraph == "Next Q\nf3 starts a paragraph."


def test_a_copy_over_a_page_that_ends_with_a_known_figurine_is_refused_not_joined(
    lone_picture: Path,
) -> None:
    last = doc_text(str(lone_picture), 1)["pages"][0]["text"].splitlines()[-1]
    (picture,) = re.findall(r"^\[picture \d+: ([0-9a-f]{6})\]$", last)
    with (
        _Pages(str(lone_picture), {picture: "R"}) as pages,
        pytest.raises(ValueError, match="page 1 ends with R: "),
    ):
        copy_passage(pages, {"page": 1, "from": "White might", "to": "Rc1 and"})


def test_lines_join_where_a_known_figurine_ends_one_and_a_square_begins_the_next() -> None:
    lines = ["dxe5 [picture 5: f4c1b7]", "a5+ 7", "Next [picture 5: f4c1b7]", "f3 is a paragraph"]
    known = {"f4c1b7": "Q"}
    assert joined_lines(lines, {3}, known, True) == [[0, 1], [2], [3]]
    assert joined_lines(lines, set(), known, True) == [[0, 1], [2, 3]]
    assert joined_lines(lines, set(), {}, True) == [[0], [1], [2], [3]]
    # A PDF marks no paragraphs, so none of its lines is joined.
    assert joined_lines(lines, set(), known, False) == [[0], [1], [2], [3]]


_QUEEN, _KNIGHT = "[picture 1: aaaaaa]", "[picture 2: bbbbbb]"


@pytest.mark.parametrize(
    ("text", "written"),
    [
        (f"{_KNIGHT} f3!", "Nf3!"),
        (f"({_KNIGHT}c3)", "(Nc3)"),
        (f"2...{_KNIGHT}f6", "2...Nf6"),
        (f"{_QUEEN}x{_KNIGHT}", "QxN"),
        (f"12 {_KNIGHT} f3", "12 Nf3"),
        (f"e8={_QUEEN}+", "e8=Q+"),
        (f"35 e8={_QUEEN} a5", "35 e8=Q a5"),
        (f"a8={_QUEEN} b1={_QUEEN}", "a8=Q b1=Q"),
        (f"a8{_QUEEN} b1", "a8Q b1"),
    ],
)
def test_the_piece_of_a_promotion_is_not_joined_to_the_move_after_it(
    text: str, written: str
) -> None:
    known = {"aaaaaa": "Q", "bbbbbb": "N"}
    assert letter_pictures(text, known) == written


def test_a_typed_move_joins_a_figurine_across_a_line_break_and_a_comment_does_not(
    tmp_path: Path,
) -> None:
    assert chess_tools._given_pictures("1 [bbbbbb]\nc3") == "1 [bbbbbb]c3"
    assert chess_tools._given_pictures("1 [bbbbbb]\nc3", comment=True) == "1 [bbbbbb]\nc3"
    # The piece of a promotion is not joined to the move after it, so that it reads.
    figurines = tmp_path / "pictures.json"
    figurines.write_text(json.dumps({"g": {"aaaaaa": "Q"}}), encoding="utf-8")
    fen = "8/P3k3/8/8/8/8/1p6/4K3 w - - 0 35"
    moved = chess_tools.validate_moves(fen, "35 a8=[aaaaaa] b1=Q", str(figurines))
    assert moved["ok"] is True, moved["error"]


def test_a_comment_reads_the_same_whether_its_figurine_was_known_before_the_build(
    broken: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    book, known = broken
    (picture,) = known
    spec: CopyingGameSpec = {
        "moves": [
            {"san": "e4"},
            {"san": "e5"},
            {
                "san": f"[{picture}]h5",
                "comment": [{"page": 1, "from": "Black plays", "to": "paragraph."}],
            },
        ]
    }
    read = build_pgn(spec, book=str(book), figurines=str(tmp_path / "read.json"))
    given = build_pgn(
        spec, book=str(book), figurines=str(tmp_path / "given.json"), pieces={picture: "Q"}
    )
    assert read["ok"] is True and given["ok"] is True, (read["errors"], given["errors"])
    comment = read_games(read["pgn"])[0].end().comment
    assert comment == read_games(given["pgn"])[0].end().comment
    assert "dxe5 Qa5+ 7 Kd1 and then 19 Qxe3 (or 19 Kf1).\nNext Q\nf3" in comment


def test_a_copy_may_not_begin_or_end_inside_a_move_whose_piece_is_a_picture(
    broken: tuple[Path, dict[str, str]],
) -> None:
    book, known = broken
    with _Pages(str(book), known) as pages:
        with pytest.raises(ValueError, match=r"begins inside the move 'Qa5\+'.*from its piece"):
            copy_passage(pages, {"page": 1, "from": "a5+ 7", "to": "Kd1"})
        for end in ("dxe5 Q", "dxe5 [picture 1: " + next(iter(known)) + "]"):
            with pytest.raises(ValueError, match=r"ends inside the move 'Qa5\+'.*to its end"):
                copy_passage(pages, {"page": 1, "from": "Black plays", "to": end})
        # The move whole, or a letter that is no move's, is no cut.
        assert copy_passage(pages, {"page": 1, "from": "dxe5 Qa5+", "to": "Qa5+"})[0] == "dxe5 Qa5+"
        assert copy_passage(pages, {"page": 1, "from": "Next", "to": "Q"})[0] == "Next Q"


def _pdf_with_a_figurine_ending_a_paragraph(folder: Path) -> Path:
    """A PDF page that ends a paragraph with a figurine, the next paragraph beginning with a square,
    and a move "2 N c3" on one line."""
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    page.insert_text((40, 100), "He keeps the ", fontsize=11)
    x = 40 + pymupdf.get_text_length("He keeps the  ", fontsize=11)
    page.insert_image(pymupdf.Rect(x, 91, x + 9, 102), stream=png(18, 22, 64))
    page.insert_text((40, 140), "e5 was Black's best reply.", fontsize=11)
    x = 40 + pymupdf.get_text_length("2 ", fontsize=11)
    page.insert_text((40, 200), "2 ", fontsize=11)
    page.insert_image(pymupdf.Rect(x, 191, x + 9, 202), stream=png(18, 22, 64))
    page.insert_text((x + 9, 200), " c3", fontsize=11)
    path = folder / "paragraphs.pdf"
    doc.save(path)
    return path


def test_in_a_pdf_a_figurine_is_joined_to_a_square_only_on_its_own_line(tmp_path: Path) -> None:
    book = _pdf_with_a_figurine_ending_a_paragraph(tmp_path)
    (picture,) = set(
        re.findall(r"\[picture \d+: ([0-9a-f]{6})\]", doc_text(str(book), 1)["pages"][0]["text"])
    )
    known = {picture: "B"}
    text = doc_text(str(book), 1, known=known)["pages"][0]["text"]
    assert text == "He keeps the B\ne5 was Black's best reply.\n2 Bc3\n"
    with _Pages(str(book), known) as pages:
        passage = copy_passage(pages, {"page": 1, "from": "He", "to": "c3"})[0]
    assert passage.replace(doc_tools.LINE, " ") == "He keeps the B e5 was Black's best reply. 2 Bc3"
    # The comment keeps it, whether the piece was given or read by the build's moves.
    spec: CopyingGameSpec = {
        "moves": [
            {"san": "e4"},
            {"san": "e5"},
            {
                "san": f"[{picture}]c4",
                "comment": [{"page": 1, "from": "He", "to": "reply."}],
            },
        ]
    }
    read = build_pgn(spec, book=str(book), figurines=str(tmp_path / "read.json"))
    given = build_pgn(
        spec, book=str(book), figurines=str(tmp_path / "given.json"), pieces={picture: "B"}
    )
    for result in (read, given):
        assert result["ok"] is True, result["errors"]
        assert (
            read_games(result["pgn"])[0].end().comment
            == "He keeps the B e5 was Black's best reply."
        )
    # Nor does a hit join them.
    (hit,) = doc_search(str(book), "e5 was", known)["hits"]
    assert hit["line"] == "e5 was Black's best reply."


def test_a_hit_counts_a_query_the_text_layer_finds_and_a_figurine_makes(tmp_path: Path) -> None:
    body = f"<p>After Nf3 he plays 2 {IMAGE} f3 again.</p><p>Later 3 {IMAGE} f3 alone.</p>"
    book = write_text_epub(tmp_path / "counted.epub", body)
    (picture,) = set(
        re.findall(r"\[picture \d+: ([0-9a-f]{6})\]", doc_text(str(book), 1)["pages"][0]["text"])
    )
    hits = doc_search(str(book), "Nf3", {picture: "N"})["hits"]
    assert [hit["line"] for hit in hits].count("After Nf3 he plays 2 Nf3 again.") == 2
    assert len(hits) == 3


def test_a_build_that_fails_on_a_move_a_saved_game_read_otherwise_names_the_game(
    inline_picture: Path, tmp_path: Path
) -> None:
    identifier = _identifier(inline_picture)
    _call(
        inline_picture,
        tmp_path,
        "build_pgn",
        {"spec": _moves("e4", "e5", f"[{identifier}]c3"), "name": "g"},
    )
    failed = _call(
        inline_picture,
        tmp_path,
        "build_pgn",
        {"spec": _moves("e4", "e5", f"[{identifier}]h5"), "name": "h"},
    )
    assert failed.structured_content is not None and failed.structured_content["ok"] is False
    message = failed.structured_content["errors"][0]["message"]
    assert f"the picture {identifier} is read as N by the moves of 'g'" in message
    assert "build that game again to change it" in message


def test_a_piece_is_checked_again_as_it_is_recorded(
    tmp_path: Path,
) -> None:
    figurines = str(tmp_path / "pictures.json")
    (tmp_path / "pictures.json").write_text(json.dumps({"g": {"aaaaaa": "N"}}), encoding="utf-8")
    # The check is made again as the piece is recorded, under the record's lock, so that a game
    # saved since the first check is found.
    with pytest.raises(ValueError, match="the moves of game 'g' read it as N"):
        record_pieces(figurines, {"aaaaaa": "B"})
    record_pieces(figurines, {"aaaaaa": "B"}, besides="g")
    assert json.loads((tmp_path / "pictures.json").read_text()) == {
        "g": {"aaaaaa": "N"},
        "@given": {"aaaaaa": "B"},
    }


def test_a_game_reads_a_picture_when_its_moves_settle_it_whether_or_not_a_piece_was_given(
    tmp_path: Path,
) -> None:
    figurines = str(tmp_path / "pictures.json")
    kept: dict[str, Any] = {"store": str(tmp_path / "games"), "figurines": figurines}
    spec: CopyingGameSpec = {"moves": [{"san": "e4"}, {"san": "e5"}, {"san": "[aaaaaa]c3"}]}
    record_pieces(figurines, {"aaaaaa": "N"})
    assert build_pgn(spec, "g", **kept)["ok"] is True
    # Only a knight can play it, so g reads it, and a piece given since is refused against g.
    assert json.loads((tmp_path / "pictures.json").read_text())["g"] == {"aaaaaa": "N"}
    with pytest.raises(ValueError, match="the moves of game 'g' read it as N"):
        record_pieces(figurines, {"aaaaaa": "B"})
    # A wrong piece given first is withdrawn, and the game then reads it.
    other = str(tmp_path / "other.json")
    record_pieces(other, {"aaaaaa": "B"})
    kept["figurines"] = other
    refused = build_pgn(spec, "g", **kept)
    assert refused["ok"] is False
    assert "or null to withdraw it" in refused["errors"][0]["message"]
    assert build_pgn(spec, "g", pieces={"aaaaaa": None}, **kept)["ok"] is True
    assert json.loads((tmp_path / "other.json").read_text()) == {
        "@given": {},
        "g": {"aaaaaa": "N"},
    }


def test_a_figurine_that_is_captured_can_be_quoted_by_its_letter(
    tmp_path: Path,
) -> None:
    body = f"<p>He plays 14 {IMAGE} x{IMAGE} at once.</p>"
    book = write_text_epub(tmp_path / "capture.epub", body)
    (picture,) = set(
        re.findall(r"\[picture \d+: ([0-9a-f]{6})\]", doc_text(str(book), 1)["pages"][0]["text"])
    )
    with _Pages(str(book), {picture: "B"}) as pages:
        passage = copy_passage(pages, {"page": 1, "from": "14", "to": "BxB"})[0]
    assert passage == "14 B xB"


def test_a_fix_that_spans_a_page_break_inside_a_paragraph_is_made(tmp_path: Path) -> None:
    body = "".join(f"<p>Line {i} of the plain prose that fills the page up.</p>" for i in range(14))
    body += "<p>" + " ".join(f"word{i}" for i in range(400)) + "</p>"
    book = write_text_epub(tmp_path / "pages.epub", body)
    last = doc_text(str(book), 1)["pages"][0]["text"].splitlines()[-1].split()[-1]
    with pymupdf.open(book) as doc:
        first = lines_of(doc, 2)[0].split()[0]
    with _Pages(str(book)) as pages:
        passage = copy_passage(
            pages,
            {"page": 1, "from": "word0", "to": first, "fix": [[f"{last} {first}", "JOINED"]]},
        )[0]
    assert passage.endswith("JOINED")


def test_hits_keep_the_text_layers_order_on_a_page_of_two_columns(tmp_path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    page.insert_textbox(
        pymupdf.Rect(20, 50, 190, 400), "Left one pawn.\n\nLeft two pawn.", fontsize=11
    )
    page.insert_textbox(pymupdf.Rect(210, 50, 380, 400), "Right one pawn.", fontsize=11)
    # A picture on the page, known, makes the hits be searched for in lettered lines too.
    page.insert_image(pymupdf.Rect(210, 300, 230, 320), stream=png(18, 22, 64))
    book = tmp_path / "columns.pdf"
    doc.save(book)
    (picture,) = re.findall(
        r"\[picture 1: ([0-9a-f]{6})\]", doc_text(str(book), 1)["pages"][0]["text"]
    )
    lines = [hit["line"] for hit in doc_search(str(book), "pawn", {picture: "B"})["hits"]]
    assert lines == ["Left one pawn.", "Left two pawn.", "Right one pawn."]
