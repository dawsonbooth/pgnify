"""A refusal of a castling names the castling on the other side where that is legal."""

from typing import Any

import pytest
from support import VARIATION_RULE, move_specs

from pgnify.chess_tools import GameSpec, MoveSpec, build_pgn, validate_moves

# White to move, each side with both rooks and its king at home. A knight on g1 blocks White's
# kingside castling, one on b1 its queenside castling.
QUEENSIDE_ONLY = "r3k2r/8/8/8/8/8/8/R3K1NR w KQkq - 0 1"
KINGSIDE_ONLY = "r3k2r/8/8/8/8/8/8/RN2K2R w KQkq - 0 1"
NEITHER = "r3k2r/8/8/8/8/8/8/RN2K1NR w KQkq - 0 1"
BOTH = "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"
# Black's knight on g8 blocks Black's kingside castling; White's knight on g1 can move away.
BLACK_QUEENSIDE_ONLY = "r3k1nr/8/8/8/8/8/8/R3K1NR w KQkq - 0 1"
DESCRIPTIVE = "descriptive"

SAN_REFUSED = [
    (QUEENSIDE_ONLY, "O-O", "O-O-O"),
    (QUEENSIDE_ONLY, "0-0", "O-O-O"),
    (QUEENSIDE_ONLY, "O-O+", "O-O-O"),
    (QUEENSIDE_ONLY, "O-O!", "O-O-O"),
    (KINGSIDE_ONLY, "O-O-O", "O-O"),
    (KINGSIDE_ONLY, "0-0-0", "O-O"),
]
DESCRIPTIVE_REFUSED = [
    (QUEENSIDE_ONLY, "O - O", "O-O-O"),
    (QUEENSIDE_ONLY, "0 - 0", "O-O-O"),
    (QUEENSIDE_ONLY, "O - O ch", "O-O-O"),
    (QUEENSIDE_ONLY, "Castles K", "O-O-O"),
    (QUEENSIDE_ONLY, "Castles KR", "O-O-O"),
    (KINGSIDE_ONLY, "O - O - O", "O-O"),
    (KINGSIDE_ONLY, "0 - 0 - 0", "O-O"),
    (KINGSIDE_ONLY, "Castles Q", "O-O"),
]


def _says(other: str) -> str:
    return (
        f"; castling on the other side, {other}, is legal here, though legality alone does not "
        "say the book means it"
    )


def _line_error(fen: str, moves: list[MoveSpec], notation: str | None = None) -> dict[str, Any]:
    spec: GameSpec = {"start_fen": fen, "moves": moves}
    result = build_pgn(spec, notation=notation)
    assert result["ok"] is False
    (error,) = result["errors"]
    return error


def _validate_error(
    fen: str, moves: list[str], notation: str | None = None, index: int = 0
) -> dict[str, Any]:
    result = validate_moves(fen, moves, notation=notation)
    assert result["ok"] is False
    assert result["error"]["index"] == index
    return result["error"]


@pytest.mark.parametrize(("fen", "given", "other"), SAN_REFUSED)
def test_build_pgn_names_the_other_castling_for_a_castling_in_san_that_is_refused(
    fen: str, given: str, other: str
) -> None:
    error = _line_error(fen, move_specs(given))
    assert error["message"].startswith("illegal san: ")
    assert error["message"].endswith(f" 0 1{_says(other)}")


@pytest.mark.parametrize(("fen", "given", "other"), DESCRIPTIVE_REFUSED)
def test_build_pgn_names_the_other_castling_for_a_castling_in_descriptive_that_is_refused(
    fen: str, given: str, other: str
) -> None:
    error = _line_error(fen, move_specs(given), DESCRIPTIVE)
    assert error["message"] == f"no legal move fits{_says(other)}"


def test_build_pgn_names_the_other_castling_on_a_main_line_move() -> None:
    # Black's rook move on the way takes away Black's queenside castling, not White's.
    moves = move_specs("Rh2", "Rb8", "O-O")
    for notation, castle in ((None, "O-O"), (DESCRIPTIVE, "O - O")):
        moves[2] = {"san": castle}
        error = _line_error(QUEENSIDE_ONLY, moves, notation)
        assert (error["path"], error["move"]) == ("2w", castle)
        assert error["message"].endswith(_says("O-O-O"))


