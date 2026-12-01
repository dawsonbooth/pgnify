"""Tests of notation "descriptive" in validate_moves and build_pgn: the moves a book prints in
English descriptive notation are read as the one legal move each means, and everything after the
reading holds SAN."""

import json
from pathlib import Path
from typing import Any

import chess
import pytest
from support import BLACK_FORK, BLACK_ROOK, ROOKS, write_text_epub

from pgnify import chess_tools, copies
from pgnify.chess_tools import build_pgn, read_games, validate_moves

DESCRIPTIVE = "descriptive"
# 1.e4 e5 2.Nf3 Nc6 3.Bb5, as a book prints it.
RUY = ["P - K 4", "P - K 4", "Kt - K B 3", "Kt - Q B 3", "B - Kt 5"]
RUY_SAN = ["e4", "e5", "Nf3", "Nc6", "Bb5"]
# Ten plies after which the knights have swapped wings: White's knight from b1 stands on g5 and
# the one from g1 on d4, so "K Kt" names the g1 knight where the game began and the g5 knight
# where it stands now.
SWAP = [
    "Kt - Q B 3",
    "P - Q R 3",
    "Kt - K 4",
    "P - Q R 4",
    "Kt - K Kt 5",
    "P - Q R 5",
    "K Kt - B 3",
    "P - Q Kt 3",
    "K Kt - Q 4",
    "P - Q Kt 4",
]
SWAP_SAN = ["Nc3", "a6", "Ne4", "a5", "Ng5", "a4", "N1f3", "b6", "Nd4", "b5"]


def _sans(pgn: str) -> list[str]:
    (game,) = read_games(pgn)
    board, sans = game.board(), []
    for node in game.mainline():
        sans.append(board.san(node.move))
        board.push(node.move)
    return sans


def _plies(result: dict[str, Any]) -> list[str]:
    return [ply["san"] for ply in result["plies"]]


def test_notation_other_than_descriptive_is_an_error_naming_both_ways() -> None:
    for call in (
        lambda: validate_moves("start", ["e4"], notation="algebraic"),
        lambda: build_pgn({"moves": [{"san": "e4"}]}, notation="algebraic"),
        lambda: copies.build_pgn({"moves": [{"san": "e4"}]}, notation=""),
    ):
        with pytest.raises(
            ValueError, match=r"notation must be \"descriptive\", or left out for SAN"
        ):
            call()


