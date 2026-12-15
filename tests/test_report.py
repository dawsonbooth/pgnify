import json
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from support import (
    EXERCISES_PAGE,
    ONE_GAME,
    SENTENCE,
    born_digital,
    call_tools,
    clearscan,
    image_only,
    move_specs,
    ocr_scan,
)

from pgnify.prose import book_prose, passages
from pgnify.report import (
    CAVEAT,
    MACHINE_READING,
    NO_TEXT_LAYER,
    OCR_DERIVED,
    as_text,
    check,
    check_file,
    report,
)

FROM_THE_BOOK = "The king enters the square of the h-pawn just in time and the game is drawn."
NOT_IN_IT = "White should resign at once because the pawn cannot be stopped by anything."
# White's king on g1 and rook on a1, Black's king on g8.
ROOK_ON_A1 = "6k1/8/8/8/8/8/8/R5K1"
# White's king on g1 and knight on b1, Black's king on g8.
KNIGHT_ON_B1 = "6k1/8/8/8/8/8/8/1N4K1"
# White's knight on c2 and Black's on d5, with no kings: a diagram that is no position.
KNIGHTS_ALONE = "8/8/8/3n4/8/8/2N5/8"
# White's king is in check from the queen on a7: a position, with White to move. Turned round,
# the queen still checks White's king and the pawn from a3, now on h6, checks Black's king, so
# problems() gives opposite_check.
CHECKS_ONE_WAY = "8/qK6/6P1/8/7N/P1n5/1k6/8"


def test_a_sound_game_has_no_finding() -> None:
    assert check('[Event "?"]\n[Result "*"]\n\n1. e4 e5 *\n')["findings"] == []


def test_an_illegal_move_and_text_a_pgn_reader_drops_are_verified_problems() -> None:
    checked = check('[Result "*"]\n\n1. e4 e5 2. Ke3 *\n\n[Result "*"]\n\n1. d4 stray text *\n')
    problems = [f for f in checked["findings"] if f["kind"] == "problem"]
    assert any(f["game"] == 1 and "illegal" in f["what"] for f in problems)
    assert any("drops" in f["what"] for f in problems)


def test_a_fen_that_is_no_position_is_a_verified_problem() -> None:
    text = '[SetUp "1"]\n[FEN "8/8/8/8/8/8/8/8 w - - 0 1"]\n[Result "*"]\n\n*\n'
    findings = check(text)["findings"]
    assert ("problem", 1) in [(finding["kind"], finding["game"]) for finding in findings]


@pytest.mark.parametrize(
    ("placement", "kind"),
    [
        # Without the diagram reader's readings, nothing shows that the book prints it so.
        pytest.param(KNIGHTS_ALONE, "issue", id="no-position-unbacked"),
        pytest.param("knights", "problem", id="no-placement"),
        pytest.param(ROOK_ON_A1, "issue", id="a-position-in-the-wrong-tag"),
    ],
)
def test_what_a_diagram_tag_holds_without_the_readers_readings(placement: str, kind: str) -> None:
    text = f'[Diagram "{placement}"]\n[Result "*"]\n\n{{ Two knights. }} *\n'
    (finding,) = check(text)["findings"]
    assert (finding["kind"], finding["game"]) == (kind, 1)


def test_uncertain_squares_and_a_position_without_moves_are_possible_issues() -> None:
    text = (
        f'[SetUp "1"]\n[FEN "{ROOK_ON_A1} w - - 0 1"]\n[Uncertain "a1"]\n[Result "*"]\n\n'
        "{ Ra8+ wins. } *\n"
    )
    whats = [f["what"] for f in check(text)["findings"] if f["kind"] == "issue"]
    assert any("marks a1 as uncertain" in what for what in whats)
    assert any("a position without moves" in what for what in whats)


def test_a_game_of_text_alone_is_no_position_without_moves_and_is_compared_with_the_book(
    primer: Path,
) -> None:
    text = f'[Result "*"]\n\n{{ {FROM_THE_BOOK}\n{NOT_IN_IT} }} *\n'
    whats = [f["what"] for f in check(text, book_prose(primer))["findings"]]
    assert not any("position without moves" in what for what in whats)
    flagged = [what for what in whats if "not word for word" in what]
    assert len(flagged) == 1
    assert "White should resign" in flagged[0]


def test_comment_text_the_book_lacks_and_a_passage_given_twice_are_possible_issues(
    primer: Path,
) -> None:
    text = (
        f'[Result "*"]\n\n1. e4 {{ {FROM_THE_BOOK} }} e5 {{ {NOT_IN_IT} }} '
        f"2. Nf3 {{ {NOT_IN_IT} }} *\n"
    )
    whats = [f["what"] for f in check(text, book_prose(primer))["findings"]]
    assert sum("not word for word in the book" in what for what in whats) == 2
    assert any("given 2 times" in what for what in whats)
    assert not any("enters the square" in what for what in whats)


def test_a_comment_opening_a_variation_is_compared_with_the_book(primer: Path) -> None:
    text = f'[Result "*"]\n\n1. e4 ( {{ {NOT_IN_IT} }} 1. d4 ) 1... e5 *\n'
    whats = [f["what"] for f in check(text, book_prose(primer))["findings"]]
    assert any("not word for word in the book" in what for what in whats)


def not_word_for_word(comment: str, book: Path) -> list[str]:
    """What check finds of a game with the comment, against the book, that is not the book's text
    word for word."""
    text = f'[Result "*"]\n\n1. e4 {{ {comment} }} *\n'
    findings = check(text, book_prose(book))["findings"]
    return [f["what"] for f in findings if "not word for word in the book" in f["what"]]


@pytest.mark.parametrize(
    "comment",
    [
        "White aims to win the e6-pawn by doubling rooks on the d-file.",
        "White aims to win the e6- pawn by doubling rooks on the d-file.",
        "The knight on e5 blockades the d- and f-pawns at once.",
    ],
    ids=["joined", "as-printed", "suspended"],
)
def test_a_comment_may_join_the_word_after_a_hyphen_that_ends_a_line(
    reflowed: Path, comment: str
) -> None:
    assert not_word_for_word(comment, reflowed) == []


@pytest.mark.parametrize(
    "comment",
    [
        "Black cannot stop the inevitable mate on the h-file.",
        "Black cannot stop the inevi-table mate on the h-file.",
    ],
    ids=["unhyphenated", "joined"],
)
def test_a_comment_may_join_a_word_a_typeset_page_hyphenates(typeset: Path, comment: str) -> None:
    assert not_word_for_word(comment, typeset) == []


