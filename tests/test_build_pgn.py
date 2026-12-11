import json
from pathlib import Path
from typing import Any

import pytest
from support import (
    BLACK_FORK,
    BLACK_ROOK,
    COUNT_FROM_ONE,
    FIRST_STARTS_LATER,
    FORK,
    LEFT_OUT,
    ROOKS,
    START_FEN_WRONG,
    STARTS_LATER,
    TELL_APART,
    VARIATION_RULE,
    VARIATION_WRONG,
    move_specs,
    movetext,
)

from pgnify.chess_tools import GameSpec, MoveSpec, build_pgn, read_games, validate_moves


@pytest.fixture
def store(tmp_path: Path) -> str:
    return str(tmp_path / "games")


@pytest.fixture
def figurines(tmp_path: Path) -> str:
    return str(tmp_path / "pictures.json")


def test_build_pgn_round_trips_a_variation_and_a_comment() -> None:
    spec: GameSpec = {
        "headers": {"Event": "Test Book", "Round": "1.1", "Annotator": "Author"},
        "moves": [
            {"san": "e4", "comment": "Best by test."},
            {"san": "e5", "variations": [[{"san": "c5", "comment": "The Sicilian."}]]},
            {"san": "Nf3", "nags": [1]},
        ],
        "result": "*",
    }
    result = build_pgn(spec)
    assert result["ok"] is True, result["errors"]
    (game,) = read_games(result["pgn"])
    assert game.headers["Event"] == "Test Book"
    assert game.headers["Round"] == "1.1"
    first = game.next()
    assert first is not None and first.comment == "Best by test."
    second = first.next()
    assert second is not None
    assert [v.san() for v in first.variations] == ["e5", "c5"]
    assert first.variations[1].comment == "The Sicilian."
    third = second.next()
    assert third is not None and 1 in third.nags
    assert game.errors == []


def test_build_pgn_emits_setup_and_fen_for_a_position() -> None:
    result = build_pgn({"headers": {}, "start_fen": FORK, "moves": move_specs("Nh7+")})
    (game,) = read_games(result["pgn"])
    assert game.headers["SetUp"] == "1"
    assert game.headers["FEN"] == FORK


@pytest.mark.parametrize("first", ["Ne2+", "Ne2+!"])
def test_build_pgn_deduces_black_to_move_from_a_placement(first: str) -> None:
    result = build_pgn({"start_fen": BLACK_FORK, "moves": move_specs(first, "Kf1", "Nxc1")})
    assert result["ok"] is True, result["errors"]
    (game,) = read_games(result["pgn"])
    assert game.headers["FEN"] == BLACK_FORK + " b - - 0 1"


def test_build_pgn_builds_a_text_only_game() -> None:
    spec: GameSpec = {
        "headers": {"Event": "Book"},
        "comment": "Preface prose.",
        "moves": [],
        "result": "*",
    }
    (game,) = read_games(build_pgn(spec)["pgn"])
    assert game.comment == "Preface prose."
    assert game.next() is None


def test_build_pgn_escapes_a_quote_and_a_backslash_in_a_tag_value() -> None:
    title = r'The "Odd" Chapter \ Part 2'
    pgn = build_pgn({"headers": {"ChapterName": title}, "moves": move_specs("e4")})["pgn"]
    assert r'[ChapterName "The \"Odd\" Chapter \\ Part 2"]' in pgn
    (game,) = read_games(pgn)
    assert game.headers["ChapterName"] == title


def test_build_pgn_takes_the_result_from_the_headers() -> None:
    result = build_pgn({"headers": {"Result": "1-0"}, "moves": move_specs("e4")})
    (game,) = read_games(result["pgn"])
    assert game.headers["Result"] == "1-0"
    assert result["pgn"].rstrip().endswith("1-0")


def test_build_pgn_refuses_a_result_that_pgn_cannot_hold() -> None:
    with pytest.raises(ValueError, match="is not one of"):
        build_pgn({"moves": move_specs("e4"), "result": "white wins"})


def test_build_pgn_reads_a_suffix_annotation_on_a_move_as_its_nag() -> None:
    spec: GameSpec = {"moves": [{"san": "e4!"}, {"san": "e5?!", "nags": [6]}, {"san": "Nf3!!"}]}
    result = build_pgn(spec)
    assert result["ok"] is True, result["errors"]
    (game,) = read_games(result["pgn"])
    assert [node.nags for node in game.mainline()] == [{1}, {6}, {3}]


def test_build_pgn_reads_the_multiplication_sign_as_the_capture_sign() -> None:
    spec: GameSpec = {"moves": move_specs("e4", "d5", "e\u00d7d5", "Q\u00d7d5", "Nc3", "Q\u00d7g2")}
    result = build_pgn(spec)
    assert result["ok"] is True, result["errors"]
    assert movetext(result["pgn"]) == "1. e4 d5 2. exd5 Qxd5 3. Nc3 Qxg2 *"


def test_build_pgn_reads_a_move_number_with_a_spaced_ellipsis_as_blacks() -> None:
    result = build_pgn({"moves": move_specs("e4", "1. \u2026 e5")})
    assert result["ok"] is True, result["errors"]
    assert movetext(result["pgn"]) == "1. e4 e5 *"
    wrong = build_pgn({"moves": move_specs("1. \u2026 e4")})
    assert "marks Black's move" in wrong["errors"][0]["message"]


