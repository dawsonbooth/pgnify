import json
import re
from pathlib import Path
from typing import Any, cast

import pymupdf
import pytest
from support import SPACED_ROW, TOUCHING_ROW, foot, narrow_epub, unreadable, write_text_epub

from pgnify import copies, doc_tools, paragraphs
from pgnify.chess_tools import read_games
from pgnify.copies import (
    Copy,
    CopyingGameSpec,
    CopyingMoveSpec,
    Line,
    Passage,
    _Copier,
    _joined,
    _Pages,
    build_pgn,
    copy_passage,
)
from pgnify.doc_tools import lines_of
from pgnify.paragraphs import Continued, Numbers


def _lines(book: Path, page: int) -> list[str]:
    """The lines of the page, as doc_text gives them."""
    with pymupdf.open(book) as doc:
        return lines_of(doc, page)


def _passage(book: Path, copy: Copy) -> Passage:
    with _Pages(str(book)) as pages:
        return copy_passage(pages, copy)


def _copy(book: Path, page: int, begin: str, end: str, fix: list[list[str]] | None = None) -> str:
    copy: Copy = {"page": page, "from": begin, "to": end}
    if fix is not None:
        copy["fix"] = fix
    return _passage(book, copy)[0]


def test_a_copy_within_a_line_runs_from_its_first_words_to_its_last(primer: Path) -> None:
    assert _copy(primer, 9, "If Black", "instead,") == "If Black pushes with 2...h3 instead,"


def test_a_copy_may_begin_and_end_within_its_lines(primer: Path) -> None:
    assert _copy(primer, 9, "White plays", "Kb7") == "White plays 3.Ke7 h2 4.c7 Kb7"


def test_a_copy_over_lines_joins_them_and_ignores_white_space_in_the_words_given(
    primer: Path,
) -> None:
    expected = (
        "The white king walks down the long diagonal, and every step brings it closer both to "
        "the h-pawn and to its own pawn on c6. Black cannot deal with both threats in time."
    )
    assert _copy(primer, 9, "The white king", "in time.") == expected
    assert _copy(primer, 9, "The   white\nking", "in\n time.") == expected


def test_a_copy_across_a_paragraph_break_keeps_the_line_break(primer: Path) -> None:
    assert _copy(primer, 9, "White to move draws", "h5,") == (
        "White to move draws\nWhite\u2019s king on h8 is outside the square of the black "
        "pawn on h5,"
    )


def test_a_copy_across_a_page_break_joins_the_pages_like_two_lines(primer: Path) -> None:
    assert _lines(primer, 9)[0] == "of 1921."
    assert _copy(primer, 8, "Sometimes a king", "of 1921.") == (
        "Sometimes a king outside the square can still stop the pawn by doing two jobs at "
        "once. Richard Réti showed this in a famous study of 1921."
    )


def test_a_block_at_the_top_of_the_next_page_begins_a_line(primer: Path) -> None:
    text = _copy(primer, 9, "The king enters", "CHAPTER 2")
    assert text == (
        "The king enters the square of the h-pawn just in time and the game is drawn.\nCHAPTER 2"
    )


def test_a_line_ending_in_a_hyphen_joins_the_next_directly_in_a_pdf(hyphenated: Path) -> None:
    assert _copy(hyphenated, 1, "The pawn", "runner,") == "The pawn is a well-known runner,"
    # Where a line broke after a hyphen, the words may be given with or without a space.
    assert _copy(hyphenated, 1, "a well- known", "runner,") == "a well-known runner,"


def test_a_soft_hyphen_ends_a_line_and_is_removed_where_the_word_joins() -> None:
    lines = [
        Line("Black cannot stop the inevi\u00ad", False),
        Line("table mate on the h-file.", False),
    ]
    assert _joined([lines])[0] == "Black cannot stop the inevitable mate on the h-file."


def test_a_copy_in_a_pdf_stays_on_its_page_and_says_to_copy_the_next_pages_part_apart(
    two_pages: Path,
) -> None:
    assert _copy(two_pages, 1, "Nf3", "Nc6") == "Nf3 Nc6"
    with pytest.raises(ValueError) as error:
        _copy(two_pages, 1, "Nf3", "Endgame")
    message = str(error.value)
    assert "page 1 holds no 'Endgame'" in message
    assert message.endswith(
        ". A copy in a PDF stays on its page: end this copy with its last words on page 1, and "
        "copy the rest from page 2 as a copy of its own"
    )
    assert _copy(two_pages, 2, "Chapter 2", "Endgame") == "Chapter 2 Endgame"


def test_no_period_follows_a_window_that_ends_in_an_ellipsis(long_pages: Path) -> None:
    with pytest.raises(ValueError) as error:
        _passage(long_pages, {"page": 1, "from": "Page 1 line 20", "to": "x"})
    message = str(error.value)
    assert "…" in message and ". A copy in a PDF" not in message
    assert "… A copy in a PDF stays on its page: end this copy" in message


def test_a_copy_in_an_epub_may_run_over_one_page_break_but_not_two(primer: Path) -> None:
    assert _copy(primer, 8, "a famous study", "of 1921.") == "a famous study of 1921."
    with pytest.raises(ValueError, match="pages 8 and 9 hold no 'CHAPTER 3'"):
        _copy(primer, 8, "a famous study", "CHAPTER 3")


def test_the_words_a_copy_ends_with_on_its_own_page_win_over_those_on_the_next(
    primer: Path,
) -> None:
    # "pawn" stands in "stop the pawn" on page 8 and again on page 9.
    passage = _passage(primer, {"page": 8, "from": "Sometimes a king", "to": "pawn"})
    assert passage.text == "Sometimes a king outside the square can still stop the pawn"
    assert passage.end[0] == 8


def test_the_lines_of_a_page_join_without_a_space_after_an_ellipsis_before_a_figurine() -> None:
    def joined(*lines: str) -> str:
        return _joined([[Line(line, False) for line in lines]])[0]

    assert joined("2...", "[picture 5: f4c1b7] f6:") == "2...[picture 5: f4c1b7] f6:"
    assert joined("2\u2026", "\u2657b5") == "2\u2026\u2657b5"
    assert joined("2...", "Nf3") == "2... Nf3"
    assert joined("then", "[picture 5: f4c1b7] f6") == "then [picture 5: f4c1b7] f6"
    # A block begins a line of its own.
    assert _joined([[Line("2...", False), Line("\u2657b5", True)]])[0] == "2...\n\u2657b5"


def test_a_copy_matches_straight_and_curved_quotes_alike_and_copies_the_books(
    tmp_path: Path,
) -> None:
    book = write_text_epub(
        tmp_path / "quotes.epub", "<p>He said \u201cno\u201d, and it\u2019s over.</p>"
    )
    assert _copy(book, 1, 'said "no",', "it's over.") == "said \u201cno\u201d, and it\u2019s over."
    assert _copy(book, 1, "said \u201cno\u201d,", "it\u2019s over.") == (
        "said \u201cno\u201d, and it\u2019s over."
    )


def test_a_copy_takes_the_punctuation_attached_to_its_first_and_last_words(tmp_path: Path) -> None:
    book = write_text_epub(
        tmp_path / "signs.epub",
        "<p>Then the Rook, at last, comes home. The rule is: \u201cNot yet,\u201d said "
        "(the coach) calmly.</p>",
    )
    # from without its word's comma: the copy still begins at the word; to without its period:
    # the copy keeps it.
    assert _copy(book, 1, "Then the Rook", "comes home") == "Then the Rook, at last, comes home."
    assert _copy(book, 1, "Rook", "home") == "Rook, at last, comes home."
    # An opening quote and a bracket are copied with the word they stand before, a closing quote
    # and a comma with the word they follow.
    assert _copy(book, 1, "Not yet", "coach") == "\u201cNot yet,\u201d said (the coach)"
    assert _copy(book, 1, "Not", "said") == "\u201cNot yet,\u201d said"
    # A word given with its signs is found with them.
    assert _copy(book, 1, "Rook,", "home.") == "Rook, at last, comes home."
    assert _copy(book, 1, "\u201cNot", "yet,\u201d") == "\u201cNot yet,\u201d"
    assert _copy(book, 1, '"Not', 'yet,"') == "\u201cNot yet,\u201d"


def test_a_copy_of_paragraphs_takes_the_punctuation_attached_to_its_trimmed_ends(
    tmp_path: Path,
) -> None:
    book = write_text_epub(
        tmp_path / "paragraphs.epub",
        "<p>Start here (and then, in time) go on.</p>"
        "<p>Next comes a rule, \u201cnever hurry.\u201d</p>",
    )
    assert _passage(book, {"page": 1, "paragraph": 1, "from": "and then"}).text == (
        "(and then, in time) go on."
    )
    assert _passage(book, {"page": 1, "paragraph": [1, 2], "to": "never hurry"}).text == (
        "Start here (and then, in time) go on.\nNext comes a rule, \u201cnever hurry.\u201d"
    )