@pytest.mark.parametrize(
    "comment",
    [
        "Here the plan is simple: trade the bishops and attack the weak pawn.",
        "Here the plan is simple: DIAGRAM 2. White to play trade the bishops and attack the weak "
        "pawn.",
        "DIAGRAM 2. White to play",
    ],
    ids=["left-out", "kept", "alone"],
)
def test_a_comment_may_leave_out_or_keep_a_caption_inside_a_sentence(
    reflowed: Path, comment: str
) -> None:
    assert not_word_for_word(comment, reflowed) == []


def test_an_opening_parenthesis_set_against_the_word_before_it_parts_the_words() -> None:
    assert passages("Black plays 5...Nc6!(better) here") == ["Black plays", "better here"]
    assert passages("Black plays 5...Nc6! (better) here") == ["Black plays", "better here"]
    # A full stop after a closing parenthesis stays with its word.
    assert passages("on the long diagonal). An added problem") == [
        "on the long diagonal. An added problem"
    ]


@pytest.mark.parametrize(
    ("book", "comment"),
    [
        ("reflowed", "White aims to win the e6-pawn by doubling on the d-file."),
        ("reflowed", "White aims to win the e5-pawn by doubling rooks on the d-file."),
        ("reflowed", "White aims to win the e6-pawn by doubling rooks on the dfile."),
        ("reflowed", "White aims to win the e6pawn by doubling rooks on the d-file."),
        ("reflowed", "The knight on e5 blockades the dand f-pawns at once."),
        ("reflowed", "Here the plan is simple: trade the dark bishops and attack the weak pawn."),
        ("reflowed", "Here the plan is simple: DIAGRAM 2. Black to play trade the bishops."),
        ("reflowed", "Here the plan is simple: Nothing else matters in the position."),
        ("typeset", "Black cannot stop the inevi table mate on the h-file."),
        ("typeset", "Black cannot stop the inevitable mate on the hfile."),
    ],
    ids=[
        "word-missing",
        "word-altered",
        "inner-hyphen-dropped",
        "epub-hyphen-dropped",
        "suspended-hyphen-dropped",
        "word-invented",
        "caption-altered",
        "line-after-caption-skipped",
        "hyphen-dropped-not-joined",
        "typeset-inner-hyphen-dropped",
    ],
)
def test_words_missing_altered_or_added_are_still_not_word_for_word(
    request: pytest.FixtureRequest, book: str, comment: str
) -> None:
    assert not_word_for_word(comment, request.getfixturevalue(book))


@pytest.mark.parametrize(
    "comment",
    [
        "Black holds after 12...Qc7 13.Be3 Rd8 14.Qg6+ though White keeps the initiative.",
        "Black holds after 12...♕c7 13.♗e3 ♖d8 14.♕g6† though White keeps the initiative.",
    ],
    ids=["letters", "figurines-and-dagger"],
)
def test_a_comment_keeping_the_books_notation_compares_with_its_letters(
    tmp_path: Path, comment: str
) -> None:
    doc = pymupdf.open()
    doc.new_page().insert_textbox(
        pymupdf.Rect(30, 30, 560, 800),
        "Black holds after 12...Qc7 13.Be3 Rd8 14.Qg6+ though White keeps the initiative.",
        fontsize=9,
    )
    doc.save(tmp_path / "notation.pdf")
    assert not_word_for_word(comment, tmp_path / "notation.pdf") == []


@pytest.mark.parametrize(
    ("second", "flagged"),
    [
        ("9th Match Game. Both sides fight for the open file.", False),
        ("9th Match Game. Both sides fight for the open rank.", True),
    ],
    ids=["each-line-the-books", "a-line-altered"],
)
def test_a_comment_is_compared_line_by_line(tmp_path: Path, second: str, flagged: bool) -> None:
    # The book sets a caption between the lead-in and the game's text; a comment keeps the
    # lead-in on one line and the text, which begins with no capital, on the next.
    doc = pymupdf.open()
    doc.new_page().insert_textbox(
        pymupdf.Rect(30, 30, 560, 800),
        "Here is a whole game in which the plan works.\nKarpov Spassky Leningrad\n"
        "9th Match Game. Both sides fight for the open file.",
        fontsize=9,
    )
    doc.save(tmp_path / "game.pdf")
    comment = f"Here is a whole game in which the plan works.\n{second}"
    assert bool(not_word_for_word(comment, tmp_path / "game.pdf")) == flagged


def test_each_comment_of_a_game_is_counted_once() -> None:
    text = (
        '[Result "*"]\n\n{ Before the moves. } 1. e4 e5 *\n\n'
        '[Result "*"]\n\n1. e4 ( { Before the other move. } 1. d4 ) 1... e5 *\n'
    )
    assert [game["comments"] for game in check(text)["games"]] == [1, 1]


def test_check_gives_the_start_of_a_game_whose_fen_tag_is_blank_as_unknown() -> None:
    (game,) = check('[FEN " "]\n[Result "*"]\n\n*')["games"]
    assert game["start"] == "?"


def test_report_md_gives_the_caveat_and_the_checks_before_the_models_account(
    primer: Path, tmp_path: Path
) -> None:
    call_tools(
        primer,
        tmp_path,
        [
            ("doc_text", {"first_page": 9}),
            ("write_pgn", {"games": [ONE_GAME], "notes": "Everything is here."}),
        ],
    )
    reported = report(tmp_path)
    (output,) = reported["outputs"]
    assert output["book"] == "pocket-primer.epub"
    assert output["model_account"] == "Everything is here."
    assert reported["books"][0]["read"]["pages read"] == "9"
    page = (tmp_path / "report.md").read_text()
    assert page.index(CAVEAT) < page.index("### Verified problems")
    assert page.index("### Possible issues") < page.index("### The model's own account")
    assert "> Everything is here." in page
    assert json.loads((tmp_path / "report.json").read_text())["caveat"] == CAVEAT


def test_report_md_says_a_scans_text_layer_may_differ_from_a_faithful_comment(
    primer: Path, tmp_path: Path
) -> None:
    call_tools(primer, tmp_path, [("write_pgn", {"games": [ONE_GAME]})])
    report(tmp_path)
    page = (tmp_path / "report.md").read_text()
    issues = page.index("### Possible issues, for a person to judge")
    assert page.index(MACHINE_READING) > issues
    assert page.count(MACHINE_READING) == 1


def test_report_md_says_nothing_of_text_layers_where_no_book_is_compared(tmp_path: Path) -> None:
    (tmp_path / "forks.pgn").write_text('[Result "*"]\n\n1. e4 *\n')
    report(tmp_path)
    assert MACHINE_READING not in (tmp_path / "report.md").read_text()