def test_build_pgn_reads_a_spec_given_as_json_text() -> None:
    spec: GameSpec = {"moves": [{"san": "e4", "variations": [move_specs("d4", "d5")]}]}
    assert build_pgn(json.dumps(spec)) == build_pgn(spec)


def test_build_pgn_says_why_and_where_json_text_breaks() -> None:
    # The variations list is closed one line too early, a slip models make in nested lists.
    text = '{"moves": [{"san": "e4", "variations": [[{"san": "d4"}]], [{"san": "c4"}]}]}'
    where = r'"d4"\}\]\], +<<here>> \[\{"san": "c4"'
    with pytest.raises(ValueError, match=r"the spec's JSON is malformed: Expecting .*" + where):
        build_pgn(text)


def test_build_pgn_refuses_json_text_that_holds_no_object() -> None:
    with pytest.raises(ValueError, match="the spec's JSON is not an object"):
        build_pgn('[{"san": "e4"}]')


def test_build_pgn_reports_an_illegal_move_by_its_path() -> None:
    result = build_pgn({"headers": {}, "moves": move_specs("e4", "e4")})
    assert result["ok"] is False
    assert result["errors"][0]["path"] == "1b"
    assert "e4" in result["errors"][0]["message"]


def test_build_pgn_reads_a_move_that_begins_with_its_number() -> None:
    numbered = ["1. e4", "1... e5", "2.Nf3", "2...Nc6", "3 Bb5"]
    result = build_pgn({"moves": move_specs(*numbered)})
    assert result["ok"] is True, result["errors"]
    assert movetext(result["pgn"]) == "1. e4 e5 2. Nf3 Nc6 3. Bb5 *"
    from_a_fen = build_pgn({"start_fen": BLACK_FORK, "moves": move_specs("1... Ne2+", "2. Kh1")})
    assert from_a_fen["ok"] is True, from_a_fen["errors"]


def _one_error_of(spec: GameSpec) -> dict[str, Any]:
    result = build_pgn(spec)
    assert result["ok"] is False
    (error,) = result["errors"]
    return error


def _one_error(moves: list[MoveSpec]) -> dict[str, Any]:
    return _one_error_of({"moves": moves})


def test_build_pgn_refuses_a_number_marking_the_other_side() -> None:
    error = _one_error(move_specs("1. e4", "2. Nf3"))
    assert (error["path"], error["move"]) == ("1b", "2. Nf3")
    assert error["message"] == (
        "the move number 2. before 'Nf3' is not the move's own, move 1 by Black: "
        "a move before it may be left out or given twice"
    )
    assert "legal_moves" not in error


def test_build_pgn_refuses_the_number_of_another_move_and_keeps_the_line_before() -> None:
    result = build_pgn({"moves": move_specs("1. e4", "1... e5", "3. Nf3", "3... Nc6")})
    (error,) = result["errors"]
    assert (error["path"], error["move"]) == ("2w", "3. Nf3")
    assert error["message"] == (
        "the move number 3. before 'Nf3' is not the move's own, move 2 by White: "
        "a move before it may be left out or given twice"
    )
    assert movetext(result["pgn"]) == "1. e4 e5 *"


def test_build_pgn_takes_a_number_with_no_periods_or_one_as_marking_white() -> None:
    for number in ("1 e5", "1. e5"):
        error = _one_error(move_specs("1 e4", number))
        assert (error["path"], error["move"]) == ("1b", number)
        assert error["message"] == (
            f"the move number {number.split()[0]} before 'e5' marks White's move, as a number "
            "with one period or none does, and the move's own is move 1 by Black: a move before "
            "it may be left out or given twice"
        )
    result = build_pgn({"moves": move_specs("1 e4", "1 e5")})
    assert movetext(result["pgn"]) == "1. e4 *"


def test_build_pgn_says_which_side_a_number_marks_when_only_the_side_is_not_the_moves() -> None:
    error = _one_error(move_specs("e4", "e5", "2... Nf3"))
    assert error["message"] == (
        "the move number 2... before 'Nf3' marks Black's move, as a run of periods or \"…\" "
        f"does, and the move's own is move 2 by White: {LEFT_OUT}, or {STARTS_LATER}{TELL_APART}"
    )


def test_build_pgn_refuses_a_variation_whose_number_marks_the_side_of_another_move() -> None:
    moves: list[MoveSpec] = [
        *move_specs("e4", "e5", "Nf3"),
        {"san": "d6", "variations": [move_specs("2 Nc6")]},
    ]
    (error,) = build_pgn({"moves": moves})["errors"]
    assert (error["path"], error["move"]) == ("2b/v1/2b", "2 Nc6")
    assert error["message"].startswith(
        "the move number 2 before 'Nc6' marks White's move, as a number with one period or none "
        "does, and the move's own is move 2 by Black: "
    )
    assert error["message"].endswith(
        f"{VARIATION_WRONG}, or {LEFT_OUT}, or {STARTS_LATER}{TELL_APART}. {VARIATION_RULE}"
    )


def test_build_pgn_checks_the_number_of_a_move_in_a_variation_at_the_move_it_replaces() -> None:
    def line(variation: list[MoveSpec]) -> list[MoveSpec]:
        return [{"san": "1. e4"}, {"san": "1... e5", "variations": [variation]}]

    assert build_pgn({"moves": line(move_specs("1... c5", "2. Nf3"))})["ok"] is True
    (error,) = build_pgn({"moves": line(move_specs("2... c5"))})["errors"]
    assert (error["path"], error["move"]) == ("1b/v1/1b", "2... c5")
    assert "is not the move's own, move 1 by Black" in error["message"]