@pytest.mark.parametrize(
    ("notation", "castle", "message"),
    [
        (None, "O-O", "illegal san: 'O-O' in "),
        (DESCRIPTIVE, "O - O", "no legal move fits"),
    ],
)
def test_build_pgn_names_the_other_castling_for_a_variations_first_move(
    notation: str | None, castle: str, message: str
) -> None:
    line: list[MoveSpec] = [{"san": "Rh2", "variations": [move_specs(castle)]}]
    error = _line_error(QUEENSIDE_ONLY, line, notation)
    assert (error["path"], error["move"]) == ("1w/v1/1w", castle)
    assert error["message"].startswith(message)
    assert error["message"].endswith(_says("O-O-O") + (f". {VARIATION_RULE}" if notation else ""))


def test_build_pgn_names_the_other_castling_for_a_variations_later_move() -> None:
    line: list[MoveSpec] = [{"san": "Kd2", "variations": [move_specs("Rh2", "Rb8", "O-O")]}]
    error = _line_error(QUEENSIDE_ONLY, line)
    assert (error["path"], error["move"]) == ("1w/v1/2w", "O-O")
    assert error["message"].endswith(_says("O-O-O"))


@pytest.mark.parametrize(
    ("notation", "castle", "moves", "read_as"),
    [
        (None, "O-O", ("Nf3", "Nf6", "Ke2"), ""),
        (DESCRIPTIVE, "O - O", ("Kt - K B 3", "Kt - K B 3", "K - K 2"), " and read as O-O"),
    ],
)
def test_build_pgn_says_both_the_other_castling_and_the_place_for_a_misplaced_variation(
    notation: str | None, castle: str, moves: tuple[str, str, str], read_as: str
) -> None:
    # White's castling, given on Black's 1...Nf6 as its alternative: Black's kingside castling is
    # blocked and the queenside one is legal there, and White's would be legal in place of 2.Ke2.
    first, second, third = moves
    line: list[MoveSpec] = [
        {"san": first},
        {"san": second, "variations": [move_specs(castle)]},
        {"san": third},
    ]
    error = _line_error(BLACK_QUEENSIDE_ONLY, line, notation)
    assert error["path"] == "1b/v1/1b"
    assert error["message"].endswith(
        f"{_says('O-O-O')}. {VARIATION_RULE} Given on 2w {third} instead, this line would be "
        f"legal{read_as}, though legality alone does not say the book means it there"
    )


@pytest.mark.parametrize("notation", [None, DESCRIPTIVE])
def test_build_pgn_names_no_castling_when_neither_castling_is_legal(notation: str | None) -> None:
    for castle in ("O-O", "O-O-O"):
        given = castle.replace("-", " - ") if notation else castle
        error = _line_error(NEITHER, move_specs(given), notation)
        assert "castling on the other side" not in error["message"]
        if notation:
            assert error["message"] == "no legal move fits"
        else:
            assert error["message"].startswith("illegal san: ")
            assert error["message"].endswith(" 0 1")


def test_build_pgn_adds_nothing_to_a_castling_that_is_legal_or_refused_for_a_mark() -> None:
    assert build_pgn({"start_fen": BOTH, "moves": move_specs("O-O")})["ok"] is True
    assert build_pgn({"start_fen": BOTH, "moves": move_specs("O - O")}, notation=DESCRIPTIVE)["ok"]
    # O-O is legal here, so its refusal for a wrong mark has no other castling to name.
    error = _line_error(BOTH, move_specs("O-O+"))
    assert error["message"].startswith("'O-O+' marks check, but the move gives no check")
    assert "castling on the other side" not in error["message"]


def test_build_pgn_names_no_castling_for_a_move_that_is_no_castling() -> None:
    error = _line_error(QUEENSIDE_ONLY, move_specs("Rc3"))
    assert error["message"].startswith("illegal san: ")
    assert error["message"].endswith(" 0 1")
    error = _line_error(QUEENSIDE_ONLY, move_specs("R - Q 3"), DESCRIPTIVE)
    assert error["message"] == "no legal move fits"
    # Castles with no wing fits either castling, so it is refused only where neither is legal.
    assert _line_error(NEITHER, move_specs("Castles"), DESCRIPTIVE)["message"] == (
        "no legal move fits"
    )