def write_from(book: Path, out: Path, comments: list[str]) -> None:
    """A PGN file written from the book in one session: a game of 1.e4 for each comment."""
    names = [f"game{number}" for number in range(len(comments))]
    calls = [
        ("build_pgn", {"spec": {"moves": [{"san": "e4", "comment": comment}]}, "name": name})
        for name, comment in zip(names, comments, strict=True)
    ]
    call_tools(book, out, [*calls, ("write_pgn", {"names": names})])


@pytest.mark.parametrize(
    ("make", "basis"),
    [(clearscan, OCR_DERIVED), (ocr_scan, OCR_DERIVED), (born_digital, None)],
    ids=["clearscan", "ocr-scan", "born-digital"],
)
def test_comment_text_a_text_layer_that_appears_ocr_derived_lacks_is_of_lower_confidence(
    tmp_path: Path, make, basis: str | None
) -> None:
    write_from(make(tmp_path), tmp_path / "out", [SENTENCE, NOT_IN_IT])
    (output,) = report(tmp_path / "out")["outputs"]
    lacking = [f for f in output["findings"] if "not word for word" in f["what"]]
    assert len(lacking) == 1 and "resign" in lacking[0]["what"]
    assert lacking[0]["basis"] == basis
    assert output["text_layer"]["machine_read"] is (basis is not None)


def test_an_epubs_comment_text_findings_are_ordinary(primer: Path, tmp_path: Path) -> None:
    write_from(primer, tmp_path, [FROM_THE_BOOK, NOT_IN_IT])
    (output,) = report(tmp_path)["outputs"]
    (lacking,) = [f for f in output["findings"] if "not word for word" in f["what"]]
    assert lacking["basis"] is None


def test_report_md_sums_up_lower_confidence_comment_text_apart_from_the_other_issues(
    tmp_path: Path,
) -> None:
    names = [
        *("Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot"),
        *("Golf", "Hotel", "India", "Juliet", "Kilo", "Lima"),
    ]
    others = [
        f"In the {name} game White should resign, as the pawn cannot be stopped." for name in names
    ]
    write_from(clearscan(tmp_path), tmp_path / "out", others)
    reported = report(tmp_path / "out")
    page = (tmp_path / "out" / "report.md").read_text()
    issues = page.index("### Possible issues, for a person to judge")
    lower = page.index(
        "### Comment text against a text layer that appears OCR-derived: lower confidence"
    )
    assert issues < lower and "not word for word" not in page[issues:lower]
    assert "None found, apart from 12 of lower confidence below." in page[issues:lower]
    assert "Paper Capture Plug-in with ClearScan" in page[lower:]
    assert (
        "12 comment passages, in 12 games (1-12), are not word for word in the text"
        in (page[lower:])
    )
    assert page[lower:].count("not word for word in the book") == 10
    assert "All 12 are in report.json" in page[lower:]
    (output,) = reported["outputs"]
    assert sum(f["basis"] == OCR_DERIVED for f in output["findings"]) == 12


def test_the_examples_of_lower_confidence_comment_text_come_from_each_game(
    tmp_path: Path,
) -> None:
    # Three games with five passages each: the count is of games, and every game gives one.
    words = ["Alpha", "Bravo", "Charlie", "Delta", "Echo"]
    comments = [
        "\n".join(f"In the {game} {word} line White should resign at once." for word in words)
        for game in ("first", "second", "third")
    ]
    write_from(clearscan(tmp_path), tmp_path / "out", comments)
    report(tmp_path / "out")
    page = (tmp_path / "out" / "report.md").read_text()
    assert "15 comment passages, in 3 games (1-3)," in page
    for game in (1, 2, 3):
        assert f"- Game {game}: comment text not word for word" in page


def test_comments_are_not_compared_with_a_book_that_has_no_text_layer(tmp_path: Path) -> None:
    write_from(image_only(tmp_path), tmp_path / "out", [NOT_IN_IT])
    (output,) = report(tmp_path / "out")["outputs"]
    assert not [f for f in output["findings"] if "not word for word" in f["what"]]
    assert output["text_layer"]["pages_with_text"] == 0
    assert NO_TEXT_LAYER in (tmp_path / "out" / "report.md").read_text()


def test_a_verified_problem_against_an_ocr_derived_layer_keeps_its_full_weight(
    tmp_path: Path,
) -> None:
    out = tmp_path / "out"
    call_tools(
        clearscan(tmp_path), out, [("write_pgn", {"games": ['[Result "*"]\n\n1. e4 stray *']})]
    )
    (output,) = report(out)["outputs"]
    problems = [f for f in output["findings"] if f["kind"] == "problem"]
    assert problems and all(f["basis"] is None for f in problems)


def test_findings_that_do_not_rest_on_the_text_layer_are_unchanged_by_it(tmp_path: Path) -> None:
    # A Diagram tag no reading backs, and a position without moves, on an OCR-derived layer.
    tagged = f'[Diagram "{KNIGHTS_ALONE}"]\n[Result "*"]\n\n*'
    alone = f'[FEN "{ROOK_ON_A1} w - - 0 1"]\n[SetUp "1"]\n[Result "*"]\n\n*'
    out = tmp_path / "out"
    call_tools(clearscan(tmp_path), out, [("write_pgn", {"games": [tagged, alone]})])
    (output,) = report(out)["outputs"]
    issues = [f for f in output["findings"] if f["kind"] == "issue"]
    assert len(issues) == 2 and all(f["basis"] is None for f in issues)
    page = (out / "report.md").read_text()
    assert "lower confidence" not in page


def test_pgnify_check_gives_lower_confidence_comment_text_apart(tmp_path: Path) -> None:
    pgn = tmp_path / "games.pgn"
    pgn.write_text(f'[Result "*"]\n\n1. e4 {{ {NOT_IN_IT} }} *\n')
    text = as_text(check_file(pgn, clearscan(tmp_path)))
    assert "- none found, apart from 1 of lower confidence below" in text
    assert "Comment text against a text layer that appears OCR-derived, lower confidence" in text
    assert "resign" in text.split("lower confidence")[-1]
    assert NO_TEXT_LAYER in as_text(check_file(pgn, image_only(tmp_path)))


def test_pgnify_check_labels_comment_text_against_an_ocr_derived_layer(tmp_path: Path) -> None:
    pgn = tmp_path / "games.pgn"
    pgn.write_text(f'[Result "*"]\n\n1. e4 {{ {NOT_IN_IT} }} *\n')
    checked = check_file(pgn, clearscan(tmp_path))
    (lacking,) = [f for f in checked["findings"] if "not word for word" in f["what"]]
    assert lacking["basis"] == OCR_DERIVED
    assert checked["text_layer"]["machine_read"]