def test_build_pgn_blames_the_move_a_variation_is_on_not_the_moves_before_it() -> None:
    moves: list[MoveSpec] = [
        {"san": "1. e4"},
        {"san": "1... e5", "variations": [move_specs("2. d4")]},
        {"san": "2. Nf3"},
    ]
    (error,) = build_pgn({"moves": moves})["errors"]
    assert (error["path"], error["move"]) == ("1b/v1/1b", "2. d4")
    assert error["message"] == (
        "the move number 2. before 'd4' is not the move's own, move 1 by Black: "
        "the variation may be on the wrong move. A variation replaces the move it is given on: "
        "its first move is made instead of that move, by the same side, and both sides then "
        "move in turn."
    )


def test_build_pgn_says_when_a_move_reads_as_descriptive_notation() -> None:
    error = _one_error(move_specs("e4", "e5", "Kt - K B 3"))
    assert (error["path"], error["move"]) == ("2w", "Kt - K B 3")
    assert error["message"] == (
        "invalid san: 'Kt - K B 3'; it reads as descriptive notation, as Nf3: give notation "
        '"descriptive", or give Nf3'
    )
    assert "Nf3" in error["legal_moves"]
    # The number that agrees is read first, the rest then as it would be without one.
    numbered = _one_error(move_specs("1. e4", "1... e5", "2. Kt - K B 3"))
    assert numbered["message"] == error["message"]


def test_build_pgn_adds_nothing_to_a_refusal_that_does_not_read_as_descriptive() -> None:
    for san in ("e4", "Nf3", "Kt - K B 9", "Q x Q R x Q"):
        assert ";" not in _one_error(move_specs("e4", san))["message"], san


def test_build_pgn_takes_a_move_number_before_a_run_of_periods_for_black() -> None:
    result = build_pgn(
        {"moves": move_specs("e4", "1. ... e5", "2. Nf3", "2 \u2026 Nc6", "3. Bb5", "3. . . a6")}
    )
    assert result["ok"] is True, result["errors"]
    assert movetext(result["pgn"]) == "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 *"


def test_build_pgn_keeps_a_suffixed_move_as_given_but_not_in_its_message() -> None:
    error = _one_error(move_specs("e4", "e5", "Kt - K B 3!"))
    assert error["move"] == "Kt - K B 3!"
    assert error["message"] == (
        "invalid san: 'Kt - K B 3'; it reads as descriptive notation, as Nf3: give notation "
        '"descriptive", or give Nf3'
    )


@pytest.mark.parametrize(
    ("castle", "message"),
    [
        ("O-O+", "'O-O+' marks check, but the move gives no check"),
        ("0-0+", "'0-0+' marks check, but the move gives no check"),
        ("O-O#", "'O-O#' marks mate, but the move does not mate"),
    ],
)
def test_build_pgn_refuses_a_castle_with_a_wrong_mark_as_san_does_and_says_no_more(
    castle: str, message: str
) -> None:
    moves = move_specs("e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", castle)
    assert _one_error(moves)["message"] == message


@pytest.mark.parametrize("text", ["0 0", "0 Nf3", "0.0", "1/2-1/2", "2)Nf3", "2: Nf3"])
def test_build_pgn_takes_no_move_number_from_text_that_is_not_one(text: str) -> None:
    error = _one_error(move_specs("e4", text))
    assert (error["path"], error["move"]) == ("1b", text)
    assert error["message"] == f"invalid san: {text!r}"


_FULL = "4k3/8/8/8/8/8/8/R3K3 w - - 0 5"


@pytest.mark.parametrize(
    ("start_fen", "line", "path", "causes"),
    [
        # The first move has no move before it, so only the start can be wrong.
        (_FULL, ["6. Ra2"], "5w", START_FEN_WRONG),
        (None, ["6. e4"], "1w", FIRST_STARTS_LATER),
        # A later move may also follow a move left out, and the start is blamed too if no number
        # before it agreed with it.
        (_FULL, ["Ra2", "Kd7", "9. Rb2"], "6w", f"{LEFT_OUT}, or {START_FEN_WRONG}{TELL_APART}"),
        (_FULL, ["5. Ra2", "5... Kd7", "9. Rb2"], "6w", LEFT_OUT),
        (None, ["e4", "e5", "7. Nf3"], "2w", f"{LEFT_OUT}, or {STARTS_LATER}{TELL_APART}"),
        (None, ["1. e4", "e5", "7. Nf3"], "2w", LEFT_OUT),
        (ROOKS, ["Ra4", "Kg7", "9. Kg2"], "2w", f"{LEFT_OUT}, or {COUNT_FROM_ONE}{TELL_APART}"),
        (ROOKS, ["23... Ra4", "Kg2", "9. Kg7"], "24b", LEFT_OUT),
    ],
)
def test_build_pgn_names_the_causes_of_a_wrong_number_that_the_moves_place_allows(
    start_fen: str | None, line: list[str], path: str, causes: str
) -> None:
    spec: GameSpec = {"moves": move_specs(*line)}
    if start_fen:
        spec["start_fen"] = start_fen
    error = _one_error_of(spec)
    assert error["path"] == path
    assert error["message"].endswith(f": {causes}"), error["message"]