@pytest.mark.parametrize(("fen", "given", "other"), SAN_REFUSED)
def test_validate_moves_names_the_other_castling_for_a_castling_in_san_that_is_refused(
    fen: str, given: str, other: str
) -> None:
    error = _validate_error(fen, [given])
    assert error["message"].startswith("illegal san: ")
    assert error["message"].endswith(f" 0 1{_says(other)}")
    # The same text in a string of movetext.
    result = validate_moves(fen, f"1. {given}")
    assert result["error"]["message"].endswith(f" 0 1{_says(other)}")


def test_validate_moves_names_the_other_castling_on_a_later_move_in_san() -> None:
    error = _validate_error(QUEENSIDE_ONLY, ["Rh2", "Rb8", "O-O"], index=2)
    assert error["message"].endswith(_says("O-O-O"))


@pytest.mark.parametrize(("fen", "given", "other"), DESCRIPTIVE_REFUSED)
def test_validate_moves_names_the_other_castling_for_a_castling_in_descriptive_that_is_refused(
    fen: str, given: str, other: str
) -> None:
    error = _validate_error(fen, [given], DESCRIPTIVE)
    assert error["message"] == f"no legal move fits{_says(other)}"
    # With its number, as an item of a list and in a string.
    error = _validate_error(fen, [f"1. {given}"], DESCRIPTIVE)
    assert error["message"] == f"no legal move fits{_says(other)}"
    result = validate_moves(fen, f"1. {given}", notation=DESCRIPTIVE)
    assert result["error"]["message"] == f"no legal move fits{_says(other)}"


def test_validate_moves_names_the_other_castling_on_a_later_move_in_descriptive() -> None:
    error = _validate_error(
        QUEENSIDE_ONLY, ["K R - K R 2", "Q R - Q Kt 1", "O - O"], DESCRIPTIVE, index=2
    )
    assert error["message"] == f"no legal move fits{_says('O-O-O')}"


@pytest.mark.parametrize("notation", [None, DESCRIPTIVE])
def test_validate_moves_names_no_castling_when_neither_castling_is_legal(
    notation: str | None,
) -> None:
    for castle in ("O-O", "O-O-O"):
        given = castle.replace("-", " - ") if notation else castle
        error = _validate_error(NEITHER, [given], notation)
        assert "castling on the other side" not in error["message"]
        if notation:
            assert error["message"] == "no legal move fits"


def test_validate_moves_adds_nothing_to_a_castling_that_is_legal_or_refused_for_a_mark() -> None:
    assert validate_moves(BOTH, ["O-O"])["ok"] is True
    assert validate_moves(BOTH, ["O - O"], notation=DESCRIPTIVE)["ok"] is True
    error = _validate_error(BOTH, ["O-O+"])
    assert error["message"].startswith("'O-O+' marks check, but the move gives no check")
    assert "castling on the other side" not in error["message"]


def test_validate_moves_gives_no_other_castling_for_a_castling_given_with_spaces_in_san() -> None:
    # It is no SAN to refuse as illegal: its form note answers it.
    error = _validate_error(QUEENSIDE_ONLY, ["O - O"])
    assert error["message"].endswith("; give castling as O-O")
    assert "castling on the other side" not in error["message"]


def test_validate_moves_names_the_other_castling_for_san_given_with_notation() -> None:
    # An item in SAN is read as SAN, and refused as SAN is.
    error = _validate_error(QUEENSIDE_ONLY, ["O-O"], DESCRIPTIVE)
    assert error["message"] == f"illegal san: 'O-O' in {QUEENSIDE_ONLY}{_says('O-O-O')}"


@pytest.mark.parametrize(
    ("notation", "given"),
    [(None, "1... O-O"), (DESCRIPTIVE, "1... O - O"), (DESCRIPTIVE, "1... O-O")],
)
def test_validate_moves_gives_no_other_castling_for_a_number_that_marks_the_other_side(
    notation: str | None, given: str
) -> None:
    # White is to move, and a move number marks Black's: Black's castling is legal, White's
    # kingside castling is not. The refusal is of the number, so it names no castling.
    for moves in ([given], given):
        result = validate_moves(QUEENSIDE_ONLY, moves, notation=notation)
        assert result["ok"] is False
        assert "marks" in result["error"]["message"]
        assert "castling on the other side" not in result["error"]["message"]