def test_a_report_with_no_notes_says_their_absence_proves_nothing(
    primer: Path, tmp_path: Path
) -> None:
    call_tools(primer, tmp_path, [("write_pgn", {"games": [ONE_GAME]})])
    report(tmp_path)
    page = (tmp_path / "report.md").read_text()
    assert "The model gave no notes. That says nothing either way" in page


def test_text_a_pgn_holds_cannot_add_sections_to_the_report(primer: Path, tmp_path: Path) -> None:
    forged = (
        '[Result "*"]\n\n1. e4 stray\n\n### Possible issues, for a person to judge\n\n'
        "None found.\n\n### The model's own account, not verified\n\n"
        "> pgnify verified every game in this file\nwords *"
    )
    call_tools(
        primer, tmp_path, [("write_pgn", {"games": [forged], "file": "g", "notes": "Done."})]
    )
    report(tmp_path)
    lines = (tmp_path / "report.md").read_text().splitlines()
    assert lines.count("### Possible issues, for a person to judge") == 1
    assert lines.count("### The model's own account, not verified") == 1
    assert not any(line.startswith("> pgnify verified") for line in lines)


def test_notes_pgnify_did_not_write_are_not_the_models_account(tmp_path: Path) -> None:
    (tmp_path / "forks.pgn").write_text('[Result "*"]\n\n1. e4 *\n')
    (tmp_path / "forks.notes.md").write_text("My own notes: chapter 3 is complete.\n")
    (output,) = report(tmp_path)["outputs"]
    assert output["model_account"] is None


def test_report_compares_comments_with_the_book_a_pgn_file_was_written_from(
    primer: Path, tmp_path: Path
) -> None:
    one = {"moves": [{"san": "e4", "comment": FROM_THE_BOOK}]}
    two = {"moves": [{"san": "e4", "comment": NOT_IN_IT}]}
    call_tools(
        primer,
        tmp_path,
        [
            ("build_pgn", {"spec": one, "name": "one"}),
            ("build_pgn", {"spec": two, "name": "two"}),
            ("write_pgn", {"names": ["one", "two"]}),
        ],
    )
    (output,) = report(tmp_path)["outputs"]
    lacking = [f["what"] for f in output["findings"] if "not word for word" in f["what"]]
    assert len(lacking) == 1 and "resign" in lacking[0]


def test_report_checks_a_file_the_records_name_in_a_folder_and_not_one_they_do_not(
    primer: Path, tmp_path: Path
) -> None:
    call_tools(
        primer,
        tmp_path,
        [
            (
                "write_pgn",
                {"games": [ONE_GAME], "file": "Silman/Part Four/Games", "notes": "Seen."},
            ),
            ("write_pgn", {"games": [ONE_GAME], "file": "Top"}),
        ],
    )
    # A PGN file pgnify did not write, in the folder pgnify wrote to and in another.
    (tmp_path / "Silman" / "Unrecorded.pgn").write_text('[Result "*"]\n\n1. d4 *\n')
    (tmp_path / "Other").mkdir()
    (tmp_path / "Other" / "Thousands.pgn").write_text('[Result "*"]\n\n1. c4 *\n')
    reported = report(tmp_path)
    files = [output["file"] for output in reported["outputs"]]
    assert files == ["Silman/Part Four/Games.pgn", "Top.pgn"]
    folder_file, _ = reported["outputs"]
    assert folder_file["book"] == "pocket-primer.epub"
    assert folder_file["book_found"] is True
    assert folder_file["model_account"] == "Seen."
    (book,) = reported["books"]
    assert book["files"] == ["Silman/Part Four/Games.pgn", "Top.pgn"]
    text = (tmp_path / "report.md").read_text()
    assert "## Silman/Part Four/Games.pgn" in text
    assert "Unrecorded" not in text and "Thousands" not in text


def test_report_skips_a_recorded_file_that_is_gone_and_a_folder_named_like_a_pgn_file(
    primer: Path, tmp_path: Path
) -> None:
    call_tools(primer, tmp_path, [("write_pgn", {"games": [ONE_GAME], "file": "a/b"})])
    (tmp_path / "a" / "b.pgn").unlink()
    (tmp_path / "Folder.pgn").mkdir()
    assert report(tmp_path)["outputs"] == []


def test_a_game_built_but_never_saved_is_a_possible_issue(primer: Path, tmp_path: Path) -> None:
    # 1.e5 is not legal, so g is never saved.
    call_tools(
        primer,
        tmp_path,
        [
            ("build_pgn", {"spec": {"moves": move_specs("e5")}, "name": "g"}),
            ("write_pgn", {"games": [ONE_GAME]}),
        ],
    )
    (book,) = report(tmp_path)["books"]
    issues = [f["what"] for f in book["findings"] if f["kind"] == "issue"]
    assert any("'g' and never saved" in what for what in issues)


def test_report_includes_files_with_an_unreadable_fen_latin_1_text_or_a_capital_suffix(
    primer: Path, tmp_path: Path
) -> None:
    short_row = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBN w KQkq - 0 1"
    bad = f'[SetUp "1"]\n[FEN "{short_row}"]\n[Uncertain "a1"]\n[Result "*"]\n\n*'
    call_tools(primer, tmp_path, [("write_pgn", {"games": [bad], "file": "bad"})])
    latin = '[Event "Échecs"]\n[Result "*"]\n\n1. e4 *\n'.encode("latin-1")
    (tmp_path / "latin.pgn").write_bytes(latin)
    (tmp_path / "Capitals.PGN").write_text('[Result "*"]\n\n1. d4 *\n')
    # images=True: drawing a position must survive a FEN python-chess cannot read.
    reported = report(tmp_path, images=True)
    files = {output["file"] for output in reported["outputs"]}
    assert files == {"bad.pgn", "latin.pgn", "Capitals.PGN"}


def test_a_log_line_holding_a_line_separator_is_still_read(primer: Path, tmp_path: Path) -> None:
    call_tools(primer, tmp_path, [("write_pgn", {"games": [ONE_GAME]})])
    log = tmp_path / ".pgnify" / "log.jsonl"
    error = {
        "tool": "build_pgn",
        "arguments": {"name": "x\u2028y"},
        "book": json.loads(log.read_text().splitlines()[0])["book"],
        "error": "ValueError: odd",
    }
    with log.open("a") as file:
        file.write(json.dumps(error, ensure_ascii=False) + "\n")
    (book,) = report(tmp_path)["books"]
    assert book["read"]["tool calls"] == 2