@pytest.mark.parametrize(
    ("words", "which"),
    [
        ("Paw", "from"),  # a prefix of a longer word
        ("known", "from"),  # inside a hyphenated word
        ("Pawn", "from"),  # before a hyphen and the rest of a word
        ("Knight", "from"),  # before a curved apostrophe-s
        ("well", "to"),  # at the start of a hyphenated word
        ("Knight", "to"),  # before a straight apostrophe-s
    ],
)
def test_a_copy_refuses_the_part_of_a_word_whatever_signs_follow_it(
    tmp_path: Path, words: str, which: str
) -> None:
    book = write_text_epub(
        tmp_path / "parts.epub",
        "<p>A well-known Pawn-storm: the Knight\u2019s march, the Knight's post.</p>",
    )
    copy = cast(Copy, {"page": 1, "from": "A", "to": "post.", which: words})
    with pytest.raises(ValueError, match="as whole words"):
        _passage(book, copy)


def test_a_word_that_also_stands_with_signs_beside_it_is_refused_as_several(tmp_path: Path) -> None:
    book = write_text_epub(
        tmp_path / "twice.epub",
        "<p>The Pawn, here, and the Pawn there. \u201cPawn\u201d is a word.</p>",
    )
    with pytest.raises(ValueError, match="holds 'Pawn' 3 times, where the copy begins"):
        _passage(book, {"page": 1, "from": "Pawn", "to": "word."})
    assert _copy(book, 1, "Pawn there", "word.") == "Pawn there. \u201cPawn\u201d is a word."


def test_a_copy_whose_last_word_ends_in_a_hyphen_finds_its_first_word_where_it_stands(
    tmp_path: Path,
) -> None:
    # The hyphen at the end of the last word is no line break before the first.
    book = write_text_epub(
        tmp_path / "hyphen.epub", "<p>Black \u2026 R - here, and nothing else.</p>"
    )
    assert _copy(book, 1, "R -", "here,") == "R - here,"


def test_a_place_is_counted_once_however_often_the_words_stand_in_it(tmp_path: Path) -> None:
    book = write_text_epub(tmp_path / "dots.epub", "<p>He said .... then left.</p>")
    assert _copy(book, 1, "...", "left.") == ".... then left."
    assert copies._find("He said .... then left.", "...", "begins", {}) == [(8, 12)]


@pytest.mark.parametrize(
    ("copy", "says"),
    [
        ({"page": 9, "from": "Kxc7", "to": "Kxh2"}, "page 9 does not hold 'Kxc7'"),
        ({"page": 9, "from": "the", "to": "drawn."}, "page 9 holds 'the' 9 times"),
        ({"page": 9, "from": "Kb7", "to": "bishop"}, "pages 9 and 10 hold no 'bishop'"),
        # The words it ends with come before those it begins with.
        ({"page": 9, "from": "both sides", "to": "Kb7"}, "hold no 'Kb7'"),
        ({"page": 14, "from": "Index", "to": "queen."}, "page 14 holds no 'queen.'"),
        ({"page": 99, "from": "If", "to": "queen."}, "no page 99"),
        ({"page": 9, "from": " ", "to": "queen."}, "no words given"),
    ],
)
def test_a_copy_the_page_does_not_hold_as_given_is_refused_and_says_why(
    primer: Path, copy: Copy, says: str
) -> None:
    with pytest.raises(ValueError, match=says):
        _passage(primer, copy)


def _nearest(error: pytest.ExceptionInfo[ValueError]) -> str:
    """The text an error shows as the nearest to the words that were not found."""
    return (
        str(error.value).split("the nearest text is: ")[1].split(" A copy in a PDF")[0].rstrip(".")
    )


def test_an_error_for_words_that_are_not_there_shows_the_text_around_the_nearest_miss(
    primer: Path,
) -> None:
    with pytest.raises(ValueError) as error:
        _passage(primer, {"page": 9, "from": "Kxc7", "to": "Kxh2"})
    # Not the page: the words around the place that shares the most with "Kxc7", at Kxc6.
    assert "Kxc6 4.Kf4" in _nearest(error)
    assert "1.Kg7!" not in _nearest(error)


def test_the_window_an_error_shows_is_about_a_hundred_and_twenty_characters(
    primer: Path, long_pages: Path
) -> None:
    with pytest.raises(ValueError) as error:
        _passage(primer, {"page": 9, "from": "If Black pushes with 2...h3 insted,", "to": "x"})
    assert "pushes with 2...h3 instead, White plays" in _nearest(error)
    with pytest.raises(ValueError) as error:
        _passage(long_pages, {"page": 1, "from": "Page 1 line 20 " + "y" * 200, "to": "x"})
    # However long the words looked for are, and however much text the page has.
    assert 20 < len(_nearest(error)) <= 125


def test_an_error_for_words_that_are_there_twice_shows_where(primer: Path) -> None:
    with pytest.raises(ValueError) as error:
        _passage(primer, {"page": 9, "from": "Black", "to": "drawn."})
    message = str(error.value)
    assert "holds 'Black' 2 times" in message
    assert "If Black pushes with" in message and "Black cannot deal" in message


def test_an_error_for_the_words_it_ends_with_points_at_the_nearest_miss_after_where_it_begins(
    primer: Path,
) -> None:
    with pytest.raises(ValueError) as error:
        _passage(primer, {"page": 9, "from": "If Black", "to": "Kb8"})
    message = str(error.value)
    assert message.startswith("pages 9 and 10 hold no 'Kb8'")
    assert "Kb7 5.Kd7" in _nearest(error)
    # A place before where the copy begins is not the one.
    with pytest.raises(ValueError) as error:
        _passage(primer, {"page": 9, "from": "White plays", "to": "Kb6"})
    assert "1.Kg7!" not in _nearest(error)


def test_the_words_it_ends_with_may_be_the_ones_it_begins_with(primer: Path) -> None:
    assert _copy(primer, 9, "Kxc6", "Kxc6") == "Kxc6"


def test_a_passage_ends_at_the_first_place_for_its_last_words_after_its_first(
    primer: Path,
) -> None:
    # "h2" stands in "h2 4.c7" and again in "h2 6.Kxh2"; a passage from "Kf4" ends at the second.
    assert _copy(primer, 9, "2...h3", "h2") == "2...h3 instead, White plays 3.Ke7 h2"
    assert _copy(primer, 9, "4.Kf4", "h2") == "4.Kf4 h3 5.Kg3 h2"


def test_a_fix_replaces_each_printed_text_once(primer: Path) -> None:
    fix = [["Kb6", "Kb7"], ["2...h3  instead,", "2...h4 instead,"]]
    assert _copy(primer, 9, "1.Kg7!", "4.c7", fix) == (
        "1.Kg7! h4 2.Kf6 Kb7\nIf Black pushes with 2...h4 instead, White plays 3.Ke7 h2 4.c7"
    )


@pytest.mark.parametrize(
    ("fix", "says"),
    [
        ([["Kxx", "Kb7"]], "fix 'Kxx' does not occur in the passage; the nearest text is: 1.Kg7!"),
        ([["2.", "3."]], "fix '2.' occurs 2 times"),
        ([["Kb", "Kc"], ["Kb6", "Kb7"]], "two fixes replace the same words"),
        ([[" ", "a"]], "no printed text"),
        # "Kb6" ends a line of the book's, and "If" begins the next.
        ([["Kb6 If", "Kb6, if"]], "fix 'Kb6 If' runs over a line break of the passage"),
    ],
)
def test_a_fix_that_does_not_stand_exactly_once_is_refused(
    primer: Path, fix: list[list[str]], says: str
) -> None:
    with pytest.raises(ValueError, match=re.escape(says) if "." in says else says):
        _copy(primer, 9, "1.Kg7!", "4.c7", fix)


def test_a_fix_may_stand_inside_a_word_and_an_empty_written_leaves_one_space(
    primer: Path,
) -> None:
    assert _copy(primer, 9, "1.Kg7!", "4.c7", [["Kg", "Kh"]]).startswith("1.Kh7! h4")
    # Between spaces, at the start of the passage, and at the end of a line.
    fixes = [["h4", ""], ["Kb6", ""], ["Why", ""]]
    assert _copy(primer, 9, "1.Kg7!", "4.c7", fixes[:1]).startswith("1.Kg7! 2.Kf6 Kb6\nIf")
    assert _copy(primer, 9, "1.Kg7!", "4.c7", fixes[1:2]).startswith("1.Kg7! h4 2.Kf6\nIf")
    assert _copy(primer, 9, "1.Kg7!", "4.c7", [["1.Kg7!", ""]]).startswith("h4 2.Kf6")
    assert _copy(primer, 9, "Why the", "Helps", [["Why", ""]]) == "the Diagonal Helps"
    assert _copy(primer, 9, "Why the", "Helps", [["Helps", ""]]) == "Why the Diagonal"


def _built(book: Path, spec: CopyingGameSpec, **arguments: Any) -> dict[str, Any]:
    return build_pgn(spec, book=str(book), **arguments)


