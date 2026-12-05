"""Tests of the moves a build copies from the book: a move's copy, in place of its san."""

import re
from copy import deepcopy
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from support import movetext, write_text_epub

from pgnify import copies
from pgnify.chess_tools import split_copied_moves, write_pgn
from pgnify.copies import CopyingMoveSpec, build_pgn
from pgnify.doc_tools import lines_of

# A book that prints its moves in descriptive notation, one move to a paragraph as Chess
# Fundamentals does, with words between them, a row run together and a SAN run in one paragraph.
PARAGRAPHS = [
    "GAME 1. QUEEN'S GAMBIT DECLINED",  # 1
    "1. P - Q 4",  # 2
    "P - Q 4",  # 3
    "2. P - Q B 4",  # 4
    "P - K 3",  # 5
    "Black declines to take the pawn.",  # 6
    "3. Kt - Q B 3",  # 7
    "Kt - K B 3",  # 8
    "4. B - Kt 5 !",  # 9
    "B - K 2",  # 10
    "5. P - K 3 O - O",  # 11
    "6. Kt - B 3 P - Q Kt 3",  # 12
    "7. B x Kt, B x B; 8. B - Q 3 Resigns.",  # 13
    "1.e4 e5 2.Nf3 Nc6",  # 14
    "Then 31...Kg7, then 32 Qe5+",  # 15
    "3.Bb5 a6 4.Ba4",  # 16
    "Resigns.",  # 17
    "Black has plenty of room and a clear extra pawn.",  # 18
    "K - R 1 best",  # 19
]