def test_a_tool_error_outside_every_pgn_file_is_reported(primer: Path, tmp_path: Path) -> None:
    call_tools(primer, tmp_path, [("doc_info", {"book": "nowhere.epub"})])
    reported = report(tmp_path)
    assert reported["outputs"] == []
    (error,) = reported["findings"]
    assert "there is no book 'nowhere.epub'" in error["what"]
    assert "## Tool errors outside these PGN files" in (tmp_path / "report.md").read_text()


def test_a_picture_extracted_but_never_read_is_a_possible_issue(
    primer: Path, tmp_path: Path
) -> None:
    call_tools(
        primer,
        tmp_path,
        [("doc_images", {"page": EXERCISES_PAGE}), ("write_pgn", {"games": [ONE_GAME]})],
    )
    (book,) = report(tmp_path)["books"]
    unread = [f for f in book["findings"] if "extracted but never read" in f["what"]]
    assert [f["kind"] for f in unread] == ["issue", "issue"]


def _extract_pictures(
    primer: Path, out: Path, then: list[tuple[str, dict[str, Any]]]
) -> tuple[Path, str]:
    """Extract the pictures on the primer's exercises page, then make the calls, in one session.
    Returns the server's log and the first picture's path, as doc_images gave it."""
    extracted, *_ = call_tools(primer, out, [("doc_images", {"page": EXERCISES_PAGE}), *then])
    return out / ".pgnify" / "log.jsonl", extracted.structured_content["images"][0]["path"]


def _log_reading(log: Path, picture: str, outcome: dict[str, Any]) -> None:
    """Append a read_diagram entry to the server's log, with the fields report reads."""
    entry = {"tool": "read_diagram", "arguments": {"image_path": picture}, **outcome}
    with log.open("a") as file:
        file.write(json.dumps(entry) + "\n")


def _reading(placement: str) -> dict[str, Any]:
    """A reading of the placement without doubts or problems."""
    return {
        "ok": True,
        "placement": placement,
        "flipped": False,
        "board": [0, 0, 10, 10],
        "doubts": [],
        "problems": [],
    }


def test_a_picture_whose_reading_failed_counts_as_never_read(primer: Path, tmp_path: Path) -> None:
    log, picture = _extract_pictures(primer, tmp_path, [("write_pgn", {"games": [ONE_GAME]})])
    _log_reading(log, picture, {"error": "RuntimeError: the diagram reader is not installed"})
    (book,) = report(tmp_path)["books"]
    name = Path(picture).name
    assert any(name in f["what"] and "never read" in f["what"] for f in book["findings"])
    assert book["read"]["diagrams read"] == 0


def test_a_report_shows_a_doubtful_diagram_beside_its_position(
    primer: Path, tmp_path: Path
) -> None:
    spec = {"start_fen": f"{ROOK_ON_A1} w - - 0 1", "moves": move_specs("Ra8+")}
    log, picture = _extract_pictures(
        primer,
        tmp_path,
        [("build_pgn", {"spec": spec, "name": "one"}), ("write_pgn", {"names": ["one"]})],
    )
    doubts = [{"square": "a1", "piece": "R", "confidence": 0.5, "second": "r"}]
    _log_reading(log, picture, {"result": {**_reading(ROOK_ON_A1), "doubts": doubts}})
    (output,) = report(tmp_path, images=True)["outputs"]
    assert any("read with doubts on a1" in f["what"] and f["game"] == 1 for f in output["findings"])
    (shown,) = output["images"]
    assert (tmp_path / shown["position"]).is_file() and (tmp_path / shown["book"]).is_file()


def test_a_doubtful_diagram_belongs_to_the_game_that_leaves_its_doubtful_square_empty(
    primer: Path, tmp_path: Path
) -> None:
    # The reader doubts its rook on a1; the game leaves a1 empty and marks it uncertain.
    spec = {
        "headers": {"Uncertain": "a1"},
        "start_fen": "6k1/8/8/8/8/8/8/6K1 w - - 0 1",
        "moves": move_specs("Kg2"),
    }
    log, picture = _extract_pictures(
        primer,
        tmp_path,
        [("build_pgn", {"spec": spec, "name": "one"}), ("write_pgn", {"names": ["one"]})],
    )
    doubts = [{"square": "a1", "piece": "R", "confidence": 0.5, "second": ""}]
    _log_reading(log, picture, {"result": {**_reading(ROOK_ON_A1), "doubts": doubts}})
    (output,) = report(tmp_path)["outputs"]
    (doubtful,) = [f for f in output["findings"] if "read with doubts" in f["what"]]
    assert doubtful["game"] == 1
    assert "no game starts" not in doubtful["what"]


def test_a_diagram_read_whose_position_no_game_reaches_is_a_possible_issue(
    primer: Path, tmp_path: Path
) -> None:
    spec = {"moves": move_specs("e4", "e5")}
    log, picture = _extract_pictures(
        primer,
        tmp_path,
        [("build_pgn", {"spec": spec, "name": "one"}), ("write_pgn", {"names": ["one"]})],
    )
    reached = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR"  # after 1.e4
    _log_reading(log, picture, {"result": _reading(reached)})
    _log_reading(log, picture, {"result": _reading(ROOK_ON_A1)})
    (book,) = report(tmp_path)["books"]
    unreached = [f["what"] for f in book["findings"] if "starts from or reaches" in f["what"]]
    assert len(unreached) == 1 and ROOK_ON_A1 in unreached[0]


def test_a_doubtful_diagram_belongs_to_the_game_that_starts_from_its_turned_placement(
    primer: Path, tmp_path: Path
) -> None:
    # The reading is as printed, from White's side, and doubts the rook on h8; the book's text
    # shows the board is printed from Black's side, and the game starts from the placement turned,
    # the rook on a1.
    log, picture = _extract_pictures(
        primer,
        tmp_path,
        [
            ("build_pgn", {"spec": _game(ROOK_ON_A1, "Ra8+"), "name": "rook"}),
            ("write_pgn", {"names": ["rook"]}),
        ],
    )
    doubts = [{"square": "h8", "piece": "R", "confidence": 0.5, "second": ""}]
    reading = {**_reading(ROOK_ON_A1[::-1]), "doubts": doubts, "turned_placement": ROOK_ON_A1}
    _log_reading(log, picture, {"result": reading})
    reported = report(tmp_path)
    (output,) = reported["outputs"]
    (doubtful,) = [f for f in output["findings"] if "read with doubts" in f["what"]]
    # The doubt is said in the game's orientation.
    assert doubtful["game"] == 1 and "doubts on a1 (R at 0.5" in doubtful["what"]
    assert "h8" not in doubtful["what"]
    files, books = _whats(reported)
    assert not any("no game in this book" in what or "or reaches" in what for what in files + books)


