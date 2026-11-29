"""Tests of building a game in parts: build_pgn's after."""

import json
import re
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from support import (
    BLACK_FORK,
    LEFT_OUT,
    ROOKS,
    SAVED_COUNT,
    TELL_APART,
    VARIATION_WRONG,
    move_specs,
    movetext,
    write_text_epub,
)

from pgnify import chess_tools, copies
from pgnify.chess_tools import build_pgn, read_games, write_pgn
from pgnify.doc_tools import doc_text, lines_of

PASSAGES = (
    "<p>White opens with the king pawn and Black copies it.</p>"
    '<p>Then 2 <img src="board.png" alt="N"/> c3 develops the knight at once.</p>'
    '<p>After that Black replies 2...<img src="board.png" alt="N"/> f6 in kind.</p>'
    "<p>White gambits with 3.f4 exf4 and the game is open.</p>"
    "<p>The quiet 2.Nf3 is the main alternative.</p>"
)
OPENS = {"page": 1, "from": "White opens", "to": "copies it."}
DEVELOPS = {"page": 1, "from": "Then 2", "to": "at once."}
REPLIES = {"page": 1, "from": "After that", "to": "in kind."}
GAMBIT = {"page": 1, "from": "White gambits", "to": "is open."}
QUIET = {"page": 1, "from": "The quiet", "to": "alternative."}