def test_build_pgn_copies_into_comments_and_reports_each_copy(primer: Path) -> None:
    spec: CopyingGameSpec = {
        "comment": [{"page": 9, "from": "White\u2019s king", "to": "h5,"}],
        "moves": [
            {
                "san": "e4",
                "comment": [
                    "As the book says:",
                    {"page": 9, "from": "The king", "to": "drawn."},
                ],
            },
            {"san": "e5"},
        ],
    }
    result = _built(primer, spec)
    assert result["ok"] is True, result["errors"]
    (game,) = read_games(result["pgn"])
    assert game.comment == "White\u2019s king on h8 is outside the square of the black pawn on h5,"
    first = game.next()
    assert first is not None and first.comment == (
        "As the book says: The king enters the square of the h-pawn just in time and the game is "
        "drawn."
    )
    assert result["copied"] == [
        {
            "path": "comment",
            "text": "White\u2019s king on h8 is … the black pawn on h5,",
            "words": 14,
        },
        {
            "path": "1w",
            "text": "The king enters the square … and the game is drawn.",
            "words": 16,
        },
    ]
    assert "repeated" not in result and "fixed" not in result


def test_a_fix_is_applied_and_reported_with_its_path(primer: Path) -> None:
    copy = {"page": 9, "from": "If Black", "to": "4.c7", "fix": [["2...h3", "2...h4"]]}
    spec: CopyingGameSpec = {"moves": [{"san": "e4"}, {"san": "e5", "comment": [copy]}]}
    result = _built(primer, spec)
    assert result["ok"] is True, result["errors"]
    (game,) = read_games(result["pgn"])
    assert (
        list(game.mainline())[1].comment
        == "If Black pushes with 2...h4 instead, White plays 3.Ke7 h2 4.c7"
    )
    assert result["fixed"] == [{"path": "1b", "printed": "2...h3", "written": "2...h4"}]


@pytest.mark.parametrize(
    ("copy", "says"),
    [
        ({"page": 9, "from": "Kxc7", "to": "Kxh2"}, "does not hold 'Kxc7'"),
        ({"page": 9, "from": "the", "to": "drawn."}, "holds 'the' 9 times"),
        ({"page": 9, "from": "If Black", "to": "bishop"}, "hold no 'bishop'"),
        ({"page": 9, "from": "If Black", "to": "4.c7", "fix": [["Kxx", "Kb7"]]}, "fix 'Kxx'"),
        ({"page": 9, "from": "If Black", "to": "4.c7", "fix": [["h", "x"]]}, "fix 'h' occurs"),
    ],
)
def test_a_copy_that_cannot_be_made_fails_the_build_and_copies_and_saves_nothing(
    primer: Path, tmp_path: Path, copy: dict[str, Any], says: str
) -> None:
    spec: CopyingGameSpec = {"moves": [{"san": "e4", "comment": ["Text.", copy]}]}
    result = _built(primer, spec, name="game", store=str(tmp_path))
    assert result["ok"] is False and result["saved"] is None
    assert not (tmp_path / "game.pgn").exists()
    assert "copied" not in result and "fixed" not in result
    assert result["errors"][0]["path"] == "1w"
    assert says in result["errors"][0]["message"]
    assert result["errors"][0]["message"].startswith("comment part 2: ")


def test_a_passage_copied_twice_is_reported(primer: Path) -> None:
    copy = {"page": 9, "from": "If Black", "to": "instead,"}
    spec: CopyingGameSpec = {
        "moves": [{"san": "e4", "comment": [copy]}, {"san": "e5", "comment": [copy]}]
    }
    result = _built(primer, spec)
    assert result["ok"] is True
    assert result["repeated"] == [
        {"path": "1b", "also_at": "1w", "text": "If Black pushes with 2...h3 instead,"}
    ]


def test_a_repeat_is_of_the_passage_copied_not_of_the_fields_given(primer: Path) -> None:
    spec: CopyingGameSpec = {
        "moves": [
            {"san": "e4", "comment": [{"page": 9, "from": "If Black", "to": "4.c7"}]},
            # Other words, and a passage that overlaps the one before.
            {"san": "e5", "comment": [{"page": 9, "from": "White plays", "to": "Kb7"}]},
            # Another passage that begins where the second ends.
            {"san": "Nf3", "comment": [{"page": 9, "from": "5.Kd7", "to": "queen."}]},
        ]
    }
    result = _built(primer, spec)
    assert result["ok"] is True, result["errors"]
    assert [(r["path"], r["also_at"]) for r in result["repeated"]] == [("1b", "1w")]


def test_a_passage_copied_across_a_page_break_overlaps_one_on_the_next_page(
    primer: Path,
) -> None:
    spec: CopyingGameSpec = {
        "moves": [
            {"san": "e4", "comment": [{"page": 8, "from": "Sometimes", "to": "of 1921."}]},
            {"san": "e5", "comment": [{"page": 9, "from": "of 1921.", "to": "h5,"}]},
        ]
    }
    result = _built(primer, spec)
    assert [(r["path"], r["also_at"]) for r in result["repeated"]] == [("1b", "1w")]


def test_text_parts_with_line_breaks_set_the_copies_on_lines_of_their_own(primer: Path) -> None:
    first = {"page": 9, "from": "If Black", "to": "instead,"}
    second = {"page": 9, "from": "The king", "to": "drawn."}
    spec: CopyingGameSpec = {"comment": ["Heading\nSecond line\n\n", first, "\n\n", second, " "]}
    result = _built(primer, spec)
    assert result["ok"] is True, result["errors"]
    (game,) = read_games(result["pgn"])
    assert game.comment == (
        "Heading\nSecond line\n\nIf Black pushes with 2...h3 instead,\n\n"
        "The king enters the square of the h-pawn just in time and the game is drawn."
    )


def test_copies_and_text_without_a_line_break_are_joined_by_single_spaces(primer: Path) -> None:
    first = {"page": 9, "from": "If Black", "to": "instead,"}
    second = {"page": 9, "from": "The king", "to": "drawn."}
    spec: CopyingGameSpec = {"comment": ["Before ", first, "  and ", second, "  after."]}
    result = _built(primer, spec)
    (game,) = read_games(result["pgn"])
    assert game.comment == (
        "Before If Black pushes with 2...h3 instead, and "
        "The king enters the square of the h-pawn just in time and the game is drawn. after."
    )


def test_a_copy_across_a_paragraph_break_and_a_fix_make_one_comment(primer: Path) -> None:
    copy = {
        "page": 9,
        "from": "White to move draws",
        "to": "h5,",
        "fix": [["White\u2019s", "White's"]],
    }
    spec: CopyingGameSpec = {"comment": ["Diagram.\n", copy, "\n", "Then:", {**copy, "fix": []}]}
    result = _built(primer, spec)
    (game,) = read_games(result["pgn"])
    assert game.comment == (
        "Diagram.\nWhite to move draws\nWhite's king on h8 is outside the square of the black "
        "pawn on h5,\nThen: White to move draws\nWhite\u2019s king on h8 is outside the square of "
        "the black pawn on h5,"
    )


def test_a_figurine_in_a_copy_is_written_as_the_piece_its_move_reads(
    inline_picture: Path,
) -> None:
    (identifier,) = re.findall(r"\[picture \d+: ([0-9a-f]{6})\]", _lines(inline_picture, 1)[0])
    spec: CopyingGameSpec = {
        "moves": [
            {"san": "e4"},
            {"san": "e5"},
            {
                "san": f"[{identifier}]c3",
                "comment": [{"page": 1, "from": "2", "to": "c3"}],
            },
        ]
    }
    result = _built(inline_picture, spec)
    assert result["ok"] is True, result["errors"]
    (game,) = read_games(result["pgn"])
    assert list(game.mainline())[2].comment == "2 Nc3"


def test_a_figurine_no_move_reads_is_written_by_a_fix(inline_picture: Path) -> None:
    copy: dict[str, Any] = {"page": 1, "from": "2", "to": "c3"}
    spec: CopyingGameSpec = {"moves": [{"san": "e4", "comment": [copy]}]}
    result = _built(inline_picture, spec)
    assert result["ok"] is False
    assert "no move reads as a piece" in result["errors"][0]["message"]
    (identifier,) = re.findall(r"\[picture \d+: ([0-9a-f]{6})\]", _lines(inline_picture, 1)[0])
    copy["fix"] = [[f"[picture 1: {identifier}] c3", "Nc3"]]
    result = _built(inline_picture, spec)
    assert result["ok"] is True, result["errors"]
    (game,) = read_games(result["pgn"])
    assert next(iter(game.mainline())).comment == "2 Nc3"


def test_build_pgn_without_a_book_copies_nothing() -> None:
    spec: CopyingGameSpec = {
        "moves": [{"san": "e4", "comment": [{"page": 9, "from": "If", "to": "h3"}]}]
    }
    result = build_pgn(spec)
    assert result["ok"] is False
    assert result["errors"][0]["message"] == "name the book to copy from"


def test_build_pgn_reports_a_copys_missing_or_wrong_fields(primer: Path) -> None:
    spec: CopyingGameSpec = {
        "moves": [
            {"san": "e4", "comment": [{"page": 9, "from": "If Black"}]},
            {
                "san": "e5",
                "comment": [
                    {"page": "9", "from": "If", "to": "h3", "line": 8, "fix": [["a"]]},
                ],
            },
        ]
    }
    result = _built(primer, spec)
    messages = [error["message"] for error in result["errors"]]
    assert messages == [
        "comment part 1: a copy is {page, from, to, fix}, fix optional: it has no to",
        "comment part 1: a copy is {page, from, to, fix}, fix optional: not a field of a copy: "
        "line; page should be a number; fix should be a list of [printed, written] pairs of text",
    ]