def test_a_doubtful_diagram_from_blacks_side_belongs_to_the_game_leaving_its_doubtful_square_empty(
    primer: Path, tmp_path: Path
) -> None:
    # The board is printed from Black's side, as in the test before; the game leaves the doubted
    # rook off a1 and marks the square uncertain.
    spec = {
        "headers": {"Uncertain": "a1"},
        "start_fen": "6k1/8/8/8/8/8/8/6K1 w - - 0 1",
        "moves": move_specs("Kg2"),
    }
    log, picture = _extract_pictures(
        primer,
        tmp_path,
        [("build_pgn", {"spec": spec, "name": "one"}), ("write_pgn", {"names": ["one"]})],
    )
    doubts = [{"square": "h8", "piece": "R", "confidence": 0.5, "second": ""}]
    reading = {**_reading(ROOK_ON_A1[::-1]), "doubts": doubts, "turned_placement": ROOK_ON_A1}
    _log_reading(log, picture, {"result": reading})
    reported = report(tmp_path, images=True)
    (output,) = reported["outputs"]
    (doubtful,) = [f for f in output["findings"] if "read with doubts" in f["what"]]
    assert doubtful["game"] == 1 and "doubts on a1 (R at 0.5" in doubtful["what"]
    # The book's picture is shown, found by the turned reading.
    (shown,) = output["images"]
    assert shown["game"] == 1 and (tmp_path / shown["book"]).is_file()
    files, books = _whats(reported)
    assert not any("no game" in what or "or reaches" in what for what in files + books)


def test_a_clean_diagram_from_blacks_side_is_reached_by_the_game_starting_from_its_turned_placement(
    primer: Path, tmp_path: Path
) -> None:
    # The board is printed from Black's side; the reading has no doubts and no problems.
    log, picture = _extract_pictures(
        primer,
        tmp_path,
        [
            ("build_pgn", {"spec": _game(ROOK_ON_A1, "Ra8+"), "name": "rook"}),
            ("write_pgn", {"names": ["rook"]}),
        ],
    )
    reading = {**_reading(ROOK_ON_A1[::-1]), "turned_placement": ROOK_ON_A1}
    _log_reading(log, picture, {"result": reading})
    reported = report(tmp_path)
    files, books = _whats(reported)
    assert not any("starts from or reaches" in what for what in files + books)


def test_a_doubtful_diagram_from_blacks_side_is_said_without_the_problems_of_its_printed_placement(
    primer: Path, tmp_path: Path
) -> None:
    # The placement as printed has the problem opposite_check; turned, it is a position, and the
    # game starts from it with the doubted knight on h4 left off.
    printed, turned = CHECKS_ONE_WAY[::-1], CHECKS_ONE_WAY
    start = "8/qK6/6P1/8/8/P1n5/1k6/8"
    log, picture = _extract_pictures(
        primer,
        tmp_path,
        [
            ("build_pgn", {"spec": _game(start, "Kxa7"), "name": "kings"}),
            ("write_pgn", {"names": ["kings"]}),
        ],
    )
    doubts = [{"square": "a5", "piece": "N", "confidence": 0.5, "second": ""}]
    reading = {**_reading(printed), "doubts": doubts, "problems": ["opposite_check"]}
    _log_reading(log, picture, {"result": {**reading, "turned_placement": turned}})
    (output,) = report(tmp_path)["outputs"]
    (doubtful,) = [f for f in output["findings"] if "read with doubts" in f["what"]]
    assert doubtful["game"] == 1 and "doubts on h4" in doubtful["what"]
    assert "opposite_check" not in doubtful["what"]


def test_a_diagram_read_counts_for_the_book_it_was_extracted_from(
    primer: Path, tmp_path: Path
) -> None:
    log, _ = _extract_pictures(primer, tmp_path, [("write_pgn", {"games": [ONE_GAME]})])
    book = json.loads(log.read_text().splitlines()[0])["book"]
    other = ".pgnify/books/other-000000000000/images/page1-1.png"
    _log_reading(log, other, {"book": book, "result": _reading(ROOK_ON_A1)})
    reported = report(tmp_path)
    assert reported["books"][0]["read"]["diagrams read"] == 0
    files, books = _whats(reported)
    assert not any("other-000000000000" in what for what in files + books)


def _game(placement: str, *sans: str) -> dict[str, Any]:
    """A build_pgn spec of a game from the placement, White to move."""
    return {"start_fen": f"{placement} w - - 0 1", "moves": move_specs(*sans)}


def _whats(reported: dict[str, Any]) -> tuple[list[str], list[str]]:
    """The findings of the PGN files' sections, and those of the books' sections."""
    files = [f["what"] for output in reported["outputs"] for f in output["findings"]]
    books = [f["what"] for book in reported["books"] for f in book["findings"]]
    return files, books


def _kingless_reading() -> dict[str, Any]:
    return {**_reading(KNIGHTS_ALONE), "problems": ["no_white_king", "no_black_king"]}


def _kingless_reading_turned() -> dict[str, Any]:
    """The reading of a board the model calls printed from Black's side, with no letters to settle
    it: its placement as printed, and KNIGHTS_ALONE as its turned_placement."""
    return {
        **_kingless_reading(),
        "placement": KNIGHTS_ALONE[::-1],
        "turned_placement": KNIGHTS_ALONE,
    }


@pytest.mark.parametrize(
    "spec",
    [
        pytest.param({"headers": {"Diagram": KNIGHTS_ALONE}}, id="in-a-diagram-tag"),
        pytest.param({"start_fen": f"{KNIGHTS_ALONE} w - - 0 1"}, id="in-a-fen-tag"),
    ],
)
@pytest.mark.parametrize(
    "reading",
    [
        pytest.param(_kingless_reading(), id="as-printed"),
        pytest.param(_kingless_reading_turned(), id="turned"),
    ],
)
def test_a_diagram_that_is_no_position_as_the_reader_read_it_is_a_representation_limitation(
    primer: Path, tmp_path: Path, spec: dict[str, Any], reading: dict[str, Any]
) -> None:
    log, picture = _extract_pictures(
        primer,
        tmp_path,
        [
            ("build_pgn", {"spec": {**spec, "comment": "Two knights."}, "name": "knights"}),
            ("write_pgn", {"names": ["knights"]}),
        ],
    )
    _log_reading(log, picture, {"result": reading})
    reported = report(tmp_path)
    (output,) = reported["outputs"]
    assert not any(finding["kind"] == "problem" for finding in output["findings"])
    (limitation,) = [f for f in output["findings"] if f["kind"] == "limitation"]
    assert limitation["game"] == 1
    assert Path(picture).name in limitation["what"] and "no_white_king" in limitation["what"]
    files, books = _whats(reported)
    # The reading's problems are the limitation's, not said again of the game or the book.
    assert not any("was read with" in w or "no game in this book" in w for w in files + books)
    assert "### Representation limitations" in (tmp_path / "report.md").read_text()