@pytest.fixture(scope="module")
def book(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _book(tmp_path_factory.mktemp("epub"), *PARAGRAPHS)


def _built(book: Path, spec: Any, **arguments: Any) -> dict[str, Any]:
    return build_pgn(spec, book=str(book), **arguments)


def _book(tmp_path: Path, *paragraphs: str) -> Path:
    return write_text_epub(tmp_path / "book.epub", "".join(f"<p>{text}</p>" for text in paragraphs))


def _moves(result: dict[str, Any]) -> str:
    return movetext(result["pgn"])


def _copied(copy: dict[str, Any]) -> CopyingMoveSpec:
    return {"copy": {"page": 1, **copy}}


def test_a_paragraph_range_of_descriptive_moves_one_to_a_paragraph_is_the_line_it_prints(
    book: Path,
) -> None:
    result = _built(book, {"moves": [_copied({"paragraph": [2, 5]})]}, notation="descriptive")
    assert result["ok"], result["errors"]
    assert _moves(result) == "1. d4 d5 2. c4 e6 *"


def test_the_same_line_typed_and_copied_builds_the_same_game(book: Path) -> None:
    typed = [{"san": san} for san in ["P - Q 4", "P - Q 4", "P - Q B 4", "P - K 3"]]
    copied = _built(book, {"moves": [_copied({"paragraph": [2, 5]})]}, notation="descriptive")
    retyped = _built(book, {"moves": typed}, notation="descriptive")
    assert copied["ok"], copied["errors"]
    assert copied["pgn"] == retyped["pgn"]


def test_a_row_run_together_and_resigns_split_by_their_form(book: Path) -> None:
    moves = [_copied({"paragraph": [2, 5]}), _copied({"paragraph": [7, 13]})]
    result = _built(book, {"moves": moves}, notation="descriptive")
    assert result["ok"], result["errors"]
    assert _moves(result).startswith("1. d4 d5 2. c4 e6 3. Nc3 Nf6 4. Bg5 $1 Be7 5. e3 O-O")
    assert "6. Nf3 b6 7. Bxf6 Bxf6 8. Bd3 *" in _moves(result)


def test_a_run_of_san_moves_in_one_paragraph_is_the_line_it_prints(book: Path) -> None:
    result = _built(book, {"moves": [_copied({"paragraph": 14})]})
    assert result["ok"], result["errors"]
    assert _moves(result) == "1. e4 e5 2. Nf3 Nc6 *"


RUY_BEFORE_A4 = "r1bqkbnr/1ppp1ppp/p1n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 4"


def test_from_and_to_trim_a_copy_of_moves_as_they_trim_a_comments(book: Path) -> None:
    copy = _copied({"paragraph": 16, "from": "4.Ba4"})
    result = _built(book, {"start_fen": RUY_BEFORE_A4, "moves": [copy]})
    assert result["ok"], result["errors"]
    assert _moves(result) == "4. Ba4 *"


def test_the_comment_nags_and_variations_of_a_copy_go_with_its_last_move(book: Path) -> None:
    move = {
        **_copied({"paragraph": [2, 5]}),
        "comment": "Black declines.",
        "nags": [1],
        "variations": [[{"san": "c6"}]],
    }
    result = _built(book, {"moves": [move]}, notation="descriptive")
    assert result["ok"], result["errors"]
    assert _moves(result) == "1. d4 d5 2. c4 e6 $1 { Black declines. } ( 2... c6 ) *"


# A model kept giving a comment's copy in a move copy's shape when the refusal said only that copy
# was not a field of a copy.
def test_a_comment_part_given_in_a_move_copys_shape_is_refused_with_the_comments_shape(
    book: Path,
) -> None:
    comment = [{"copy": {"page": 1, "paragraph": 6}}]
    result = _built(book, {"moves": [{"san": "e4", "comment": comment}]})
    assert not result["ok"]
    (error,) = result["errors"]
    assert error["path"] == "1w"
    assert "give the copy itself" in error["message"]
    assert "in place of its san" in error["message"]


def test_a_printed_number_that_is_not_the_moves_own_is_refused_as_a_typed_one_is(
    book: Path,
) -> None:
    # Paragraph 4 prints "2. P - Q B 4", where the game's first move is move 1.
    result = _built(book, {"moves": [_copied({"paragraph": [4, 5]})]}, notation="descriptive")
    assert not result["ok"]
    (error,) = result["errors"]
    assert error["path"] == "1w"
    assert (
        "the move number 2. before 'P - Q B 4' is not the move's own, move 1 by White"
        in error["message"]
    )


def test_the_number_a_copy_prints_is_checked_after_the_moves_before_it(book: Path) -> None:
    moves = [{"san": "d4"}, {"san": "d5"}, _copied({"paragraph": [4, 5]})]
    result = _built(book, {"moves": moves}, notation="descriptive")
    assert result["ok"], result["errors"]
    assert _moves(result) == "1. d4 d5 2. c4 e6 *"


WORDS_GO_IN_SPEC_COMMENT = (
    ". Where the copy gives the book's prose, such as a note, even one that quotes moves, its "
    "words go in the spec's comment, before its first move, "
    'as "comment": '
)


def test_a_copy_with_words_between_its_moves_is_refused_naming_them(book: Path) -> None:
    with pytest.raises(ValueError) as error:
        _built(book, {"moves": [_copied({"paragraph": [5, 8]})]}, notation="descriptive")
    message = str(error.value)
    assert message.startswith("moves[0], a copy of moves: holds text that is no move: ")
    assert "'Black declines to take the pawn.'" in message
    assert (
        "Where the copy gives moves the book sets apart from its prose, copy only the moves, "
        "as several copies where words stand between them" in message
    )
    assert message.endswith(WORDS_GO_IN_SPEC_COMMENT + '[{"page": 1, "paragraph": [5, 8]}]')


@pytest.mark.parametrize(
    ("moves", "notation", "place", "words_go", "example"),
    [
        # After a typed move, in descriptive notation and in SAN.
        (
            [{"san": "P - Q 4"}, _copied({"paragraph": 18})],
            "descriptive",
            "moves[1]",
            "the comment of the move they follow, moves[0] (P - Q 4)",
            '[{"page": 1, "paragraph": 18}]',
        ),
        (
            [{"san": "e4"}, _copied({"paragraph": 18})],
            None,
            "moves[1]",
            "the comment of the move they follow, moves[0] (e4)",
            '[{"page": 1, "paragraph": 18}]',
        ),
        # After a copy: the copy is named by its place alone.
        (
            [_copied({"paragraph": 14}), _copied({"paragraph": 18})],
            None,
            "moves[1]",
            "the comment of the move they follow, moves[0]",
            '[{"page": 1, "paragraph": 18}]',
        ),
        # The main line's first entry.
        (
            [_copied({"paragraph": 18})],
            None,
            "moves[0]",
            "the spec's comment, before its first move",
            '[{"page": 1, "paragraph": 18}]',
        ),
        # A variation's first entry follows the move the variation replaces, which is not named.
        (
            [{"san": "e4", "variations": [[_copied({"paragraph": 18})]]}],
            None,
            "moves[0].variations[0][0]",
            "the comment of the move they follow",
            '[{"page": 1, "paragraph": 18}]',
        ),
        (
            [{"san": "e4", "variations": [[{"san": "c5"}, _copied({"paragraph": 18})]]}],
            None,
            "moves[0].variations[0][1]",
            "the comment of the move they follow, moves[0].variations[0][0] (c5)",
            '[{"page": 1, "paragraph": 18}]',
        ),
        # A move with a word after it is told the same.
        (
            [{"san": "P - Q 4"}, _copied({"paragraph": 19})],
            "descriptive",
            "moves[1]",
            "the comment of the move they follow, moves[0] (P - Q 4)",
            '[{"page": 1, "paragraph": 19}]',
        ),
    ],
)
def test_a_copy_with_text_that_is_no_move_names_the_comment_for_prose(
    book: Path, moves: list[Any], notation: str | None, place: str, words_go: str, example: str
) -> None:
    with pytest.raises(ValueError) as error:
        _built(book, {"moves": moves}, notation=notation)
    message = str(error.value)
    assert message.startswith(f"{place}, a copy of moves: holds text that is no move: ")
    assert "Where the copy gives moves the book sets apart from its prose, copy only" in message
    assert message.endswith(
        f". Where the copy gives the book's prose, such as a note, even one that quotes moves, "
        f'its words go in {words_go}, as "comment": {example}'
    )


def test_a_copy_of_words_gives_the_comment_as_the_model_wrote_the_copy(tmp_path: Path) -> None:
    book = _book(tmp_path, "1.e4 e5", "Le jeu \u00e9gal, dit-on.")
    copy = {"paragraph": 2, "from": "\u00e9gal,"}
    with pytest.raises(ValueError) as error:
        _built(book, {"moves": [{"san": "e4"}, _copied(copy)]})
    message = str(error.value)
    assert message.endswith('as "comment": [{"page": 1, "paragraph": 2, "from": "\u00e9gal,"}]')
    assert "\\u00e9" not in message


def test_two_moves_run_together_are_refused_without_the_words_alone_advice(
    tmp_path: Path,
) -> None:
    book = _book(tmp_path, "Nf3Nc6")
    with pytest.raises(ValueError) as error:
        _built(book, {"moves": [_copied({"paragraph": 1})]})
    message = str(error.value)
    assert "'Nf3Nc6' is two moves run together" in message
    assert "Where the copy gives the book's prose" not in message


def test_a_copy_of_descriptive_moves_with_no_notation_given_is_refused_naming_it(
    book: Path,
) -> None:
    with pytest.raises(ValueError) as error:
        _built(book, {"moves": [_copied({"paragraph": [2, 3]})]})
    message = str(error.value)
    assert message.startswith("moves[0], a copy of moves: holds text that is no move: ")
    assert 'The moves read as descriptive notation: give notation "descriptive"' in message
    assert message.endswith(WORDS_GO_IN_SPEC_COMMENT + '[{"page": 1, "paragraph": [2, 3]}]')


def test_words_between_san_moves_are_refused_naming_them(book: Path) -> None:
    with pytest.raises(ValueError) as error:
        _built(book, {"moves": [_copied({"paragraph": 15})]})
    message = str(error.value)
    assert "no move: 'Then', 'Kg7,', 'then'" in message
    assert "as several copies where words stand between them" in message
    assert message.endswith(WORDS_GO_IN_SPEC_COMMENT + '[{"page": 1, "paragraph": 15}]')


def test_nothing_is_built_from_a_spec_with_a_copy_refused(book: Path, tmp_path: Path) -> None:
    store = tmp_path / "games"
    moves = [{"san": "d4"}, _copied({"paragraph": [5, 8]})]
    with pytest.raises(ValueError):
        _built(book, {"moves": moves}, notation="descriptive", name="a", store=str(store))
    assert not store.exists()


def test_a_copy_that_cannot_be_made_is_refused_with_its_error_and_the_moves_place(
    book: Path,
) -> None:
    moves = [{"san": "e4", "variations": [[_copied({"paragraph": 99})]]}]
    with pytest.raises(ValueError) as error:
        _built(book, {"moves": moves})
    assert str(error.value).startswith("moves[0].variations[0][0], a copy of moves: page 1 has")
    with pytest.raises(ValueError, match=r"moves\[0\], a copy of moves: .*no page 9"):
        _built(book, {"moves": [{"copy": {"page": 9, "paragraph": 2}}]})
    with pytest.raises(
        ValueError, match=r"moves\[0\], a copy of moves: name the book to copy from"
    ):
        build_pgn({"moves": [_copied({"paragraph": 14})]})


def test_every_copy_that_cannot_be_made_is_named_at_once(book: Path) -> None:
    moves = [_copied({"paragraph": 99}), {"san": "e4"}, _copied({"paragraph": 15})]
    with pytest.raises(ValueError) as error:
        _built(book, {"moves": moves})
    assert "moves[0], a copy of moves" in str(error.value)
    assert "moves[2], a copy of moves" in str(error.value)


def test_a_row_that_splits_more_than_one_way_is_refused_as_validate_moves_refuses_it() -> None:
    with pytest.raises(ValueError, match="the row splits into moves in more than one way"):
        split_copied_moves("Q x Q Kt P x Q", "descriptive")


def test_a_copy_that_holds_no_move_is_refused(book: Path) -> None:
    with pytest.raises(ValueError, match="holds no moves"):
        _built(book, {"moves": [_copied({"paragraph": 17})]}, notation="descriptive")


def test_split_copied_moves_splits_by_form_alone_and_keeps_the_numbers_printed() -> None:
    assert split_copied_moves("1. P - K 4\nP - K 4\n2. Kt - K B 3 Kt - Q B 3", "descriptive") == [
        "1. P - K 4",
        "P - K 4",
        "2. Kt - K B 3",
        "Kt - Q B 3",
    ]
    assert split_copied_moves("1.e4 e5! 2...Nc6 Nf3 1-0", None) == [
        "1. e4",
        "e5!",
        "2... Nc6",
        "Nf3",
    ]
    # Not legal, and not refused: legality is the build's.
    assert split_copied_moves("1.Ke5 e5", None) == ["1. Ke5", "e5"]
    assert split_copied_moves("Resigns.", "descriptive") == []


def test_a_copy_in_a_variation_is_listed_by_its_path_and_may_be_its_first_move(book: Path) -> None:
    moves = [
        {"san": "e4", "variations": [[_copied({"paragraph": 2}), _copied({"paragraph": 3})]]},
        {"san": "e5"},
    ]
    result = _built(book, {"moves": moves}, notation="descriptive")
    assert result["ok"], result["errors"]
    assert _moves(result) == "1. e4 ( 1. d4 d5 ) 1... e5 *"
    assert [copied["path"] for copied in result["copied_moves"]] == ["1w/v1/1w", "1w/v1/1b"]
    # A copy may be a variation's first move, which replaces the move it is given on.
    moves = [{"san": "e4", "variations": [[_copied({"paragraph": [2, 3]})]]}]
    result = _built(book, {"moves": moves}, notation="descriptive")
    assert result["ok"], result["errors"]
    assert _moves(result) == "1. e4 ( 1. d4 d5 ) *"


def test_a_copy_in_a_part_built_with_after_is_listed_where_it_is_and_builds_again_the_same(
    book: Path, tmp_path: Path
) -> None:
    store = str(tmp_path / "games")
    saved = _built(
        book,
        {"moves": [_copied({"paragraph": [2, 5]})]},
        notation="descriptive",
        name="a",
        store=store,
    )
    assert saved["saved"] == "a"
    part = {"moves": [_copied({"paragraph": [7, 10]})]}
    later = _built(book, part, notation="descriptive", name="a", store=store, after="2b")
    assert later["ok"], later["errors"]
    assert later["outline"].endswith("3. Nc3 Nf6 4. Bg5 $1 Be7 *")
    assert later["copied_moves"] == [{"path": "3w", "moves": 4, "text": "3. Kt - Q B … ! B - K 2"}]
    # The same part given again is the game it gave once, and its copy is listed where it is.
    again = _built(book, part, notation="descriptive", name="a", store=store, after="2b")
    assert again["outline"] == later["outline"]
    assert again["copied_moves"] == later["copied_moves"]


def test_a_part_can_copy_a_variation_of_a_saved_move(book: Path, tmp_path: Path) -> None:
    store = str(tmp_path / "games")
    _built(book, {"moves": [{"san": "e4"}, {"san": "e5"}]}, name="a", store=store)
    part = {"moves": [{"san": "e4", "variations": [[_copied({"paragraph": [2, 3]})]]}]}
    result = _built(book, part, notation="descriptive", name="a", store=store, after="start")
    assert result["ok"], result["errors"]
    assert result["outline"] == "1. e4 ( 1. d4 d5 ) 1... e5 *"
    assert result["copied_moves"][0]["path"] == "1w/v1/1w"


def test_the_result_lists_each_copy_with_its_first_move_its_count_and_its_words(
    book: Path,
) -> None:
    moves = [_copied({"paragraph": [2, 5]}), _copied({"paragraph": [7, 10]})]
    result = _built(book, {"moves": moves}, notation="descriptive")
    assert result["copied_moves"] == [
        {"path": "1w", "moves": 4, "text": "1. P - Q 4 … 4 P - K 3"},
        {"path": "3w", "moves": 4, "text": "3. Kt - Q B … ! B - K 2"},
    ]
    assert "copied" not in result  # the comments' copies are listed apart


def test_a_fix_in_a_copy_of_moves_is_listed_with_the_copy(book: Path) -> None:
    copy = _copied({"paragraph": [2, 3], "fix": [["P - Q 4", "P - K 4"]]})
    # The fix may change only one place: "P - Q 4" stands twice.
    with pytest.raises(ValueError, match="occurs 2 times"):
        _built(book, {"moves": [copy]}, notation="descriptive")
    copy = _copied({"paragraph": [2, 3], "fix": [["1. P - Q 4", "1. P - K 4"]]})
    result = _built(book, {"moves": [copy]}, notation="descriptive")
    assert _moves(result) == "1. e4 d5 *"
    assert result["copied_moves"][0]["fixed"] == [
        {"printed": "1. P - Q 4", "written": "1. P - K 4"}
    ]


def test_a_game_remembers_which_of_its_moves_were_copied_through_its_parts(
    book: Path, tmp_path: Path
) -> None:
    store = tmp_path / "games"
    _built(
        book,
        {"moves": [_copied({"paragraph": [2, 5]})]},
        notation="descriptive",
        name="copied",
        store=str(store),
    )
    typed = [{"san": san} for san in ("d4", "d5", "c4")]
    _built(book, {"moves": typed}, name="typed", store=str(store))
    _built(
        book,
        {"moves": [{"san": "Nc3"}, _copied({"paragraph": [8, 8], "to": "B 3"})]},
        name="copied",
        store=str(store),
        after="2b",
        notation="descriptive",
    )
    out = tmp_path / "out.pgn"
    written = write_pgn(path=str(out), names=["copied", "typed"], store=str(store))
    assert written["copied_counts"] == [
        {"name": "copied", "copied": 5, "moves": 6},
        {"name": "typed", "copied": 0, "moves": 3},
    ]


def test_write_pgn_names_no_count_for_games_it_is_given_as_text(tmp_path: Path) -> None:
    written = write_pgn(path=str(tmp_path / "out.pgn"), games=['[Result "*"]\n\n1. e4 *'])
    assert "copied_counts" not in written


def test_a_picture_in_copied_moves_reaches_the_move_as_a_san_takes_it(tmp_path: Path) -> None:
    book = _book(tmp_path, '1.<img src="board.png" alt="N"/>f3 d5 2.e4')
    with pymupdf.open(book) as doc:
        (identifier,) = set(
            re.findall(r"\[picture \d+: ([0-9a-f]{6})\]", " ".join(lines_of(doc, 1)))
        )
    moves = [_copied({"paragraph": 1})]
    unknown = _built(book, {"moves": moves})
    assert unknown["ok"], unknown["errors"]
    assert unknown["pictures"] == {identifier: "N"}
    assert _moves(unknown) == "1. Nf3 d5 2. e4 *"
    known = _built(book, {"moves": moves}, pieces={identifier: "N"})
    assert _moves(known) == "1. Nf3 d5 2. e4 *"
    # As in a typed move, a picture cannot stand in descriptive notation.
    refused = _built(book, {"moves": moves}, notation="descriptive")
    assert not refused["ok"]
    assert (
        "a picture cannot stand in a move in descriptive notation"
        in refused["errors"][0]["message"]
    )


def test_the_description_says_how_a_move_copies() -> None:
    said = " ".join(copies.build_pgn_description().split())
    assert "A move may give copy, a copy as above, in place of san, exactly one of the two" in said
    assert "The comment, nags and variations of the move go on the last of them" in said
    assert "A copy with words between its moves is refused, naming them" in said
    assert "copy only the moves, as one copy for each run, or type them as printed" in said
    assert "A number printed before a move is checked as a typed one is" in said
    assert "The result also has copied_moves" in said


def test_a_picture_is_joined_to_a_square_within_its_line_only() -> None:
    assert split_copied_moves("1.e4 e5 2.[picture 1: aaaaaa] f3", None) == [
        "1. e4",
        "e5",
        "2. [aaaaaa]f3",
    ]
    with pytest.raises(ValueError, match=r"no move: '\[aaaaaa\]'"):
        split_copied_moves("1.e4 e5 2.[picture 1: aaaaaa]\nf3", None)


def test_a_diagram_between_two_paragraphs_of_moves_is_no_move_and_the_copy_stops_before_it(
    tmp_path: Path,
) -> None:
    book = _book(tmp_path, "1.e4 e5 2.Nf3", '<img src="board.png" alt="diagram"/>', "d6 3.d4")
    with pytest.raises(ValueError) as error:
        _built(book, {"moves": [_copied({"paragraph": [1, 3]})]})
    message = str(error.value)
    assert message.startswith("moves[0], a copy of moves: holds text that is no move: '[")
    assert "A picture alone, such as a diagram, is no move: end the copy before it" in message
    assert "and begin the next copy after it" in message
    for notation in (None, "descriptive"):
        with pytest.raises(ValueError, match="A picture alone, such as a diagram"):
            _built(book, {"moves": [_copied({"paragraph": [2, 3]})]}, notation=notation)
    # Copied apart, the paragraphs on either side of the diagram build a game with no picture read.
    moves = [_copied({"paragraph": 1}), _copied({"paragraph": 3})]
    result = _built(book, {"moves": moves})
    assert result["ok"], result["errors"]
    assert _moves(result) == "1. e4 e5 2. Nf3 d6 3. d4 *"
    assert "pictures" not in result


def test_split_copied_moves_splits_captures_printed_with_the_multiplication_sign() -> None:
    assert split_copied_moves("1.e4 d5 2.e\u00d7d5 Q\u00d7d5 3.Nc3 Q\u00d7g2+!", None) == [
        "1. e4",
        "d5",
        "2. e\u00d7d5",
        "Q\u00d7d5",
        "3. Nc3",
        "Q\u00d7g2+!",
    ]
    with pytest.raises(ValueError, match="'Nc3d\u00d7e4' is two moves run together"):
        split_copied_moves("1.e4 d5 2.Nc3d\u00d7e4", None)


def test_a_copy_that_prints_its_captures_with_the_multiplication_sign_builds_the_game(
    tmp_path: Path,
) -> None:
    book = _book(tmp_path, "1.e4 d5 2.e\u00d7d5 Q\u00d7d5 3.Nc3 Q\u00d7g2")
    result = _built(book, {"moves": [_copied({"paragraph": 1})]})
    assert result["ok"], result["errors"]
    assert _moves(result) == "1. e4 d5 2. exd5 Qxd5 3. Nc3 Qxg2 *"


def test_a_picture_is_joined_to_the_capture_sign_whichever_it_is() -> None:
    for sign in ("x", "\u00d7"):
        assert split_copied_moves(f"4.[picture 1: aaaaaa] {sign}d5", None) == [
            f"4. [aaaaaa]{sign}d5"
        ]


@pytest.mark.parametrize(
    ("printed", "moves"),
    [
        ("(1.Nd1? Rxd1)", ["1. Nd1?", "Rxd1"]),
        ("(1\u2026Qc3? Qd8#)", ["1\u2026 Qc3?", "Qd8#"]),
        ("(3.Ke3?! Re2+)", ["3. Ke3?!", "Re2+"]),
        ("(1.Nd1", ["1. Nd1"]),
        ("1.e4 e5 2.Qh5.", ["1. e4", "e5", "2. Qh5"]),
        ("1.e4 e5 2.Qh5,", ["1. e4", "e5", "2. Qh5"]),
        ("1.e4 e5 2.Qh5;", ["1. e4", "e5", "2. Qh5"]),
        ("1.e4 e5 2.Qh5?).", ["1. e4", "e5", "2. Qh5?"]),
        ("(1.e4 e5 2.Qh5),", ["1. e4", "e5", "2. Qh5"]),
        ("(1. e4 e5)", ["1. e4", "e5"]),
        ("(12. \u2026 Bb6)", ["12. \u2026 Bb6"]),
        ("(12. ...Bb6)", ["12. ... Bb6"]),
        ("(12 ... Bb6)", ["12 ... Bb6"]),
        ("(12...Bb6)", ["12... Bb6"]),
        ("1.e4 e5 2.Nf3 !)", ["1. e4", "e5", "2. Nf3!"]),
        ("1.e4 e5 2.Nf3 ?!.", ["1. e4", "e5", "2. Nf3?!"]),
    ],
)
def test_a_copy_of_san_may_begin_with_an_opening_bracket_and_end_with_a_closing_one_and_a_stop(
    printed: str, moves: list[str]
) -> None:
    assert split_copied_moves(printed, None) == moves


@pytest.mark.parametrize(
    "printed",
    [
        "1.e4 (e5 2.Nf3)",
        "1.e4 e5) 2.Nf3",
        "1.e4 e5. 2.Nf3",
        "1.e4, e5",
        "1.e4 e5 2.Nf3)(",
        "1.e4 e5 2.Nf3).)",
        "1.e4 e5 2.Nf3)?",
        "1.e4 e5 2.Nf3 .",
        "1.e4 e5 2.",
        "((1.e4 e5",
        "( 1.e4 e5",
    ],
)
def test_a_bracket_or_a_stop_elsewhere_in_a_copy_of_san_is_no_move(printed: str) -> None:
    with pytest.raises(ValueError, match="holds text that is no move"):
        split_copied_moves(printed, None)


@pytest.mark.parametrize(
    ("printed", "quoted"),
    [
        ("1.e4 e5 2.Nf3))", "Nf3))"),
        ("(Zf3 e5", "(Zf3"),
        ("1.e4 e5 Zf3).", "Zf3)."),
        ("( 1.e4 e5", "("),
    ],
)
def test_a_refused_token_is_quoted_with_its_bracket_or_stop_as_printed(
    printed: str, quoted: str
) -> None:
    with pytest.raises(ValueError, match=f"no move: '{re.escape(quoted)}'"):
        split_copied_moves(printed, None)


def test_a_bracket_or_a_stop_of_a_copy_is_no_part_of_a_move_the_game_builds(tmp_path: Path) -> None:
    book = _book(tmp_path, "(1.e4? e5)", "2.Nf3 Nc6 3.Bb5.")
    result = _built(book, {"moves": [_copied({"paragraph": 1}), _copied({"paragraph": 2})]})
    assert result["ok"], result["errors"]
    assert _moves(result) == "1. e4 $2 e5 2. Nf3 Nc6 3. Bb5 *"


@pytest.mark.parametrize(
    ("printed", "last"),
    [
        ("2.Nf3 2. \u2026 Nc6", "2. \u2026 Nc6"),
        ("2.Nf3 2.\u00a0\u2026\u00a0Nc6", "2. \u2026 Nc6"),
        ("2.Nf3 2. \u2026Nc6", "2. \u2026 Nc6"),
        ("2.Nf3 2 \u2026 Nc6", "2 \u2026 Nc6"),
    ],
)
def test_a_move_number_and_a_spaced_ellipsis_stay_with_their_move(printed: str, last: str) -> None:
    assert split_copied_moves(f"1.e4 e5 {printed}", None) == ["1. e4", "e5", "2. Nf3", last]


def test_a_copy_with_a_move_number_and_a_spaced_ellipsis_builds_the_game(tmp_path: Path) -> None:
    book = _book(tmp_path, "1.e4 e5 2.Nf3", "2. \u2026 Nc6 3.Bb5")
    result = _built(book, {"moves": [_copied({"paragraph": 1}), _copied({"paragraph": 2})]})
    assert result["ok"], result["errors"]
    assert _moves(result) == "1. e4 e5 2. Nf3 Nc6 3. Bb5 *"
    wrong = _built(book, {"moves": [_copied({"paragraph": 2})]})
    assert not wrong["ok"]
    assert "is not the move's own, move 1 by White" in wrong["errors"][0]["message"]


@pytest.mark.parametrize(
    ("printed", "notation", "moves"),
    [
        ("43. Bf4+ resigns.", None, ["43. Bf4+"]),
        ("43. Bf4+ resigns", None, ["43. Bf4+"]),
        ("31. R \u00d7 P ! resigns.", "descriptive", ["31. R \u00d7 P !"]),
    ],
)
def test_a_result_word_in_lower_case_ends_a_copy_as_it_does_capitalised(
    printed: str, notation: str | None, moves: list[str]
) -> None:
    assert split_copied_moves(printed, notation) == moves


@pytest.mark.parametrize(
    ("printed", "word"),
    [("21.Rxf7 wins.", "wins."), ("22...Qd5 draws.", "draws."), ("1.e4 e5 draw", "draw")],
)
def test_a_lower_case_wins_or_draws_is_the_books_word_and_is_refused_naming_it(
    printed: str, word: str
) -> None:
    with pytest.raises(ValueError, match=f"no move: '{word}'"):
        split_copied_moves(printed, None)


def test_words_after_a_lower_case_result_word_are_refused_naming_them() -> None:
    with pytest.raises(ValueError, match="no move: 'The', 'mate'"):
        split_copied_moves("1.e4 e5 resigns. The mate", None)


def test_a_lower_case_result_word_before_a_move_is_no_move() -> None:
    with pytest.raises(ValueError, match="no move: 'e5'"):
        split_copied_moves("1.e4 resigns e5", None)


def test_a_suffix_annotation_standing_apart_goes_with_the_move_before_it() -> None:
    assert split_copied_moves("4.Bg5 ! Be7", None) == ["4. Bg5!", "Be7"]
    assert split_copied_moves("1.e4 ! e5 ?! 2.Nf3 !!", None) == ["1. e4!", "e5?!", "2. Nf3!!"]
    for text in ("! e4", "1. ! e4", "e4 $1", "e4 !!!"):
        with pytest.raises(ValueError, match="holds text that is no move"):
            split_copied_moves(text, None)


def test_a_suffix_annotation_standing_apart_reaches_the_games_nag(tmp_path: Path) -> None:
    book = _book(tmp_path, "1.e4 ! e5 ?")
    result = _built(book, {"moves": [_copied({"paragraph": 1})]})
    assert result["ok"], result["errors"]
    assert _moves(result) == "1. e4 $1 e5 $2 *"


def test_words_after_a_result_word_in_a_row_are_refused_naming_them() -> None:
    with pytest.raises(ValueError, match="no move: 'The mate cannot be stopped'"):
        split_copied_moves("31. R \u00d7 P ! Resigns. The mate cannot be stopped", "descriptive")
    with pytest.raises(ValueError, match="no move: 'The mate'"):
        split_copied_moves("Resigns. The mate", "descriptive")
    assert split_copied_moves("31. R \u00d7 P ! Resigns.", "descriptive") == ["31. R \u00d7 P !"]


@pytest.mark.parametrize(
    ("printed", "moves"),
    [
        ("51 Kg3 Kg8 52 d6 Resigns", ["51 Kg3", "Kg8", "52 d6"]),
        ("55 Kg3 56\u2026Resigns.", ["55 Kg3"]),
        ("23 Nf3 Nc6 24 Resigns", ["23 Nf3", "Nc6"]),
        ("1.e4 e5 Draws", ["1. e4", "e5"]),
    ],
)
def test_a_result_word_that_ends_a_copy_of_san_is_left_out_with_the_number_before_it(
    printed: str, moves: list[str]
) -> None:
    assert split_copied_moves(printed, None) == moves


def test_words_after_a_result_word_in_a_copy_of_san_are_refused_naming_them() -> None:
    with pytest.raises(ValueError, match="no move: 'The', 'mate'"):
        split_copied_moves("1.e4 e5 Resigns. The mate", None)


@pytest.mark.parametrize(
    ("text", "notation", "says"),
    [
        ("P - K 4 P - K 4", None, 'give notation "descriptive"'),
        ("1.\u2658f3 d5", None, "give its letter in pieces"),
        ("1.e4 e5 [picture 1: aaaaaa]", None, "A picture alone, such as a diagram, is no move"),
        ("P - K 4\n[picture 1: aaaaaa]\nP - K 4", "descriptive", "A picture alone, such as a"),
    ],
)
def test_text_that_is_no_move_names_its_likely_cause(
    text: str, notation: str | None, says: str
) -> None:
    with pytest.raises(ValueError, match="holds text that is no move") as error:
        split_copied_moves(text, notation)
    assert says in str(error.value)


def test_a_part_that_types_a_saved_copied_move_leaves_it_typed(book: Path, tmp_path: Path) -> None:
    store = tmp_path / "games"
    first = {"moves": [_copied({"paragraph": [2, 5]})]}
    _built(book, first, notation="descriptive", name="a", store=str(store))
    _built(book, {"moves": [{"san": "d4"}]}, name="a", store=str(store), after="start")
    written = write_pgn(path=str(tmp_path / "out.pgn"), names=["a"], store=str(store))
    assert written["copied_counts"] == [{"name": "a", "copied": 3, "moves": 4}]
    # A part that copies the move again marks it again.
    again = {"moves": [_copied({"paragraph": 2})]}
    _built(book, again, notation="descriptive", name="a", store=str(store), after="start")
    written = write_pgn(path=str(tmp_path / "out.pgn"), names=["a"], store=str(store))
    assert written["copied_counts"] == [{"name": "a", "copied": 4, "moves": 4}]


def test_a_build_leaves_the_spec_it_was_given_as_it_was(book: Path) -> None:
    spec = {"moves": [{**_copied({"paragraph": [2, 5]}), "comment": "Declined."}]}
    before = deepcopy(spec)
    result = _built(book, spec, notation="descriptive")
    assert result["ok"], result["errors"]
    assert spec == before


# The forms in which algebraic EPUBs print a move's number, each beside the sans typed for it.
PRINTED_NUMBERS = [
    ("1 e4 1 ... e5 2 Nf3 2 ... Nc6", ["1 e4", "1 ... e5", "2 Nf3", "2 ... Nc6"]),
    ("1 e4 1 … e5 2 Nf3 2 … Nc6", ["1 e4", "1 … e5", "2 Nf3", "2 … Nc6"]),
    ("1 e4 1…e5 2 Nf3 2…Nc6", ["1 e4", "1… e5", "2 Nf3", "2… Nc6"]),
    ("1 e4 1 …e5 2 Nf3 2 …Nc6", ["1 e4", "1 …e5", "2 Nf3", "2 …Nc6"]),
    ("1 e4 1 ...e5 2 Nf3 2 ...Nc6", ["1 e4", "1 ...e5", "2 Nf3", "2 ...Nc6"]),
    ("1. e4 1. ...e5 2. Nf3 2. ...Nc6", ["1. e4", "1. ...e5", "2. Nf3", "2. ...Nc6"]),
    ("1e4 e5 2Nf3 Nc6", ["1 e4", "e5", "2 Nf3", "Nc6"]),
    ("1 e4 e5 2 ♘f3 2 … ♞c6 3♗b5!", ["1 e4", "e5", "2 Nf3", "2 … Nc6", "3 Bb5!"]),
]
FIGURINES = {"♘": "N", "♞": "N", "♗": "B"}


@pytest.mark.parametrize(("printed", "typed"), PRINTED_NUMBERS)
def test_a_copy_of_san_reads_the_numbers_a_book_prints_as_a_typed_san_does(
    tmp_path: Path, printed: str, typed: list[str]
) -> None:
    book = _book(tmp_path, printed)
    copied = _built(book, {"moves": [_copied({"paragraph": 1})]}, pieces=FIGURINES)
    retyped = _built(book, {"moves": [{"san": san} for san in typed]}, pieces=FIGURINES)
    assert copied["ok"], copied["errors"]
    assert copied["pgn"] == retyped["pgn"]
    assert copied["copied_moves"][0]["moves"] == len(typed)


def test_a_number_that_ends_a_paragraph_goes_with_the_move_in_the_next(tmp_path: Path) -> None:
    book = _book(tmp_path, "1 e4", "1 …", "e5", "2 Nf3 2", "…", "Nc6")
    result = _built(book, {"moves": [_copied({"paragraph": [1, 6]})]})
    assert result["ok"], result["errors"]
    assert _moves(result) == "1. e4 e5 2. Nf3 Nc6 *"


def test_a_picture_alone_after_a_number_is_no_move(tmp_path: Path) -> None:
    book = _book(tmp_path, "1 e4 1 …", '<img src="board.png" alt="diagram"/>', "e5")
    with pytest.raises(ValueError, match="A picture alone, such as a diagram"):
        _built(book, {"moves": [_copied({"paragraph": [1, 3]})]})


@pytest.mark.parametrize(
    ("printed", "run", "first", "second"),
    [
        ("33 Kf3Nf5", "Kf3Nf5", "Kf3", "Nf5"),
        ("34 Bxf5gxf5", "Bxf5gxf5", "Bxf5", "gxf5"),
        ("1 e4 e5 2 Nf3Nc6!", "Nf3Nc6!", "Nf3", "Nc6!"),
        (
            "1.e4 e5 2.[picture 1: aaaaaa]f3[picture 2: bbbbbb]c6",
            "[aaaaaa]f3[bbbbbb]c6",
            "[aaaaaa]f3",
            "[bbbbbb]c6",
        ),
    ],
)
def test_two_moves_run_together_are_refused_naming_the_two_moves(
    printed: str, run: str, first: str, second: str
) -> None:
    with pytest.raises(ValueError) as error:
        split_copied_moves(printed, None)
    assert str(error.value) == (
        f"{run!r} is two moves run together, {first!r} and {second!r}: give them as moves of "
        "their own, each with its san"
    )


def test_text_that_splits_into_two_moves_in_more_than_one_way_is_no_move() -> None:
    with pytest.raises(ValueError, match="holds text that is no move: 'e8Qe5'"):
        split_copied_moves("e8Qe5", None)


def test_the_texts_that_are_no_move_are_shown_up_to_eight_and_the_rest_counted() -> None:
    with pytest.raises(ValueError) as error:
        split_copied_moves("In the end Black must be content with a draw", None)
    message = str(error.value)
    assert message.startswith(
        "holds text that is no move: 'In', 'the', 'end', 'Black', 'must', 'be', 'content', 'with', "
        "and 2 more. Where the copy gives moves the book sets apart from its prose"
    )
    assert "'draw'" not in message


def test_a_text_that_is_no_move_is_shown_cut_to_forty_characters() -> None:
    clause = "Soon Black has plenty of room to complete his development"
    with pytest.raises(ValueError) as error:
        split_copied_moves(clause, "descriptive")
    assert str(error.value).startswith(f"holds text that is no move: '{clause[:40]}…'. ")


def test_the_cause_of_text_that_is_no_move_comes_from_all_its_texts_not_only_those_shown() -> None:
    with pytest.raises(ValueError) as error:
        split_copied_moves("After that Black has nothing better than to play ♘f3", None)
    message = str(error.value)
    assert "♘f3" not in message
    assert "A figurine printed as a character is no move: give its letter in pieces" in message


def test_a_move_number_with_no_move_after_it_ends_a_copy_as_text_that_is_no_move() -> None:
    for text in ("1.e4 e5 2.", "1.e4 e5 2", "1.e4 e5 2 …", "1.e4 e5 2.\n"):
        with pytest.raises(ValueError, match=r"holds text that is no move: '2[ .…]*'"):
            split_copied_moves(text, None)
    assert split_copied_moves("1.e4 e5 2.Nf3 1-0", None) == ["1. e4", "e5", "2. Nf3"]


def test_words_at_a_copys_end_are_refused_with_the_advice_to_trim_them(tmp_path: Path) -> None:
    book = _book(tmp_path, "1.e4 e5 2.Nf3 (D)")
    with pytest.raises(ValueError) as error:
        _built(book, {"moves": [_copied({"paragraph": 1})]})
    assert "no move: '(D)'" in str(error.value)
    assert "trim words at the copy's start or end with from and to" in str(error.value)
    assert "or type the moves as printed" in str(error.value)
    result = _built(book, {"moves": [_copied({"paragraph": 1, "to": "2.Nf3"})]})
    assert result["ok"], result["errors"]
    assert _moves(result) == "1. e4 e5 2. Nf3 *"


def test_the_moves_of_a_copy_with_a_fix_count_as_typed(book: Path, tmp_path: Path) -> None:
    store = str(tmp_path / "games")
    fixed = _copied({"paragraph": [2, 3], "fix": [["1. P - Q 4", "1. P - K 4"]]})
    moves = [fixed, _copied({"paragraph": [4, 5]})]
    result = _built(book, {"moves": moves}, notation="descriptive", name="a", store=store)
    assert result["ok"], result["errors"]
    assert result["outline"] == "1. e4 d5 2. c4 e6 *"
    written = write_pgn(path=str(tmp_path / "out.pgn"), names=["a"], store=store)
    assert written["copied_counts"] == [{"name": "a", "copied": 2, "moves": 4}]


# "Q x P ch" fits three moves here, and "K - Kt 2" can be played after only one of them.
THREE_CAPTURES = "1q6/2kp4/pp5p/3p1p2/p2Q4/3NP1NP/PPP2B2/1K6 w - - 0 31"


def test_a_copied_move_that_fits_several_is_settled_by_the_next_move_of_a_copy(
    tmp_path: Path,
) -> None:
    book = _book(tmp_path, "31. P - Q B 4", "P x P", "32. Q x P ch", "K - Kt 2")
    for moves in (
        [_copied({"paragraph": [1, 4]})],
        [_copied({"paragraph": [1, 3]}), _copied({"paragraph": 4})],
        [_copied({"paragraph": [1, 3]}), {"san": "K - Kt 2"}],
    ):
        result = _built(book, {"start_fen": THREE_CAPTURES, "moves": moves}, notation="descriptive")
        assert result["ok"], result["errors"]
        assert _moves(result) == "31. c4 dxc4 32. Qxc4+ Kb7 *"
        (reading,) = result["readings"]
        assert (reading["path"], reading["san"]) == ("32w", "Qxc4+")
        assert "it can be played only after Qxc4+" in reading["notes"][0]


def test_a_copy_ending_on_a_move_that_fits_several_is_refused(tmp_path: Path) -> None:
    book = _book(tmp_path, "31. P - Q B 4", "P x P", "32. Q x P ch", "K - Kt 2")
    moves = [_copied({"paragraph": [1, 3]})]
    result = _built(book, {"start_fen": THREE_CAPTURES, "moves": moves}, notation="descriptive")
    assert not result["ok"]
    (error,) = result["errors"]
    assert (error["path"], error["candidates"]) == ("32w", ["Qxb6+", "Qxc4+", "Qxd7+"])


def test_a_copied_wing_naming_two_pieces_from_a_fen_gets_the_from_start_refusal(
    tmp_path: Path,
) -> None:
    fen = "r4r1k/1bbq2pp/p3p3/1pPp1p1n/1P1P4/2N1B1P1/2Q1PPBP/R2R2K1 w - - 0 19"
    book = _book(tmp_path, "19. R - Q 3", "Q R - B 1", "20. Q R - Q 1", "P - K R 3")
    moves = [_copied({"paragraph": [1, 4]})]
    result = _built(book, {"start_fen": fen, "moves": moves}, notation="descriptive")
    assert not result["ok"]
    (error,) = result["errors"]
    assert error["path"] == "20w"
    assert '"Q R" names a piece by the wing it stood on' in error["message"]
    assert error["candidates"] == ["Rad1", "Rdd1"]