def test_build_pgn_takes_the_move_number_of_a_placement_alone_from_its_first_move() -> None:
    result = build_pgn({"start_fen": ROOKS, "moves": move_specs("23... Ra4", "24. Kg2")})
    assert result["ok"] is True, result["errors"]
    assert f'[FEN "{ROOKS} b - - 0 23"]' in result["pgn"]
    assert movetext(result["pgn"]) == "23... Ra4 24. Kg2 *"
    # A number with no periods marks White's move, and a line without a number begins at move 1.
    white = build_pgn({"start_fen": ROOKS, "moves": move_specs("23 Ra4", "Rb8")})
    assert f'[FEN "{ROOKS} w - - 0 23"]' in white["pgn"]
    assert movetext(white["pgn"]) == "23. Ra4 Rb8 *"
    unnumbered = build_pgn({"start_fen": ROOKS, "moves": move_specs("Ra4", "Rb8")})
    assert f'[FEN "{ROOKS} w - - 0 1"]' in unnumbered["pgn"]
    # A number on a later move sets neither the side nor the count.
    later = build_pgn({"start_fen": ROOKS, "moves": move_specs("Ra4", "1... Kg7")})
    assert later["ok"] is True, later["errors"]
    assert f'[FEN "{ROOKS} w - - 0 1"]' in later["pgn"]


@pytest.mark.parametrize(
    ("start_fen", "line", "on", "variation", "path", "causes"),
    [
        (_FULL, ["Ra2", "Kd7", "Rb2"], 2, ["9. Rc2"], "6w/v1/6w", (True, True, START_FEN_WRONG)),
        (_FULL, ["5. Ra2", "Kd7", "Rb2"], 2, ["9. Rc2"], "6w/v1/6w", (True, True, None)),
        (_FULL, ["Ra2", "Kd7", "6. Rb2"], 2, ["9. Rc2"], "6w/v1/6w", (True, False, None)),
        (_FULL, ["Ra2"], 0, ["9. Rb2"], "5w/v1/5w", (True, False, START_FEN_WRONG)),
        (
            _FULL,
            ["Ra2", "Kd7", "Rb2"],
            2,
            ["Rc2", "9... Kc7"],
            "6w/v1/6b",
            (True, True, START_FEN_WRONG),
        ),
        (_FULL, ["Ra2", "Kd7", "Rb2"], 2, ["6. Rc2", "9... Kc7"], "6w/v1/6b", (False, True, None)),
        (_FULL, ["5. Ra2", "Kd7", "Rb2"], 2, ["Rc2", "9... Kc7"], "6w/v1/6b", (True, True, None)),
        (
            None,
            ["e4", "e5", "Bc4", "Bc5", "c3"],
            3,
            ["3... d6"],
            "2b/v1/2b",
            (True, True, STARTS_LATER),
        ),
        (None, ["1. e4", "e5", "Bc4", "Bc5"], 3, ["3... d6"], "2b/v1/2b", (True, True, None)),
        (None, ["e4", "e5"], 0, ["9. d4"], "1w/v1/1w", (True, False, FIRST_STARTS_LATER)),
        (ROOKS, ["Ra4", "Kg8"], 0, ["5. Ra3"], "1w/v1/1w", (True, False, COUNT_FROM_ONE)),
        (
            ROOKS,
            ["Ra4", "Kg8", "Kg2"],
            2,
            ["Kg1", "9... Kf8"],
            "2w/v1/2b",
            (True, True, COUNT_FROM_ONE),
        ),
        (
            ROOKS,
            ["23... Ra4", "Kg2", "Kg8"],
            1,
            ["Kg1", "9... Kg8"],
            "24w/v1/24b",
            (True, True, None),
        ),
    ],
)
def test_build_pgn_names_each_cause_of_a_wrong_number_where_its_condition_holds(
    start_fen: str | None,
    line: list[str],
    on: int,
    variation: list[str],
    path: str,
    causes: tuple[bool, bool, str | None],
) -> None:
    moves = move_specs(*line)
    moves[on]["variations"] = [move_specs(*variation)]
    spec: GameSpec = {"moves": moves}
    if start_fen:
        spec["start_fen"] = start_fen
    error = _one_error_of(spec)
    assert error["path"] == path
    message = error["message"]
    named, left_out, start = causes
    assert (VARIATION_WRONG in message) == named
    assert (VARIATION_RULE in message) == named
    assert (LEFT_OUT in message) == left_out
    for text in (START_FEN_WRONG, STARTS_LATER, FIRST_STARTS_LATER, COUNT_FROM_ONE):
        assert (text in message) == (text == start), text
    assert (TELL_APART in message) == (named + left_out + (start is not None) > 1)


_SPANISH = "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - {} {}"