def test_a_game_built_with_notation_holds_sans_in_its_pgn_and_its_saved_record(
    tmp_path: Path,
) -> None:
    store = str(tmp_path / "games")
    result = build_pgn({"moves": [{"san": text} for text in RUY]}, "g", store, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert _sans((Path(store) / "g.pgn").read_text()) == RUY_SAN
    record = json.loads((Path(store) / "g.spec.json").read_text())
    assert [move["san"] for move in record["spec"]["moves"]] == RUY_SAN


def test_a_part_of_a_descriptive_game_is_read_on_the_board_after_the_saved_move(
    tmp_path: Path,
) -> None:
    store = str(tmp_path / "games")
    first = build_pgn(
        {"moves": [{"san": text} for text in RUY[:2]]}, "g", store, notation=DESCRIPTIVE
    )
    assert first["ok"] is True, first["errors"]
    # "Kt - K B 3" is Nf3 for White after 1.e4 e5, and the part's own next move is read after it.
    part: Any = {"moves": [{"san": text} for text in RUY[2:]]}
    result = build_pgn(part, "g", store, after="1b", notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert _sans((Path(store) / "g.pgn").read_text()) == RUY_SAN


def test_a_move_the_book_prints_is_read_in_its_position_with_its_marks_as_a_nag() -> None:
    spec: Any = {"moves": [{"san": "P - K 4 !"}, {"san": "P - K 4 ?!"}, {"san": "Kt - K B 3"}]}
    result = build_pgn(spec, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    (game,) = read_games(result["pgn"])
    first = game.next()
    assert first is not None and first.nags == {1}
    second = first.next()
    assert second is not None and second.nags == {6}
    assert "readings" not in result


def test_a_move_with_an_annotation_that_has_no_nag_is_an_error() -> None:
    result = build_pgn({"moves": [{"san": "P - K 4 !!!"}]}, notation=DESCRIPTIVE)
    assert result["ok"] is False
    assert result["errors"][0]["path"] == "1w"
    assert "!!!" in result["errors"][0]["message"]


def test_the_variations_of_a_descriptive_game_are_read_from_the_position_before_the_move() -> None:
    spec: Any = {
        "moves": [
            {"san": "P - K 4"},
            {"san": "P - K 4"},
            {
                "san": "Kt - K B 3",
                "variations": [
                    [{"san": "P - K B 4"}, {"san": "P x P", "variations": [[{"san": "P - Q 4"}]]}]
                ],
            },
        ]
    }
    result = build_pgn(spec, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert " ".join(result["pgn"].split("\n\n")[1].split()) == (
        "1. e4 e5 2. Nf3 ( 2. f4 exf4 ( 2... d5 ) ) *"
    )


def test_a_move_that_reads_with_notes_is_listed_by_path_with_what_it_was_read_from() -> None:
    spec: Any = {"moves": [{"san": "P - K 4 ch"}, {"san": "P K 4"}]}
    result = build_pgn(spec, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert result["readings"] == [
        {
            "path": "1w",
            "printed": "P - K 4 ch",
            "san": "e4",
            "notes": ["printed with check, but the move gives none"],
        },
        {
            "path": "1b",
            "printed": "P K 4",
            "san": "e5",
            "notes": ["printed without the hyphen between the piece and its square"],
        },
    ]


def test_a_move_that_does_not_read_is_an_error_with_its_path_text_why_and_legal_moves() -> None:
    spec: Any = {"moves": [{"san": "P - K 4"}, {"san": "P - K 9"}, {"san": "Kt - K B 3"}]}
    result = build_pgn(spec, notation=DESCRIPTIVE)
    assert result["ok"] is False
    (error,) = result["errors"]
    assert (error["path"], error["move"]) == ("1b", "P - K 9")
    assert error["message"].startswith("not a move in English descriptive notation")
    assert "e5" in error["legal_moves"]
    assert " ".join(result["pgn"].split("\n\n")[1].split()) == "1. e4 *"


def test_a_move_that_could_be_more_than_one_names_its_candidates_in_san() -> None:
    # Either knight can go to a bishop's file.
    result = build_pgn({"moves": [{"san": "Kt - B 3"}]}, notation=DESCRIPTIVE)
    assert result["ok"] is False
    (error,) = result["errors"]
    assert (error["path"], error["move"]) == ("1w", "Kt - B 3")
    assert error["candidates"] == ["Nc3", "Nf3"]
    assert "more than one legal move fits" in error["message"]
    assert error["message"].endswith("; give the move meant in SAN")


def test_a_move_given_as_its_san_is_read_as_san_before_it_is_read_as_printed() -> None:
    # Read as printed, "O-O+" would be castling with a check mark the move does not give, and
    # read with a note; as SAN it is refused for that mark, as it is without notation.
    fen = "4k3/8/8/8/8/8/8/4K2R w K - 0 1"
    spec: Any = {"start_fen": fen, "moves": [{"san": "O-O+"}]}
    refused = build_pgn(spec, notation=DESCRIPTIVE)
    assert refused["ok"] is False
    assert refused == build_pgn(spec)
    printed: Any = {"start_fen": fen, "moves": [{"san": "Castles ch"}]}
    result = build_pgn(printed, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert result["readings"] == [
        {
            "path": "1w",
            "printed": "Castles ch",
            "san": "O-O",
            "notes": ["printed with check, but the move gives none"],
        }
    ]
    mixed = build_pgn({"moves": [{"san": "Nf3"}, {"san": "P - K 4"}]}, notation=DESCRIPTIVE)
    assert _sans(mixed["pgn"]) == ["Nf3", "e5"] and "readings" not in mixed


def test_a_move_the_book_leaves_open_is_given_as_its_san_in_a_game_of_descriptive_moves() -> None:
    open_move: Any = {"moves": [{"san": "Kt - B 3"}, {"san": "P - Q 4"}]}
    refused = build_pgn(open_move, notation=DESCRIPTIVE)
    assert refused["ok"] is False and refused["errors"][0]["candidates"] == ["Nc3", "Nf3"]
    given = build_pgn({"moves": [{"san": "Nc3"}, {"san": "P - Q 4"}]}, notation=DESCRIPTIVE)
    assert given["ok"] is True, given["errors"]
    assert _sans(given["pgn"]) == ["Nc3", "d5"]


def test_a_move_with_the_shape_of_san_that_is_not_legal_is_refused_as_san_refuses_it() -> None:
    for san in ("Nxf3", "Qh5", "Nf3+", "e5"):
        spec: Any = {"moves": [{"san": san}]}
        assert build_pgn(spec, notation=DESCRIPTIVE) == build_pgn(spec), san


def test_a_picture_in_a_descriptive_move_is_an_error_even_where_it_could_be_san() -> None:
    result = build_pgn({"moves": [{"san": "[aaaaaa]f3"}]}, notation=DESCRIPTIVE)
    assert result["ok"] is False
    assert result["errors"][0]["path"] == "1w"
    assert (
        "picture cannot stand in a move in descriptive notation" in result["errors"][0]["message"]
    )
    checked = validate_moves("start", ["[aaaaaa]f3"], notation=DESCRIPTIVE)
    assert checked["ok"] is False and checked["error"]["index"] == 0
    assert "picture cannot stand" in checked["error"]["message"]


def test_cells_the_layout_ran_together_are_read_by_validate_moves_and_refused_by_build_pgn() -> (
    None
):
    checked = validate_moves("start", ["1. P - K 4 P - Q 4", "2. P x PQ x P"], notation=DESCRIPTIVE)
    assert checked["ok"] is True, checked["error"]
    assert _plies(checked) == ["e4", "d5", "exd5", "Qxd5"]
    # build_pgn's san is one move: two moves are an error that says to give them apart.
    moves: Any = [{"san": "P - K 4"}, {"san": "P - Q 4"}, {"san": "P x PQ x P"}]
    built = build_pgn({"moves": moves}, notation=DESCRIPTIVE)
    assert built["ok"] is False
    (error,) = built["errors"]
    assert (error["path"], error["move"]) == ("2w", "P x PQ x P")
    assert error["message"] == "moves run together: give the moves apart, each as its own san"


def test_a_variation_of_a_part_that_does_not_read_is_numbered_by_the_parts_own_order(
    tmp_path: Path,
) -> None:
    store = str(tmp_path / "games")
    build_pgn({"moves": [{"san": t} for t in RUY]}, "g", store, notation=DESCRIPTIVE)
    part: Any = {"moves": [{"san": "Kt - K B 3", "variations": [[{"san": "P - K B 9"}]]}]}
    result = build_pgn(part, "g", store, after="1b", notation=DESCRIPTIVE)
    (error,) = result["errors"]
    assert error["path"] == "2w/v1/2w"
    assert error["message"].endswith(
        "(the v numbers in this path count the part's own variations, not the game's)"
    )


# validate_moves


def test_validate_moves_reads_a_list_item_by_item_and_gives_what_it_read_from() -> None:
    result = validate_moves("start", RUY, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["error"]
    assert _plies(result) == RUY_SAN
    assert [ply["printed"] for ply in result["plies"]] == RUY
    assert all(ply["notes"] == [] for ply in result["plies"])
    ruy = "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3"
    assert result["final_fen"] == ruy


def test_build_pgn_reads_a_printed_move_that_begins_with_its_number() -> None:
    numbered = ["1. P - K 4", "1... P - K 4", "2. Kt - K B 3", "2... Kt - Q B 3", "3. B - Kt 5"]
    result = build_pgn({"moves": [{"san": text} for text in numbered]}, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert _sans(result["pgn"]) == RUY_SAN
    wrong = build_pgn({"moves": [{"san": "1... P - K 4"}]}, notation=DESCRIPTIVE)
    (error,) = wrong["errors"]
    assert (error["path"], error["move"]) == ("1w", "1... P - K 4")
    assert error["message"] == (
        "the move number 1... before 'P - K 4' marks Black's move, as a run of periods or \"…\" "
        "does, and the move's own is move 1 by White: moves before it may be left out, or the "
        "game starts from a later position, which start_fen gives"
    )


def test_validate_moves_without_notation_says_when_a_row_item_reads_as_descriptive() -> None:
    result = validate_moves("start", ["1. e4", "1... e5", "2. Kt - K B 3 Kt - Q B 3"])
    assert result["error"]["message"] == (
        "invalid san: 'Kt'; '2. Kt - K B 3 Kt - Q B 3' reads as descriptive notation, as Nf3 "
        'Nc6: give notation "descriptive", or give Nf3 Nc6'
    )


def test_build_pgn_with_notation_reads_a_number_that_marks_black_however_it_is_printed() -> None:
    for printed in ("1... P - K 4", "1. ........ P - K 4", "1. . . P - K 4", "1 \u2026 P - K 4"):
        result = build_pgn({"moves": [{"san": "P - K 4"}, {"san": printed}]}, notation=DESCRIPTIVE)
        assert result["ok"] is True, (printed, result["errors"])
        assert _sans(result["pgn"]) == ["e4", "e5"]
    # From move 7, Black's knight takes the knight on e4.
    fen = "4k3/8/5n2/8/4N3/8/8/4K3 b - - 0 7"
    for printed in ("7. ........ Kt \u00d7 Kt", "7 \u2026 Kt x Kt"):
        result = build_pgn({"start_fen": fen, "moves": [{"san": printed}]}, notation=DESCRIPTIVE)
        assert result["ok"] is True, (printed, result["errors"])
        assert _sans(result["pgn"]) == ["Nxe4"]
    wrong = build_pgn({"moves": [{"san": "1. ........ P - K 4"}]}, notation=DESCRIPTIVE)
    assert wrong["errors"][0]["message"].startswith(
        "the move number 1. ........ before 'P - K 4' marks Black's move, as a run of periods "
        'or "…" does, and the move\'s own is move 1 by White: '
    )


# 1.d4 d5 2.Nc3 Nc6 3.Bf4 Bf5 4.Qd2 Qd7, after which White can castle long, and 1.e4 e5 2.Nf3 Nc6
# 3.Bc4 Bc5, after which White can castle short, as a book prints them.
TO_CASTLE_LONG = [
    "P - Q 4",
    "P - Q 4",
    "Kt - Q B 3",
    "Kt - Q B 3",
    "B - K B 4",
    "B - K B 4",
    "Q - Q 2",
    "Q - Q 2",
]
TO_CASTLE_SHORT = ["P - K 4", "P - K 4", "Kt - K B 3", "Kt - Q B 3", "B - B 4", "B - B 4"]
TO_NBD2 = [
    "P - K 4",
    "P - K 4",
    "Kt - K B 3",
    "Kt - Q B 3",
    "P - Q 3",
    "P - Q 3",
    "P - B 3",
    "B - Kt 5",
]


@pytest.mark.parametrize("printed", ["0 - 0 - 0", "0 -0 -0", "0 \u2014 0 \u2014 0"])
def test_long_castling_printed_with_zeros_is_no_move_number(printed: str) -> None:
    result = build_pgn(
        {"moves": [{"san": text} for text in [*TO_CASTLE_LONG, printed]]}, notation=DESCRIPTIVE
    )
    assert result["ok"] is True, result["errors"]
    assert _sans(result["pgn"])[-1] == "O-O-O"


@pytest.mark.parametrize("printed", ["0 - 0", "0 -0", "0 \u2014 0", "0 - 0 ch"])
def test_short_castling_printed_with_zeros_is_no_move_number(printed: str) -> None:
    result = build_pgn(
        {"moves": [{"san": text} for text in [*TO_CASTLE_SHORT, printed]]}, notation=DESCRIPTIVE
    )
    assert result["ok"] is True, result["errors"]
    assert _sans(result["pgn"])[-1] == "O-O"


def test_a_move_keeps_its_number_where_it_is_printed_or_refused() -> None:
    read = build_pgn({"moves": [{"san": "1. P K 4"}]}, notation=DESCRIPTIVE)
    assert read["ok"] is True, read["errors"]
    assert read["readings"][0]["printed"] == "1. P K 4"
    refused = build_pgn({"moves": [{"san": "1. P - K 9"}]}, notation=DESCRIPTIVE)
    (error,) = refused["errors"]
    assert error["move"] == "1. P - K 9"


def test_a_variation_refused_for_its_number_gets_no_second_error_from_notation() -> None:
    moves: Any = [
        {"san": "1. P - K 4"},
        {"san": "1... P - K 4", "variations": [[{"san": "2. P - Q 4"}]]},
        {"san": "2. Kt - K B 3"},
    ]
    (error,) = build_pgn({"moves": moves}, notation=DESCRIPTIVE)["errors"]
    assert (error["path"], error["move"]) == ("1b/v1/1b", "2. P - Q 4")
    assert error["message"].startswith(
        "the move number 2. before 'P - Q 4' is not the move's own, move 1 by Black: "
        "the variation may be on the wrong move. A variation replaces the move"
    )


def test_read_errors_come_in_the_order_of_their_paths() -> None:
    moves: Any = [
        {"san": "P - K 4"},
        {"san": "P - K 4", "variations": [[{"san": "P - K 9"}]]},
        {"san": "Kt - K B 3"},
        {"san": "5. P - Q 4"},
    ]
    result = build_pgn({"moves": moves}, notation=DESCRIPTIVE)
    assert [error["path"] for error in result["errors"]] == ["1b/v1/1b", "2b"]


def test_a_variation_whose_number_marks_the_side_of_another_move_is_refused_in_notation() -> None:
    moves: Any = [
        *({"san": text} for text in RUY[:3]),
        {"san": "P - Q 3", "variations": [[{"san": "2 Kt - Q B 3"}]]},
    ]
    result = build_pgn({"moves": moves}, notation=DESCRIPTIVE)
    (error,) = result["errors"]
    assert (error["path"], error["move"]) == ("2b/v1/2b", "2 Kt - Q B 3")
    assert error["message"].startswith(
        "the move number 2 before 'Kt - Q B 3' marks White's move, as a number with one period "
        "or none does, and the move's own is move 2 by Black: "
    )
    assert "the variation may be on the wrong move" in error["message"]


@pytest.mark.parametrize("number", ["1.", "1"])
def test_a_placement_says_it_takes_its_side_from_the_number_when_only_the_other_reads_in_notation(
    number: str,
) -> None:
    # Black's rook reads R - R 4 as a5 and White has no rook, but the number marks White's move.
    spec: Any = {"start_fen": BLACK_ROOK, "moves": [{"san": f"{number} R - R 4"}]}
    (error,) = build_pgn(spec, notation=DESCRIPTIVE)["errors"]
    assert (error["path"], error["move"]) == ("1w", f"{number} R - R 4")
    assert error["message"].endswith(
        "; the move number marks White's move, and a placement alone takes its side to move from "
        "it, but only Black can play this move"
    )


def test_a_placement_takes_its_move_number_from_its_first_move_in_notation() -> None:
    # Either rook can go to a4 (a5, as Black counts).
    moves: Any = [{"san": "23... R - R 5"}, {"san": "24. K - Kt 2"}]
    result = build_pgn({"start_fen": ROOKS, "moves": moves}, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert f'[FEN "{ROOKS} b - - 0 23"]' in result["pgn"]
    assert _sans(result["pgn"]) == ["Ra4", "Kg2"]


def test_validate_moves_reads_a_row_with_its_number_as_an_item() -> None:
    rows = ["1. P - K 4   P - K 4", "2. Kt - K B 3   Kt - Q B 3", "3. B - Kt 5"]
    result = validate_moves("start", rows, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["error"]
    assert _plies(result) == RUY_SAN


def test_validate_moves_takes_a_final_result_as_it_does_for_san() -> None:
    result = validate_moves("start", ["1. P - K 4", "P - K 4", "1/2-1/2"], notation=DESCRIPTIVE)
    assert result["ok"] is True, result["error"]
    assert _plies(result) == ["e4", "e5"]


def test_validate_moves_reads_a_string_as_rows() -> None:
    result = validate_moves(
        "start", "1. P - K 4 P - K 4; 2. Kt - K B 3, Kt - Q B 3; 3. B - Kt 5", notation=DESCRIPTIVE
    )
    assert result["ok"] is True, result["error"]
    assert _plies(result) == RUY_SAN


def test_validate_moves_gives_the_notes_of_a_mark_the_position_contradicts() -> None:
    result = validate_moves("start", ["P - K 4 ch"], notation=DESCRIPTIVE)
    assert result["ok"] is True
    assert result["plies"][0]["notes"] == ["printed with check, but the move gives none"]


def test_validate_moves_takes_a_list_item_in_san_beside_printed_moves() -> None:
    result = validate_moves(
        "start", ["1. P - K 4", "e5", "2. Nf3 Nc6", "B - Kt 5"], notation=DESCRIPTIVE
    )
    assert result["ok"] is True, result["error"]
    assert _plies(result) == RUY_SAN
    assert [ply["printed"] for ply in result["plies"]][:3] == ["P - K 4", "e5", "Nf3"]


def test_validate_moves_refuses_a_move_that_does_not_read_with_its_index_text_and_legal_moves() -> (
    None
):
    result = validate_moves(
        "start", ["P - K 4", "P - K 4", "Kt - K B 9", "P - Q 4"], notation=DESCRIPTIVE
    )
    assert result["ok"] is False
    error = result["error"]
    assert (error["index"], error["move"]) == (2, "Kt - K B 9")
    assert error["message"].startswith("not a move in English descriptive notation")
    assert "Nf3" in error["legal_moves"]
    assert _plies(result) == ["e4", "e5"]
    assert result["final_fen"].split()[1] == "w"


def test_validate_moves_gives_the_candidates_of_a_move_that_could_be_more_than_one() -> None:
    result = validate_moves("start", ["Kt - B 3"], notation=DESCRIPTIVE)
    assert result["ok"] is False
    assert result["error"]["candidates"] == ["Nc3", "Nf3"]
    assert "SAN" in result["error"]["message"]


def test_validate_moves_checks_a_move_number_against_the_side_to_move() -> None:
    result = validate_moves("start", ["1... P - K 4"], notation=DESCRIPTIVE)
    assert result["ok"] is False
    assert result["error"]["index"] == 0
    assert "marks Black's move" in result["error"]["message"]
    san = validate_moves("start", ["1... e5"], notation=DESCRIPTIVE)
    assert san["ok"] is False and "marks Black's move" in san["error"]["message"]


def test_validate_moves_refuses_a_move_with_the_shape_of_san_in_the_words_san_does() -> None:
    printed = validate_moves("start", ["e4", "e4"], notation=DESCRIPTIVE)
    assert printed["ok"] is False
    assert printed["error"] == validate_moves("start", ["e4", "e4"])["error"]


@pytest.mark.parametrize(
    ("line", "basis"),
    [
        (["1... Kt - K 7 ch", "2. K - B 1", "Kt x B"], "notation"),
        ("1... Kt - K 7 ch 2. K - B 1 Kt x B", "notation"),
        (["Kt - K 7 ch", "K - B 1", "Kt x B"], "deduced"),
    ],
)
def test_validate_moves_takes_the_side_to_move_of_a_placement_from_the_first_number_or_the_line(
    line: list[str] | str, basis: str
) -> None:
    result = validate_moves(BLACK_FORK, line, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["error"]
    assert (result["side_to_move"], result["side_to_move_basis"]) == ("b", basis)
    assert _plies(result) == ["Ne2+", "Kf1", "Nxc1"]
    assert result["start_fen"] == BLACK_FORK + " b - - 0 1"


def test_validate_moves_assumes_white_when_either_side_reads_the_line() -> None:
    result = validate_moves("r3k3/8/8/8/8/8/8/R3K3", ["R - R 5"], notation=DESCRIPTIVE)
    assert result["ok"] is True
    assert (result["side_to_move"], result["side_to_move_basis"]) == ("w", "assumed")


def test_validate_moves_says_when_neither_side_reads_the_line() -> None:
    result = validate_moves(BLACK_FORK, ["Q - K 5"], notation=DESCRIPTIVE)
    assert result["ok"] is False
    assert result["side_to_move_basis"] == "assumed"
    assert "neither side" in result["error"]["message"]


def test_validate_moves_reads_a_full_fen_as_given() -> None:
    fen = chess.Board().fen()
    result = validate_moves(fen, ["P - K 4"], notation=DESCRIPTIVE)
    assert (result["side_to_move"], result["side_to_move_basis"]) == ("w", "given")


def test_a_line_of_sans_with_an_illegal_move_is_refused_at_that_move_in_sans_words() -> None:
    san = validate_moves("start", "1. e4 e5 2. Nf3 Nxe5")
    for line in ("1. e4 e5 2. Nf3 Nxe5", ["1. e4 e5", "2. Nf3 Nxe5"], ["e4", "e5", "Nf3", "Nxe5"]):
        result = validate_moves("start", line, notation=DESCRIPTIVE)
        assert _plies(result) == ["e4", "e5", "Nf3"]
        assert result["error"] == san["error"]
        assert result["error"]["index"] == 3 and result["error"]["move"] == "Nxe5"


def test_a_comma_or_semicolon_after_a_move_is_no_part_of_it() -> None:
    line = ["P - K 4", "P - Q 4", "P x P,", "Q x P;", "Kt - Q B 3,"]
    result = build_pgn({"moves": [{"san": text} for text in line]}, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert _sans(result["pgn"]) == ["e4", "d5", "exd5", "Qxd5", "Nc3"]


def test_a_text_that_does_not_read_is_quoted_as_given_and_a_long_one_is_cut() -> None:
    result = validate_moves("start", "1. P - K 4 P - K 4 2. Q - Z  9 P - Q 4", notation=DESCRIPTIVE)
    assert result["error"]["move"] == "Q - Z 9 P - Q 4"
    assert result["error"]["message"] == (
        "not a move in English descriptive notation: Q - Z 9 P - Q 4"
    )
    long = validate_moves("start", "Q - Z 9 " * 20, notation=DESCRIPTIVE)
    assert long["error"]["message"] == (
        "not a move in English descriptive notation: " + "Q - Z 9 " * 7 + "Q - \u2026"
    )


# A piece named by a wing


def test_a_wing_is_where_the_piece_stood_where_the_moves_began() -> None:
    whole = validate_moves("start", [*SWAP, "K Kt - B 3"], notation=DESCRIPTIVE)
    assert whole["ok"] is True, whole["error"]
    assert _plies(whole)[:10] == SWAP_SAN
    # The knight from g1, now on d4.
    assert whole["plies"][-1]["san"] == "Ndf3"


def test_moves_from_a_fen_name_pieces_by_where_they_stand_in_it() -> None:
    first = validate_moves("start", SWAP, notation=DESCRIPTIVE)
    assert first["ok"] is True, first["error"]
    # From the position reached the history is lost: "K Kt" is the knight on the king's wing,
    # the one from b1, legally, and with no note.
    second = validate_moves(first["final_fen"], ["K Kt - B 3"], notation=DESCRIPTIVE)
    assert second["ok"] is True
    assert second["plies"][0]["san"] == "Ngf3"


def test_a_game_from_a_fen_names_pieces_by_where_they_stand_in_the_fen() -> None:
    fen = validate_moves("start", SWAP, notation=DESCRIPTIVE)["final_fen"]
    result = build_pgn({"start_fen": fen, "moves": [{"san": "K Kt - B 3"}]}, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert _sans(result["pgn"]) == ["Ngf3"]


def test_a_game_built_in_parts_names_pieces_as_the_game_built_whole(tmp_path: Path) -> None:
    moves = [*SWAP, "K Kt - B 3", "P - Q 3"]
    whole = str(tmp_path / "whole")
    result = build_pgn(
        {"moves": [{"san": text} for text in moves]}, "g", whole, notation=DESCRIPTIVE
    )
    assert result["ok"] is True, result["errors"]
    parts = str(tmp_path / "parts")
    build_pgn({"moves": [{"san": text} for text in moves[:10]]}, "g", parts, notation=DESCRIPTIVE)
    result = build_pgn(
        {"moves": [{"san": text} for text in moves[10:]]},
        "g",
        parts,
        after="5b",
        notation=DESCRIPTIVE,
    )
    assert result["ok"] is True, result["errors"]
    assert (Path(parts) / "g.pgn").read_text() == (Path(whole) / "g.pgn").read_text()
    assert _sans((Path(parts) / "g.pgn").read_text())[10] == "Ndf3"


def test_a_wing_that_fits_no_move_from_a_fen_lists_the_moves_that_fit_without_it() -> None:
    # The queen's rook has left for the king's wing: from this FEN no rook stands on the queen's.
    fen = "4k3/8/8/8/8/8/8/4RK2 w - - 0 1"
    result = validate_moves(fen, ["Q R - K 2"], notation=DESCRIPTIVE)
    assert result["ok"] is False
    assert result["error"]["candidates"] == ["Re2+"]


# The side to move of a placement in build_pgn


def test_a_placement_alone_takes_the_side_to_move_that_reads_its_line() -> None:
    spec: Any = {"start_fen": BLACK_FORK, "moves": [{"san": t} for t in ("Kt - K 7 ch", "K - B 1")]}
    result = build_pgn(spec, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert f'FEN "{BLACK_FORK} b - - 0 1"' in result["pgn"]
    assert _sans(result["pgn"]) == ["Ne2+", "Kf1"]


def test_a_placement_alone_with_no_moves_yet_leaves_the_side_to_the_part_that_follows(
    tmp_path: Path,
) -> None:
    store = str(tmp_path / "games")
    first = build_pgn({"start_fen": BLACK_FORK, "comment": "Black to play."}, "g", store)
    assert first["ok"] is True, first["errors"]
    part: Any = {"moves": [{"san": t} for t in ("Kt - K 7 ch", "K - B 1")]}
    result = build_pgn(part, "g", store, after="start", notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    pgn = (Path(store) / "g.pgn").read_text()
    assert f'FEN "{BLACK_FORK} b - - 0 1"' in pgn
    assert _sans(pgn) == ["Ne2+", "Kf1"]


def test_neither_side_reading_a_placements_main_line_is_said_at_the_first_error() -> None:
    line = ["Kt - K 7 ch", "K - B 1", "Kt x Z"]
    spec: Any = {"start_fen": BLACK_FORK, "moves": [{"san": text} for text in line]}
    result = build_pgn(spec, notation=DESCRIPTIVE)
    (error,) = result["errors"]
    assert error["path"] == "1w"
    assert error["message"].endswith(
        "(the position was given as a placement alone and neither side to move plays this line, "
        "so White was assumed: give start_fen with its side to move to settle it)"
    )
    # A main line one side reads has no note, whatever fails in a variation.
    first = {"san": line[0], "variations": [[{"san": "Kt - K 9"}]]}
    varied: Any = {"start_fen": BLACK_FORK, "moves": [first, {"san": line[1]}]}
    (error,) = build_pgn(varied, notation=DESCRIPTIVE)["errors"]
    assert error["path"] == "1b/v1/1b"
    assert "neither side" not in error["message"]
    # The note goes to the first error in the game's order, not to the first the reading found.
    numbered = {"san": line[1], "variations": [[{"san": "3. K - B 2"}]]}
    both: Any = {"start_fen": BLACK_FORK, "moves": [{"san": line[0]}, numbered, {"san": line[2]}]}
    first_error, second_error = build_pgn(both, notation=DESCRIPTIVE)["errors"]
    assert (first_error["path"], second_error["path"]) == ("1w", "1b/v1/1b")
    assert "neither side" in first_error["message"]
    assert "neither side" not in second_error["message"]


# A part


def test_a_part_that_does_not_read_is_an_error_at_its_path_in_the_whole_game(
    tmp_path: Path,
) -> None:
    store = str(tmp_path / "games")
    build_pgn({"moves": [{"san": t} for t in RUY[:2]]}, "g", store, notation=DESCRIPTIVE)
    before = (Path(store) / "g.pgn").read_text()
    part: Any = {"moves": [{"san": "Kt - K B 3"}, {"san": "Kt - Q B 9"}, {"san": "B - Kt 5"}]}
    result = build_pgn(part, "g", store, after="1b", notation=DESCRIPTIVE)
    assert result["ok"] is False and result["saved"] is None
    (error,) = result["errors"]
    assert (error["path"], error["move"]) == ("2b", "Kt - Q B 9")
    assert (Path(store) / "g.pgn").read_text() == before


def test_a_part_repeating_a_saved_move_as_printed_adds_a_variation_read_before_it(
    tmp_path: Path,
) -> None:
    store = str(tmp_path / "games")
    build_pgn({"moves": [{"san": t} for t in RUY]}, "g", store, notation=DESCRIPTIVE)
    part: Any = {"moves": [{"san": "Kt - K B 3", "variations": [[{"san": "P - K B 4"}]]}]}
    result = build_pgn(part, "g", store, after="1b", notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert "2. Nf3 ( 2. f4 )" in " ".join((Path(store) / "g.pgn").read_text().split())


def test_a_part_after_a_move_in_a_variation_is_read_on_the_variations_board(
    tmp_path: Path,
) -> None:
    store = str(tmp_path / "games")
    spec: Any = {
        "moves": [
            {"san": "P - K 4"},
            {"san": "P - K 4"},
            {"san": "Kt - K B 3", "variations": [[{"san": "P - K B 4"}, {"san": "P x P"}]]},
        ]
    }
    assert build_pgn(spec, "g", store, notation=DESCRIPTIVE)["ok"] is True
    # After 2.f4 exf4 White's g1 knight is still at home, and on the main line it is not.
    part: Any = {"moves": [{"san": "Kt - K B 3"}]}
    result = build_pgn(part, "g", store, after="2w/v1/2b", notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert "2. Nf3 ( 2. f4 exf4 3. Nf3 )" in " ".join((Path(store) / "g.pgn").read_text().split())
    bad: Any = {"moves": [{"san": "Kt - K B 9"}]}
    refused = build_pgn(bad, "g", store, after="2w/v1/2b", notation=DESCRIPTIVE)
    assert refused["ok"] is False
    assert [(error["path"], error["move"]) for error in refused["errors"]] == [
        ("2w/v1/3w", "Kt - K B 9")
    ]


def test_pieces_still_apply_to_the_comments_of_a_game_of_descriptive_moves() -> None:
    spec: Any = {"moves": [{"san": "Kt - K B 3", "comment": "The \u2658 develops."}]}
    result = copies.build_pgn(spec, pieces={"\u2658": "N"}, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert "The N develops." in result["pgn"]
    assert _sans(result["pgn"]) == ["Nf3"]


# Copies, and the checks a saved game keeps for them


PARAGRAPHS = (
    "<p>White opens with the king pawn and Black copies it.</p>"
    "<p>White gambits with 3.f4 exf4 and the game is open.</p>"
    "<p>The quiet 2.Nf3 is the main alternative.</p>"
)


def _record(store: Path) -> dict[str, Any]:
    return json.loads((store / "g.spec.json").read_text())


def test_a_saved_check_is_dropped_only_where_a_descriptive_part_gives_a_comment(
    tmp_path: Path,
) -> None:
    book = write_text_epub(tmp_path / "book.epub", PARAGRAPHS)
    store = tmp_path / "games"

    def build(spec: Any, **arguments: Any) -> dict[str, Any]:
        return copies.build_pgn(
            spec, "g", str(store), book=str(book), notation=DESCRIPTIVE, **arguments
        )

    copy = {"page": 1, "paragraph": 2}
    assert build({"moves": [{"san": "P - K 4", "comment": [copy]}, {"san": "P - K 4"}]})["ok"]
    record = _record(store)
    record["checks"][0]["check"] = ["The quiet 2.Nf3", "main alternative."]
    (store / "g.spec.json").write_text(json.dumps(record))
    # The same copy given at another move does not clear the saved check of 1w.
    part: Any = {"moves": [{"san": "Kt - K B 3", "comment": [dict(copy)]}]}
    result = build(part, after="1b")
    assert result["ok"] is False
    assert [error["path"] for error in result["errors"]] == ["1w"]
    # The part that gives the comment at 1w reads it afresh, and the game is saved as SAN.
    again = build({"moves": [{"san": "P - K 4", "comment": [dict(copy)]}]}, after="start")
    assert again["ok"] is True, again["errors"]
    assert [move["san"] for move in _record(store)["spec"]["moves"]] == ["e4", "e5"]


def test_a_descriptive_part_keeps_the_checks_of_the_comments_it_adds(tmp_path: Path) -> None:
    book = write_text_epub(tmp_path / "book.epub", PARAGRAPHS)
    store = tmp_path / "games"
    first = copies.build_pgn(
        {"moves": [{"san": "P - K 4", "comment": [{"page": 1, "paragraph": 1}]}]},
        "g",
        str(store),
        book=str(book),
        notation=DESCRIPTIVE,
    )
    assert first["ok"] is True, first["errors"]
    part: Any = {"moves": [{"san": "P - K 4", "comment": [{"page": 1, "paragraph": 3}]}]}
    result = copies.build_pgn(
        part, "g", str(store), book=str(book), after="1w", notation=DESCRIPTIVE
    )
    assert result["ok"] is True, result["errors"]
    assert [check["path"] for check in _record(store)["checks"]] == ["1w", "1b"]


def test_copies_build_reports_the_readings_and_the_errors_of_the_moves() -> None:
    result = copies.build_pgn(
        {"moves": [{"san": "P - K 4 ch"}, {"san": "P - K 9"}]}, notation=DESCRIPTIVE
    )
    assert result["ok"] is False
    assert [error["path"] for error in result["errors"]] == ["1b"]
    assert [reading["path"] for reading in result["readings"]] == ["1w"]


# The served text


def test_the_served_text_says_what_notation_reads_and_where_to_start() -> None:
    checked = " ".join((chess_tools.validate_moves.__doc__ or "").split())
    built = " ".join((chess_tools.build_pgn.__doc__ or "").split())
    assert checked.startswith(
        "Replay moves from a position, in SAN or, with notation, as a book prints them in "
        "descriptive notation, and report where they stop being legal."
    )
    assert (
        'Two moves the layout runs together, as "10. P \u00d7 PP \u00d7 P", are split where '
        "exactly one split gives moves by their form alone."
    ) in checked
    assert (
        "give a game's moves from where the book begins it, the initial position or the diagram it "
        "starts from, since from a position in the middle of a game such a name is read by where "
        "the pieces stand in it"
    ) in checked
    assert "Give two moves the layout runs together as two moves. When a move fits several" in built
    assert "pgnify tries the next move of the same line after each of those" in built
    assert "in a variation, that is the variation's next move, never the main line's" in built
    assert "its entry in readings notes the moves that fit and the next move" in built
    for text in (checked, built):
        assert "A move that still reads as more than one, or as no legal move, is an error" in text
    assert "pgnify tries the next move after each of those that agree with the printed" in checked
    assert "which for a list item's last move is the first move of the next item" in checked
    assert (
        "Date in PGN form, YYYY.MM.DD, with ? for each digit not known, "
        'as "1924.??.??" for a year alone'
    ) in built
    assert (
        "so build a game from where the book begins it, the initial position or the diagram it "
        "starts from, whole or in parts with after; a start_fen from the middle of a game names "
        "pieces by where they stand in it"
    ) in built
    assert "With notation, readings lists each move read with a note" in built


def test_a_variation_whose_first_move_does_not_read_says_how_a_variation_is_given() -> None:
    spec: Any = {
        "moves": [
            {"san": "P - K 4"},
            {"san": "P - K 4", "variations": [[{"san": "B - B 4"}]]},
            {"san": "Kt - K B 3"},
        ]
    }
    result = build_pgn(spec, notation=DESCRIPTIVE)
    (error,) = result["errors"]
    assert error["path"] == "1b/v1/1b"
    assert error["message"].startswith("no legal move fits")
    assert error["message"].endswith(
        ". A variation replaces the move it is given on: its first move is made instead of that "
        "move, by the same side, and both sides then move in turn. Given on 2w Kt - K B 3 "
        "instead, this line would be legal and read as Bc4, though legality alone does not say the "
        "book means it there"
    )
    # The sentence from the rule on is the one SAN gives, with the reading added and the place's
    # move as printed.
    in_san = build_pgn(
        {"moves": [{"san": "e4"}, {"san": "e5", "variations": [[{"san": "Bc4"}]]}, {"san": "Nf3"}]}
    )["errors"][0]["message"]
    rule = "A variation replaces"
    same = error["message"].replace("Kt - K B 3", "Nf3").replace(" and read as Bc4", "")
    assert same[same.index(rule) :] == in_san[in_san.index(rule) :]
    # It is said for a move that fits nothing, not for one that could be several.
    ambiguous: Any = {
        "moves": [{"san": "P - K 4"}, {"san": "P - K 4", "variations": [[{"san": "Kt - B 3"}]]}]
    }
    (error,) = build_pgn(ambiguous, notation=DESCRIPTIVE)["errors"]
    assert error["candidates"] == ["Nc6", "Nf6"]
    assert "A variation replaces" not in error["message"]
    # On a later move of a variation, the rule is said only with a place where the whole line
    # would read.
    inner: Any = {
        "moves": [{"san": "P - K 4", "variations": [[{"san": "P - Q 4"}, {"san": "R - K 1"}]]}]
    }
    (error,) = build_pgn(inner, notation=DESCRIPTIVE)["errors"]
    assert "A variation replaces" not in error["message"]


def _variation_error(
    variation: list[Any], *, on: int = 1, moves: list[str] = RUY[:3]
) -> dict[str, Any]:
    """The one error of a game given in descriptive notation, with variation, a list of moves each
    a text or a move with its own variations, given on the move at index on."""
    line: Any = [{"san": text} for text in moves]
    line[on]["variations"] = [[{"san": m} if isinstance(m, str) else m for m in variation]]
    (error,) = build_pgn({"moves": line}, notation=DESCRIPTIVE)["errors"]
    return error


def _places_said(message: str) -> str:
    """The message from the places it names on."""
    return message[message.index("Given on") :]


def test_a_variation_that_does_not_read_names_the_move_before_it_would_read_on() -> None:
    # The text given as White's 2nd move is Black's pawn move: it reads in place of 1...P - K 4.
    error = _variation_error(["P - K 3"], on=2)
    assert error["path"] == "2w/v1/2w"
    assert _places_said(error["message"]) == (
        "Given on 1b P - K 4 instead, this line would be legal and read as e6, though legality "
        "alone does not say the book means it there"
    )


def test_a_variation_that_fails_after_its_first_move_names_where_it_reads_whole() -> None:
    # 2...Kt - K B 3 3.Kt x P, Black's alternative to 2...Kt - Q B 3, given on White's 2.Kt - K B 3:
    # there Kt - K B 3 is White's own move, and Kt x P fails.
    error = _variation_error(["Kt - K B 3", "Kt x P"], on=2, moves=RUY[:4])
    assert (error["path"], error["move"]) == ("2w/v1/2b", "Kt x P")
    assert error["message"].startswith("no legal move fits. A variation replaces the move")
    assert error["message"].endswith(
        "Given on 2b Kt - Q B 3 instead, this line would be legal and read as Nf6 Nxe5, "
        "though legality alone does not say the book means it there"
    )
    assert error["message"].count("A variation replaces") == 1


def test_a_variation_on_two_places_gives_one_reading_if_it_reads_alike_and_each_if_not() -> None:
    both = [*RUY, "P - Q R 3"]
    alike = _variation_error(["P - K B 4"], on=4, moves=both)
    assert _places_said(alike["message"]) == (
        "Given on 2b Kt - Q B 3 or on 3b P - Q R 3 instead, this line would be legal and read as "
        "f5, though legality alone does not say the book means it there"
    )
    # Black's K Kt - K 2 is Ne7 with one knight out and Nge7 with both: as Ne7 in place of
    # 2...Kt - Q B 3 and as Nge7 in place of 3...P - Q R 3.
    differ = _variation_error(["K Kt - K 2"], on=4, moves=both)
    assert differ["path"] == "3w/v1/3w"
    assert _places_said(differ["message"]) == (
        "Given on 2b Kt - Q B 3 or on 3b P - Q R 3 instead, this line would be legal and read on "
        "2b as Ne7 and on 3b as Nge7, though legality alone does not say the book means it there"
    )


def test_a_variation_is_read_at_a_place_with_its_next_move_settling_a_choice() -> None:
    # Kt - Q 2 fits Nbd2 and Nfd2 at 5w, and only Nbd2 can be followed by B x Kt (Bxf3).
    error = _variation_error(["Kt - Q 2", "B x Kt"], on=7, moves=[*TO_NBD2, "B - K 2"])
    assert error["path"] == "4b/v1/4b"
    assert _places_said(error["message"]) == (
        "Given on 5w B - K 2 instead, this line would be legal and read as Nbd2 Bxf3, though "
        "legality alone does not say the book means it there"
    )


def test_a_variation_is_read_at_a_place_with_the_moves_before_it_for_a_wing_name() -> None:
    # "K Kt" is the knight that began on the king's wing, which stands on d4 at that place; only
    # the moves before the place say which knight that is.
    moves = ["Kt - K B 3", "P - Q 4", "Kt - Q 4", "Kt - Q B 3", "Kt - Q B 3", "P - Q R 3"]
    error = _variation_error(["K Kt - K 6"], on=5, moves=moves)
    assert _places_said(error["message"]) == (
        "Given on 3w Kt - Q B 3 instead, this line would be legal and read as Ne6, though legality "
        "alone does not say the book means it there"
    )


def test_a_variation_inside_a_variation_names_the_moves_beside_it_in_its_own_line() -> None:
    nested = {"san": "P - Q 4", "variations": [[{"san": "Kt - K B 3"}]]}
    error = _variation_error(["P - Q 3", nested, "Kt - Q B 3"], on=3, moves=RUY)
    assert error["path"] == "2b/v1/3w/v1/3w"
    assert _places_said(error["message"]) == (
        "Given on 2b/v1/2b P - Q 3 or on 2b/v1/3b Kt - Q B 3 instead, this line would be legal "
        "and read as Nf6, though legality alone does not say the book means it there"
    )


def test_a_variation_on_the_first_move_of_a_variation_names_only_the_move_after_it() -> None:
    # Nothing comes before the first move of its line, though 2...Kt - Q B 3 comes before the line.
    nested = {"san": "P - Q 3", "variations": [[{"san": "P - K B 3"}]]}
    error = _variation_error([nested, "P - Q 4"], on=4, moves=RUY)
    assert error["path"] == "3w/v1/3w/v1/3w"
    assert _places_said(error["message"]) == (
        "Given on 3w/v1/3b P - Q 4 instead, this line would be legal and read as f6, though "
        "legality alone does not say the book means it there"
    )


def test_a_variation_names_no_move_for_a_later_failure_when_no_nearby_move_fits() -> None:
    error = _variation_error(["P - K B 4", "R - K 1"], on=2)
    assert (error["path"], error["move"]) == ("2w/v1/2b", "R - K 1")
    assert "Given on" not in error["message"]
    assert "A variation replaces" not in error["message"]


def test_a_variation_names_no_move_for_its_first_move_when_no_nearby_move_fits() -> None:
    error = _variation_error(["R - K 1"])
    assert error["message"].endswith("both sides then move in turn.")


def test_a_variation_names_no_place_where_its_marks_are_wrong() -> None:
    # B - B 4 reads in place of 2.Kt - K B 3, but Nf6+ gives no check, as the build would say.
    assert "Given on" in _variation_error(["B - B 4", "Kt - K B 3"])["message"]
    error = _variation_error(["B - B 4", "Nf6+"])
    assert (error["path"], error["move"]) == ("1b/v1/1b", "B - B 4")
    assert error["message"].endswith("both sides then move in turn.")
    # An annotation on a SAN-shaped move, such as "!", changes neither its place nor its reading.
    annotated = _variation_error(["B - B 4", "Nf6!"])
    assert (
        "Given on 2w Kt - K B 3 instead, this line would be legal and read as Bc4 Nf6,"
        in annotated["message"]
    )


def _san_error(moves: list[Any]) -> str:
    """The message of the first error of a game given in SAN."""
    return build_pgn({"moves": moves})["errors"][0]["message"]


def test_a_variation_names_no_place_whose_move_is_the_variations_own_first_move() -> None:
    # "2. Bc4 ( 2. Bc4 )" is no alternative: Bc4 is the main line's 2nd move already. The move
    # after is read at its place as the build reads it, the move after that settling a choice:
    # Kt - Q 2 there is Nbd2.
    after = _variation_error(["B - B 4"], moves=["P - K 4", "P - K 4", "B - B 4"])
    assert after["message"].endswith("both sides then move in turn.")
    settled = ["Kt - Q 2", "B x Kt"]
    settled_after = _variation_error(settled, on=7, moves=[*TO_NBD2, *settled])
    assert settled_after["message"].endswith("both sides then move in turn.")
    # The move before is the same: P - K 4 is Black's 1st move already.
    before = _variation_error(["P - K 4"], on=2)
    assert before["message"].endswith("both sides then move in turn.")
    # The same in SAN, wherever the move is played, whatever its marks, annotation or picture.
    line: Any = [{"san": "e4"}, {"san": "e5", "variations": [[{"san": "Bc4"}]]}]
    for own in ("Bc4", "Bc4!", "Bc4+"):
        assert "Given on" not in _san_error([*line, {"san": own}])
    assert "Given on" not in _san_error(
        [{"san": "e4"}, {"san": "e5"}, {"san": "Nf3", "variations": [[{"san": "e5"}]]}]
    )
    figurine = [{"san": "e4"}, {"san": "e5", "variations": [[{"san": "[0ebed3]c4"}]]}]
    assert "Given on" not in _san_error([*figurine, {"san": "[0ebed3]c4"}])
    # With 2.Nf3 played instead, 2w is named.
    assert "Given on 2w Nf3" in _san_error([*line, {"san": "Nf3"}])


def test_a_variation_that_carries_its_move_numbers_names_no_other_place() -> None:
    plain = _variation_error(["B - B 4"])
    assert "this line would be legal" in plain["message"]
    numbered = _variation_error(["1... B - B 4"])
    assert (numbered["path"], numbered["move"]) == ("1b/v1/1b", "1... B - B 4")
    assert numbered["message"].endswith("both sides then move in turn.")


def test_a_variation_at_the_start_of_a_part_names_the_saved_move_before(tmp_path: Path) -> None:
    store = str(tmp_path / "games")
    build_pgn({"moves": [{"san": t} for t in RUY[:2]]}, "g", store, notation=DESCRIPTIVE)
    part: Any = {"moves": [{"san": "Kt - K B 3", "variations": [[{"san": "P - K 3"}]]}]}
    result = build_pgn(part, "g", store, after="1b", notation=DESCRIPTIVE)
    (error,) = result["errors"]
    assert error["path"] == "2w/v1/2w"
    # The saved move is named in SAN, as the game saved it.
    assert "Given on 1b e5 instead, this line would be legal" in error["message"]


def test_a_printed_annotation_with_no_nag_is_refused_by_both_tools() -> None:
    built = build_pgn({"moves": [{"san": "P - K 4 !!!?"}]}, notation=DESCRIPTIVE)
    checked = validate_moves("start", ["P - K 4 !!!?"], notation=DESCRIPTIVE)
    for message in (built["errors"][0]["message"], checked["error"]["message"]):
        assert message == "the printed '!!!?' is not one of ! ? !! ?? !? ?!"


# A queen capture fits three moves in check here, and K - K 3 can be played after only one of them.
THREE_CAPTURES = "3n4/ppq2pp1/2p2k2/4p1p1/1PP1Q3/4PN1P/P4PP1/6K1 w - - 0 24"
CAPTURE_ROWS = [
    "24. P - K R 4, P x P",
    "25. Q x P ch, K - K 3",
    "26. Q - Kt 4 ch, K - B 3",
    "27. Q - Kt 5 ch, K - K 3",
    "28. Q x P, Q - Q 3",
]
CAPTURE_SANS = ["h4", "gxh4", "Qxh4+", "Ke6", "Qg4+", "Kf6", "Qg5+", "Ke6", "Qxg7", "Qd6"]
CAPTURE_NOTES = {
    2: "the next move, 'K - K 3', settled which of the moves that fit (Qxc6+, Qxe5+, Qxh4+) was "
    "meant: it can be played only after Qxh4+",
    8: "the next move, 'Q - Q 3', settled which of the moves that fit (Qxe5+, Qxg7) was meant: "
    "it can be played only after Qxg7",
}
# White's rooks on a1 and h1 can both go to d1; Black's rook on a8 can capture White's rook on a1,
# if it stays there.
TWO_ROOKS = "r5k1/8/8/8/8/8/4K3/R6R w - - 0 1"
# Without the next move only Black can read "R - Q 1, R x R" here (Rd8, Rxd8); for White, R - Q 1
# fits Rad1 and Rhd1, and only the next move settles it.
ONLY_BLACK_READS = "r5k1/8/8/8/3R4/3P3K/8/R6R"


def _notes(result: dict[str, Any]) -> dict[int, str]:
    return {index: ply["notes"][0] for index, ply in enumerate(result["plies"]) if ply["notes"]}


def _typed(*texts: str) -> list[Any]:
    return [{"san": text} for text in texts]


def test_validate_moves_settles_a_move_that_fits_several_by_the_next_move() -> None:
    for moves in (CAPTURE_ROWS, " ".join(CAPTURE_ROWS), [" ".join(CAPTURE_ROWS)]):
        result = validate_moves(THREE_CAPTURES, moves, notation=DESCRIPTIVE)
        assert result["ok"] is True, result["error"]
        assert _plies(result) == CAPTURE_SANS
        assert _notes(result) == CAPTURE_NOTES


def test_validate_moves_settles_by_the_first_move_of_the_next_list_item() -> None:
    items = ["24. P - K R 4", "P x P", "25. Q x P ch", "K - K 3"]
    result = validate_moves(THREE_CAPTURES, items, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["error"]
    assert _plies(result) == ["h4", "gxh4", "Qxh4+", "Ke6"]
    assert _notes(result) == {2: CAPTURE_NOTES[2]}
    # The next item may be SAN, and an empty item between is passed over.
    for next_items in (["Ke6"], ["", "K - K 3"]):
        result = validate_moves(THREE_CAPTURES, [*items[:3], *next_items], notation=DESCRIPTIVE)
        assert result["ok"] is True, result["error"]
        assert 2 in _notes(result)


@pytest.mark.parametrize(
    "next_item",
    [
        "Rxa8",  # SAN, not legal after either move
        "1. R x R",  # its number marks the other side
        "R x R !!!?",  # has an annotation that no NAG stands for
    ],
)
def test_validate_moves_keeps_the_error_where_the_next_item_is_not_read_in_turn(
    next_item: str,
) -> None:
    result = validate_moves(TWO_ROOKS, ["R - Q 1", next_item], notation=DESCRIPTIVE)
    assert result["ok"] is False
    error = result["error"]
    assert (error["index"], error["move"]) == (0, "R - Q 1")
    assert error["candidates"] == ["Rad1", "Rhd1"]
    assert error["message"].endswith("; give the move meant in SAN")
    assert result["plies"] == []


def test_a_placement_alone_keeps_the_side_that_reads_without_the_next_move() -> None:
    for moves in (["R - Q 1", "R x R"], "R - Q 1, R x R"):
        result = validate_moves(ONLY_BLACK_READS, moves, notation=DESCRIPTIVE)
        assert result["ok"] is True, result["error"]
        assert (result["side_to_move"], result["side_to_move_basis"]) == ("b", "deduced")
        assert _plies(result) == ["Rd8", "Rxd8+"]
    built = build_pgn(
        {"start_fen": ONLY_BLACK_READS, "moves": _typed("R - Q 1", "R x R")}, notation="descriptive"
    )
    assert built["ok"] is True, built["errors"]
    assert _sans(built["pgn"]) == ["Rd8", "Rxd8+"]
    assert "readings" not in built


def test_a_placement_alone_falls_back_to_the_side_the_next_move_settles() -> None:
    placement = THREE_CAPTURES.split()[0]
    moves = ["P - K R 4, P x P", "Q x P ch", "K - K 3"]
    result = validate_moves(placement, moves, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["error"]
    assert result["side_to_move_basis"] == "deduced"
    assert _plies(result) == ["h4", "gxh4", "Qxh4+", "Ke6"]


def test_build_pgn_settles_a_move_that_fits_several_by_the_next_move_of_its_line() -> None:
    texts = _typed(
        "P - K R 4",
        "P x P",
        "Q x P ch",
        "K - K 3",
        "Q - Kt 4 ch",
        "K - B 3",
        "Q - Kt 5 ch",
        "K - K 3",
        "Q x P",
        "Q - Q 3",
    )
    result = build_pgn({"start_fen": THREE_CAPTURES, "moves": texts}, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert _sans(result["pgn"]) == CAPTURE_SANS
    assert result["readings"] == [
        {"path": "25w", "printed": "Q x P ch", "san": "Qxh4+", "notes": [CAPTURE_NOTES[2]]},
        {"path": "28w", "printed": "Q x P", "san": "Qxg7", "notes": [CAPTURE_NOTES[8]]},
    ]


def test_build_pgn_settles_a_variations_move_by_the_variations_own_next_move() -> None:
    line = _typed("P - K R 4", "P x P", "Q x P ch", "K - K 3")
    spec: Any = {
        "start_fen": THREE_CAPTURES,
        "moves": [{"san": "h4", "variations": [line]}, {"san": "gxh4"}],
    }
    result = build_pgn(spec, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert result["readings"] == [
        {"path": "24w/v1/25w", "printed": "Q x P ch", "san": "Qxh4+", "notes": [CAPTURE_NOTES[2]]}
    ]


def test_build_pgn_does_not_settle_a_variations_last_move_by_the_main_lines_next() -> None:
    # The main line goes on with the move that can be played after Qxh4+ only.
    line = _typed("P - K R 4", "P x P", "Q x P ch")
    spec: Any = {
        "start_fen": THREE_CAPTURES,
        "moves": [{"san": "h4", "variations": [line]}, *_typed("gxh4", "Qxh4+", "Ke6")],
    }
    result = build_pgn(spec, notation=DESCRIPTIVE)
    assert result["ok"] is False
    (error,) = result["errors"]
    assert (error["path"], error["move"]) == ("24w/v1/25w", "Q x P ch")
    assert error["candidates"] == ["Qxc6+", "Qxe5+", "Qxh4+"]


def test_build_pgn_reads_a_next_move_given_as_san_in_turn() -> None:
    settled: Any = {"start_fen": TWO_ROOKS, "moves": _typed("R - Q 1", "Kh8")}
    result = build_pgn(settled, notation=DESCRIPTIVE)
    assert result["ok"] is True, result["errors"]
    assert _sans(result["pgn"]) == ["Rhd1", "Kh8"]


@pytest.mark.parametrize("next_move", ["Rxa8", "R x R !!!?"])
def test_build_pgn_keeps_the_error_where_the_next_move_is_not_read_in_turn(next_move: str) -> None:
    # Rxa8 is SAN and not legal after either move; the annotation has no NAG.
    spec: Any = {"start_fen": TWO_ROOKS, "moves": _typed("R - Q 1", next_move)}
    result = build_pgn(spec, notation=DESCRIPTIVE)
    assert result["ok"] is False
    (error,) = result["errors"]
    assert (error["path"], error["move"]) == ("1w", "R - Q 1")
    assert error["candidates"] == ["Rad1", "Rhd1"]
    assert "readings" not in result


# The first 18 moves of Chess Fundamentals, Part II Game 3, as the book prints them, and the
# position they reach, in which both White rooks stand on the queen's wing: the rook from Q R 1, and
# the one from K R 1 on Q 1.
GAME_TO_18 = [
    "1. P - Q 4 Kt - K B 3",
    "2. Kt - K B 3 P - Q 3",
    "3. B - Kt 5 Q Kt - Q 2",
    "4. P - K 3 P - K 4",
    "5. Kt - B 3 P - B 3",
    "6. B - Q 3 B - K 2",
    "7. Q - K 2 Q - R 4",
    "8. O - O Kt - B 1",
    "9. K R - Q 1 B - Kt 5",
    "10. P - K R 3 B - R 4",
    "11. P x P P x P",
    "12. Kt - K 4 Kt x Kt",
    "13. B x B K x B",
    "14. B x Kt B - Kt 3",
    "15. Q - B 4 Kt - K 3",
    "16. P - Q Kt 4 Q - B 2",
    "17. B x B R P x B",
    "18. Q - K 4 K - B 3",
]
AFTER_18 = "r6r/ppq2pp1/2p1nkp1/4p3/1P2Q3/4PN1P/P1P2PP1/R2R2K1 w - - 2 19"
THEN = ["19. R - Q 3", "19. ........ Q R - Q 1", "20. Q R - Q 1", "P - K Kt 4"]
FROM_START = (
    'more than one legal move fits; "Q R" names a piece by the wing it stood on in the position '
    "these moves start from, and more than one stood there: give the game's moves from where the "
    "book begins it, so that they show which piece it is, or give this move in SAN"
)


def test_a_wing_naming_several_pieces_from_a_fen_says_to_give_the_moves_from_the_start() -> None:
    result = validate_moves(AFTER_18, THEN, notation=DESCRIPTIVE)
    assert result["ok"] is False
    error = result["error"]
    assert (error["index"], error["move"]) == (2, "Q R - Q 1")
    assert error["message"] == FROM_START
    assert error["candidates"] == ["Rad1", "Rdd1"]
    typed = _typed("R - Q 3", "Q R - Q 1", "Q R - Q 1", "P - K Kt 4")
    built = build_pgn({"start_fen": AFTER_18, "moves": typed}, notation=DESCRIPTIVE)
    assert built["ok"] is False
    (refused,) = built["errors"]
    assert (refused["path"], refused["message"]) == ("20w", FROM_START)
    assert refused["candidates"] == ["Rad1", "Rdd1"]


def test_the_same_moves_from_the_start_read_the_rook_that_began_on_the_wing() -> None:
    result = validate_moves("start", [*GAME_TO_18, *THEN], notation=DESCRIPTIVE)
    assert result["ok"] is True, result["error"]
    assert result["plies"][35]["fen"] == AFTER_18
    assert _plies(result)[-4:] == ["Rd3", "Rad8", "Rad1", "g5"]


def test_other_refusals_keep_the_text_that_says_only_to_give_the_move_in_san() -> None:
    result = validate_moves(TWO_ROOKS, ["R - Q 1", "K - B 1"], notation=DESCRIPTIVE)
    assert result["error"]["message"] == "more than one legal move fits; give the move meant in SAN"
    built = build_pgn(
        {"start_fen": TWO_ROOKS, "moves": [{"san": "R - Q 1"}, {"san": "K - B 1"}]},
        notation=DESCRIPTIVE,
    )
    assert built["errors"][0]["message"] == result["error"]["message"]