QR_FEN = "4k3/8/8/8/7R/8/8/Q3K3 w - - 0 1"


def _identifier(book: Path) -> str:
    (identifier,) = re.findall(r"\[picture \d+: ([0-9a-f]{6})\]", _lines(book, 1)[0])
    return identifier


def test_pieces_write_the_letters_of_picture_marks_and_characters_in_copied_and_typed_comments(
    primer: Path,
) -> None:
    pieces = {"♖": "R", "♔": "K", "♗": "B"}
    copy = {"page": 10, "from": "1.d6", "to": "4.♔c6"}
    spec: CopyingGameSpec = {
        "comment": ["Typed ♗b5.", {**copy, "to": "♖c1+"}],
        "moves": [{"san": "e4", "comment": [copy, " Typed ♔."]}],
    }
    result = _built(primer, spec, pieces=pieces)
    assert result["ok"] is True, result["errors"]
    (game,) = read_games(result["pgn"])
    assert game.comment == "Typed Bb5. 1.d6 Rb1! 2.Ke6 Re1+ 3.Kd5 Rd1+ 4.Kc6 Rc1+"
    assert next(iter(game.mainline())).comment == ("1.d6 Rb1! 2.Ke6 Re1+ 3.Kd5 Rd1+ 4.Kc6 Typed K.")
    assert result["copied"][0]["text"] == "1.d6 Rb1! 2.Ke6 Re1+ 3.Kd5 Rd1+ 4.Kc6 Rc1+"
    # Without pieces the book's characters are copied as printed.
    plain = _built(primer, {"comment": [{"page": 10, "from": "1.d6", "to": "2.♔e6"}]})
    assert read_games(plain["pgn"])[0].comment == "1.d6 ♖b1! 2.♔e6"


def test_pieces_write_the_letter_of_a_chess_fonts_code(tmp_path: Path) -> None:
    book = write_text_epub(tmp_path / "font.epub", "<p>29...¢xh8 30.£h6† Done.</p>")
    spec: CopyingGameSpec = {
        "comment": [{"page": 1, "from": "29...¢xh8", "to": "30.£h6†"}, " ¢ typed"]
    }
    result = _built(book, spec, pieces={"¢": "R", "£": "Q"})
    assert result["ok"] is True, result["errors"]
    assert read_games(result["pgn"])[0].comment == "29...Rxh8 30.Qh6† R typed"


def test_pieces_write_the_letter_of_a_picture_in_a_copy_that_no_move_reads(
    inline_picture: Path,
) -> None:
    identifier = _identifier(inline_picture)
    spec: CopyingGameSpec = {"comment": [{"page": 1, "from": "2", "to": "c3"}]}
    refused = _built(inline_picture, spec)
    assert refused["ok"] is False
    assert "no move reads as a piece" in refused["errors"][0]["message"]
    assert refused["errors"][0]["message"].endswith(
        "give each such piece's letter in pieces or in the comment, or leave out a picture that "
        "is not a piece"
    )
    # With the piece given, the page's text has the letter, and the copy ends with it.
    lettered_to: CopyingGameSpec = {"comment": [{"page": 1, "from": "2", "to": "Nc3"}]}
    result = _built(inline_picture, lettered_to, pieces={identifier: "N"})
    assert result["ok"] is True, result["errors"]
    assert read_games(result["pgn"])[0].comment == "2 Nc3"
    assert "pictures" not in result  # no move gave it
    # The quote made before the piece was known still holds.
    original = _built(inline_picture, spec, pieces={identifier: "N"})
    assert original["ok"] is True, original["errors"]
    assert read_games(original["pgn"])[0].comment == "2 Nc3"


def test_a_comment_that_still_holds_a_unicode_figurine_is_listed_and_is_no_error(
    primer: Path,
) -> None:
    copy = {"page": 10, "from": "1.d6", "to": "2.\u2654e6"}
    spec: CopyingGameSpec = {
        "comment": "The key: \u2654 king, \u2655 queen, \u2654 again.",
        "moves": [{"san": "e4", "comment": [copy, "Then \u2656 \u2656."]}, {"san": "e5"}],
    }
    result = _built(primer, spec, pieces={"\u2656": "R"})
    assert result["ok"] is True, result["errors"]
    assert result["figurines_left"] == [
        {"path": "comment", "figurines": ["\u2654", "\u2655"]},
        {"path": "1w", "figurines": ["\u2654"]},
    ]
    assert "Then R R." in result["pgn"]
    # None are left once each is given a letter.
    given = _built(primer, spec, pieces={"\u2656": "R", "\u2654": "K", "\u2655": "Q"})
    assert given["ok"] is True and "figurines_left" not in given


def test_a_moves_unread_picture_error_gets_no_note_of_the_pieces_given() -> None:
    spec: CopyingGameSpec = {
        "start_fen": QR_FEN,
        "moves": [{"san": "[0ebed3]a4", "comment": "the [aaaaaa] there"}],
    }
    result = build_pgn(spec, pieces={"0ebed3": "R"})
    assert result["ok"] is False
    (error,) = result["errors"]
    assert error["move"] == "[0ebed3]a4" and "legal_moves" not in error
    assert "aaaaaa, which no move reads as a piece" in error["message"]
    assert "give each such piece's letter in pieces or in the comment" in error["message"]
    assert "pieces gives" not in error["message"]


def test_pieces_settle_a_picture_whose_move_is_legal_as_a_queen_or_a_rook() -> None:
    spec: CopyingGameSpec = {
        "start_fen": QR_FEN,
        "moves": [{"san": "[0ebed3]a4", "comment": "the [0ebed3] moves"}],
    }
    refused = build_pgn(spec)
    assert refused["ok"] is False
    assert "could be Q or R" in refused["errors"][0]["message"]
    for letter in "QR":
        result = build_pgn(spec, pieces={"0ebed3": letter})
        assert result["ok"] is True, result["errors"]
        assert f"1. {letter}a4" in result["pgn"] and f"the {letter} moves" in result["pgn"]
        assert result["pictures"] == {"0ebed3": letter}


def test_pieces_that_contradict_legality_are_an_error_that_names_them(
    inline_picture: Path,
) -> None:
    identifier = _identifier(inline_picture)
    moves: list[CopyingMoveSpec] = [{"san": "e4"}, {"san": "e5"}, {"san": f"[{identifier}]c3"}]
    assert build_pgn({"moves": moves})["ok"] is True
    assert build_pgn({"moves": moves}, pieces={identifier: "N"})["ok"] is True
    result = build_pgn({"moves": moves}, pieces={identifier: "Q"})
    assert result["ok"] is False
    (error,) = result["errors"]
    assert error["path"] == "2w"
    assert f"pieces gives the picture {identifier} as Q" in error["message"]


def test_pieces_cannot_contradict_what_a_saved_games_moves_read(tmp_path: Path) -> None:
    spec: CopyingGameSpec = {"moves": [{"san": "e4"}, {"san": "e5"}, {"san": "[0ebed3]c3"}]}
    kept: dict[str, Any] = {"store": str(tmp_path), "figurines": str(tmp_path / "figurines.json")}
    # Only a knight can play it, so the moves read it as a knight.
    assert build_pgn(spec, "a", **kept)["pictures"] == {"0ebed3": "N"}
    assert build_pgn(spec, "b", **kept)["pictures"] == {"0ebed3": "N"}
    with pytest.raises(
        ValueError,
        match=r"gives the picture 0ebed3 as Q, but the moves of games 'a', 'b' read it as N",
    ):
        build_pgn(spec, "c", pieces={"0ebed3": "Q"}, **kept)
    # Game a replaces its own reading, but game b still reads it as N.
    with pytest.raises(ValueError, match=r"the moves of game 'b' read it as N: give N, or build"):
        build_pgn(spec, "a", pieces={"0ebed3": "Q"}, **kept)


def test_a_piece_given_in_a_build_is_no_games_reading_but_names_the_games_built_with_it(
    tmp_path: Path,
) -> None:
    spec: CopyingGameSpec = {"start_fen": QR_FEN, "moves": [{"san": "[0ebed3]a4"}]}
    kept: dict[str, Any] = {"store": str(tmp_path), "figurines": str(tmp_path / "figurines.json")}
    record = tmp_path / "figurines.json"
    assert build_pgn(spec, "a", pieces={"0ebed3": "R"}, **kept)["pictures"] == {"0ebed3": "R"}
    # The piece is the model's, kept apart from the games' readings, with the game built with it.
    assert json.loads(record.read_text()) == {
        "@given": {"0ebed3": "R"},
        "a": {},
        "@built": {"a": {"0ebed3": "R"}},
    }
    # Another piece for it is refused, naming the game, until that game is built again with it.
    with pytest.raises(ValueError, match=r"game 'a' was built with it as R: build that game again"):
        build_pgn(spec, "b", pieces={"0ebed3": "Q"}, **kept)
    with pytest.raises(ValueError, match=r"withdraws the picture 0ebed3, but game 'a' was built"):
        build_pgn(spec, "b", pieces={"0ebed3": None}, **kept)
    assert build_pgn(spec, "a", pieces={"0ebed3": "Q"}, **kept)["pictures"] == {"0ebed3": "Q"}
    assert build_pgn(spec, "b", pieces={"0ebed3": "Q"}, **kept)["pictures"] == {"0ebed3": "Q"}
    assert json.loads(record.read_text())["@given"] == {"0ebed3": "Q"}