def test_build_pgn_says_the_causes_are_told_apart_by_the_numbers_of_the_moves_before() -> None:
    # The variation belongs on b5, not on Be7: its 7. c3 is no number of 6.
    moves = move_specs("a6", "Ba4", "Nf6", "O-O", "Be7", "Re1", "b5")
    moves[4]["variations"] = [move_specs("d6", "7. c3")]
    error = _one_error_of({"start_fen": _SPANISH.format(3, 3), "moves": moves})
    assert error["path"] == "5b/v1/6w"
    assert error["message"] == (
        "the move number 7. before 'c3' is not the move's own, move 6 by White: "
        f"{VARIATION_WRONG}, or {LEFT_OUT}, or {START_FEN_WRONG}{TELL_APART}. {VARIATION_RULE}"
    )
    # With the main line numbered, changing the FEN's number instead is refused at the first move.
    numbered = move_specs("3... a6", "4. Ba4", "4... Nf6", "5. O-O", "5... Be7")
    wrong = _one_error_of({"start_fen": _SPANISH.format(3, 4), "moves": numbered})
    assert (wrong["path"], wrong["move"]) == ("4b", "3... a6")
    # With the main line numbered the start is not blamed, and the variation builds on b5.
    moves = move_specs("3... a6", "4. Ba4", "4... Nf6", "5. O-O", "5... Be7", "6. Re1", "6... b5")
    moves[4]["variations"] = [move_specs("d6", "7. c3")]
    blamed = _one_error_of({"start_fen": _SPANISH.format(3, 3), "moves": moves})
    assert VARIATION_WRONG in blamed["message"]
    assert START_FEN_WRONG not in blamed["message"]
    moves[6]["variations"], moves[4]["variations"] = moves[4]["variations"], []
    assert build_pgn({"start_fen": _SPANISH.format(3, 3), "moves": moves})["ok"] is True


def test_build_pgn_names_the_moves_before_for_a_game_with_a_move_left_out() -> None:
    # 2.Nf3 Nc6 is left out, so 3... d6 is Black's second move, not the third.
    moves = move_specs("e4", "e5", "Bc4", "Bc5", "c3", "Nf6", "d4")
    moves[3]["variations"] = [move_specs("3... d6")]
    error = _one_error_of({"moves": moves})
    assert (error["path"], error["move"]) == ("2b/v1/2b", "3... d6")
    assert error["message"] == (
        "the move number 3... before 'd6' is not the move's own, move 2 by Black: "
        f"{VARIATION_WRONG}, or {LEFT_OUT}, or {STARTS_LATER}{TELL_APART}. {VARIATION_RULE}"
    )
    # With the main line numbered, the moves left out show at 3. Bc4.
    numbered = move_specs("1. e4", "1... e5", "3. Bc4", "3... Bc5", "4. c3", "4... Nf6")
    assert _one_error_of({"moves": numbered})["move"] == "3. Bc4"


def test_build_pgn_names_a_later_start_for_a_move_no_number_before_it_agreed_with() -> None:
    error = _one_error(move_specs("Nf3", "12... Nc6"))
    assert error["message"].endswith(f": {LEFT_OUT}, or {STARTS_LATER}{TELL_APART}")


def test_build_pgn_gives_no_other_places_for_a_variation_that_carries_its_numbers() -> None:
    def line(variation: list[str]) -> list[MoveSpec]:
        moves = move_specs("e4", "e5", "Nf3")
        moves[1]["variations"] = [move_specs(*variation)]
        return moves

    plain = _one_error(line(["Nc3"]))
    assert "this line would be legal" in plain["message"]
    numbered = _one_error(line(["1... Nc3"]))
    assert (numbered["path"], numbered["move"]) == ("1b/v1/1b", "1... Nc3")
    assert "this line would be legal" not in numbered["message"]


@pytest.mark.parametrize("number", ["1.", "1"])
def test_build_pgn_says_a_placement_takes_its_side_from_the_number_when_only_the_other_plays(
    number: str,
) -> None:
    # Only Black has a rook to play Ra4, but the number marks White's move.
    spec: GameSpec = {"start_fen": BLACK_ROOK, "moves": move_specs(f"{number} Ra4")}
    error = _one_error_of(spec)
    assert (error["path"], error["move"]) == ("1w", f"{number} Ra4")
    assert error["message"] == (
        f"illegal san: 'Ra4' in {BLACK_ROOK} w - - 0 1; the move number marks White's "
        "move, and a placement alone takes its side to move from it, but only Black can play "
        "this move"
    )
    black = build_pgn({"start_fen": BLACK_ROOK, "moves": move_specs("1... Ra4")})
    assert black["ok"] is True, black["errors"]


@pytest.mark.parametrize(
    ("text", "castles"),
    [
        ("O - O", "O-O"),
        ("0 - 0", "O-O"),
        ("4. 0 - 0", "O-O"),
        ("O - O - O", "O-O-O"),
        ("0 - 0 - 0+", "O-O-O+"),
        ("O - O +", "O-O+"),
        ("O - O +!", "O-O+!"),
    ],
)
def test_build_pgn_says_to_give_castling_with_spaces_as_o_o_and_names_no_notation(
    text: str, castles: str
) -> None:
    error = _one_error(move_specs("e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", text))
    assert (error["path"], error["move"]) == ("4w", text)
    assert error["message"].endswith(f"; give castling as {castles}")
    assert "descriptive" not in error["message"]


def test_build_pgn_gives_number_errors_and_move_errors_in_the_order_of_their_paths() -> None:
    result = build_pgn({"moves": move_specs("e4", "Qh4", "3. Nf3")})
    assert [error["path"] for error in result["errors"]] == ["1b", "2w"]