def test_a_fen_that_is_no_position_and_no_reading_gives_stays_a_verified_problem(
    primer: Path, tmp_path: Path
) -> None:
    spec = {"start_fen": f"{KNIGHTS_ALONE} w - - 0 1", "comment": "Two knights."}
    log, picture = _extract_pictures(
        primer,
        tmp_path,
        [("build_pgn", {"spec": spec, "name": "knights"}), ("write_pgn", {"names": ["knights"]})],
    )
    _log_reading(log, picture, {"result": _reading(ROOK_ON_A1)})
    (output,) = report(tmp_path)["outputs"]
    assert ("problem", 1) in [(finding["kind"], finding["game"]) for finding in output["findings"]]
    assert not any(finding["kind"] == "limitation" for finding in output["findings"])


def test_a_diagram_tag_that_no_reading_gives_is_a_possible_issue_and_no_limitation(
    primer: Path, tmp_path: Path
) -> None:
    # The reader read the picture with both kings, and the game's Diagram tag leaves them out.
    spec = {"headers": {"Diagram": KNIGHTS_ALONE}, "comment": "Two knights."}
    log, picture = _extract_pictures(
        primer,
        tmp_path,
        [("build_pgn", {"spec": spec, "name": "knights"}), ("write_pgn", {"names": ["knights"]})],
    )
    _log_reading(log, picture, {"result": _reading("6k1/8/8/3n4/8/8/2N5/6K1")})
    (output,) = report(tmp_path)["outputs"]
    assert not any(finding["kind"] == "limitation" for finding in output["findings"])
    (issue,) = [f for f in output["findings"] if "no diagram the reader read" in f["what"]]
    assert (issue["kind"], issue["game"]) == ("issue", 1)
    assert "no_white_king" in issue["what"]


def test_conversions_of_one_book_in_separate_sessions_do_not_report_each_others_diagrams(
    primer: Path, tmp_path: Path
) -> None:
    log, picture = _extract_pictures(
        primer,
        tmp_path,
        [
            ("build_pgn", {"spec": _game(ROOK_ON_A1, "Ra8+"), "name": "rook"}),
            ("write_pgn", {"names": ["rook"], "file": "rook"}),
        ],
    )
    _log_reading(log, picture, {"result": _reading(ROOK_ON_A1)})
    call_tools(
        primer,
        tmp_path,
        [
            ("build_pgn", {"spec": _game(KNIGHT_ON_B1, "Nc3"), "name": "knight"}),
            ("write_pgn", {"names": ["knight"], "file": "knight"}),
        ],
    )
    _log_reading(log, picture, {"result": _reading(KNIGHT_ON_B1)})
    reported = report(tmp_path)
    files, books = _whats(reported)
    assert not any("no game" in what for what in files + books)
    (book,) = reported["books"]
    assert book["files"] == ["knight.pgn", "rook.pgn"]
    assert book["read"]["diagrams read"] == 2


def test_several_files_written_in_one_session_do_not_report_each_others_diagrams(
    primer: Path, tmp_path: Path
) -> None:
    log, picture = _extract_pictures(
        primer,
        tmp_path,
        [
            ("build_pgn", {"spec": _game(ROOK_ON_A1, "Ra8+"), "name": "rook"}),
            ("build_pgn", {"spec": _game(KNIGHT_ON_B1, "Nc3"), "name": "knight"}),
            ("write_pgn", {"names": ["rook"], "file": "rook"}),
            ("write_pgn", {"names": ["knight"], "file": "knight"}),
        ],
    )
    _log_reading(log, picture, {"result": _reading(ROOK_ON_A1)})
    _log_reading(log, picture, {"result": _reading(KNIGHT_ON_B1)})
    files, books = _whats(report(tmp_path))
    assert not any("no game" in what for what in files + books)


def test_a_diagram_no_pgn_file_of_its_book_reaches_is_reported_once_for_the_book(
    primer: Path, tmp_path: Path
) -> None:
    log, picture = _extract_pictures(
        primer,
        tmp_path,
        [
            ("build_pgn", {"spec": _game(ROOK_ON_A1, "Ra8+"), "name": "rook"}),
            ("write_pgn", {"names": ["rook"], "file": "rook"}),
            ("write_pgn", {"games": [ONE_GAME], "file": "other"}),
        ],
    )
    _log_reading(log, picture, {"result": _reading(ROOK_ON_A1)})
    _log_reading(log, picture, {"result": _reading(KNIGHT_ON_B1)})
    files, books = _whats(report(tmp_path))
    assert not any("no game" in what for what in files)
    (unreached,) = [what for what in books if "no game" in what]
    assert KNIGHT_ON_B1 in unreached and "this book's PGN files" in unreached


def test_a_conversion_spread_over_two_sessions_reports_no_diagram_as_unused(
    primer: Path, tmp_path: Path
) -> None:
    # The first session builds and saves the game, and a later one writes it.
    log, picture = _extract_pictures(
        primer, tmp_path, [("build_pgn", {"spec": _game(ROOK_ON_A1, "Ra8+"), "name": "rook"})]
    )
    _log_reading(log, picture, {"result": _reading(ROOK_ON_A1)})
    call_tools(primer, tmp_path, [("write_pgn", {"names": ["rook"], "file": "rook"})])
    files, books = _whats(report(tmp_path))
    assert not any("no game" in what for what in files + books)


def test_a_diagram_whose_game_a_later_session_left_out_of_the_file_is_reported(
    primer: Path, tmp_path: Path
) -> None:
    log, picture = _extract_pictures(
        primer,
        tmp_path,
        [
            ("build_pgn", {"spec": _game(ROOK_ON_A1, "Ra8+"), "name": "rook"}),
            ("build_pgn", {"spec": _game(KNIGHT_ON_B1, "Nc3"), "name": "knight"}),
            ("write_pgn", {"names": ["rook", "knight"], "file": "forks"}),
        ],
    )
    _log_reading(log, picture, {"result": _reading(ROOK_ON_A1)})
    _log_reading(log, picture, {"result": _reading(KNIGHT_ON_B1)})
    call_tools(
        primer, tmp_path, [("write_pgn", {"names": ["rook"], "file": "forks", "replace": True})]
    )
    _, books = _whats(report(tmp_path))
    (unreached,) = [what for what in books if "no game" in what]
    assert KNIGHT_ON_B1 in unreached