@pytest.fixture(scope="module")
def book(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An EPUB of one page of prose with two figurines among its moves."""
    return write_text_epub(tmp_path_factory.mktemp("epub") / "figurines.epub", PASSAGES)


def _picture(book: Path) -> str:
    """The id of the figurine the book prints, which is the same picture throughout."""
    with pymupdf.open(book) as doc:
        (identifier,) = set(
            re.findall(r"\[picture \d+: ([0-9a-f]{6})\]", " ".join(lines_of(doc, 1)))
        )
    return identifier


class Games:
    """A folder of saved games and the figurines record, as a server keeps them for one book."""

    def __init__(self, folder: Path, book: Path | None = None) -> None:
        self.store = folder / "games"
        self.figurines = folder / "pictures.json"
        self.book = book

    def build(self, spec: Any, name: str | None = "g", **arguments: Any) -> dict[str, Any]:
        return copies.build_pgn(
            spec,
            name,
            str(self.store),
            str(self.figurines),
            book=str(self.book) if self.book else None,
            **arguments,
        )

    def pgn(self, name: str = "g") -> str:
        return (self.store / f"{name}.pgn").read_text(encoding="utf-8")

    def files(self) -> dict[str, bytes]:
        """Every file of the store and the figurines record, as bytes."""
        found = {path.name: path.read_bytes() for path in sorted(self.store.glob("*"))}
        if self.figurines.exists():
            found[self.figurines.name] = self.figurines.read_bytes()
        return found


def _without(result: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {key: value for key, value in result.items() if key not in keys}


def _whole_and_parts(
    tmp_path: Path,
    book: Path | None,
    whole: tuple[Any, dict[str, Any]],
    parts: list[tuple[Any, dict[str, Any]]],
) -> tuple[Games, dict[str, Any], Games, dict[str, Any]]:
    """The same game built whole, and in parts, each with the arguments it is given, in folders
    of their own: the games and the last result of each."""
    built, in_parts = Games(tmp_path / "whole", book), Games(tmp_path / "parts", book)
    result = built.build(whole[0], **whole[1])
    for spec, arguments in parts:
        last = in_parts.build(spec, **arguments)
        assert last["ok"] is True, last["errors"]
    return built, result, in_parts, last


def test_a_game_built_in_parts_is_the_game_built_whole(book: Path, tmp_path: Path) -> None:
    pic = f"[{_picture(book)}]"
    pieces = {_picture(book): "N"}
    whole = (
        {
            "headers": {"Event": "Parts", "Round": "1.1", "Zeta": "z", "Alpha": "a"},
            "comment": "A new introduction.",
            "moves": [
                {"san": "e4", "comment": "Best.", "nags": [3]},
                {"san": "e5"},
                {
                    "san": f"{pic}c3",
                    "comment": ["Replaced:", GAMBIT],
                    "variations": [[{"san": f"{pic}f3", "comment": [QUIET]}, {"san": f"{pic}c6"}]],
                },
                {"san": f"{pic}f6", "comment": [REPLIES]},
                {"san": "f4"},
                {"san": "exf4"},
            ],
            "result": "1-0",
        },
        {"pieces": pieces},
    )
    first = {
        "headers": {"Event": "Parts", "Round": "1.1", "Zeta": "z", "Alpha": "a"},
        "comment": [OPENS],
        "moves": [
            {"san": "e4", "comment": "Best.", "nags": [1]},
            {"san": "e5"},
            {"san": f"{pic}c3", "comment": [DEVELOPS]},
        ],
    }
    parts: list[tuple[Any, dict[str, Any]]] = [
        (first, {"pieces": pieces}),
        # The main line goes on, in a later part that gives no pieces.
        (
            {"moves": [{"san": f"{pic}f6", "comment": [REPLIES]}, {"san": "f4"}, {"san": "exf4"}]},
            {"after": "2w"},
        ),
        # A variation on an earlier move, its move written as a letter, and a comment replaced.
        (
            {
                "moves": [
                    {"san": "e5"},
                    {
                        "san": "Nc3",
                        "comment": ["Replaced:", GAMBIT],
                        "variations": [[{"san": f"{pic}f3", "comment": [QUIET]}]],
                    },
                ]
            },
            {"after": "1w"},
        ),
        # A variation goes on, and the result is given.
        ({"moves": [{"san": f"{pic}c6"}], "result": "1-0"}, {"after": "2w/v1/2w"}),
        # The game's comment and a move's nags are replaced; the move's comment stays.
        (
            {"comment": "A new introduction.", "moves": [{"san": "e4", "nags": [3]}]},
            {"after": "start"},
        ),
    ]
    built, result, in_parts, last = _whole_and_parts(tmp_path, book, whole, parts)
    assert result["ok"] is True, result["errors"]
    assert in_parts.pgn() == built.pgn()
    assert _without(last, "replaced", "replaced_comments") == _without(result, "replaced")
    # The last part replaced the game's comment, a copy, and the result names it from its words.
    assert last["replaced_comments"] == [
        {"path": "comment", "comment": "White opens with the king…"}
    ]
    assert result["variations"] == 1 and result["comments"] == 5 and result["plies"] == 6
    assert last["replaced"] is True and result["replaced"] is False
    assert last["copied"] == result["copied"] and len(result["copied"]) == 3


def test_a_game_from_a_fen_built_in_parts_is_the_game_built_whole(tmp_path: Path) -> None:
    whole = {
        "headers": {"Event": "Fork"},
        "start_fen": BLACK_FORK,
        "comment": "The fork.",
        "moves": [
            {"san": "Ne2+", "comment": "Check.", "variations": [[{"san": "Nf3+"}]]},
            {"san": "Kf1"},
            {"san": "Nxc1", "nags": [1]},
        ],
        "result": "0-1",
    }
    parts: list[tuple[Any, dict[str, Any]]] = [
        (
            {
                "headers": {"Event": "Fork"},
                "start_fen": BLACK_FORK,
                "moves": [{"san": "Ne2+", "comment": "Hm."}],
            },
            {},
        ),
        ({"moves": [{"san": "Kf1"}, {"san": "Nxc1!"}], "result": "0-1"}, {"after": "1b"}),
        (
            {"comment": "The fork.", "moves": [{"san": "Ne2+", "comment": "Check."}]},
            {"after": "start"},
        ),
        ({"moves": [{"san": "Ne2+", "variations": [[{"san": "Nf3+"}]]}]}, {"after": "start"}),
    ]
    built, result, in_parts, last = _whole_and_parts(tmp_path, None, (whole, {}), parts)
    assert in_parts.pgn() == built.pgn()
    assert f'FEN "{BLACK_FORK} b - - 0 1"' in in_parts.pgn()
    assert _without(last, "replaced") == _without(result, "replaced")


def test_a_placement_alone_with_no_moves_leaves_the_side_to_move_to_the_merged_line(
    tmp_path: Path,
) -> None:
    whole = {
        "start_fen": BLACK_FORK,
        "comment": "Black to play.",
        "moves": [{"san": "Ne2+"}, {"san": "Kf1"}],
    }
    parts: list[tuple[Any, dict[str, Any]]] = [
        ({"start_fen": BLACK_FORK, "comment": "Black to play."}, {}),
        ({"moves": [{"san": "Ne2+"}, {"san": "Kf1"}]}, {"after": "start"}),
    ]
    built, result, in_parts, last = _whole_and_parts(tmp_path, None, (whole, {}), parts)
    assert in_parts.pgn() == built.pgn()
    assert f'FEN "{BLACK_FORK} b - - 0 1"' in in_parts.pgn()
    assert _without(last, "replaced") == _without(result, "replaced")


def test_a_placement_alone_takes_its_move_number_from_the_first_moves_number_in_every_build(
    tmp_path: Path,
) -> None:
    def moves() -> list[dict[str, Any]]:
        return [{"san": "23... Ne2+"}, {"san": "24. Kf1"}]

    parts: list[tuple[Any, dict[str, Any]]] = [
        ({"start_fen": BLACK_FORK}, {}),
        ({"moves": moves()}, {"after": "start"}),
    ]
    built, result, in_parts, _ = _whole_and_parts(
        tmp_path, None, ({"start_fen": BLACK_FORK, "moves": moves()}, {}), parts
    )
    assert result["ok"] is True, result["errors"]
    assert f'FEN "{BLACK_FORK} b - - 0 23"' in built.pgn()
    assert in_parts.pgn() == built.pgn()
    assert movetext(built.pgn()) == "23... Ne2+ 24. Kf1 *"


def test_a_placement_alone_whose_saved_line_both_sides_can_play_keeps_the_side_it_shows(
    tmp_path: Path,
) -> None:
    # Either side can play Ra4 alone, so the first part's game has White to move. Only Black could
    # play Ra4 Ra3, but a part is played on the side the game shows: it is refused at its own
    # move, and no saved move changes.
    placement = "r3k3/8/8/8/8/8/8/R3K3"
    games = Games(tmp_path)
    games.build({"start_fen": placement, "moves": [{"san": "Ra4", "comment": "White's rook."}]})
    before = games.files()
    for _ in range(2):
        result = games.build({"moves": [{"san": "Ra3"}]}, after="1w")
        assert result["ok"] is False and result["saved"] is None
        (error,) = result["errors"]
        assert error["path"] == "1b" and error["move"] == "Ra3"
        assert games.files() == before
    assert f'FEN "{placement} w - - 0 1"' in games.pgn()
    # A part legal for that side is added, and the saved move stays White's.
    result = games.build({"moves": [{"san": "Kd8"}]}, after="1w")
    assert result["ok"] is True, result["errors"]
    assert "1. Ra4 { White's rook. } 1... Kd8" in " ".join(games.pgn().split())


def test_a_placement_alone_whose_line_one_side_alone_could_play_keeps_that_side(
    tmp_path: Path,
) -> None:
    games = Games(tmp_path)
    games.build({"start_fen": BLACK_FORK, "moves": [{"san": "Ne2+"}]})
    assert f'FEN "{BLACK_FORK} b - - 0 1"' in games.pgn()
    # White has no queen: the error is at the part's own move, not at the first part's.
    result = games.build({"moves": [{"san": "Qd1"}]}, after="1b")
    assert result["ok"] is False
    (error,) = result["errors"]
    assert error["path"] == "2w" and error["move"] == "Qd1"


def test_a_part_of_a_game_saved_by_chess_tools_adds_to_it(tmp_path: Path) -> None:
    store = str(tmp_path / "games")
    build_pgn({"moves": [{"san": "e4"}]}, name="g", store=store)
    result = build_pgn({"moves": [{"san": "e5"}]}, name="g", store=store, after="1w")
    assert result["saved"] == "g" and result["replaced"] is True and result["plies"] == 2


def test_write_pgn_writes_a_game_built_in_parts_as_it_writes_the_game_built_whole(
    tmp_path: Path,
) -> None:
    whole = {"headers": {"Event": "A"}, "moves": [{"san": "e4"}, {"san": "e5"}, {"san": "Nf3"}]}
    parts: list[tuple[Any, dict[str, Any]]] = [
        ({"headers": {"Event": "A"}, "moves": [{"san": "e4"}]}, {}),
        ({"moves": [{"san": "e5"}]}, {"after": "1w"}),
        ({"moves": [{"san": "Nf3"}]}, {"after": "1b"}),
    ]
    built, _, in_parts, _ = _whole_and_parts(tmp_path, None, (whole, {}), parts)
    whole_file, parts_file = tmp_path / "whole.pgn", tmp_path / "parts.pgn"
    written = write_pgn(path=str(whole_file), names=["g"], store=str(built.store))
    in_the_end = write_pgn(path=str(parts_file), names=["g"], store=str(in_parts.store))
    assert parts_file.read_bytes() == whole_file.read_bytes()
    assert _without(in_the_end, "path") == _without(written, "path")


def test_the_record_beside_a_game_is_no_saved_game(tmp_path: Path) -> None:
    games = Games(tmp_path)
    games.build({"moves": [{"san": "e4"}]})
    with pytest.raises(ValueError, match=r"the games saved are: g$"):
        write_pgn(path=str(tmp_path / "x.pgn"), names=["nope"], store=str(games.store))
    with pytest.raises(ValueError, match=r"no game saved as 'g\.spec'"):
        write_pgn(path=str(tmp_path / "x.pgn"), names=["g.spec"], store=str(games.store))
    with pytest.raises(ValueError, match=r"the games saved are: g\."):
        copies.build_pgn({}, "nope", str(games.store), after="start")


def _refused(games: Games, spec: Any, says: str, **arguments: Any) -> None:
    """Building the part is refused with ValueError, and the store and the figurines record are
    as they were."""
    before = games.files()
    with pytest.raises(ValueError, match=says):
        games.build(spec, **arguments)
    assert games.files() == before


@pytest.fixture
def saved(tmp_path: Path) -> Games:
    """A game saved with a picture read as a knight: 1.e4 e5 2.Nf3 Nc6, with 2.Nc3 Nc6 as a
    variation of 2.Nf3."""
    games = Games(tmp_path)
    result = games.build(
        {
            "headers": {"Event": "Saved"},
            "moves": [
                {"san": "e4"},
                {"san": "e5"},
                {
                    "san": "[aaaaaa]f3",
                    "comment": "Develops.",
                    "variations": [[{"san": "Nc3"}, {"san": "Nc6"}]],
                },
                {"san": "Nc6"},
            ],
        },
        pieces={"aaaaaa": "N"},
    )
    assert result["ok"] is True, result["errors"]
    return games


def test_after_without_a_name_is_refused_and_says_to_give_one(saved: Games) -> None:
    _refused(
        saved,
        {"moves": [{"san": "Bb5"}]},
        "after adds a part to the game saved under name, so give name",
        name=None,
        after="2b",
    )


def test_after_for_a_game_not_saved_is_refused_and_says_to_build_its_first_part(
    saved: Games,
) -> None:
    _refused(
        saved,
        {"moves": [{"san": "Bb5"}]},
        "no game is saved as 'other'; the games saved are: g\\. Build the game's first part "
        "without after, or give the name of a game saved",
        name="other",
        after="2b",
    )


@pytest.mark.parametrize(
    ("after", "says"),
    [
        ("9w", "no move 9w: its main line has the moves 1w to 2b"),
        ("1b/v1/1b", "move 1b has no variation v1: it has none"),
        ("2w/v2/2w", "move 2w has no variation v2: its only variation is v1"),
        ("2w/v1/3w", "no move 2w/v1/3w: the saved game's line 2w/v1 has the moves 2w to 2b"),
    ],
)
def test_a_path_the_game_does_not_have_is_refused_and_says_what_it_has(
    saved: Games, after: str, says: str
) -> None:
    _refused(saved, {"moves": [{"san": "Bb5"}]}, says, after=after)


def test_the_pieces_given_decide_the_side_of_a_placement_whose_first_move_has_no_number(
    tmp_path: Path,
) -> None:
    # Black's knight and White's bishop can each go to a4: with a knight given, only Black can.
    spec: Any = {
        "start_fen": "4k3/8/8/2n5/8/8/8/3B1K2",
        "moves": [{"san": "[aaaaaa]a4"}, {"san": "2. Ke2"}],
    }
    games = Games(tmp_path)
    result = games.build(spec, pieces={"aaaaaa": "N"})
    assert result["ok"] is True, result["errors"]
    assert '[FEN "4k3/8/8/2n5/8/8/8/3B1K2 b - - 0 1"]' in games.pgn()


def test_a_part_whose_numbers_fit_its_place_is_merged_and_a_wrong_after_shows_in_the_numbers(
    saved: Games,
) -> None:
    # After 1...e5 the saved game's next move is 2.Nf3: the part's numbers fit "1b" and not "2b".
    def part() -> dict[str, Any]:
        return {"moves": [{"san": "2. Nf3"}, {"san": "2... Nc6"}, {"san": "3. Bb5"}]}

    result = saved.build(part(), after="1b")
    assert result["ok"] is True, result["errors"]
    assert movetext(saved.pgn()) == (
        "1. e4 e5 2. Nf3 { Develops. } ( 2. Nc3 Nc6 ) 2... Nc6 3. Bb5 *"
    )
    wrong = saved.build(part(), after="2b")
    assert wrong["ok"] is False
    (error,) = wrong["errors"]
    assert (error["path"], error["move"]) == ("3w", "2. Nf3")
    assert error["message"] == (
        "the move number 2. before 'Nf3' is not the move's own, move 3 by White: "
        f"{LEFT_OUT}, or the part's after, '2b', may name the wrong move, or {SAVED_COUNT}"
    )


def test_a_part_after_start_whose_number_is_wrong_names_its_after_not_a_game_start_it_cannot_change(
    saved: Games,
) -> None:
    result = saved.build({"moves": [{"san": "4. Ba4"}]}, after="start")
    (error,) = result["errors"]
    assert (error["path"], error["move"]) == ("1w", "4. Ba4")
    assert error["message"] == (
        "the move number 4. before 'Ba4' is not the move's own, move 1 by White: the part's "
        f"after, 'start', may name the wrong move, or {SAVED_COUNT}"
    )
    # A later move of the part names a move left out as well.
    later = saved.build({"moves": move_specs("e4", "e5", "7. Nf3")}, after="start")
    (error,) = later["errors"]
    assert error["message"].endswith(
        f": {LEFT_OUT}, or the part's after, 'start', may name the wrong move, or {SAVED_COUNT}"
        f"{TELL_APART}"
    )


@pytest.mark.parametrize(
    ("first", "arguments", "middle", "last"),
    [
        # A game saved from a placement alone, then a part, then a part with a wrong number.
        pytest.param(
            {"start_fen": ROOKS, "moves": ["Ra4", "Kg8"]},
            {},
            ("Kg2", "1b"),
            ("24... Kg7", "2w"),
            id="placement-merged",
        ),
        # A placement alone in descriptive notation, which saves a full FEN.
        pytest.param(
            {"start_fen": ROOKS, "moves": ["R - R 4", "K - Kt 1"]},
            {"notation": "descriptive"},
            None,
            ("24. K - Kt 2", "1b"),
            id="descriptive",
        ),
        pytest.param(
            {"start_fen": "r6k/8/8/8/8/8/8/R6K w - - 0 1", "moves": ["Ra4", "Kg8"]},
            {},
            None,
            ("24. Kg2", "1b"),
            id="full-fen",
        ),
    ],
)
def test_a_part_with_a_wrong_number_names_its_after_and_the_saved_count_however_it_began(
    tmp_path: Path,
    first: dict[str, Any],
    arguments: dict[str, Any],
    middle: tuple[str, str] | None,
    last: tuple[str, str],
) -> None:
    games = Games(tmp_path)
    games.build({**first, "moves": move_specs(*first["moves"])}, **arguments)
    if middle:
        assert games.build({"moves": move_specs(middle[0])}, after=middle[1])["ok"] is True
    text, after = last
    (error,) = games.build({"moves": move_specs(text)}, after=after, **arguments)["errors"]
    assert error["message"].endswith(
        f": {LEFT_OUT}, or the part's after, {after!r}, may name the wrong move, or {SAVED_COUNT}"
    )


@pytest.mark.parametrize(
    ("start", "first", "later"),
    [
        pytest.param({}, ["7. e4"], ["e4", "e5", "7. Nf3"], id="absent"),
        pytest.param({"start_fen": None}, ["7. e4"], ["e4", "e5", "7. Nf3"], id="null"),
        pytest.param({"start_fen": "start"}, ["7. e4"], ["e4", "e5", "7. Nf3"], id="start"),
        pytest.param(
            {"start_fen": "r6k/8/8/8/8/8/8/R6K w - - 0 1"},
            ["7. Ra4"],
            ["Ra4", "Kg8", "7. Kg2"],
            id="full-fen",
        ),
    ],
)
def test_a_first_part_on_a_saved_game_without_moves_names_the_saved_count_not_start_fen(
    tmp_path: Path, start: dict[str, Any], first: list[str], later: list[str]
) -> None:
    games = Games(tmp_path)
    spec = {"headers": {"Event": "Saved"}, "comment": "An introduction.", **start}
    assert games.build(spec)["ok"] is True
    (error,) = games.build({"moves": move_specs(*first)}, after="start")["errors"]
    assert error["message"].endswith(f": {SAVED_COUNT}")
    (error,) = games.build({"moves": move_specs(*later)}, after="start")["errors"]
    assert error["message"].endswith(f": {LEFT_OUT}, or {SAVED_COUNT}{TELL_APART}")


@pytest.mark.parametrize(
    ("after", "moves", "path", "causes"),
    [
        # Whether a variation is named, a move before it left out, and the after and saved count.
        ("1b", [("Nf3", ["9. Nc3"])], "2w/v1/2w", (True, True, True)),
        ("1b", [("2. Nf3", ["9. Nc3"])], "2w/v1/2w", (True, False, False)),
        ("1b", [("Nf3", ["Nc3", "9... Nc6"])], "2w/v1/2b", (True, True, True)),
        ("start", [("e4", ["9. d4"])], "1w/v1/1w", (True, False, True)),
        ("start", [("e4", ["d4", "9... d5"])], "1w/v1/1b", (True, True, True)),
    ],
)
def test_a_part_names_each_cause_of_a_wrong_number_where_its_condition_holds(
    saved: Games,
    after: str,
    moves: list[tuple[str, list[str]]],
    path: str,
    causes: tuple[bool, bool, bool],
) -> None:
    spec = {"moves": [{"san": san, "variations": [move_specs(*line)]} for san, line in moves]}
    (error,) = saved.build(spec, after=after)["errors"]
    assert error["path"] == path
    named, left_out, after_wrong = causes
    message = error["message"]
    assert (VARIATION_WRONG in message) == named
    assert (LEFT_OUT in message) == left_out
    assert ("the part's after" in message) == after_wrong
    assert (SAVED_COUNT in message) == after_wrong


def test_a_part_that_is_not_the_saved_continuation_quotes_the_move_as_the_part_gave_it(
    saved: Games,
) -> None:
    _refused(saved, {"moves": [{"san": "2. Bc4"}]}, "at 2w, not '2. Bc4'", after="1b")


@pytest.mark.parametrize("after", ["12", "3x", "", "2w/v1"])
def test_an_after_that_is_not_a_path_is_refused_and_says_how_a_path_is_given(
    saved: Games, after: str
) -> None:
    _refused(
        saved,
        {"moves": [{"san": "Bb5"}]},
        "is not a path: give a move's path as errors give it",
        after=after,
    )


def test_a_part_that_is_not_the_saved_continuation_is_refused_and_names_the_saved_move(
    saved: Games,
) -> None:
    says = (
        "the saved game continues with Nf3 at 2w, not 'Nc3': a part's move there is Nf3, with an "
        "alternative in that move's variations; if the saved move is wrong, build the game again "
        "without after"
    )
    _refused(saved, {"moves": [{"san": "Nc3"}]}, says, after="1b")


def test_a_move_further_along_the_line_or_inside_a_variation_is_checked_as_the_first_is(
    saved: Games,
) -> None:
    along = {"moves": [{"san": "e5"}, {"san": "Nf3"}, {"san": "Nf6"}]}
    _refused(saved, along, "continues with Nc6 at 2b, not 'Nf6'", after="1w")
    variation = {"moves": [{"san": "Nf3", "variations": [[{"san": "Nc3"}, {"san": "Nf6"}]]}]}
    _refused(saved, variation, "continues with Nc6 at 2w/v1/2b, not 'Nf6'", after="1b")


def test_a_parts_move_that_is_not_legal_is_refused_as_not_the_continuation(saved: Games) -> None:
    _refused(
        saved,
        {"moves": [{"san": "Nf7"}]},
        "continues with Nf3 at 2w, not 'Nf7', which is not a legal move there",
        after="1b",
    )


@pytest.mark.parametrize("given", [{"headers": {"Event": "Other"}}, {"start_fen": BLACK_FORK}])
def test_headers_and_a_start_fen_in_a_part_are_refused_and_say_they_belong_to_the_first_part(
    saved: Games, given: dict[str, Any]
) -> None:
    field = next(iter(given))
    _refused(
        saved,
        {**given, "moves": [{"san": "Bb5"}]},
        f"a part cannot give {field}, which only the game's first part gives",
        after="2b",
    )


def test_a_part_with_empty_headers_is_taken_as_one_without(saved: Games) -> None:
    result = saved.build({"headers": {}, "moves": [{"san": "Bb5"}]}, after="2b")
    assert result["ok"] is True, result["errors"]


def test_a_game_saved_without_its_record_is_refused_and_says_to_build_it_again(
    saved: Games,
) -> None:
    says = "has no record of the spec it was built from, or its PGN has changed since"
    (saved.store / "g.spec.json").unlink()
    _refused(saved, {"moves": [{"san": "Bb5"}]}, says, after="2b")


def test_a_game_whose_pgn_no_longer_matches_its_record_is_refused_and_says_to_build_it_again(
    saved: Games,
) -> None:
    pgn = saved.store / "g.pgn"
    pgn.write_text(pgn.read_text(encoding="utf-8").replace("Develops.", "Moves."), encoding="utf-8")
    _refused(
        saved,
        {"moves": [{"san": "Bb5"}]},
        "PGN has changed since it was saved: build it again without after",
        after="2b",
    )


def test_a_record_that_holds_no_spec_is_refused_and_says_to_build_the_game_again(
    saved: Games,
) -> None:
    (saved.store / "g.spec.json").write_text("{}", encoding="utf-8")
    _refused(
        saved,
        {"moves": [{"san": "Bb5"}]},
        "PGN has changed since it was saved: build it again without after",
        after="2b",
    )


def test_a_merged_game_with_errors_is_not_saved_and_names_paths_in_the_whole_game(
    saved: Games,
) -> None:
    before = saved.files()
    result = saved.build({"moves": [{"san": "Bb5"}, {"san": "Nf6"}, {"san": "Bb5"}]}, after="2b")
    assert result["ok"] is False and result["saved"] is None and result["replaced"] is False
    (error,) = result["errors"]
    assert error["path"] == "4w" and error["move"] == "Bb5"
    assert saved.files() == before


@pytest.mark.parametrize(
    ("san", "says"),
    [
        ("Nxf3", "marks a capture, but the move captures nothing"),
        ("Nf3+", "marks check, but the move gives no check"),
        ("Nf3#", "marks mate, but the move does not mate"),
    ],
)
def test_a_mark_that_a_move_both_games_have_contradicts_is_an_error_as_in_a_whole_build(
    saved: Games, san: str, says: str
) -> None:
    before = saved.files()
    result = saved.build({"moves": [{"san": "e5"}, {"san": san}]}, after="1w")
    assert result["ok"] is False and says in result["errors"][0]["message"]
    assert result["errors"][0]["path"] == "2w"
    assert saved.files() == before


def test_a_check_mark_a_part_adds_to_a_saved_move_that_gives_check_is_kept(
    tmp_path: Path,
) -> None:
    games = Games(tmp_path)
    games.build({"moves": [{"san": "e4"}, {"san": "f5"}, {"san": "Qh5"}]})
    result = games.build({"moves": [{"san": "f5"}, {"san": "Qh5+"}]}, after="1w")
    assert result["ok"] is True, result["errors"]
    assert "2. Qh5+" in games.pgn()


def test_what_a_part_gives_replaces_the_games_and_what_it_leaves_out_stays(
    tmp_path: Path,
) -> None:
    games = Games(tmp_path)
    games.build(
        {
            "comment": "Intro.",
            "moves": [
                {"san": "e4", "comment": "King.", "nags": [1]},
                {"san": "d5!", "comment": "Counter."},
                {"san": "exd5", "nags": [2]},
            ],
            "result": "1-0",
        }
    )

    def seen() -> list[tuple[str, str, set[int]]]:
        (game,) = read_games(games.pgn())
        return [(node.san(), node.comment, set(node.nags)) for node in game.mainline()]

    kept = [("e4", "King.", {1}), ("d5", "Counter.", {1}), ("exd5", "", {2})]
    assert seen() == kept
    # A part that gives only the moves keeps everything, the nag of a saved suffix included.
    games.build({"moves": [{"san": "e4"}, {"san": "d5"}, {"san": "exd5"}]}, after="start")
    assert seen() == kept
    assert read_games(games.pgn())[0].comment == "Intro."
    assert read_games(games.pgn())[0].headers["Result"] == "1-0"
    # What it gives, even empty, replaces: comments, nags, the game's comment and its result. The
    # suffix of a saved san does not bring back a nag the part replaced.
    games.build(
        {
            "comment": "",
            "moves": [{"san": "e4", "comment": "", "nags": []}, {"san": "d5", "nags": []}],
            "result": "*",
        },
        after="start",
    )
    assert seen() == [("e4", "", set()), ("d5", "Counter.", set()), ("exd5", "", {2})]
    assert read_games(games.pgn())[0].comment == ""
    assert read_games(games.pgn())[0].headers["Result"] == "*"
    # A suffix in the part is a nag, and replaces the saved nags.
    games.build({"moves": [{"san": "e4"}, {"san": "d5?", "nags": [3]}]}, after="start")
    assert seen()[1] == ("d5", "Counter.", {2, 3})


def test_a_part_after_a_move_replaces_that_moves_comment(tmp_path: Path) -> None:
    games = Games(tmp_path)
    games.build({"moves": [{"san": "e4", "comment": "King."}, {"san": "e5", "comment": "Same."}]})

    def comments() -> list[str]:
        return [node.comment for node in read_games(games.pgn())[0].mainline()]

    games.build({"comment": "Pawn.", "moves": [{"san": "Nf3"}]}, after="1b")
    assert comments() == ["King.", "Pawn.", ""]
    games.build({"comment": ""}, after="1w")
    assert comments() == ["", "Pawn.", ""]
    games.build({"moves": [{"san": "Nc6"}]}, after="2w")
    assert comments() == ["", "Pawn.", "", ""]


def test_the_variations_of_a_part_merge_into_those_of_the_game(tmp_path: Path) -> None:
    games = Games(tmp_path)
    games.build(
        {
            "moves": [
                {"san": "e4", "variations": [[{"san": "d4", "comment": "Queen."}, {"san": "d5"}]]},
                {"san": "e5"},
            ]
        }
    )
    games.build(
        {
            "moves": [
                {
                    "san": "e4",
                    "variations": [
                        [{"san": "c4"}],
                        [{"san": "d4", "comment": "Pawn."}, {"san": "d5"}, {"san": "c4"}],
                    ],
                }
            ]
        },
        after="start",
    )
    (game,) = read_games(games.pgn())
    # The line that begins with the variation's first move goes into it; the other is added after
    # the variations.
    assert [(node.san(), node.comment) for node in game.variations] == [
        ("e4", ""),
        ("d4", "Pawn."),
        ("c4", ""),
    ]
    assert [node.san() for node in game.variations[1].mainline()] == ["d5", "c4"]


def test_an_empty_saved_variation_is_skipped_when_a_part_adds_a_variation(tmp_path: Path) -> None:
    games = Games(tmp_path)
    assert games.build({"moves": [{"san": "e4", "variations": [[]]}, {"san": "e5"}]})["ok"]
    result = games.build({"moves": [{"san": "e4", "variations": [[{"san": "d4"}]]}]}, after="start")
    assert result["ok"] is True, result["errors"]
    assert "1. e4 ( 1. d4 ) 1... e5" in " ".join(games.pgn().split())


def test_two_variations_with_the_same_first_move_merge_as_in_a_whole_build(saved: Games) -> None:
    both = {
        "moves": [
            {"san": "e5"},
            {
                "san": "Nf3",
                "variations": [[{"san": "Nc3"}, {"san": "Nc6"}], [{"san": "Nc3"}, {"san": "Nf6"}]],
            },
        ]
    }
    whole = Games(saved.store.parent / "whole")
    whole.build(
        {
            "headers": {"Event": "Saved"},
            "moves": [
                {"san": "e4"},
                {"san": "e5"},
                {
                    "san": "[aaaaaa]f3",
                    "comment": "Develops.",
                    "variations": [
                        [{"san": "Nc3"}, {"san": "Nc6"}],
                        [{"san": "Nc3"}, {"san": "Nf6"}],
                    ],
                },
                {"san": "Nc6"},
            ],
        },
        pieces={"aaaaaa": "N"},
    )
    once = saved.build(both, after="1w")
    assert once["ok"] is True, once["errors"]
    assert saved.pgn() == whole.pgn()
    twice = saved.build(both, after="1w")
    assert twice == once and saved.pgn() == whole.pgn()


def test_a_part_adding_two_lines_that_begin_alike_given_twice_gives_the_game_given_once(
    tmp_path: Path,
) -> None:
    games = Games(tmp_path)
    games.build({"moves": [{"san": "e4"}, {"san": "e5"}, {"san": "Nf3"}, {"san": "Nc6"}]})
    lines = [[{"san": "Nc3"}, {"san": "Nc6"}], [{"san": "Nc3"}, {"san": "Nf6"}]]
    part = {"moves": [{"san": "e5"}, {"san": "Nf3", "variations": lines}]}
    once = games.build(part, after="1w")
    pgn = games.pgn()
    assert "( 2. Nc3 Nc6 ) ( 2. Nc3 Nf6 )" in " ".join(pgn.split())
    assert games.build(part, after="1w") == once and games.pgn() == pgn


def test_a_part_given_twice_gives_the_game_it_gave_once(tmp_path: Path) -> None:
    games = Games(tmp_path)
    games.build({"headers": {"Event": "E"}, "moves": [{"san": "e4"}, {"san": "e5"}]})
    part = {
        "comment": "Given.",
        "moves": [
            {"san": "e5", "comment": "Again.", "variations": [[{"san": "c5"}, {"san": "Nf3"}]]},
            {"san": "Nf3", "nags": [1]},
        ],
        "result": "1-0",
    }
    once = games.build(part, after="1w")
    after_once = games.files()
    twice = games.build(part, after="1w")
    assert once["ok"] is twice["ok"] is True
    assert games.files() == after_once
    assert twice == once


def test_pieces_carry_over_within_a_game_and_a_later_key_takes_the_later_letter(
    tmp_path: Path,
) -> None:
    games = Games(tmp_path)
    first = games.build(
        {"moves": [{"san": "e4", "comment": "A ♗ and a ♘."}, {"san": "e5"}, {"san": "[aaaaaa]f3"}]},
        pieces={"aaaaaa": "N", "♗": "B"},
    )
    assert first["ok"] is True, first["errors"]
    assert "Nf3" in games.pgn() and "A B and a ♘." in games.pgn()
    # A later part that leaves the pieces out leaves the earlier comments and moves as they were.
    second = games.build(
        {"moves": [{"san": "e4"}, {"san": "e5"}, {"san": "[aaaaaa]f3"}]}, after="start"
    )
    assert second["ok"] is True, second["errors"]
    third = games.build({"moves": [{"san": "e4", "comment": "A ♗ and a ♘."}]}, after="start")
    assert third["ok"] is True, third["errors"]
    assert "Nf3" in games.pgn() and "A B and a ♘." in games.pgn()
    # A later part adds a key, and a key given again takes the later letter.
    games.build(
        {"moves": [{"san": "e4", "comment": "A ♗ and a ♘."}]},
        after="start",
        pieces={"♘": "N", "♗": "R"},
    )
    assert "A R and a N." in games.pgn() and "Nf3" in games.pgn()
    games.build({"moves": [{"san": "e4", "comment": "A ♗ and a ♘."}]}, after="start")
    assert "A R and a N." in games.pgn()
    # A build without after starts afresh.
    games.build({"moves": [{"san": "e4", "comment": "A ♗ and a ♘."}]})
    games.build({"moves": [{"san": "e4"}, {"san": "e5"}, {"san": "Nf3"}]}, after="start")
    assert "A ♗ and a ♘." in games.pgn() and "Nf3" in games.pgn()


def test_a_picture_is_compared_as_the_saved_game_read_it(saved: Games) -> None:
    # aaaaaa was read as a knight, so [aaaaaa]f3 is the saved Nf3; bbbbbb can only be a knight on
    # c6, so [bbbbbb]c6 is the saved Nc6.
    result = saved.build(
        {"moves": [{"san": "e5"}, {"san": "[aaaaaa]f3", "comment": "Again."}]}, after="1w"
    )
    assert result["ok"] is True, result["errors"]
    result = saved.build({"moves": [{"san": "[bbbbbb]c6"}]}, after="2w")
    assert result["ok"] is True, result["errors"]
    assert result["pictures"] == {"aaaaaa": "N", "bbbbbb": "N"}
    assert "2. Nf3 { Again. }" in " ".join(saved.pgn().split())


def test_a_picture_that_the_moves_do_not_settle_is_never_taken_for_the_saved_move(
    tmp_path: Path,
) -> None:
    games = Games(tmp_path)
    games.build({"moves": [{"san": san} for san in ("e4", "e5", "Nf3", "Nc6", "Be2")]})
    # The picture could be the bishop, the queen or the king on e2.
    _refused(
        games,
        {"moves": [{"san": "[bbbbbb]e2"}]},
        "the picture in '\\[bbbbbb\\]e2' at 3w could be more than one piece, and the saved game "
        "continues with Be2 there: give the piece's letter in the move, or in pieces",
        after="2b",
    )
    result = games.build({"moves": [{"san": "[bbbbbb]e2"}]}, after="2b", pieces={"bbbbbb": "B"})
    assert result["ok"] is True, result["errors"]


@pytest.mark.parametrize("letter", ["Q", "B"])
def test_pieces_that_read_a_saved_moves_picture_as_another_piece_are_refused(
    saved: Games, letter: str
) -> None:
    _refused(
        saved,
        {"moves": [{"san": "Bb5"}]},
        f"pieces gives the picture aaaaaa as {letter}, where the saved game read it as N: a part "
        "cannot change a saved move, so leave each such picture out of pieces, or build the game "
        "again without after",
        after="2b",
        pieces={"aaaaaa": letter},
    )


def test_a_part_keeps_to_the_game_named(tmp_path: Path) -> None:
    games = Games(tmp_path)
    games.build({"moves": [{"san": "e4"}]}, name="a")
    games.build({"moves": [{"san": "d4"}]}, name="b")
    games.build({"moves": [{"san": "e5"}]}, name="a", after="1w")
    assert "1. e4 e5" in " ".join(games.pgn("a").split()) and "1. d4" in games.pgn("b")


def test_a_part_keeps_a_saved_move_when_another_game_has_since_read_its_picture_otherwise(
    tmp_path: Path,
) -> None:
    games = Games(tmp_path)
    picture = "[aaaaaa]f3"
    # Game h reads aaaaaa as a knight, and game g, whose move could be the knight or the queen,
    # takes that reading.
    games.build(
        {"moves": [{"san": "d4"}, {"san": "d5"}, {"san": picture}]}, "h", pieces={"aaaaaa": "N"}
    )
    games.build({"moves": [{"san": "e4"}, {"san": "e5"}, {"san": picture}]})
    assert "2. Nf3" in games.pgn()
    # The record as it stands once game h reads aaaaaa as the queen: no piece given can make it so.
    record = json.loads(games.figurines.read_text(encoding="utf-8"))
    games.figurines.write_text(json.dumps({**record, "h": {"aaaaaa": "Q"}}), encoding="utf-8")
    # A part of g that adds only Black's reply leaves the saved Nf3 as it was.
    result = games.build({"moves": [{"san": "Nc6"}]}, after="2w")
    assert result["ok"] is True, result["errors"]
    assert "1. e4 e5 2. Nf3 Nc6" in " ".join(games.pgn().split())
    assert result["pictures"] == {"aaaaaa": "N"}


def test_a_part_keeps_a_saved_move_when_chess_tools_reads_another_games_picture_otherwise(
    tmp_path: Path,
) -> None:
    store, figurines = str(tmp_path / "games"), str(tmp_path / "pictures.json")

    def build(moves: list[str], name: str, **arguments: Any) -> dict[str, Any]:
        return build_pgn(
            {"moves": move_specs(*moves)}, name=name, store=store, figurines=figurines, **arguments
        )

    # Game h read aaaaaa as a knight, and game g, whose move could be the knight or the queen,
    # took that reading.
    Path(figurines).parent.mkdir(parents=True, exist_ok=True)
    Path(figurines).write_text(json.dumps({"h": {"aaaaaa": "N"}}), encoding="utf-8")
    assert build(["e4", "e5", "[aaaaaa]f3"], "g")["pictures"] == {"aaaaaa": "N"}
    # The record as game h would leave it, built again with pieces reading aaaaaa as the queen.
    record = json.loads(Path(figurines).read_text(encoding="utf-8"))
    Path(figurines).write_text(json.dumps({**record, "h": {"aaaaaa": "Q"}}), encoding="utf-8")
    assert chess_tools.read_figurines(figurines, besides="g") == {"aaaaaa": "Q"}
    result = build(["Nc6"], "g", after="2w")
    assert result["ok"] is True, result["errors"]
    saved = " ".join((tmp_path / "games" / "g.pgn").read_text(encoding="utf-8").split())
    assert "1. e4 e5 2. Nf3 Nc6" in saved
    assert result["pictures"] == {"aaaaaa": "N"}


def test_a_part_may_give_a_saved_pictures_move_as_a_letter_while_a_comment_still_gives_the_picture(
    tmp_path: Path,
) -> None:
    games = Games(tmp_path)
    comment = "The [aaaaaa] comes out."
    first = games.build(
        {"moves": [{"san": "e4"}, {"san": "e5"}, {"san": "[aaaaaa]c3", "comment": comment}]}
    )
    assert first["ok"] is True and first["pictures"] == {"aaaaaa": "N"}
    result = games.build({"moves": [{"san": "e5"}, {"san": "Nc3"}, {"san": "Nc6"}]}, after="1w")
    assert result["ok"] is True, result["errors"]
    assert "2. Nc3 { The N comes out. } 2... Nc6" in " ".join(games.pgn().split())
    # The game still reads the picture, as the next part shows.
    assert result["pictures"] == {"aaaaaa": "N"}
    result = games.build({"moves": [{"san": "Bc4"}]}, after="2b")
    assert result["ok"] is True, result["errors"]
    assert "2... Nc6 3. Bc4" in " ".join(games.pgn().split())


def test_a_part_that_replaces_a_comment_says_which_and_what_it_began_with(
    tmp_path: Path,
) -> None:
    games = Games(tmp_path)
    games.build(
        {
            "comment": "An introduction of more than five words here.",
            "moves": [
                {"san": "e4", "comment": "The king pawn opens the game."},
                {"san": "e5", "comment": ""},
                {"san": "Nf3", "comment": "Develops.", "variations": [[{"san": "f4"}]]},
            ],
        }
    )
    result = games.build(
        {
            "comment": "A new introduction.",
            "moves": [
                {"san": "e4", "comment": "The king pawn."},
                {"san": "e5", "comment": "Copies it."},
                {
                    "san": "Nf3",
                    "comment": "Develops.",
                    "variations": [[{"san": "f4", "comment": "A gambit."}]],
                },
            ],
        },
        after="start",
    )
    # An empty comment replaced, and a comment given again as it was, are not named.
    assert result["replaced_comments"] == [
        {"path": "comment", "comment": "An introduction of more than…"},
        {"path": "1w", "comment": "The king pawn opens the…"},
    ]
    # The part's comment on the move after names, and a comment on a move of a variation.
    result = games.build({"comment": "", "moves": [{"san": "e5"}]}, after="1w")
    assert result["replaced_comments"] == [{"path": "1w", "comment": "The king pawn."}]
    result = games.build(
        {
            "moves": [
                {"san": "e5"},
                {"san": "Nf3", "variations": [[{"san": "f4", "comment": "Sound."}]]},
            ]
        },
        after="1w",
    )
    assert result["replaced_comments"] == [{"path": "2w/v1/2w", "comment": "A gambit."}]
    # A part that replaces none, or a game built whole, names none.
    assert "replaced_comments" not in games.build({"moves": [{"san": "e5"}]}, after="1w")
    assert "replaced_comments" not in games.build({"comment": "Whole."})


def test_a_part_names_a_comment_it_replaced_that_was_copied_from_the_book(
    book: Path, tmp_path: Path
) -> None:
    games = Games(tmp_path, book)
    games.build({"moves": [{"san": "e4", "comment": [OPENS]}, {"san": "e5"}]})
    # A note given again whole, as the part's comment on the move after names.
    result = games.build({"comment": [QUIET]}, after="1w")
    assert result["replaced_comments"] == [{"path": "1w", "comment": "White opens with the king…"}]
    assert result["copied"] == [
        {"path": "1w", "text": "The quiet 2.Nf3 is the main alternative.", "words": 7}
    ]
    # A comment with a copy in it is named though the part gives no book to read it from: what is
    # typed in it is its words.
    games.build({"comment": ["Note:", QUIET]}, after="1w")
    games.book = None
    result = games.build({"moves": [{"san": "e4", "comment": "Typed."}]}, after="start")
    assert result["ok"] is True, result["errors"]
    assert result["replaced_comments"] == [{"path": "1w", "comment": "Note:"}]


def test_chess_tools_names_a_comment_a_part_replaced(tmp_path: Path) -> None:
    store = str(tmp_path / "games")
    build_pgn(
        {"moves": [{"san": "e4", "comment": "A long comment on the first move."}]},
        name="g",
        store=store,
    )
    result = build_pgn(
        {"moves": [{"san": "e4", "comment": "Short."}, {"san": "e5"}]},
        name="g",
        store=store,
        after="start",
    )
    assert result["replaced_comments"] == [{"path": "1w", "comment": "A long comment on the…"}]


def test_chess_tools_names_a_comment_a_part_replaced_that_was_copied_from_the_book(
    book: Path, tmp_path: Path
) -> None:
    games = Games(tmp_path, book)
    games.build({"moves": [{"san": "e4", "comment": ["Typed ", OPENS]}, {"san": "e5"}]})
    result = build_pgn(
        {"moves": [{"san": "e4", "comment": "New."}]},
        name="g",
        store=str(games.store),
        after="start",
    )
    assert result["ok"] is True, result["errors"]
    assert result["replaced_comments"] == [{"path": "1w", "comment": "Typed"}]
    assert "1. e4 { New. }" in " ".join(games.pgn().split())


def _half_writes(monkeypatch: pytest.MonkeyPatch, prefix: str) -> None:
    """Make the write of each file whose name begins with prefix fail half way, as a full disk
    does."""
    write_text = Path.write_text

    def half(self: Path, text: str, *arguments: Any, **keywords: Any) -> int:
        if self.name.startswith(prefix):
            write_text(self, text[: len(text) // 2], *arguments, **keywords)
            raise OSError("disk full")
        return write_text(self, text, *arguments, **keywords)

    monkeypatch.setattr(Path, "write_text", half)


def _with_a_picture(games: Games) -> None:
    """Save game g with a picture its moves read as a knight, so that its save writes the figurines
    record too."""
    first = games.build({"moves": [{"san": "e4"}, {"san": "e5"}, {"san": "[aaaaaa]c3"}]})
    assert first["ok"] is True, first["errors"]


def _leftovers(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.rglob("*.new"))


@pytest.mark.parametrize("prefix", ["g.pgn", "g.spec.json", "pictures.json"])
def test_a_save_that_fails_leaves_the_games_pgn_record_and_figurines_as_they_were(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prefix: str
) -> None:
    games = Games(tmp_path)
    _with_a_picture(games)
    before = games.files()
    with monkeypatch.context() as broken:
        _half_writes(broken, prefix)
        # Both a part and a whole build fail, and each leaves the files as they were.
        with pytest.raises(OSError, match="disk full"):
            games.build({"moves": [{"san": "Nc6"}]}, after="2w")
        with pytest.raises(OSError, match="disk full"):
            games.build({"moves": [{"san": "d4"}]})
    assert games.files() == before
    assert _leftovers(tmp_path) == []
    # The game is still one a part can be added to.
    result = games.build({"moves": [{"san": "Nc6"}]}, after="2w")
    assert result["ok"] is True, result["errors"]
    assert "2. Nc3 Nc6" in " ".join(games.pgn().split())


@pytest.mark.parametrize("prefix", ["g.pgn", "g.spec.json", "pictures.json"])
def test_a_first_save_that_fails_leaves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prefix: str
) -> None:
    games = Games(tmp_path)
    with monkeypatch.context() as broken:
        _half_writes(broken, prefix)
        with pytest.raises(OSError, match="disk full"):
            _with_a_picture(games)
    assert games.files() == {}
    assert _leftovers(tmp_path) == []


def test_a_save_whose_rollback_cannot_write_says_which_file_it_could_not_put_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    games = Games(tmp_path)
    games.build({"moves": [{"san": "e4"}]})
    record = (games.store / "g.spec.json").read_bytes()
    replace_text = chess_tools.replace_text
    calls = 0

    def once(path: Path, text: str) -> None:
        nonlocal calls
        calls += 1
        if calls > 1:
            raise OSError("still full")
        replace_text(path, text)

    def fail(*arguments: Any, **keywords: Any) -> None:
        raise OSError("disk full")

    with monkeypatch.context() as broken:
        broken.setattr(chess_tools, "replace_json", fail)
        broken.setattr(chess_tools, "replace_text", once)
        with pytest.raises(OSError, match="disk full") as failure:
            games.build({"moves": [{"san": "e5"}]}, after="1w")
    assert any("g.pgn could not be put back" in note for note in failure.value.__notes__)
    # The record is as it was, the PGN is not, and the game says so until it is built again.
    assert (games.store / "g.spec.json").read_bytes() == record
    _refused(games, {"moves": [{"san": "Nf3"}]}, "has changed since it was saved", after="1b")
    assert games.build({"moves": [{"san": "e4"}, {"san": "e5"}]})["ok"] is True


def test_a_part_after_a_copy_quoted_before_its_figurine_was_known_resolves_it_again(
    inline_picture: Path, tmp_path: Path
) -> None:
    (identifier,) = re.findall(
        r"\[picture 1: ([0-9a-f]{6})\]", doc_text(str(inline_picture), 1)["pages"][0]["text"]
    )
    games = Games(tmp_path, inline_picture)
    first = games.build(
        {
            "moves": [
                {"san": "e4"},
                {"san": "e5"},
                {"san": f"[{identifier}]c3", "comment": [{"page": 1, "from": "2", "to": "c3"}]},
            ]
        }
    )
    assert first["ok"] is True, first["errors"]
    # The piece is known now, and the saved quote still resolves.
    result = games.build({"moves": [{"san": "Nc6"}]}, after="2w")
    assert result["ok"] is True, result["errors"]
    assert "2. Nc3 { 2 Nc3 } 2... Nc6" in " ".join(games.pgn().split())


def test_a_part_may_withdraw_a_piece_and_the_next_part_still_builds(
    inline_picture: Path, tmp_path: Path
) -> None:
    (identifier,) = re.findall(
        r"\[picture 1: ([0-9a-f]{6})\]", doc_text(str(inline_picture), 1)["pages"][0]["text"]
    )
    games = Games(tmp_path, inline_picture)
    moves = [{"san": "e4"}, {"san": "e5"}, {"san": f"[{identifier}]c3"}]
    first = games.build({"moves": moves}, pieces={identifier: "N"})
    assert first["ok"] is True, first["errors"]
    # Only a knight can play it, so the moves settle it too, and the game reads it as a knight.
    assert json.loads(games.figurines.read_text()) == {
        "@given": {identifier: "N"},
        "g": {identifier: "N"},
    }
    # The part withdraws the piece the model gave; the saved move stays as it was.
    second = games.build({"moves": [{"san": "Nc6"}]}, after="2w", pieces={identifier: None})
    assert second["ok"] is True, second["errors"]
    assert json.loads(games.figurines.read_text()) == {"@given": {}, "g": {identifier: "N"}}
    assert json.loads((games.store / "g.spec.json").read_text())["pieces"] == {}
    third = games.build({"moves": [{"san": "Bc4"}]}, after="2b")
    assert third["ok"] is True, third["errors"]
    assert "2. Nc3 Nc6 3. Bc4" in " ".join(games.pgn().split())


def test_a_part_that_gives_a_saved_move_in_letters_keeps_its_picture_and_the_games_reading(
    tmp_path: Path,
) -> None:
    games = Games(tmp_path)
    picture = "[aaaaaa]c3"
    first = games.build({"moves": [{"san": "e4"}, {"san": "e5"}, {"san": picture}]})
    assert first["ok"] is True and first["pictures"] == {"aaaaaa": "N"}
    # The part gives the saved move in letters, as doc_text shows it, and goes on.
    second = games.build({"moves": [{"san": "Nc3"}, {"san": "Nc6"}]}, after="1b")
    assert second["ok"] is True, second["errors"]
    spec = json.loads((games.store / "g.spec.json").read_text())["spec"]
    assert spec["moves"][2]["san"] == picture
    assert json.loads(games.figurines.read_text())["g"] == {"aaaaaa": "N"}
    # A whole rebuild typed in letters leaves the game's reading as it was built.
    third = games.build({"moves": [{"san": san} for san in ("e4", "e5", "Nc3", "Nc6")]})
    assert third["ok"] is True, third["errors"]
    assert json.loads(games.figurines.read_text())["g"] == {"aaaaaa": "N"}
    # So another game cannot read the picture otherwise unopposed.
    other = games.build({"moves": [{"san": "e4"}, {"san": "e5"}, {"san": "[aaaaaa]h5"}]}, name="h")
    assert other["ok"] is False
    assert "read as N by the moves of 'g'" in other["errors"][0]["message"]
    # A game's reading changes when it is built again with the picture in its moves.
    again = games.build(
        {
            "moves": [
                {"san": "e4"},
                {"san": "e5"},
                {"san": "Bc4"},
                {"san": "Nc6"},
                {"san": "[aaaaaa]h5"},
            ]
        }
    )
    assert again["ok"] is True and again["pictures"] == {"aaaaaa": "Q"}
    assert json.loads(games.figurines.read_text())["g"] == {"aaaaaa": "Q"}


def test_a_piece_changed_after_a_game_was_built_with_it_names_the_game(tmp_path: Path) -> None:
    games = Games(tmp_path)
    figurines = str(games.figurines)
    chess_tools.record_pieces(figurines, {"aaaaaa": "B"})
    spec = {"moves": [{"san": "e4"}, {"san": "e5"}, {"san": "[aaaaaa]e2"}]}
    # Both a bishop and a queen can play it: the game is built with the piece given.
    assert games.build(spec)["pictures"] == {"aaaaaa": "B"}
    assert (
        "g" not in json.loads(games.figurines.read_text())
        or not json.loads(games.figurines.read_text())["g"]
    )
    for corrected in ({"aaaaaa": "Q"}, {"aaaaaa": None}):
        with pytest.raises(ValueError, match=r"game 'g' was built with it as B"):
            chess_tools.check_given(
                chess_tools.saved_figurines(figurines),
                {k: v for k, v in corrected.items() if v},
                withdrawn=[k for k, v in corrected.items() if v is None],
            )
    # Building that game again with the new piece is allowed, and then the piece may change.
    assert games.build(spec, pieces={"aaaaaa": "Q"})["pictures"] == {"aaaaaa": "Q"}


@pytest.mark.parametrize("pieces", [{"aaaaaa": "B"}, {"aaaaaa": None}])
def test_a_wrong_reading_is_cleared_by_building_the_game_again_with_a_piece_for_the_picture(
    tmp_path: Path, pieces: dict[str, str | None]
) -> None:
    games = Games(tmp_path)
    # A mistyped move that only a knight plays: the game reads the picture as a knight.
    first = games.build({"moves": [{"san": "e4"}, {"san": "e5"}, {"san": "[aaaaaa]c3"}]})
    assert first["ok"] is True
    assert json.loads(games.figurines.read_text()) == {"g": {"aaaaaa": "N"}}
    # Built again in letters, as the book prints it, without the picture: the reading stays.
    letters: dict[str, Any] = {"moves": [{"san": san} for san in ("e4", "e5", "Bc4")]}
    assert games.build(letters)["ok"] is True
    assert json.loads(games.figurines.read_text()) == {"g": {"aaaaaa": "N"}}
    with pytest.raises(ValueError, match=r"the moves of game 'g' read it as N"):
        chess_tools.check_given(chess_tools.saved_figurines(str(games.figurines)), {"aaaaaa": "B"})
    # Built again with a piece for the picture, or without the piece given for it, it is cleared.
    again = games.build(letters, pieces=pieces)
    assert again["ok"] is True, again["errors"]
    assert json.loads(games.figurines.read_text()) == {"g": {}}
    chess_tools.check_given(chess_tools.saved_figurines(str(games.figurines)), {"aaaaaa": "B"})
    other = games.build(
        {"moves": [{"san": "e4"}, {"san": "e5"}, {"san": "[aaaaaa]c4"}]},
        name="h",
        pieces={"aaaaaa": "B"},
    )
    assert other["ok"] is True, other["errors"]


def test_a_game_saved_with_copies_by_from_and_to_builds_a_later_part_that_copies_paragraphs(
    book: Path, tmp_path: Path
) -> None:
    games = Games(tmp_path, book)
    first = games.build({"moves": [{"san": "e4", "comment": [OPENS]}, {"san": "e5"}]})
    assert first["ok"] is True, first["errors"]
    saved = json.loads((games.store / "g.spec.json").read_text())["spec"]
    assert saved["moves"][0]["comment"] == [OPENS]
    # A later part copies by paragraph, and the saved copy is read again as it was given.
    part = {"moves": [{"san": "Nf3", "comment": [{"page": 1, "paragraph": [4, 5]}]}]}
    result = games.build(part, after="1b")
    assert result["ok"] is True, result["errors"]
    assert " ".join(games.pgn().split()).endswith(
        "1. e4 { White opens with the king pawn and Black copies it. } 1... e5 2. Nf3 "
        "{ White gambits with 3.f4 exf4 and the game is open. "
        "The quiet 2.Nf3 is the main alternative. } *"
    )


def _record(games: Games) -> dict[str, Any]:
    return json.loads((games.store / "g.spec.json").read_text())


def test_a_game_keeps_what_each_copy_of_paragraphs_begins_and_ends_with(
    book: Path, tmp_path: Path
) -> None:
    games = Games(tmp_path, book)
    spec = {"moves": [{"san": "e4", "comment": [{"page": 1, "paragraph": [4, 5]}]}, {"san": "e5"}]}
    assert games.build(spec)["ok"] is True
    (check,) = _record(games)["checks"]
    assert check == {
        "path": "1w",
        "part": 1,
        "copy": {"page": 1, "paragraph": [4, 5]},
        "check": ["White gambits with 3.f4 exf4", "2.Nf3 is the main alternative."],
    }
    # The same part given twice lists no comment it replaced, and the saved check of 1w stands.
    part = {"moves": [{"san": "Nf3", "comment": [{"page": 1, "paragraph": 1}]}]}
    assert games.build(part, after="1b")["ok"] is True
    again = games.build(part, after="1b")
    assert again["ok"] is True and "replaced_comments" not in again
    assert _record(games)["checks"][0]["check"] == check["check"]
    assert len(_record(games)["checks"]) == 2


def test_a_copy_of_paragraphs_that_no_longer_begins_and_ends_as_saved_is_an_error_apart(
    book: Path, tmp_path: Path
) -> None:
    games = Games(tmp_path, book)
    spec = {
        "comment": [{"page": 1, "paragraph": 4}],
        "moves": [
            {"san": "e4", "comment": [{"page": 1, "paragraph": 4}]},
            {"san": "e5", "comment": [{"page": 1, "paragraph": 5}]},
        ],
    }
    assert games.build(spec)["ok"] is True
    # The book's paragraphs are numbered differently now: what was paragraph 4 is paragraph 1.
    record = _record(games)
    for check in record["checks"]:
        if check["path"] in ("comment", "1w"):
            check["check"] = ["White opens with the king", "and Black copies it."]
    (games.store / "g.spec.json").write_text(json.dumps(record))
    before = games.pgn()
    result = games.build({"moves": [{"san": "Nf3"}]}, after="1b")
    assert result["ok"] is False
    first, second = result["errors"]
    assert (first["path"], second["path"]) == ("comment", "1w")
    assert first["message"] == (
        'comment part 1: the comment at start copied page 1, paragraph 4, which began with "White '
        'opens with the king" and ended with "and Black copies it." when the game was saved, and '
        "no longer does. Find the passage with doc_text, and give the comment again in a part with "
        'after "start", naming the paragraph as doc_text numbers it now'
    )
    assert 'after "1w"' in second["message"]
    assert games.pgn() == before
    # The errors name every comment to give again, since a build with errors saves nothing; one
    # part gives both, each with the paragraph's new number, and they are read afresh.
    part = {
        "comment": [{"page": 1, "paragraph": 1}],
        "moves": [{"san": "e4", "comment": [{"page": 1, "paragraph": 1}]}],
    }
    fixed = games.build(part, after="start")
    assert fixed["ok"] is True, fixed["errors"]
    assert games.build({"moves": [{"san": "Nf3"}]}, after="1b")["ok"] is True


def test_a_saved_check_is_dropped_only_where_the_part_gives_a_comment(
    book: Path, tmp_path: Path
) -> None:
    games = Games(tmp_path, book)
    copy = {"page": 1, "paragraph": 4}
    spec = {"moves": [{"san": "e4", "comment": [copy]}, {"san": "e5"}]}
    assert games.build(spec)["ok"] is True
    record = _record(games)
    record["checks"][0]["check"] = ["Then 2 c3 develops", "the knight at once."]
    (games.store / "g.spec.json").write_text(json.dumps(record))
    # The same copy given at another move does not clear the saved check of 1w.
    result = games.build({"moves": [{"san": "Nf3", "comment": [dict(copy)]}]}, after="1b")
    assert result["ok"] is False
    assert [error["path"] for error in result["errors"]] == ["1w"]


def test_a_game_saved_before_copies_were_checked_builds_a_later_part(
    book: Path, tmp_path: Path
) -> None:
    games = Games(tmp_path, book)
    spec = {"moves": [{"san": "e4", "comment": [{"page": 1, "paragraph": 4}]}, {"san": "e5"}]}
    assert games.build(spec)["ok"] is True
    record = _record(games)
    del record["checks"]
    (games.store / "g.spec.json").write_text(json.dumps(record))
    result = games.build({"moves": [{"san": "Nf3"}]}, after="1b")
    assert result["ok"] is True, result["errors"]
    # The record has the check again, taken from the book as it is.
    (check,) = _record(games)["checks"]
    assert check["path"] == "1w" and check["check"][0] == "White gambits with 3.f4 exf4"


def test_a_changed_trim_of_a_saved_copy_of_paragraphs_is_a_replaced_comment(
    book: Path, tmp_path: Path
) -> None:
    games = Games(tmp_path, book)
    assert games.build({"moves": [{"san": "e4", "comment": [{"page": 1, "paragraph": 4}]}]})["ok"]
    trimmed = {"page": 1, "paragraph": 4, "from": "3.f4"}
    result = games.build({"comment": [trimmed]}, after="1w")
    assert result["ok"] is True, result["errors"]
    assert result["replaced_comments"] == [
        {"path": "1w", "comment": "White gambits with 3.f4 exf4…"}
    ]
    assert [item["copy"] for item in _record(games)["checks"]] == [trimmed]