def test_build_pgn_says_to_give_two_moves_in_one_san_apart() -> None:
    error = _one_error(move_specs("e4", "e5 Nf3"))
    assert (error["path"], error["move"]) == ("1b", "e5 Nf3")
    assert error["message"] == (
        "invalid san: 'e5 Nf3'; moves run together: give the moves apart, each as its own san"
    )
    numbered = _one_error(move_specs("e4", "e5", "2. Nf3 Nc6"))
    assert numbered["message"].endswith(
        "moves run together: give the moves apart, each as its own san"
    )
    assert numbered["move"] == "2. Nf3 Nc6"
    # Two moves that do not read one after the other are no such mistake.
    assert ";" not in _one_error(move_specs("e4", "e5 Nf6"))["message"]


def test_build_pgn_says_to_give_two_descriptive_moves_in_one_san_apart() -> None:
    error = _one_error(move_specs("e4", "e5", "Kt - K B 3 Kt - Q B 3"))
    assert error["message"] == (
        "invalid san: 'Kt - K B 3 Kt - Q B 3'; moves run together in descriptive notation: "
        'give the moves apart, each as its own san, with notation "descriptive"'
    )
    # Given with a comma between them, they get the same note.
    commas = _one_error(move_specs("e4", "e5", "Kt - K B 3, Kt - Q B 3"))
    assert commas["message"] == (
        "unsupported multi-leg move: 'Kt - K B 3, Kt - Q B 3'; moves run together in descriptive "
        'notation: give the moves apart, each as its own san, with notation "descriptive"'
    )


def test_build_pgn_reports_an_illegal_move_in_a_variation_and_keeps_the_main_line() -> None:
    line: list[MoveSpec] = [
        *move_specs("e4", "e5", "Nf3", "Nc6"),
        {"san": "Bb5", "variations": [move_specs("Bc4", "Qd5")]},
    ]
    result = build_pgn({"moves": line})
    assert [error["path"] for error in result["errors"]] == ["3w/v1/3b"]
    (game,) = read_games(result["pgn"])
    assert len(list(game.mainline_moves())) == 5


def test_build_pgn_numbers_paths_from_the_start_fens_move() -> None:
    result = build_pgn({"start_fen": FORK, "moves": move_specs("Nh7+", "Kh8")})
    assert result["errors"][0]["path"] == "2b"


def test_build_pgn_names_the_next_move_on_which_a_misplaced_variation_would_be_legal() -> None:
    # 2.d4 exd4, White's alternative to 2.Nf3, given on Black's 1...e5 instead.
    line: list[MoveSpec] = [
        {"san": "e4"},
        {"san": "e5", "variations": [move_specs("d4", "exd4")]},
        {"san": "Nf3"},
    ]
    result = build_pgn({"moves": line})
    assert [(e["path"], e["move"]) for e in result["errors"]] == [("1b/v1/1b", "d4")]
    message = result["errors"][0]["message"]
    assert (
        "A variation replaces the move it is given on: its first move is made instead of that "
        "move, by the same side, and both sides then move in turn." in message
    )
    assert (
        "Given on 2w Nf3 instead, this line would be legal, though legality alone does not say "
        "the book means it there" in message
    )
    assert "1w e4" not in message  # on 1.e4 it would be 1.d4 exd4, which is not legal


def test_build_pgn_names_no_move_before_on_which_a_misplaced_variation_would_be_legal() -> None:
    # 1...e6, Black's alternative to 1...e5, given on White's 2.Nf3 instead: legal only in place
    # of 1...e5, the move before, which no error names.
    line: list[MoveSpec] = [
        *move_specs("e4", "e5"),
        {"san": "Nf3", "variations": [move_specs("e6")]},
    ]
    result = build_pgn({"moves": line})
    assert [(e["path"], e["move"]) for e in result["errors"]] == [("2w/v1/2w", "e6")]
    assert result["errors"][0]["message"] == (
        "illegal san: 'e6' in rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
    )


def test_build_pgn_names_only_the_next_move_where_the_move_before_would_fit_too() -> None:
    # 2...Nf6, Black's alternative to 2...Nc6, given on White's 2.Nf3 instead: legal in place of
    # 1...e5 as well, and in place of 2...Nc6, the next move, which alone is named.
    line: list[MoveSpec] = [
        *move_specs("e4", "e5"),
        {"san": "Nf3", "variations": [move_specs("Nf6")]},
        {"san": "Nc6"},
    ]
    message = build_pgn({"moves": line})["errors"][0]["message"]
    assert message.endswith(
        "Given on 2b Nc6 instead, this line would be legal, though legality alone does not say "
        "the book means it there"
    )


def test_build_pgn_names_the_move_for_a_capturing_variation_given_one_move_early() -> None:
    # 3...Bxc5 4.Nc3, Black's alternative to 3...Bb7, given on White's 3.Bc5 instead, where
    # python-chess would read Bxc5 as 3.Bc5 itself and the line would fail only at 4.Nc3.
    line: list[MoveSpec] = [
        *move_specs("b3", "e6", "Ba3", "b6"),
        {"san": "Bc5", "variations": [move_specs("Bxc5", "Nc3")]},
        {"san": "Bb7"},
    ]
    result = build_pgn({"moves": line})
    assert [(e["path"], e["move"]) for e in result["errors"]] == [("3w/v1/3w", "Bxc5")]
    assert "Given on 3b Bb7 instead, this line would be legal" in result["errors"][0]["message"]