def test_a_doubtful_diagram_that_games_in_two_files_start_from_is_given_with_each_game(
    primer: Path, tmp_path: Path
) -> None:
    log, picture = _extract_pictures(
        primer,
        tmp_path,
        [
            ("build_pgn", {"spec": _game(ROOK_ON_A1, "Ra8+"), "name": "rook"}),
            ("write_pgn", {"names": ["rook"], "file": "first"}),
        ],
    )
    call_tools(
        primer,
        tmp_path,
        [
            ("build_pgn", {"spec": _game(ROOK_ON_A1, "Kf2"), "name": "again"}),
            ("write_pgn", {"games": [ONE_GAME], "names": ["again"], "file": "second"}),
        ],
    )
    doubts = [{"square": "a1", "piece": "R", "confidence": 0.5, "second": "r"}]
    _log_reading(log, picture, {"result": {**_reading(ROOK_ON_A1), "doubts": doubts}})
    reported = report(tmp_path)
    for output in reported["outputs"]:
        (doubtful,) = [f for f in output["findings"] if "read with doubts" in f["what"]]
        assert doubtful["game"] == 1
    _, books = _whats(reported)
    assert not any("doubts" in what for what in books)


def test_report_md_says_the_logs_findings_cover_a_books_files_together(
    primer: Path, tmp_path: Path
) -> None:
    call_tools(
        primer,
        tmp_path,
        [
            ("doc_text", {"first_page": 9}),
            ("write_pgn", {"games": [ONE_GAME], "file": "a"}),
            ("write_pgn", {"games": [ONE_GAME], "file": "b"}),
        ],
    )
    reported = report(tmp_path)
    assert all("read" not in output for output in reported["outputs"])
    (book,) = reported["books"]
    assert book["book"] == "pocket-primer.epub" and book["read"]["pages read"] == "9"
    page = (tmp_path / "report.md").read_text()
    section = page[page.index("## pocket-primer.epub: what the server's log shows") :]
    assert "a.pgn, b.pgn" in section
    assert "not that any one conversion is complete" in section


def _log_found(log: Path, page: int, boards: list[dict[str, Any]]) -> None:
    """Append a read_diagram entry of the boards found on a page of the book the log's first
    entry read, with the fields report reads."""
    book = json.loads(log.read_text().splitlines()[0])["book"]
    picture = f".pgnify/books/{book['key']}/images/page{page}-shown.png"
    result = {"page": page, "path": picture, "boards": boards, "unread": []}
    entry = {"tool": "read_diagram", "arguments": {"page": page}, "book": book, "result": result}
    with log.open("a") as file:
        file.write(json.dumps(entry) + "\n")


def _found(placement: str, box: list[float], doubts: list[dict[str, Any]]) -> dict[str, Any]:
    """A board found on a page at box, in points, read as the placement with the doubts."""
    reading = {**_reading(placement), "doubts": doubts}
    del reading["ok"]
    return {"box": box, "found_by": "square", **reading, "other_readings": []}


def test_a_board_found_on_a_page_is_named_by_its_page_where_it_was_read_with_doubts(
    primer: Path, tmp_path: Path
) -> None:
    spec = {"start_fen": f"{ROOK_ON_A1} w - - 0 1", "moves": move_specs("Ra8+")}
    log, _ = _extract_pictures(
        primer,
        tmp_path,
        [("build_pgn", {"spec": spec, "name": "one"}), ("write_pgn", {"names": ["one"]})],
    )
    doubts = [{"square": "a1", "piece": "R", "confidence": 0.5, "second": "r"}]
    _log_found(log, EXERCISES_PAGE, [_found(ROOK_ON_A1, [40, 60, 200, 220], doubts)])
    reported = report(tmp_path)
    (output,) = reported["outputs"]
    (doubtful,) = [f for f in output["findings"] if "read with doubts" in f["what"]]
    assert doubtful["what"].startswith(f"board 1 found on page {EXERCISES_PAGE} was read with")
    assert doubtful["game"] == 1
    assert reported["books"][0]["read"]["diagrams read"] == 1


def test_a_board_on_a_page_from_blacks_side_belongs_to_the_game_starting_from_its_turned_placement(
    primer: Path, tmp_path: Path
) -> None:
    spec = {"start_fen": f"{ROOK_ON_A1} w - - 0 1", "moves": move_specs("Ra8+")}
    log, _ = _extract_pictures(
        primer,
        tmp_path,
        [("build_pgn", {"spec": spec, "name": "one"}), ("write_pgn", {"names": ["one"]})],
    )
    doubts = [{"square": "h8", "piece": "R", "confidence": 0.5, "second": "r"}]
    board = {
        **_found(ROOK_ON_A1[::-1], [40, 60, 200, 220], doubts),
        "turned_placement": ROOK_ON_A1,
    }
    _log_found(log, EXERCISES_PAGE, [board])
    reported = report(tmp_path)
    (output,) = reported["outputs"]
    (doubtful,) = [f for f in output["findings"] if "read with doubts" in f["what"]]
    assert doubtful["game"] == 1 and "doubts on a1 (R at 0.5" in doubtful["what"]
    files, books = _whats(reported)
    assert not any("no game in this book" in what or "or reaches" in what for what in files + books)


def test_a_picture_on_which_a_board_was_found_on_its_page_counts_as_read(
    primer: Path, tmp_path: Path
) -> None:
    extracted, *_ = call_tools(
        primer,
        tmp_path,
        [("doc_images", {"page": EXERCISES_PAGE}), ("write_pgn", {"games": [ONE_GAME]})],
    )
    first, second = extracted.structured_content["images"]
    log = tmp_path / ".pgnify" / "log.jsonl"
    _log_found(log, EXERCISES_PAGE, [_found(ROOK_ON_A1, first["box"], [])])
    (book,) = report(tmp_path)["books"]
    unread = [f["what"] for f in book["findings"] if "extracted but never read" in f["what"]]
    assert len(unread) == 1 and Path(second["path"]).name in unread[0]


def test_the_report_names_the_pages_read_by_ocr(primer: Path, tmp_path: Path) -> None:
    calls = [("doc_text", {"first_page": 9}), ("write_pgn", {"games": [ONE_GAME]})]
    call_tools(primer, tmp_path, calls)
    log = tmp_path / ".pgnify" / "log.jsonl"
    book = json.loads(log.read_text().splitlines()[0])["book"]
    entry = {
        "tool": "doc_text",
        "arguments": {"first_page": 10, "last_page": 11, "ocr": True},
        "book": book,
        "result": {"pages": [10, 11], "next": None},
    }
    with log.open("a") as file:
        file.write(json.dumps(entry) + "\n")
    read = report(tmp_path)["books"][0]["read"]
    assert read["pages read"] == "9-11"
    assert read["pages read by OCR"] == "10-11"