@pytest.mark.parametrize(
    ("pieces", "says"),
    [
        (
            {"[0ebed3]": "N"},
            "'[0ebed3]' is neither a picture's id, 6 hex digits, nor one character",
        ),
        ({"0ebed": "N"}, "'0ebed' is neither"),
        ({"": "N"}, "'' is neither"),
        ({"0ebed3": "P"}, "the letter for '0ebed3' is 'P', not one of K, Q, R, B or N"),
        ({"♗": "b"}, "the letter for '♗' is 'b'"),
        ({"♗": "BB"}, "the letter for '♗' is 'BB'"),
        (
            {"n": "N"},
            "pieces: no key may be 'n', since prose or the book's marks may use it: give that "
            "figurine's letter by a fix",
        ),
        ({"7": "R"}, "no key may be '7'"),
        ({"+": "K"}, "no key may be '+'"),
        ({"$": "K"}, "no key may be '$'"),
        ({"é": "B"}, "no key may be 'é'"),
        ({"\u2013": "K"}, "no key may be '\u2013'"),
        ({"†": "K"}, "no key may be '†'"),
        ({"±": "K"}, "no key may be '±'"),
        ({"\u00ad": "K"}, "no key may be '\\xad'"),
        ({"\u0301": "K"}, "no key may be '\u0301'"),
    ],
)
def test_pieces_that_are_not_ids_or_characters_with_piece_letters_are_refused(
    pieces: dict[str, str], says: str
) -> None:
    with pytest.raises(ValueError, match=re.escape(says)):
        build_pgn({"moves": [{"san": "e4"}]}, pieces=pieces)


@pytest.mark.parametrize("key", ["\u2657", "¢", "£", "¥", "¤", "¦", "\uf035"])
def test_pieces_accept_a_figurine_a_chess_fonts_code_or_a_private_use_code(key: str) -> None:
    result = build_pgn({"comment": f"The {key}b5 move."}, pieces={key: "B"})
    assert result["ok"] is True and "The Bb5 move." in result["pgn"]


def test_a_copy_across_a_page_that_ends_with_a_picture_is_refused(
    lone_picture: Path,
) -> None:
    # What the layout does, which the test needs: page 1 ends with a picture alone on a line, and
    # page 2 prints the same picture again at its top.
    mark = _lines(lone_picture, 1)[-1].strip()
    (identifier,) = re.findall(r"^\[picture \d+: ([0-9a-f]{6})\]$", mark)
    assert f": {identifier}]" in _lines(lone_picture, 2)[0]
    across: Copy = {"page": 1, "from": "Soon White", "to": "c1 and"}
    # With the figurine known, the page's text has its letter and the copy ends with it.
    lettered_across: Copy = {"page": 1, "from": "Soon White", "to": "Rc1 and"}
    with pytest.raises(ValueError) as error:
        _passage(lone_picture, across)
    assert str(error.value) == (
        f"page 1 ends with {mark}: in an EPUB's layout a picture at the end of a page is a "
        "diagram or another picture, a figurine whose move goes on at the top of page 2, or a "
        f"figurine that page 2 prints again there. {ADVICE}"
    )
    # A copy that ends on the page does not run over its end.
    assert _copy(lone_picture, 1, "Soon White", "by 10").endswith(" by 10")
    # The build reports the refusal as a copy that cannot be made, and copies nothing.
    refused = _built(lone_picture, {"comment": [dict(lettered_across)]}, pieces={identifier: "R"})
    assert refused["ok"] is False and "copied" not in refused
    assert refused["errors"][0]["message"].startswith("comment part 1: page 1 ends with R: in an ")
    # The quote made before the piece was known is refused for the same reason.
    quoted = _built(lone_picture, {"comment": [dict(across)]}, pieces={identifier: "R"})
    assert quoted["errors"][0]["message"] == refused["errors"][0]["message"]
    # The passage as two copies, each on its page, has the figurine once.
    top = _lines(lone_picture, 2)[0].split(" c1 ")[0]
    parts: CopyingGameSpec = {
        "comment": [
            {"page": 1, "from": "Soon White", "to": "by 10"},
            {"page": 2, "from": f"{top} c1", "to": "d2."},
        ]
    }
    result = _built(lone_picture, parts, pieces={identifier: "R"})
    assert result["ok"] is True, result["errors"]
    assert read_games(result["pgn"])[0].comment == (
        "Soon White may activate the R by 10 Rc1 and after that the knight can head for d2."
    )


@pytest.mark.parametrize(
    ("last", "pictures"),
    [
        ("[picture 16: 01fd11]", "[picture 16: 01fd11]"),
        ("[picture 13: 0ebed3][picture 14: 0ebed3]", "[picture 13: 0ebed3][picture 14: 0ebed3]"),
        ("27 [picture 11: 0ebed3] d2[picture 12: 01fd11]", "[picture 12: 01fd11]"),
        ("33...[picture 9: b1a1cc] g8 34 [picture 10: f4c1b7]", "[picture 10: f4c1b7]"),
        ("by 10 [picture 1: 01fd11] c1 and", None),
        ("of a slight edge in space on the queen's wing.", None),
    ],
    ids=["alone", "two-together", "after-words", "move-goes-on", "inside-the-line", "words"],
)
def test_the_pictures_a_page_ends_with_are_found_in_the_shapes_the_layout_gives(
    last: str, pictures: str | None
) -> None:
    page = [Line("A line before.", True), Line(last, False), Line("", False)]
    assert copies._ending_pictures(page) == pictures