def test_build_pgn_names_a_move_for_a_variation_that_fails_after_its_first_move() -> None:
    # 3...Nd4 4.Nxd4 exd4, Black's alternative to 3...Bc5, given on White's 3.Bc4 instead: there
    # Nd4 is White's knight move, and the line fails only at exd4.
    line: list[MoveSpec] = [
        *move_specs("e4", "e5", "Nf3", "Nc6"),
        {"san": "Bc4", "variations": [move_specs("Nd4", "Nxd4", "exd4")]},
        {"san": "Bc5"},
    ]
    result = build_pgn({"moves": line})
    assert [(e["path"], e["move"]) for e in result["errors"]] == [("3w/v1/4w", "exd4")]
    assert "Given on 3b Bc5 instead, this line would be legal" in result["errors"][0]["message"]


def test_build_pgn_names_no_move_for_a_variation_when_no_nearby_move_fits() -> None:
    line: list[MoveSpec] = [
        {"san": "e4"},
        {"san": "e5", "variations": [move_specs("Ke3")]},
        {"san": "Nf3"},
    ]
    message = build_pgn({"moves": line})["errors"][0]["message"]
    assert "Given on" not in message


def test_build_pgn_names_no_move_for_a_later_failure_when_no_nearby_move_fits() -> None:
    # A mistyped second move, legal on no move nearby: 3.d4 exd5 on 3.Bc4.
    line: list[MoveSpec] = [
        *move_specs("e4", "e5", "Nf3", "Nc6"),
        {"san": "Bc4", "variations": [move_specs("d4", "exd5")]},
        {"san": "Bc5"},
    ]
    result = build_pgn({"moves": line})
    assert [(e["path"], e["move"]) for e in result["errors"]] == [("3w/v1/3b", "exd5")]
    assert "Given on" not in result["errors"][0]["message"]


def test_build_pgn_saves_a_named_game_and_gives_its_outline_not_its_pgn(store: str) -> None:
    spec: GameSpec = {
        "comment": "A hint about the position.",
        "moves": [{"san": "e4", "comment": "The best move by test, they say."}, {"san": "e5"}],
    }
    result = build_pgn(spec, name="g", store=store)
    assert "pgn" not in result
    assert (result["ok"], result["saved"], result["replaced"]) == (True, "g", False)
    assert result["outline"] == (
        "{ A hint about the position. } 1. e4 { The best move by test,… } 1... e5 *"
    )
    assert movetext((Path(store) / "g.pgn").read_text()) == (
        "{ A hint about the position. } 1. e4 { The best move by test, they say. } 1... e5 *"
    )


def test_build_pgn_replaces_a_game_saved_under_the_same_name(store: str) -> None:
    build_pgn({"moves": move_specs("e4")}, name="g", store=store)
    result = build_pgn({"moves": move_specs("d4")}, name="g", store=store)
    assert result["replaced"] is True
    assert "1. d4 *" in (Path(store) / "g.pgn").read_text()


def test_build_pgn_saves_nothing_when_a_move_is_illegal(store: str) -> None:
    build_pgn({"moves": move_specs("e4")}, name="g", store=store)
    result = build_pgn({"moves": move_specs("e5")}, name="g", store=store)
    assert (result["ok"], result["saved"]) == (False, None)
    assert result["errors"]
    assert "1. e4 *" in (Path(store) / "g.pgn").read_text()


@pytest.mark.parametrize("name", ["../out", "a/b", "x" * 41])
def test_build_pgn_refuses_a_name_that_is_not_a_plain_name(store: str, name: str) -> None:
    with pytest.raises(ValueError, match="a game's name"):
        build_pgn({"moves": move_specs("e4")}, name=name, store=store)


def test_build_pgn_reads_a_figurine_in_a_variation_or_comment_as_the_main_line_reads_it() -> None:
    # Alone, 2.[aaaaaa]e2 could be a bishop, king, knight or queen; the main line makes it a knight.
    spec: GameSpec = {
        "moves": [
            {"san": "e4"},
            {"san": "e5"},
            {
                "san": "[aaaaaa]f3",
                "comment": "Better than 2 [aaaaaa]e2, which blocks the bishop.",
                "variations": [move_specs("[aaaaaa]e2")],
            },
            {"san": "[picture 7: aaaaaa] c6"},
        ]
    }
    result = build_pgn(spec)
    assert result["ok"] is True, result["errors"]
    assert result["pictures"] == {"aaaaaa": "N"}
    assert movetext(result["pgn"]) == (
        "1. e4 e5 2. Nf3 { Better than 2 Ne2, which blocks the bishop. } ( 2. Ne2 ) 2... Nc6 *"
    )


def test_build_pgn_reads_figurines_as_far_as_a_line_is_legal_and_reports_where_it_is_not() -> None:
    # 3.e5 is not legal. As a queen, [aaaaaa] stops the line sooner, at 2...Qc6.
    result = build_pgn({"moves": move_specs("e4", "e5", "[aaaaaa]f3", "[aaaaaa]c6", "e5")})
    assert result["ok"] is False
    assert [(e["path"], e["move"]) for e in result["errors"]] == [("3w", "e5")]
    assert "2. Nf3 Nc6" in result["pgn"]
    assert result["pictures"] == {"aaaaaa": "N"}