def test_a_build_opens_the_book_once_however_many_copies_it_makes(
    primer: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = []
    real = pymupdf.open
    monkeypatch.setattr(copies.pymupdf, "open", lambda *args: opened.append(args) or real(*args))
    spec: CopyingGameSpec = {
        "moves": [
            {"san": "e4", "comment": [{"page": 9, "from": "If Black", "to": "instead,"}]},
            {"san": "e5", "comment": [{"page": 9, "from": "The king", "to": "drawn."}]},
            {"san": "Nf3", "comment": [{"page": 8, "from": "Sometimes", "to": "of 1921."}]},
            {"san": "Nc6", "comment": [{"page": 10, "from": "CHAPTER 2", "to": "Defence"}]},
        ]
    }
    result = _built(primer, spec)
    assert result["ok"] is True, result["errors"]
    assert len(opened) == 1


def test_a_fix_may_name_one_picture_by_its_numbered_mark_once_its_piece_is_known(
    inline_picture: Path,
) -> None:
    identifier = _identifier(inline_picture)
    # By its mark or by its letter, the fix makes the same text.
    for printed in (f"[picture 1: {identifier}]", "N"):
        copy = {"page": 1, "from": "2", "to": "develops.", "fix": [[printed, "B"]]}
        with _Pages(str(inline_picture), {identifier: "N"}) as pages:
            passage = copy_passage(pages, cast(Copy, copy))[0]
        assert passage.replace(doc_tools.LINE, " ") == "2 Bc3 White develops."


def _paragraphs(book: Path, page: int, paragraph: int | list[int], **trim: str) -> str:
    """The text of a copy of the paragraphs, trimmed by from and to, given as from_ and to."""
    copy: dict[str, Any] = {"page": page, "paragraph": paragraph}
    copy.update({"from" if key == "from_" else key: value for key, value in trim.items()})
    return _passage(book, cast(Copy, copy))[0]


@pytest.fixture
def long_paragraph(tmp_path: Path) -> Path:
    """An EPUB whose second paragraph runs over three pages."""
    words = " ".join(f"word{number}" for number in range(700))
    body = f"<p>Intro paragraph.</p><p>{words}</p><p>After it.</p>"
    return write_text_epub(tmp_path / "long-paragraph.epub", body)


def test_a_copy_names_paragraphs_by_the_numbers_doc_text_gives_and_takes_them_whole(
    primer: Path,
) -> None:
    shown = doc_tools.doc_text(str(primer), 9)["pages"][0]["text"]
    assert "\n¶2 White to move draws\n¶3 White\u2019s king on h8" in shown
    assert _paragraphs(primer, 9, 2) == "White to move draws"
    assert _paragraphs(primer, 9, 3) == (
        "White\u2019s king on h8 is outside the square of the black pawn on h5, and White\u2019s "
        "own pawn on c6 is about to fall to the king on a6."
    )
    # Several paragraphs are on lines of their own, from the first's start to the last's end.
    assert _paragraphs(primer, 9, [8, 9]) == (
        "3.Ke5! Kxc6 4.Kf4 h3 5.Kg3 h2 6.Kxh2\n"
        "The king enters the square of the h-pawn just in time and the game is drawn."
    )


def test_a_copy_of_paragraphs_runs_on_over_the_pages_the_last_paragraph_covers(
    primer: Path, long_paragraph: Path
) -> None:
    whole = (
        "Sometimes a king outside the square can still stop the pawn by doing two jobs at once. "
        "Richard Réti showed this in a famous study of 1921."
    )
    passage = _passage(primer, {"page": 8, "paragraph": 13})
    assert passage.text == whole
    # It ends where the next block begins, on page 9, and places are in each page's own text.
    assert passage.begin[0] == 8 and passage.end == (9, len("of 1921."))
    covered = _paragraphs(long_paragraph, 1, 2)
    assert covered.split()[:2] == ["word0", "word1"] and covered.endswith(" word699")
    assert len(covered.split()) == 700
    # The paragraph that follows is not part of it, and the intro is not either.
    assert "After it." not in covered and "Intro" not in covered
    assert _paragraphs(long_paragraph, 1, [1, 2]).startswith("Intro paragraph.\nword0 ")


def test_a_copy_names_a_cell_that_the_layout_sets_on_a_line_with_the_cell_before(
    tmp_path: Path,
) -> None:
    book = write_text_epub(tmp_path / "row.epub", f"<p>Before.</p>{TOUCHING_ROW}{SPACED_ROW}")
    with pymupdf.open(book) as doc:
        # The layout runs the first row's cells together, with nothing between them.
        assert "26.\xa0Kt\xa0x\xa0QKt\xa0-\xa0B\xa05" in lines_of(doc, 1)
    assert _paragraphs(book, 1, 2) == "26. Kt x Q"
    assert _paragraphs(book, 1, 3) == "Kt - B 5"
    assert _paragraphs(book, 1, 4) == "9. B - Q 3"
    assert _paragraphs(book, 1, 5) == "Kt x B"
    assert _paragraphs(book, 1, [2, 3]) == "26. Kt x Q\nKt - B 5"


def test_from_and_to_trim_the_ends_of_the_paragraphs_a_copy_names(primer: Path) -> None:
    assert _paragraphs(primer, 9, 7, from_="every step", to="in time.") == (
        "every step brings it closer both to the h-pawn and to its own pawn on c6. Black "
        "cannot deal with both threats in time."
    )
    assert _paragraphs(primer, 9, 7, from_="Black cannot") == (
        "Black cannot deal with both threats in time."
    )
    assert _paragraphs(primer, 9, 7, to="to the h-pawn") == (
        "The white king walks down the long diagonal, and every step brings it closer both to "
        "the h-pawn"
    )
    # to is looked for in the last paragraph, from the end of from on; from, in the first.
    assert _paragraphs(primer, 9, [7, 8], from_="Black cannot", to="Kxc6") == (
        "Black cannot deal with both threats in time.\n3.Ke5! Kxc6"
    )
    # A paragraph that runs on has all its pages for from, as one text.
    assert _paragraphs(primer, 8, 13, from_="famous study of 1921.") == "famous study of 1921."
    assert _paragraphs(primer, 8, 13, from_="of 1921.") == "of 1921."


def test_from_and_to_are_looked_for_only_in_the_paragraphs_named(primer: Path) -> None:
    # "the square" stands in paragraphs 3 and 9 of the page, and once in paragraph 3.
    assert _paragraphs(primer, 9, 3, from_="the square") == (
        "the square of the black pawn on h5, and White\u2019s own pawn on c6 is about to fall to "
        "the king on a6."
    )
    # "enters" stands only outside paragraph 3, "king" twice inside it.
    with pytest.raises(ValueError, match=r"paragraph 3 of page 9 does not hold 'enters' as whole"):
        _paragraphs(primer, 9, 3, from_="enters")
    with pytest.raises(ValueError, match=r"paragraph 3 of page 9 holds 'king' 2 times"):
        _paragraphs(primer, 9, 3, from_="king")
    # "a6." stands in paragraph 3 only: it does not end paragraphs 4 to 5.
    with pytest.raises(ValueError, match=r"paragraph 5 of page 9 holds no 'a6\.' as whole words"):
        _paragraphs(primer, 9, [4, 5], to="a6.")
    # to ends the copy after from, in the last paragraph.
    with pytest.raises(ValueError, match="holds no 'If' as whole words ending at or after"):
        _paragraphs(primer, 9, 5, from_="Black pushes", to="If")


def test_a_copy_of_paragraphs_may_not_begin_inside_a_move_whose_piece_is_a_picture(
    lone_picture: Path,
) -> None:
    (identifier,) = re.findall(r"\[picture \d+: ([0-9a-f]{6})\]", _lines(lone_picture, 2)[0])
    copy: Copy = {"page": 1, "paragraph": 15, "from": "c1 and after"}
    with _Pages(str(lone_picture), {identifier: "R"}) as pages:
        with pytest.raises(ValueError, match="begins inside the move 'Rc1'"):
            copy_passage(pages, copy)
        copy = {"page": 1, "paragraph": 15, "from": "Rc1 and after"}
        passage = copy_passage(pages, copy)[0]
    assert passage == "Rc1 and after that the knight can head for d2."


def test_a_copy_of_paragraphs_may_not_end_inside_a_move_whose_piece_is_a_picture(
    tmp_path: Path,
) -> None:
    figurine = '<img src="board.png" alt="N"/>'
    book = write_text_epub(tmp_path / "move.epub", f"<p>Then 2 {figurine} f3 develops.</p>")
    identifier = _identifier(book)
    with _Pages(str(book), {identifier: "N"}) as pages:
        with pytest.raises(ValueError, match="ends inside the move 'Nf3'"):
            copy_passage(pages, {"page": 1, "paragraph": 1, "to": "Then 2 N"})
        passage = copy_passage(pages, {"page": 1, "paragraph": 1, "to": "Nf3"})[0]
    assert passage == "Then 2 Nf3"


def test_a_paragraph_is_refused_in_a_pdf_and_in_an_epub_whose_markup_cannot_be_read(
    two_pages: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ValueError) as error:
        _passage(two_pages, {"page": 1, "paragraph": 1})
    assert str(error.value) == (
        "paragraph names a paragraph by the number doc_text gives it, and a PDF marks no "
        "paragraphs: name the passage by from and to"
    )
    book = write_text_epub(tmp_path / "unreadable.epub", "<p>Some words here.</p>")

    monkeypatch.setattr(paragraphs, "_markup", unreadable)
    assert "¶" not in doc_tools.doc_text(str(book), 1)["pages"][0]["text"]
    with pytest.raises(ValueError) as error:
        _passage(book, {"page": 1, "paragraph": 1})
    assert str(error.value) == (
        "paragraph names a paragraph by the number doc_text gives it, and this EPUB's markup "
        "cannot be read, so doc_text gives no numbers: name the passage by from and to"
    )
    # Without paragraph, the same book copies by from and to.
    assert _copy(book, 1, "Some words", "here.") == "Some words here."


def test_a_paragraph_the_page_does_not_have_is_refused_naming_the_pages_numbers(
    primer: Path,
) -> None:
    with pytest.raises(ValueError, match=r"page 9 has the paragraphs 1 to 9, not paragraph 10$"):
        _passage(primer, {"page": 9, "paragraph": 10})
    with pytest.raises(
        ValueError, match=r"page 9 has the paragraphs 1 to 9, not paragraphs 8 to 10$"
    ):
        _passage(primer, {"page": 9, "paragraph": [8, 10]})
    with pytest.raises(ValueError, match="no page 99"):
        _passage(primer, {"page": 99, "paragraph": 1})


def test_a_page_that_begins_no_paragraph_is_refused_saying_which_paragraph_it_continues(
    long_paragraph: Path,
) -> None:
    text = doc_tools.doc_text(str(long_paragraph), 2)["pages"][0]["text"]
    assert text.startswith("(continues ¶2 of page 1) word")
    with pytest.raises(ValueError) as error:
        _passage(long_paragraph, {"page": 2, "paragraph": 1})
    assert str(error.value) == (
        "page 2 begins no paragraph; its text continues paragraph 2 of page 1, which "
        "{page: 1, paragraph: 2} copies whole"
    )


@pytest.mark.parametrize("kind", ["paragraph", "no paragraph"])
@pytest.mark.parametrize("where", ["from", "to"])
def test_words_that_quote_a_paragraphs_number_are_refused_saying_it_is_doc_texts(
    primer: Path, kind: str, where: str
) -> None:
    copy: dict[str, Any] = {"page": 9, "from": "White to move", "to": "draws"}
    if kind == "paragraph":
        copy = {"page": 9, "paragraph": 2}
    copy[where] = "¶2 White to move draws"
    with pytest.raises(ValueError, match=r"is doc_text's, not the book's text") as error:
        _passage(primer, cast(Copy, copy))
    assert "name a paragraph by its number in paragraph" in str(error.value)
    assert "(continues ¶7 of page 18)" in str(error.value)


@pytest.mark.parametrize(
    "paragraph", [0, -1, "2", True, 1.5, [], [2], [3, 2], [1, 2, 3], [1, "2"], [0, 1], None]
)
def test_a_copys_paragraph_is_a_number_or_a_first_and_a_last(primer: Path, paragraph: Any) -> None:
    spec: CopyingGameSpec = {"comment": [{"page": 9, "paragraph": paragraph}]}
    result = _built(primer, spec)
    assert result["ok"] is False
    assert result["errors"][0]["message"] == (
        "comment part 1: a copy is {page, paragraph, from, to, fix}, from, to and fix optional: "
        "paragraph should be a number from 1 on, or [first, last], the last not before the first"
    )


def test_a_copy_of_paragraphs_needs_no_from_or_to_and_a_copy_by_words_needs_both(
    primer: Path,
) -> None:
    result = _built(primer, {"comment": [{"page": 9, "paragraph": 2}]})
    assert result["ok"] is True, result["errors"]
    assert result["copied"] == [{"path": "comment", "text": "White to move draws", "words": 4}]
    result = _built(primer, {"comment": [{"page": 9}]})
    assert result["errors"][0]["message"] == (
        "comment part 1: a copy is {page, from, to, fix}, fix optional: it has no from, to"
    )


ADVICE = (
    "Give to as the words before the picture, or as the picture to keep it; give what the page "
    "break splits, such as a move, as a text part; and begin the next copy with from on the "
    "words that follow."
)


def test_a_paragraph_that_runs_on_past_a_page_ending_with_a_figurine_is_copied_in_two(
    lone_picture: Path,
) -> None:
    mark = _lines(lone_picture, 1)[-1].strip()
    (identifier,) = re.findall(r"^\[picture \d+: ([0-9a-f]{6})\]$", mark)
    with pytest.raises(ValueError) as error:
        _passage(lone_picture, {"page": 1, "paragraph": 15})
    assert str(error.value) == (
        f"paragraph 15 of page 1 runs on past page 1, which ends with {mark}: the layout may have "
        f"printed a figurine there twice, or apart from its square. {ADVICE}"
    )
    # A copy that stops on the page, or begins on the next, does not cross its end. The figurine
    # at the page's foot is the layout's, printed again at the top of page 2, where the move is.
    first: Copy = {"page": 1, "paragraph": 15, "to": "by 10"}
    second: Copy = {"page": 1, "paragraph": 15, "from": "Rc1 and"}
    assert _passage(lone_picture, first)[0].endswith(
        "activate the [picture 1: " + identifier + "] by 10"
    )
    result = _built(
        lone_picture, {"comment": [dict(first), dict(second)]}, pieces={identifier: "R"}
    )
    assert result["ok"] is True, result["errors"]
    assert read_games(result["pgn"])[0].comment == (
        "Soon White may activate the R by 10 Rc1 and after that the knight can head for d2."
    )


def test_the_places_of_a_copy_of_paragraphs_let_repeated_find_it_overlapping_a_copy_by_words(
    primer: Path,
) -> None:
    spec: CopyingGameSpec = {
        "moves": [
            {"san": "e4", "comment": [{"page": 9, "paragraph": 7}]},
            {"san": "e5", "comment": [{"page": 9, "from": "Black cannot", "to": "in time."}]},
        ]
    }
    result = _built(primer, spec)
    assert result["ok"] is True, result["errors"]
    assert [item["path"] for item in result["repeated"]] == ["1b"]
    assert result["repeated"][0]["also_at"] == "1w"


def test_copies_of_whole_paragraphs_in_a_row_are_on_lines_of_their_own(primer: Path) -> None:
    spec: CopyingGameSpec = {
        "comment": [{"page": 9, "paragraph": 6}, {"page": 9, "paragraph": [7, 7]}],
    }
    result = _built(primer, spec)
    assert result["ok"] is True, result["errors"]
    (game,) = read_games(result["pgn"])
    assert game.comment == (
        "Why the Diagonal Helps\nThe white king walks down the long diagonal, and every step "
        "brings it closer both to the h-pawn and to its own pawn on c6. Black cannot deal with "
        "both threats in time."
    )
    # A copy by from and to that ends a paragraph and one that begins the next are joined so too.
    by_words: CopyingGameSpec = {
        "comment": [
            {"page": 9, "from": "Why the", "to": "Helps"},
            {"page": 9, "from": "The white king", "to": "in time."},
        ]
    }
    (again,) = read_games(_built(primer, by_words)["pgn"])
    assert again.comment == game.comment


def test_other_parts_are_joined_as_they_were_not_by_a_line_break(primer: Path) -> None:
    ends = {"page": 9, "paragraph": 6}
    middle = {"page": 9, "from": "Black cannot", "to": "in time."}
    inside = {"page": 9, "from": "Kxc6", "to": "h2"}
    # Text between copies, a copy that begins inside a paragraph and one that ends inside one.
    spec: CopyingGameSpec = {"comment": [ends, "and", ends, middle, inside]}
    (game,) = read_games(_built(primer, spec)["pgn"])
    assert game.comment == (
        "Why the Diagonal Helps and Why the Diagonal Helps Black cannot deal with both threats "
        "in time. Kxc6 4.Kf4 h3 5.Kg3 h2"
    )


def test_a_copy_runs_over_a_diagram_as_a_paragraph_of_its_own(primer: Path) -> None:
    # The diagram is a paragraph of its own between two others.
    passage = _copy(primer, 10, "François-André", "White to move; Black")
    assert passage.endswith("in 1777.\n[picture 1: ad6a9e]\nWhite to move; Black")


def test_a_fix_that_deletes_a_diagram_between_two_paragraphs_leaves_one_line_break(
    primer: Path,
) -> None:
    copy = {"page": 12, "paragraph": [4, 6], "fix": [["[picture 1: 375162]", ""]]}
    assert _passage(primer, cast(Copy, copy))[0] == "Exercise 1\nWhite to move"


def test_a_hyphen_after_a_word_joins_the_next_line_directly_if_that_begins_with_a_word() -> None:
    def joined(*lines: str) -> str:
        return _joined([[Line(line, False) for line in lines]])[0]

    assert joined("clear-", "cut and to the point") == "clear-cut and to the point"
    assert joined("well- ", "known") == "well-known"
    # A dash that stands apart, or a sign, or a line that begins with a blank, joins with a space.
    assert joined("K\u00a0-", "\u00a0Kt\u00a01; 2\u00a0K") == "K - Kt 1; 2 K"
    assert joined("K\u00a0-", "Kt\u00a01") == "K - Kt 1"
    assert joined("Pachman -", "Welling") == "Pachman - Welling"
    assert joined("1.e4 +-", "Black") == "1.e4 +- Black"
    assert joined("d- ", " and f-pawns") == "d- and f-pawns"
    assert joined("Larsen (1935-", "), a pawn") == "Larsen (1935- ), a pawn"
    # Across a page break, and past a line with nothing on it.
    assert _joined([[Line("f7-", False)], [Line("pawn", False)]])[0] == "f7-pawn"
    assert _joined([[Line("K\u00a0-", False)], [Line("\u00a0Kt", False)]])[0] == "K - Kt"
    assert joined("f7-", "", "pawn") == "f7-pawn"
    # A soft hyphen still joins directly, whatever begins the next line.
    assert joined("inevi\u00ad", " table") == "inevitable"


def test_a_copy_across_a_break_after_the_dash_of_a_move_keeps_the_books_spacing(
    tmp_path: Path,
) -> None:
    lines = ["Check: 1 R - Q 7, K\u00a0-", "\u00a0R\u00a01; 2\u00a0K - Kt 2."]
    book = write_text_epub(tmp_path / "dash.epub", "<p>" + "<br/>".join(lines) + "</p>")
    assert _copy(book, 1, "Check:", "Kt 2.") == "Check: 1 R - Q 7, K - R 1; 2 K - Kt 2."


HIDDEN = '<span style="display:none">hidden</span>'


@pytest.mark.parametrize(
    ("markup", "copied"),
    [
        ("Black resigns at once\u2014White wins the pawn.", "once\u2014White wins"),
        ("Black resigns at once \u2014 White wins the pawn.", "once \u2014 White wins"),
        ("Black resigns at once\u2014<br/>White wins the pawn.", "once\u2014 White wins"),
        ("Black says that after 21\u2026<b>Nc6</b> 22 Qd2 the knight.", "21\u2026Nc6 22"),
        ("Black says that after 21\u2026 <b>Nc6</b> 22 Qd2 the knight.", "21\u2026 Nc6 22"),
        (
            "Black says that after 21\u2026 <b>\u2657b5</b> 22 Qd2 the knight.",
            "21\u2026 \u2657b5 22",
        ),
        ("Black says that after 21\u2026<b>\u2657b5</b> 22 Qd2 the knight.", "21\u2026\u2657b5 22"),
        # The line is not found where the line before it ends, so the ellipsis is joined by a space.
        (f"Black says that after 21\u2026{HIDDEN}<b>Nc6</b> 22 Qd2 the knight.", "21\u2026 Nc6 22"),
    ],
    ids=[
        "dash",
        "spaced-dash",
        "dash-and-line-break",
        "ellipsis",
        "spaced-ellipsis",
        "spaced-figurine",
        "figurine",
        "not-found",
    ],
)
def test_a_break_after_a_dash_or_an_ellipsis_is_joined_as_the_markup_has_it(
    tmp_path: Path, markup: str, copied: str
) -> None:
    book = narrow_epub(tmp_path / "narrow.epub", markup)
    assert any(line.endswith(("\u2014", "\u2026")) for line in _lines(book, 1)[:-1])
    assert copied in _paragraphs(book, 1, 1)
    # A copy by its words has the same joint.
    assert _copy(book, 1, copied.split()[0], copied.split()[-1]) == copied


@pytest.mark.parametrize(
    ("markup", "copied"),
    [
        ("White holds on to the d- and f-pawns firmly.", "d- and f-pawns"),
        ("White holds on to the d-<b>pawn</b> firmly.", "d-pawn"),
    ],
    ids=["suspended", "compound"],
)
def test_a_break_after_a_hyphen_is_joined_as_the_markup_has_it(
    tmp_path: Path, markup: str, copied: str
) -> None:
    book = narrow_epub(tmp_path / "narrow.epub", markup)
    assert _lines(book, 1)[0].endswith("d-")
    assert copied in _paragraphs(book, 1, 1)


def test_a_break_before_a_picture_that_follows_an_ellipsis_is_joined_directly(
    tmp_path: Path,
) -> None:
    picture = '<img src="board.png" alt="B" style="width:1em;height:1em"/>'
    book = narrow_epub(
        tmp_path / "narrow.epub", f"Black says that when 2\u2026{picture}\n b5 and then Qd2."
    )
    lines = _lines(book, 1)
    assert lines[0].endswith("\u2026") and lines[1].startswith("[picture")
    assert "2\u2026[picture 1: bb2db0] b5" in _paragraphs(book, 1, 1)


def test_a_break_is_joined_by_the_layouts_rules_where_the_markup_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dash = narrow_epub(tmp_path / "dash.epub", "Black resigns at once\u2014White wins the pawn.")
    figurine = narrow_epub(
        tmp_path / "figurine.epub",
        "Black says that after 21\u2026 <b>\u2657b5</b> 22 Qd2 the knight.",
    )
    monkeypatch.setattr(paragraphs, "_markup", unreadable)
    assert _copy(dash, 1, "once", "White") == "once\u2014 White"
    assert _copy(figurine, 1, "after", "22") == "after 21\u2026\u2657b5 22"


def test_a_lines_mark_decides_its_joint_over_the_rules_for_hyphens_and_figurines() -> None:
    def joined(first: str, then: str, spaced: bool | None) -> str:
        return _joined([[Line(first, False), Line(then, False, spaced)]])[0]

    assert joined("once\u2014", "White", False) == "once\u2014White"
    assert joined("once\u2014", "White", True) == "once\u2014 White"
    assert joined("once\u2014", "White", None) == "once\u2014 White"
    assert joined("clear-", "cut", True) == "clear- cut"
    assert joined("2\u2026", "\u2657b5", True) == "2\u2026 \u2657b5"
    assert _joined([[Line("once\u2014", False)], [Line("White", False, False)]])[0] == (
        "once\u2014White"
    )
    # A soft hyphen joins directly whatever the mark says.
    assert joined("inevi\u00ad", "table", True) == "inevitable"


def test_a_paragraph_copied_whole_to_the_end_of_a_page_that_ends_with_a_picture_is_refused(
    tmp_path: Path,
) -> None:
    figurine = '<img src="board.png" alt="R"/>'

    def body(lines: int) -> str:
        prose = "".join(f"<p>Line {n} of the plain prose.</p>" for n in range(lines))
        after = "".join(f"<p>Next {n} text of the following page.</p>" for n in range(60))
        words = "Soon White may continue by 10."
        return f"{prose}<p>{words}</p><p>{figurine} c1 and so.</p>{after}"

    book = foot(tmp_path, range(10, 20), body)
    mark = _lines(book, 1)[-1].strip()
    (identifier,) = re.findall(r"\[picture \d+: ([0-9a-f]{6})\]", mark)
    # The paragraph that ends the page has the picture on a line of its own, apart from its words.
    number = max(paragraphs.paragraph_numbers(str(book))[1].lines.values())
    assert _lines(book, 1)[-2].endswith("by 10.")
    refused = (
        f"paragraph {number} of page 1 ends where page 1 ends, with {mark}, which the layout may "
        f"print there for the next page, or apart from its square. {ADVICE}"
    )
    for paragraph in (number, [number - 1, number]):
        with pytest.raises(ValueError) as error:
            _passage(book, {"page": 1, "paragraph": paragraph})
        assert str(error.value) == refused
    # With to, on the words before the picture, or on the picture to keep it, it is copied.
    words = "Soon White may continue by 10."
    assert _paragraphs(book, 1, number, to="by 10.") == words
    assert _paragraphs(book, 1, number, to=mark) == f"{words} {mark}"
    with _Pages(str(book), {identifier: "R"}) as pages:
        passage = copy_passage(pages, {"page": 1, "paragraph": number, "to": "R"})[0]
    assert passage == f"{words} R"
    # A copy that ends before the end of the page is no such case.
    assert _paragraphs(book, 1, number - 1) == f"Line {number - 2} of the plain prose."


def test_a_paragraph_that_is_a_diagram_alone_at_the_foot_of_a_page_is_copied_whole(
    tmp_path: Path,
) -> None:
    def body(lines: int) -> str:
        prose = "".join(
            f"<p>Line {n} of the plain prose that fills the page up.</p>" for n in range(lines)
        )
        after = "".join(f"<p>Next {n} text of the following page.</p>" for n in range(60))
        return f'{prose}<div><img src="board.png" alt="D"/></div>{after}'

    book = foot(tmp_path, range(8, 24), body)
    number = max(paragraphs.paragraph_numbers(str(book))[1].lines.values())
    assert re.fullmatch(r"\[picture 1: [0-9a-f]{6}\]", _paragraphs(book, 1, number))


class _Stub:
    """Pages of an EPUB as the layout gives them, where a move is split by a page break: the
    piece is the last picture of page 1, and its square begins page 2."""

    def __init__(self) -> None:
        self.path = "stub.epub"
        self.epub = True
        self.lettered: set[str] = set()
        self.known = {"abcdef": "Q"}
        self.read = {
            1: [Line("If Black plays 33...Kg8 34 [picture 1: abcdef]", True)],
            2: [Line("h6 and 35 [picture 1: abcdef] g7#.", False)],
        }

    def page(self, number: int) -> list[Line]:
        if number not in self.read:
            raise ValueError(f"no page {number}")
        return self.read[number]

    def numbers(self, number: int) -> Numbers:
        return (
            Numbers({0: 1}, 0, None, {}, {})
            if number == 1
            else Numbers({}, 0, Continued(1, 1), {}, {})
        )


def test_a_copy_may_not_begin_or_end_inside_a_move_that_a_page_break_splits() -> None:
    pages: Any = _Stub()
    # No copy can quote such a move whole, so the advice is how to copy around it.
    says = (
        r"the copy {} inside the move 'Qh6', whose piece is a picture, which a page break parts "
        r"from its square\. " + re.escape(ADVICE)
    )
    for copy, where in (
        ({"page": 1, "from": "If Black", "to": "34 Q"}, "ends"),
        ({"page": 2, "from": "h6 and", "to": "g7#."}, "begins"),
        ({"page": 1, "paragraph": 1, "to": "34 Q"}, "ends"),
        ({"page": 1, "paragraph": 1, "from": "h6 and"}, "begins"),
    ):
        with pytest.raises(ValueError, match=says.format(where)):
            copy_passage(pages, cast(Copy, copy))
    # Ending before the move, and beginning after its square, are no cut; the move is typed.
    assert (
        copy_passage(pages, {"page": 1, "from": "If Black", "to": "34"})[0]
        == "If Black plays 33...Kg8 34"
    )
    assert copy_passage(pages, {"page": 2, "from": "and 35", "to": "g7#."})[0] == "and 35 Qg7#."
    passage = copy_passage(pages, {"page": 1, "paragraph": 1, "from": "and 35"})[0]
    assert passage == "and 35 Qg7#."


def test_a_fix_that_deletes_the_first_or_the_last_line_of_a_passage_leaves_no_line_break(
    tmp_path: Path,
) -> None:
    body = '<p>Before.</p><div><img src="board.png" alt=""/></div><p>After it.</p>'
    book = write_text_epub(tmp_path / "ends.epub", body)
    mark = re.findall(r"\[picture 1: [0-9a-f]{6}\]", _lines(book, 1)[1])[0]
    with _Pages(str(book)) as pages:
        fix = [[mark, ""]]
        assert _Copier(pages, {}).text(
            ["See:", {"page": 1, "paragraph": [2, 3], "fix": fix}], "a"
        ) == ("See: After it.")
        assert _Copier(pages, {}).text(
            [{"page": 1, "paragraph": [1, 2], "fix": fix}, "then"], "b"
        ) == ("Before. then")
        # Between two paragraphs it leaves one line break, as before.
        assert _Copier(pages, {}).text([{"page": 1, "paragraph": [1, 3], "fix": fix}], "c") == (
            "Before.\nAfter it."
        )


def test_a_text_part_with_nothing_in_it_leaves_two_copies_in_a_row_on_lines_of_their_own(
    primer: Path,
) -> None:
    first, second = {"page": 9, "paragraph": 6}, {"page": 9, "paragraph": 7}
    with _Pages(str(primer)) as pages:
        together = _Copier(pages, {}).text([first, second], "a")
        assert "\n" in together
        assert _Copier(pages, {}).text([first, "", second], "b") == together
        assert _Copier(pages, {}).text([first, " ", second], "c") == together
        # Words between them are another matter.
        assert "\n" not in _Copier(pages, {}).text([first, "and", second], "d")