def test_build_pgn_joins_a_figurine_in_a_comment_to_its_square_on_the_same_line() -> None:
    # In a comment, blanks join the figurine to its square but a line break does not, as it does
    # in a typed move: a comment's lines are joined where the book sets them.
    comment = "Or 2 [picture 2: aaaaaa]  f3, developing the [aaaaaa] by a move."
    moves: list[MoveSpec] = [
        {"san": "e4"},
        {"san": "e5", "comment": comment},
        *move_specs("[aaaaaa]f3", "[aaaaaa]c6"),
    ]
    result = build_pgn({"moves": moves})
    assert result["ok"] is True, result["errors"]
    assert "{ Or 2 Nf3, developing the N by a move. }" in movetext(result["pgn"])


def test_build_pgn_reports_a_figurine_in_a_comment_that_no_move_reads() -> None:
    result = build_pgn({"moves": [{"san": "e4", "comment": "Not 1 [cccccc]h5 at once."}]})
    assert result["ok"] is False
    assert [(e["path"], e["move"]) for e in result["errors"]] == [("1w", "e4")]
    assert "cccccc" in result["errors"][0]["message"]


def test_build_pgn_gives_the_move_as_given_in_the_error_of_a_figurine_no_move_reads() -> None:
    result = build_pgn({"moves": [{"san": "1. e4", "comment": "Not 1 [cccccc]h5 at once."}]})
    assert [(e["path"], e["move"]) for e in result["errors"]] == [("1w", "1. e4")]


@pytest.mark.parametrize(
    ("sans", "path", "says"),
    [
        (("e4", "e5", "[cccccc]e2"), "2w", "could be B, K, N or Q"),
        (("e4", "[cccccc]e5"), "1b", "no piece"),
    ],
)
def test_build_pgn_names_the_pieces_a_figurine_could_be_or_says_none_fits(
    sans: tuple[str, ...], path: str, says: str
) -> None:
    result = build_pgn({"moves": move_specs(*sans)})
    assert [(e["path"], e["move"]) for e in result["errors"]] == [(path, sans[-1])]
    assert says in result["errors"][0]["message"]


def test_build_pgn_says_where_a_line_stops_when_a_figurine_is_left_open() -> None:
    result = build_pgn({"moves": move_specs("e4", "e5", "[aaaaaa]f3", "d6", "d5")})
    assert [(e["path"], e["move"]) for e in result["errors"]] == [("2w", "[aaaaaa]f3")]
    assert "3w, 'd5'" in result["errors"][0]["message"]


def test_a_figurine_read_in_a_saved_game_keeps_its_piece_in_later_calls(
    store: str, figurines: str
) -> None:
    moves = move_specs("e4", "e5", "[aaaaaa]f3", "[aaaaaa]c6")
    build_pgn({"moves": moves}, name="g", store=store, figurines=figurines)
    # Alone, 2.[aaaaaa]e2 could be a bishop, king, knight or queen.
    later = validate_moves("start", "1 e4 e5 2 [aaaaaa]e2", figurines=figurines)
    assert later["ok"] is True, later["error"]
    assert later["plies"][-1]["san"] == "Ne2"
    alone = move_specs("e4", "e5", "[aaaaaa]e2")
    assert build_pgn({"moves": alone}, name="h", store=store, figurines=figurines)["ok"] is True


def test_a_figurine_read_in_a_game_not_saved_keeps_no_piece(store: str, figurines: str) -> None:
    moves = move_specs("e4", "e5", "[aaaaaa]f3", "[aaaaaa]c6", "e5")
    # 3.e5 is not legal, so g is not saved.
    build_pgn({"moves": moves}, name="g", store=store, figurines=figurines)
    build_pgn({"moves": moves[:4]}, figurines=figurines)
    later = validate_moves("start", "1 e4 e5 2 [aaaaaa]e2", figurines=figurines)
    assert "could be B, K, N or Q" in later["error"]["message"]


def test_saving_a_game_again_reads_its_figurines_afresh(store: str, figurines: str) -> None:
    # The first save mistypes the square: only a queen goes to h5.
    first = move_specs("e4", "e5", "[bbbbbb]h5")
    saved = build_pgn({"moves": first}, name="g", store=store, figurines=figurines)
    assert saved["pictures"] == {"bbbbbb": "Q"}
    again = move_specs("e4", "e5", "[bbbbbb]f3", "[cccccc]c6", "[bbbbbb]xe5")
    result = build_pgn({"moves": again}, name="g", store=store, figurines=figurines)
    assert result["ok"] is True, result["errors"]
    assert result["pictures"] == {"bbbbbb": "N", "cccccc": "N"}


def test_figurines_read_in_two_saved_games_both_hold_later(store: str, figurines: str) -> None:
    a = move_specs("e4", "e5", "[aaaaaa]f3", "[aaaaaa]c6")
    b = move_specs("e4", "e5", "[bbbbbb]c4")
    build_pgn({"moves": a}, name="a", store=store, figurines=figurines)
    build_pgn({"moves": b}, name="b", store=store, figurines=figurines)
    # Alone, 2.[bbbbbb]e2 and 2...[aaaaaa]e7 could each be a bishop, king, knight or queen.
    later = validate_moves("start", "1 e4 e5 2 [bbbbbb]e2 [aaaaaa]e7", figurines=figurines)
    assert later["ok"] is True, later["error"]
    assert [p["san"] for p in later["plies"]][2:] == ["Be2", "Ne7"]
