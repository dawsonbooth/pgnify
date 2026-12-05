import time

import chess
import pytest

from pgnify.descriptive import marked_side, playable, read_line, read_move


def played(*sans: str) -> chess.Board:
    board = chess.Board()
    for san in sans:
        board.push_san(san)
    return board


WING_ERROR = (
    "no legal move fits with the wing read as where the piece stood when the moves began; "
    "candidates lists the moves that fit without the wing"
)


@pytest.mark.parametrize(
    ("text", "san"),
    [
        ("P - K 4", "e4"),
        ("P - Q B 4", "c4"),
        ("P - K Kt 3", "g3"),
        ("Kt - K B 3", "Nf3"),
        ("Kt - Q B 3", "Nc3"),
        ("N - K B 3", "Nf3"),
        ("P-K4", "e4"),
    ],
)
def test_white_squares_count_ranks_from_the_first_rank(text: str, san: str) -> None:
    assert read_move(chess.Board(), text).san == san


@pytest.mark.parametrize(
    ("text", "san"),
    [("P - K 4", "e5"), ("P - Q B 4", "c5"), ("Kt - K B 3", "Nf6"), ("P - Q R 3", "a6")],
)
def test_black_squares_count_ranks_from_the_eighth_rank(text: str, san: str) -> None:
    assert read_move(played("e4"), text).san == san


def test_a_file_name_without_its_wing_is_settled_by_the_legal_move() -> None:
    board = played("e4", "e5")
    assert read_move(board, "B - B 4").san == "Bc4"
    board = chess.Board("4k3/8/8/8/8/8/8/1N2K3 w - - 0 1")
    assert read_move(board, "Kt - B 3").san == "Nc3"


def test_a_file_name_without_its_wing_that_fits_two_moves_lists_both() -> None:
    reading = read_move(chess.Board(), "Kt - B 3")
    assert reading.move is None
    assert reading.error == "more than one legal move fits"
    assert reading.candidates == ("Nc3", "Nf3")


def test_a_pawn_move_to_either_wing_lists_both() -> None:
    reading = read_move(chess.Board(), "P - Kt 3")
    assert reading.candidates == ("b3", "g3")


@pytest.mark.parametrize(
    "text", ["R -  R 2", "R - R 2", "R\n-\nR\n2", "R -\n R 2", "R- R2", "R \u2013 R 2"]
)
def test_spacing_and_dashes_do_not_change_a_move(text: str) -> None:
    board = chess.Board("4k3/8/8/7R/8/8/8/4K3 w - - 0 1")
    assert read_move(board, text).san == "Rh2"


def test_a_capture_without_a_qualifier_reads_when_one_move_fits() -> None:
    board = played("e4", "d5")
    assert read_move(board, "P x P").san == "exd5"
    board = played("e4", "e5", "Nf3", "Nc6")
    assert read_move(board, "Kt x P").san == "Nxe5"
    assert read_move(board, "Kt x K P").san == "Nxe5"


def test_a_captured_pawn_is_named_by_the_file_it_stands_on() -> None:
    board = played("e4", "d5")
    assert read_move(board, "K P x Q P").san == "exd5"
    assert read_move(board, "K P x B P").move is None
    assert read_move(board, "K P x P").san == "exd5"
    board = played("e4", "d5", "exd5", "e6")
    assert read_move(board, "Q P x P").san == "dxe6"
    assert read_move(board, "P x K P").san == "dxe6"


def test_a_pawn_is_named_by_the_file_it_stands_on_not_the_file_it_started_on() -> None:
    board = played("e4", "d5", "exd5", "e6")
    assert read_move(board, "K P x P").move is None


def test_a_pawn_qualified_by_two_names_is_read_by_its_file() -> None:
    board = chess.Board()
    assert read_move(board, "K B P - B 4").san == "f4"
    assert read_move(board, "Q B P - B 4").san == "c4"
    assert read_move(board, "B P - B 4").candidates == ("c4", "f4")
    assert read_move(board, "K Kt P - Kt 3").san == "g3"


def test_a_captured_piece_is_named_by_where_it_started() -> None:
    board = played("e4", "Nc6", "Nf3", "Ne5")
    assert read_move(board, "Kt x Kt").san == "Nxe5"
    assert read_move(board, "Kt x Q Kt").san == "Nxe5"
    assert read_move(board, "Kt x K Kt").move is None


def test_a_captured_piece_is_named_by_its_wing_from_a_fen() -> None:
    board = chess.Board(played("e4", "Nc6", "Nf3", "Ne5").fen())
    assert read_move(board, "Kt x K Kt").san == "Nxe5"
    assert read_move(board, "Kt x Q Kt").move is None


def test_a_captured_rook_is_named_by_its_wing() -> None:
    board = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w - - 0 1")
    assert read_move(board, "R x Q R").san == "Rxa8+"
    assert read_move(board, "R x K R").san == "Rxh8+"
    assert read_move(board, "R x R").candidates == ("Rxa8+", "Rxh8+")


def test_a_piece_that_captures_keeps_its_own_name() -> None:
    board = played("Nf3", "e5", "Nxe5", "Nc6", "Nxc6")
    assert read_move(board, "Q P x Kt").san == "dxc6"
    assert read_move(board, "Q P x K Kt").san == "dxc6"
    assert read_move(board, "Q P x Q Kt").move is None


def test_a_moving_piece_is_named_by_the_square_it_started_on() -> None:
    board = played("Nc3", "a6", "Ne4", "a5", "Ng5", "a4")
    assert read_move(board, "Q Kt - B 3").san == "N5f3"
    assert read_move(board, "K Kt - B 3").san == "N1f3"
    assert read_move(board, "Kt - B 3").candidates == ("N1f3", "N5f3")


def test_a_moving_piece_is_named_by_its_wing_from_a_fen() -> None:
    board = chess.Board(played("Nc3", "a6", "Ne4", "a5", "Ng5", "a4").fen())
    assert read_move(board, "Q Kt - B 3").move is None
    assert read_move(board, "K Kt - B 3").candidates == ("N1f3", "N5f3")


def test_a_qualifier_that_fits_no_wing_from_a_fen_lists_the_moves_without_it() -> None:
    board = chess.Board("7k/8/8/8/8/8/8/4R2K w - - 0 1")
    reading = read_move(board, "Q R - K 3")
    assert reading.move is None
    assert reading.error == WING_ERROR
    assert reading.candidates == ("Re3",)


def test_a_qualifier_that_fits_nothing_from_the_initial_position_is_not_relaxed() -> None:
    reading = read_move(chess.Board(), "K Kt - Q B 3")
    assert reading.error == "no legal move fits"
    assert reading.candidates == ()


def test_a_moving_piece_is_named_by_its_wing_when_the_wing_settles_it() -> None:
    board = chess.Board("4k3/8/8/8/8/8/8/R3K2R w - - 0 1")
    assert read_move(board, "K R - Kt 1").san == "Rg1"
    assert read_move(board, "Q R - Q 1").san == "Rd1"


KINGSIDE_CASTLED = ("e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "O-O", "Nf6")
QUEENSIDE_CASTLED = (
    *("d4", "d5", "Nc3", "Nc6", "Bf4", "Bf5", "Qd2", "Qd7", "Nf3", "Nf6", "e3", "e6", "Be2", "Be7"),
    *("O-O-O", "O-O-O"),
)
CROSSED_ROOKS = ("a4", "a5", "Ra3", "Ra6", "Re3", "Re6", "h4", "h5", "Rhh3", "g6")


def test_a_rook_that_castled_kingside_is_the_king_rook() -> None:
    board = played(*KINGSIDE_CASTLED)
    assert read_move(board, "K R - K 1").san == "Re1"
    assert read_move(board, "R - K 1").san == "Re1"


def test_a_castled_king_that_moves_on_leaves_the_rooks_names_alone() -> None:
    board = played(*KINGSIDE_CASTLED, "d3", "d6", "Kh1", "h6")
    assert read_move(board, "K R - K 1").san == "Re1"


def test_a_rook_that_castled_queenside_is_the_queen_rook() -> None:
    board = played(*QUEENSIDE_CASTLED)
    assert read_move(board, "R - K 1").candidates == ("Rde1", "Rhe1")
    assert read_move(board, "Q R - K 1").san == "Rde1"
    assert read_move(board, "K R - K 1").san == "Rhe1"


def test_a_rook_is_named_by_the_wing_it_started_on_after_crossing_the_board() -> None:
    board = played(*CROSSED_ROOKS)
    assert read_move(board, "R - K Kt 3").candidates == ("Reg3", "Rhg3")
    assert read_move(board, "Q R - K Kt 3").san == "Reg3"
    assert read_move(board, "K R - K Kt 3").san == "Rhg3"


def test_a_board_made_from_a_fen_names_a_piece_by_the_wing_it_stood_on_when_made() -> None:
    board = chess.Board(played(*CROSSED_ROOKS).fen())
    assert read_move(board, "K R - K Kt 3").candidates == ("Reg3", "Rhg3")
    assert read_move(board, "Q R - K Kt 3").error == WING_ERROR


def test_pieces_are_followed_from_a_fen_through_the_moves_pushed_on_it() -> None:
    board = chess.Board("k7/8/8/8/7R/8/8/R5K1 w - - 0 1")
    readings = read_line(board, "1 R - Q 4, K - Kt 2; 2 Q R - K 1, K - R 2; 3 Q R - K 4")
    assert [r.san for r in readings] == ["Rd4+", "Kb7", "Re1", "Ka7", "Ree4"]


def test_a_wing_is_the_king_wing_from_the_e_file_and_the_queen_wing_to_the_d_file() -> None:
    board = chess.Board("7k/8/8/8/8/8/8/3RR2K w - - 0 1")
    assert read_move(board, "Q R - Q 2").san == "Rd2"
    assert read_move(board, "K R - K 2").san == "Re2"
    assert read_move(board, "K R - Q 2").move is None


def test_a_promoted_rook_has_no_wing_to_be_named_by() -> None:
    board = chess.Board("7k/1P6/8/8/8/8/8/4K3 w - - 0 1")
    board.push_san("b8=R+")
    board.push_san("Kg7")
    assert read_move(board, "R - Q 8").san == "Rd8"
    assert read_move(board, "Q R - Q 8").move is None


def test_a_promoted_rook_that_moves_on_leaves_the_other_pieces_readable() -> None:
    board = chess.Board("7k/1P6/8/8/8/8/8/R3K3 w - - 0 1")
    for san in ("b8=R+", "Kg7", "Rd8", "Kf7"):
        board.push_san(san)
    assert read_move(board, "R - Q 1").candidates == ("Rad1", "Rdd1")
    assert read_move(board, "Q R - Q 1").san == "Rad1"


def test_a_rook_that_promotes_by_capturing_does_not_take_the_name_of_the_piece_it_took() -> None:
    board = chess.Board("1r5k/P7/8/8/8/8/8/K7 w - - 0 1")
    board.push_san("axb8=R+")
    board.push_san("Kg7")
    assert read_move(board, "R - Q 8").san == "Rd8"
    assert read_move(board, "Q R - Q 8").move is None


@pytest.mark.parametrize("text", ["Castles", "O - O", "Castles K R", "0-0"])
def test_castles_and_o_o_read_as_kingside_castling(text: str) -> None:
    board = chess.Board("4k3/8/8/8/8/8/8/4K2R w K - 0 1")
    assert read_move(board, text).san == "O-O"


@pytest.mark.parametrize("text", ["Castles", "O - O - O", "Castles Q R", "O-O-O"])
def test_castles_and_o_o_o_read_as_queenside_castling(text: str) -> None:
    board = chess.Board("4k3/8/8/8/8/8/8/R3K3 w Q - 0 1")
    assert read_move(board, text).san == "O-O-O"


def test_black_castles_on_the_wing_its_rook_names() -> None:
    board = chess.Board("r3k2r/8/8/8/8/8/8/4K3 b kq - 0 1")
    assert read_move(board, "Castles K R").san == "O-O"
    assert read_move(board, "Castles Q R").san == "O-O-O"


@pytest.mark.parametrize(
    ("text", "san"),
    [
        ("Castles (Q)", "O-O-O"),
        ("Castles Q", "O-O-O"),
        ("Castles Q R", "O-O-O"),
        ("Castles (K)", "O-O"),
        ("Castles K", "O-O"),
        ("Castles K R", "O-O"),
    ],
)
def test_castles_names_its_side_by_the_rook_or_the_wing(text: str, san: str) -> None:
    board = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    assert read_move(board, text).san == san


def test_castles_without_a_side_fits_two_moves_when_both_are_legal() -> None:
    board = chess.Board("4k3/8/8/8/8/8/8/R3K2R w KQ - 0 1")
    reading = read_move(board, "Castles")
    assert reading.error == "more than one legal move fits"
    assert reading.candidates == ("O-O", "O-O-O")


def test_castling_that_is_not_legal_fits_nothing() -> None:
    reading = read_move(chess.Board(), "Castles")
    assert reading.error == "no legal move fits"


def test_the_king_does_not_castle_by_a_plain_king_move() -> None:
    board = chess.Board("4k3/8/8/8/8/8/8/4K2R w K - 0 1")
    assert read_move(board, "K - Kt 1").move is None
    assert read_move(board, "K - B 1").san == "Kf1"


@pytest.mark.parametrize(
    ("text", "san"),
    [
        ("P - R 8 (Q)", "a8=Q+"),
        ("P - R 8 = Q", "a8=Q+"),
        ("P - R 8 queens", "a8=Q+"),
        ("P - R 8 (Kt)", "a8=N"),
        ("P - R 8 = R", "a8=R+"),
        ("P - R 8 (B)", "a8=B"),
    ],
)
def test_promotion_with_the_piece_chosen(text: str, san: str) -> None:
    board = chess.Board("7k/P7/8/8/8/8/8/K7 w - - 0 1")
    assert read_move(board, text).san == san


def test_promotion_without_a_piece_fits_four_moves() -> None:
    board = chess.Board("7k/P7/8/8/8/8/8/K7 w - - 0 1")
    reading = read_move(board, "P - R 8")
    assert reading.error == "more than one legal move fits"
    assert reading.candidates == ("a8=B", "a8=N", "a8=Q+", "a8=R+")


def test_a_capture_onto_the_last_rank_promotes_to_the_piece_printed() -> None:
    board = chess.Board("1r5k/P7/8/8/8/8/8/K7 w - - 0 1")
    assert read_move(board, "P x R (Q)").san == "axb8=Q+"
    assert read_move(board, "P x Kt P").move is None


def test_a_promotion_piece_in_brackets_is_part_of_the_move_not_a_mark_that_settles() -> None:
    board = chess.Board("1r1r3k/P1P5/8/8/8/8/8/K7 w - - 0 1")
    reading = read_move(board, "P x R (Q)")
    assert reading.candidates == ("axb8=Q", "cxb8=Q", "cxd8=Q+")
    assert reading.error == "more than one legal move fits"


def test_a_black_pawn_promotes_on_its_own_eighth_rank() -> None:
    board = chess.Board("7k/8/8/8/8/8/p7/7K b - - 0 1")
    assert read_move(board, "P - R 8 (Q)").san == "a1=Q+"


def test_a_promotion_mark_on_a_move_that_does_not_promote_is_noted() -> None:
    reading = read_move(chess.Board(), "P - K 4 (Q)")
    assert reading.san == "e4"
    assert reading.notes == ("printed as a promotion, but the move does not promote",)


EN_PASSANT = "4k3/8/5p2/3pP3/8/8/8/4K3 w - d6 0 1"


def test_en_passant_is_read_with_its_mark() -> None:
    reading = read_move(chess.Board(EN_PASSANT), "P x P e. p.")
    assert reading.san == "exd6"
    assert reading.notes == (
        "the printed e. p. mark settled which of the moves that fit was meant",
    )


def test_a_capture_that_fits_an_en_passant_and_an_ordinary_move_lists_both_without_the_mark() -> (
    None
):
    reading = read_move(chess.Board(EN_PASSANT), "P x P")
    assert reading.candidates == ("exd6", "exf6")


def test_an_en_passant_mark_on_another_capture_is_noted() -> None:
    board = chess.Board("4k3/8/5p2/4P3/8/8/8/4K3 w - - 0 1")
    reading = read_move(board, "P x P e.p.")
    assert reading.san == "exf6"
    assert reading.notes == ("printed as en passant, but the move is not",)


def test_the_captured_pawn_of_an_en_passant_is_read_by_its_own_file() -> None:
    board = chess.Board(EN_PASSANT)
    assert read_move(board, "P x Q P e.p.").san == "exd6"
    assert read_move(board, "P x B P").san == "exf6"


def test_a_check_mark_on_a_move_that_mates_leaves_no_note() -> None:
    board = played("e4", "e5", "Qh5", "Nc6", "Bc4", "Nf6")
    reading = read_move(board, "Q x B P ch")
    assert reading.san == "Qxf7#"
    assert reading.notes == ()


def test_a_check_mark_on_a_move_without_check_is_noted_not_refused() -> None:
    reading = read_move(chess.Board(), "P - K 4 ch")
    assert reading.san == "e4"
    assert reading.notes == ("printed with check, but the move gives none",)


def test_a_check_printed_and_given_leaves_no_note() -> None:
    board = chess.Board("4k3/8/8/8/8/8/8/R3K3 w - - 0 1")
    reading = read_move(board, "R - R 8 ch")
    assert reading.san == "Ra8+"
    assert reading.notes == ()


def test_a_mate_mark_that_matches_leaves_no_note() -> None:
    board = played("f3", "e5", "g4")
    reading = read_move(board, "Q - R 5 mate")
    assert reading.san == "Qh4#"
    assert reading.notes == ()


def test_a_mate_mark_on_a_move_that_does_not_mate_is_noted() -> None:
    reading = read_move(played("e4"), "Kt - K B 3 ch mate")
    assert reading.san == "Nf6"
    assert reading.notes == (
        "printed with check, but the move gives none",
        "printed with mate, but the move does not mate",
    )


def test_a_discovered_check_mark_on_a_discovered_check_leaves_no_note() -> None:
    board = chess.Board("4k3/8/8/8/8/8/4B3/4RK2 w - - 0 1")
    assert read_move(board, "B - Q 3 dis. ch").notes == ()


def test_a_double_check_mark_on_a_single_check_is_noted() -> None:
    board = chess.Board("4k3/8/8/8/8/8/4B3/4RK2 w - - 0 1")
    noted = read_move(board, "B - Q 3 dbl. ch")
    assert noted.san == "Bd3+"
    assert noted.notes == ("printed as a double check, but the move gives a single check",)


def test_a_double_check_mark_on_a_double_check_leaves_no_note() -> None:
    board = chess.Board("4k3/8/8/8/8/8/4B3/4RK2 w - - 0 1")
    reading = read_move(board, "B - Q Kt 5 dbl. ch")
    assert reading.san == "Bb5+"
    assert reading.notes == ()


def test_a_discovered_check_mark_on_a_check_the_moved_piece_gives_is_noted() -> None:
    board = chess.Board("4k3/8/8/8/8/8/8/R3K3 w - - 0 1")
    reading = read_move(board, "R - R 8 dis. ch")
    assert reading.notes == ("printed as a discovered check, but the moved piece alone gives it",)


ROOK_ON_E5 = "5k2/8/8/4R3/8/8/8/7K w - - 0 1"


def test_a_check_mark_settles_which_of_two_moves_was_meant() -> None:
    board = chess.Board(ROOK_ON_E5)
    assert read_move(board, "R - B 5").candidates == ("Rc5", "Rf5+")
    reading = read_move(board, "R - B 5 ch")
    assert reading.san == "Rf5+"
    assert reading.notes == (
        "the printed check mark settled which of the moves that fit was meant",
    )


def test_a_check_mark_that_fits_none_of_the_moves_leaves_them_all() -> None:
    reading = read_move(chess.Board("7k/8/8/4R3/8/8/8/7K w - - 0 1"), "R - B 5 ch")
    assert reading.move is None
    assert reading.error == "more than one legal move fits"
    assert reading.candidates == ("Rc5", "Rf5")


def test_a_check_mark_that_fits_several_of_the_moves_leaves_those() -> None:
    board = chess.Board("3k4/8/8/8/8/8/8/R6R w - - 0 1")
    reading = read_move(board, "R - Q 1 ch")
    assert reading.move is None
    assert reading.error == "more than one legal move fits"
    assert reading.candidates == ("Rad1+", "Rhd1+")


def test_a_check_mark_that_narrows_the_moves_without_settling_one_leaves_all_of_them() -> None:
    board = chess.Board("N3k3/8/N7/4N3/8/8/8/6K1 w - - 0 1")
    reading = read_move(board, "Kt - B 7 ch")
    assert reading.candidates == ("N6c7+", "N8c7+", "Nf7")


def test_a_discovered_check_mark_settles_between_a_direct_and_a_discovered_check() -> None:
    board = chess.Board("4k3/8/N7/4N3/8/8/8/4R1K1 w - - 0 1")
    assert read_move(board, "Kt - B 7 ch").candidates == ("Nc7+", "Nf7+")
    reading = read_move(board, "Kt - B 7 dis. ch")
    assert reading.san == "Nf7+"
    assert reading.notes == (
        "the printed dis. ch mark settled which of the moves that fit was meant",
    )


def test_a_mate_mark_settles_which_of_two_moves_was_meant() -> None:
    board = chess.Board("6k1/5pp1/8/8/8/8/8/R6R w - - 0 1")
    assert read_move(board, "R - R 8 ch").candidates == ("Ra8#", "Rh8+")
    reading = read_move(board, "R - R 8 mate")
    assert reading.san == "Ra8#"
    assert reading.notes == ("the printed mate mark settled which of the moves that fit was meant",)


@pytest.mark.parametrize(
    ("text", "annotation"),
    [("P - K 4 !", "!"), ("P - K 4?", "?"), ("P - K 4 !!", "!!"), ("P - K 4 ?!", "?!")],
)
def test_an_annotation_is_returned_apart_from_the_move(text: str, annotation: str) -> None:
    reading = read_move(chess.Board(), text)
    assert reading.san == "e4"
    assert reading.annotation == annotation


def test_a_square_in_brackets_names_where_the_mover_stands() -> None:
    board = chess.Board("7k/8/8/8/8/8/8/R3R1K1 w - - 0 1")
    assert read_move(board, "R (K 1) - Q 1").san == "Red1"
    assert read_move(board, "R (Q R 1) - Q 1").san == "Rad1"
    assert read_move(board, "R - Q 1").candidates == ("Rad1", "Red1")


def test_a_black_mover_in_brackets_counts_from_black() -> None:
    board = chess.Board("r3r1k1/8/8/8/8/8/8/7K b - - 0 1")
    assert read_move(board, "R (K 1) - Q 1").san == "Red8"


def test_a_square_in_brackets_after_the_captured_piece_names_where_it_stands() -> None:
    board = chess.Board("4k3/8/8/3p1p2/8/8/8/3QK3 w - - 0 1")
    assert read_move(board, "Q x P (Q 5)").san == "Qxd5"
    assert read_move(board, "Q x P (K B 5)").move is None


def test_a_capital_x_reads_as_a_capture() -> None:
    assert read_move(played("e4", "d5"), "P X P").san == "exd5"


@pytest.mark.parametrize(
    ("text", "san"), [("P K 4", "e4"), ("Kt K B 3", "Nf3"), ("K B P B 4", "f4")]
)
def test_a_move_without_its_hyphen_reads_with_a_note(text: str, san: str) -> None:
    reading = read_move(chess.Board(), text)
    assert reading.san == san
    assert reading.notes == ("printed without the hyphen between the piece and its square",)


def test_a_move_without_its_hyphen_that_fits_several_lists_them() -> None:
    reading = read_move(chess.Board(), "Kt B 3")
    assert reading.candidates == ("Nc3", "Nf3")


@pytest.mark.parametrize("text", ["P K", "K K 4 4", "B P", "4"])
def test_text_without_a_hyphen_that_is_not_a_piece_and_a_square_is_refused(text: str) -> None:
    error = read_move(chess.Board(), text).error
    assert error is not None
    assert error.startswith("not a move in English descriptive notation")


def test_a_move_that_fits_no_legal_move_is_an_error_with_no_candidates() -> None:
    reading = read_move(chess.Board(), "P - K 5")
    assert reading.move is None
    assert reading.san is None
    assert reading.error == "no legal move fits"
    assert reading.candidates == ()


def test_a_capture_of_nothing_fits_no_legal_move() -> None:
    assert read_move(chess.Board(), "Kt x P").error == "no legal move fits"


def test_a_plain_move_onto_a_capture_square_fits_no_legal_move() -> None:
    assert read_move(played("e4", "d5"), "P - Q 5").error == "no legal move fits"


@pytest.mark.parametrize("text", ["", "Resigns", "e4", "R", "Kt - ", "P x", "K K - K 2", "P - K"])
def test_text_that_is_not_a_move_is_refused_with_its_reason(text: str) -> None:
    reading = read_move(chess.Board(), text)
    assert reading.move is None
    assert reading.error is not None
    assert reading.error.startswith("not a move in English descriptive notation")


def test_reading_a_move_does_not_change_the_board() -> None:
    board = played("e4")
    read_move(board, "P - K 4")
    assert board.move_stack == [chess.Move.from_uci("e2e4")]


def test_the_reading_keeps_the_text_as_printed() -> None:
    reading = read_move(chess.Board(), "P -  K 4 !")
    assert reading.text == "P -  K 4 !"
    assert reading.move == chess.Move.from_uci("e2e4")


def test_a_line_reads_move_by_move_from_a_board() -> None:
    readings = read_line(chess.Board(), "1 P - K 4, P - K 4; 2 Kt - K B 3, Kt - Q B 3.")
    assert [r.san for r in readings] == ["e4", "e5", "Nf3", "Nc6"]


def test_a_line_may_begin_with_blacks_move() -> None:
    board = played("e4")
    readings = read_line(board, "1... P - K 4; 2 Kt - K B 3, Kt - Q B 3")
    assert [r.san for r in readings] == ["e5", "Nf3", "Nc6"]


def test_a_line_reads_with_periods_after_its_numbers() -> None:
    readings = read_line(chess.Board(), "1. P - K 4, P - K 4; 2. Kt - K B 3")
    assert [r.san for r in readings] == ["e4", "e5", "Nf3"]


def test_a_line_split_across_lines_reads_as_one() -> None:
    text = "1 P - K 4, P -\n K 4; 2 Kt -\n K B 3, Kt - Q\n B 3."
    assert [r.san for r in read_line(chess.Board(), text)] == ["e4", "e5", "Nf3", "Nc6"]


def test_a_line_tracks_the_origin_of_each_piece_through_its_moves() -> None:
    text = (
        "1 Kt - Q B 3, P - Q R 3; 2 Kt - K 4, P - Q R 4; 3 Kt - K Kt 5, P - Q R 5; 4 Q Kt - K B 3"
    )
    readings = read_line(chess.Board(), text)
    assert readings[-1].san == "N5f3"


def test_a_line_leaves_the_board_it_was_given_alone() -> None:
    board = chess.Board()
    read_line(board, "1 P - K 4, P - K 4")
    assert not board.move_stack


def test_a_line_stops_at_the_first_move_that_does_not_read() -> None:
    readings = read_line(chess.Board(), "1 P - K 4, P - K 5; 2 Kt - K B 3")
    assert [r.san for r in readings] == ["e4", None]
    assert readings[1].error == "no legal move fits"


def test_a_line_stops_at_a_move_that_fits_several() -> None:
    readings = read_line(chess.Board(), "1 Kt - B 3, P - K 4")
    assert len(readings) == 1
    assert readings[0].candidates == ("Nc3", "Nf3")


def test_a_move_number_that_marks_the_other_side_is_an_error() -> None:
    readings = read_line(chess.Board(), "1... P - K 4")
    assert readings[0].move is None
    assert readings[0].error == "the move number marks Black's move, but White is to move"


def test_a_move_number_without_periods_marks_whites_move() -> None:
    assert [r.san for r in read_line(chess.Board(), "1 P - K 4")] == ["e4"]
    readings = read_line(played("e4"), "1 P - K 4")
    assert readings[0].error == "the move number marks White's move, but Black is to move"


@pytest.mark.parametrize(
    "text",
    ["1... P - K 4", "1. ... P - K 4", "1 . . . P - K 4", "1\u2026 P - K 4", "1. \u2026 P - K 4"],
)
def test_a_run_of_periods_after_a_move_number_marks_blacks_move(text: str) -> None:
    assert [r.san for r in read_line(played("e4"), text)] == ["e5"]
    assert read_line(chess.Board(), text)[0].error is not None


def test_a_line_with_castling_in_it_is_not_taken_for_a_move_number() -> None:
    board = played("e4", "e5", "Nf3", "Nc6", "Bc4", "Nf6", "Nc3", "Bc5")
    assert [r.san for r in read_line(board, "4 0-0, 0-0")] == ["O-O", "O-O"]
    assert [r.san for r in read_line(board, "4 O - O, O - O")] == ["O-O", "O-O"]
    assert [r.san for r in read_line(board, "0-0, 0-0")] == ["O-O", "O-O"]


def test_a_line_reads_marks_that_match_with_no_notes() -> None:
    readings = read_line(
        chess.Board("4k3/8/8/8/8/8/8/R3K3 w - - 0 1"), "1 R - R 8 ch, K - Q 2; 2 R - R 7 ch"
    )
    assert [r.san for r in readings] == ["Ra8+", "Kd7", "Ra7+"]
    assert all(not r.notes for r in readings)


def test_moves_printed_side_by_side_read_as_whites_and_blacks() -> None:
    text = "1. P - K 4      P - K 4\n2. Kt - K B 3     Kt - Q B 3"
    assert [r.san for r in read_line(chess.Board(), text)] == ["e4", "e5", "Nf3", "Nc6"]


def test_side_by_side_moves_split_after_a_capture_and_after_a_check_mark() -> None:
    board = chess.Board("4k3/8/8/3p4/4P3/8/8/R3K3 w - - 0 1")
    readings = read_line(board, "1. P x P      K - K 2")
    assert [r.san for r in readings] == ["exd5", "Ke7"]
    board = chess.Board("4k3/8/8/8/8/8/8/R3K3 w - - 0 1")
    readings = read_line(board, "1. R - R 8 ch      K - Q 2")
    assert [r.san for r in readings] == ["Ra8+", "Kd7"]


def test_side_by_side_moves_split_after_castles_and_after_a_capture_with_check() -> None:
    board = chess.Board("r3k3/8/8/8/8/8/8/R3K2R w KQq - 0 1")
    readings = read_line(board, "1. Castles K R    Castles Q R")
    assert [r.san for r in readings] == ["O-O", "O-O-O"]
    board = chess.Board("3rk3/8/8/8/8/8/8/R2QK3 w - - 0 1")
    assert [r.san for r in read_line(board, "1. Q x R ch     K x Q")] == ["Qxd8+", "Kxd8"]


def test_rows_run_together_on_one_line_split_at_each_move_number() -> None:
    text = "1. P - K 4 P - K 4 2. Kt - K B 3 Kt - Q B 3"
    assert [r.san for r in read_line(chess.Board(), text)] == ["e4", "e5", "Nf3", "Nc6"]


def test_a_row_with_a_black_move_only() -> None:
    readings = read_line(played("e4"), "1. ........ P - K 4")
    assert [r.san for r in readings] == ["e5"]


@pytest.mark.parametrize(
    "row",
    [
        "Castles      Q R - Q 1",
        "Castles      K R - K 1",
        "Castles      Q Kt - Q 2",
        "Castles   K Kt - B 3",
        "Castles      Q B - K 3",
        "Q x Q    Kt P x Q",
        "B x Q    B P x B",
        "R x Q    Kt P x R",
    ],
)
def test_a_row_that_splits_into_moves_in_more_than_one_way_is_refused(row: str) -> None:
    readings = read_line(chess.Board(), f"12. {row}")
    assert len(readings) == 1
    assert readings[0].move is None
    assert readings[0].error is not None
    assert readings[0].error.startswith("the row splits into moves in more than one way: '")


def test_a_row_is_not_split_by_which_of_its_readings_is_legal() -> None:
    board = chess.Board("7k/1p6/q7/8/8/2p5/3nQ3/7K w - - 0 1")
    readings = read_line(board, "1. Q x Q        Kt P x Q")
    assert [r.san for r in readings] == [None]
    assert readings[0].error == (
        "the row splits into moves in more than one way: 'Q x Q' | 'Kt P x Q'; "
        "'Q x Q Kt' | 'P x Q'; "
        "give its moves apart, as a list or separated by commas"
    )
    board = chess.Board("r4rk1/8/8/8/8/8/8/R3K2R w KQ - 0 1")
    readings = read_line(board, "12. Castles        Q R - Q 1")
    assert [r.san for r in readings] == [None]


def test_the_same_moves_split_by_commas_read_as_they_are_printed() -> None:
    board = chess.Board("7k/1p6/q7/8/8/2p5/3nQ3/7K w - - 0 1")
    assert [r.san for r in read_line(board, "1 Q x Q, Kt P x Q")] == ["Qxa6", "bxa6"]


def test_a_mark_ends_a_move_so_that_it_does_not_start_the_next_one() -> None:
    board = chess.Board("7k/8/6p1/7q/8/8/4Q3/K7 w - - 0 1")
    readings = read_line(board, "1. Q x Q ch      Kt P x Q")
    assert [r.san for r in readings] == ["Qxh5+", "gxh5"]


def test_a_rows_moves_stay_one_way_when_a_bracket_or_a_castle_ends_a_move() -> None:
    board = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    readings = read_line(board, "1. Castles (K R)    Castles (Q R)")
    assert [r.san for r in readings] == ["O-O", "O-O-O"]


def test_a_long_row_reads_move_by_move() -> None:
    board = chess.Board("4k3/8/8/8/8/8/8/R3K3 w - - 0 1")
    readings = read_line(board, " ".join(["R - R 2 K - Q 1 R - R 1 K - K 1"] * 20))
    assert len(readings) == 80
    assert all(reading.move is not None for reading in readings)


@pytest.mark.parametrize(
    "word",
    ["Resigns.", "Resigns", "Draw", "Draw.", "Draws", "Wins.", "resigns.", "resigns"],
)
def test_a_word_that_ends_a_game_ends_a_rows_moves_and_is_not_read_as_a_move(word: str) -> None:
    board = chess.Board("3rk3/8/8/8/8/8/8/R2QK3 w - - 0 1")
    readings = read_line(board, f"25. Q x R ch     {word}")
    assert [(r.text, r.san, r.error) for r in readings] == [("Q x R ch", "Qxd8+", None)]


def test_a_move_number_after_a_capture_that_ends_in_a_piece_name_starts_a_new_row() -> None:
    board = chess.Board("4k3/8/8/3p4/4P3/8/8/4K3 b - - 0 1")
    readings = read_line(board, "1... P x P 2. K - K 2 K - Q 2")
    assert [r.san for r in readings] == ["dxe4", "Ke2", "Kd7"]


def test_a_move_number_after_an_en_passant_capture_starts_a_new_row() -> None:
    board = chess.Board("4k3/8/8/8/3p4/8/4P3/4K3 w - - 0 1")
    readings = read_line(board, "1. P - K 4 P x P e. p. 2. K - K 2")
    assert [r.san for r in readings] == ["e4", "dxe3", "Ke2"]


def test_a_rank_digit_before_a_full_stop_does_not_start_a_new_row() -> None:
    readings = read_line(chess.Board(), "1. Kt - Q B 3. 1... P - K 4")
    assert [r.san for r in readings] == ["Nc3", "e5"]
    readings = read_line(chess.Board(), "1. P - K 4, P - K 4; 2. Kt - Q B 3.")
    assert [r.san for r in readings] == ["e4", "e5", "Nc3"]


def test_a_long_row_that_ends_in_text_that_is_not_a_move_is_refused_in_well_under_a_second() -> (
    None
):
    started = time.perf_counter()
    readings = read_line(chess.Board(), " ".join(["Castles Q R - Q 1"] * 24 + ["x"]))
    assert time.perf_counter() - started < 0.5
    assert len(readings) == 1
    assert readings[0].error is not None
    assert readings[0].error.startswith("not a move in English descriptive notation")


@pytest.mark.parametrize(
    ("text", "side"),
    [
        ("1. P - K 4", chess.WHITE),
        ("1 P - K 4", chess.WHITE),
        ("12. Kt - K B 3   Kt - Q B 3", chess.WHITE),
        ("3... P - K 4", chess.BLACK),
        ("3. . . P - K 4", chess.BLACK),
        ("3\u2026 P - K 4", chess.BLACK),
        ("2. Kt - K B 3; 1... P - K 4", chess.WHITE),
        ("P - K 4", None),
        ("", None),
    ],
)
def test_the_side_the_first_move_number_marks_is_read_as_a_line_reads_it(
    text: str, side: chess.Color | None
) -> None:
    assert marked_side(text) is side


def test_cells_run_together_are_split_where_exactly_one_split_gives_moves() -> None:
    readings = read_line(played("e4", "d5"), "2. P \u00d7 PQ \u00d7 P")
    assert [(r.text, r.san) for r in readings] == [("P \u00d7 P", "exd5"), ("Q \u00d7 P", "Qxd5")]


def test_cells_run_together_that_split_two_ways_are_refused_naming_the_splits() -> None:
    # Without a space, "Q x Q" and "Kt P x P" are as much a row as "Q x Q Kt" and "P x P".
    readings = read_line(chess.Board(), "1. QxQKtPxP")
    assert len(readings) == 1
    assert readings[0].move is None
    assert readings[0].error == (
        "the row splits into moves in more than one way: 'QxQ' | 'KtPxP'; 'QxQKt' | 'PxP'; "
        "give its moves apart, as a list or separated by commas"
    )


def test_cells_run_together_with_a_mark_after_the_second_read_the_mark_with_it() -> None:
    readings = read_line(played("e4", "d5"), "2. P x PQ x P ch")
    assert [r.san for r in readings] == ["exd5", "Qxd5"]
    assert readings[0].notes == ()
    assert readings[1].notes == ("printed with check, but the move gives none",)


def test_cells_run_together_with_a_missing_hyphen_and_an_annotation_at_the_join() -> None:
    board = chess.Board("6k1/8/8/3q4/8/4P3/8/6K1 w - - 0 30")
    readings = read_line(board, "30. P K 4 !Q - Q 8 ch")
    assert [r.san for r in readings] == ["e4", "Qd1+"]
    assert readings[0].annotation == "!"
    assert readings[0].notes == ("printed without the hyphen between the piece and its square",)
    assert readings[1].notes == ()


def test_cells_run_together_in_a_row_among_rows_are_split_before_the_next_number() -> None:
    readings = read_line(played("e4", "d5"), "2. P x PQ x P 3. Kt - Q B 3 P - K 3")
    assert [r.san for r in readings] == ["exd5", "Qxd5", "Nc3", "e6"]


def test_a_split_beside_a_space_is_tried_with_the_others_and_two_ways_are_refused() -> None:
    # "Q x Q Kt P x Q" with a space splits after "Q x Q" and, as the cells ran together, also
    # after "Q x Q Kt"; both read, so the row is refused, whichever is legal.
    board = chess.Board("6k1/1p6/q1n5/8/Q7/8/8/6K1 w - - 0 1")
    readings = read_line(board, "1. Q \u00d7 QKt P \u00d7 Q")
    assert [r.san for r in readings] == [None]
    assert readings[0].error == (
        "the row splits into moves in more than one way: 'Q \u00d7 Q' | 'Kt P \u00d7 Q'; "
        "'Q \u00d7 QKt' | 'P \u00d7 Q'; give its moves apart, as a list or separated by commas"
    )


def test_castles_run_into_the_next_cell_is_refused_as_it_is_with_a_space() -> None:
    board = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    for text in ("1. CastlesQ R - Q 1", "1. Castles Q R - Q 1"):
        (reading,) = read_line(board, text)
        assert reading.move is None
        assert reading.error is not None
        assert reading.error.startswith("the row splits into moves in more than one way")


def test_a_move_ending_in_e_p_run_into_the_next_cell_reads_as_two_moves() -> None:
    board = chess.Board("4k1n1/8/8/3pP3/8/8/8/4K3 w - d6 0 2")
    readings = read_line(board, "2. P x P e. p.Kt - B 3")
    assert [(r.text, r.san) for r in readings] == [("P x P e. p.", "exd6"), ("Kt - B 3", "Nf6")]


def test_a_split_is_never_made_just_before_a_period() -> None:
    board = chess.Board("6k1/8/8/8/8/8/8/Q5K1 w - - 0 1")
    readings = read_line(board, "1. Q - Q R 8 ch.K - R 2")
    assert [(r.text, r.san) for r in readings] == [("Q - Q R 8 ch.", "Qa8+"), ("K - R 2", "Kh7")]


def test_a_castles_after_a_mark_is_a_move_after_a_mark() -> None:
    board = chess.Board("r3k2r/pppq1ppp/2n1bn2/3pp3/1b1PP3/2NBBN2/PPPQ1PPP/R3K2R w Kk - 0 9")
    readings = read_line(board, "9. P - K R 3 ! Castles")
    assert [r.san for r in readings] == ["h3", "O-O"]
    assert readings[0].annotation == "!"


def test_a_comma_or_semicolon_ends_a_move_it_follows() -> None:
    assert read_move(chess.Board(), "P - K 4 ch;").san == "e4"
    assert read_move(chess.Board(), "P - K 4,").san == "e4"


# White's rooks on a1 and h1 can both go to d1; Black's rook on a8 can capture White's rook on a1,
# if it stays there, and Black's king can go to f8 after either move.
TWO_ROOKS = "r5k1/8/8/8/8/8/4K3/R6R w - - 0 1"
# White's knights on b5 and f5 can both go to d6; the one on b5 stands between the rook on b1 and
# Black's king on b8, so that Nbd6 gives check and Nfd6 does not.
DISCOVERED_CHECK = "1k6/p7/8/1N3N2/8/8/8/1R4K1 w - - 0 1"
BOTH_ROOKS = ("Rad1", "Rhd1")
# White's knights on b5 and f5 can both go to d6; Black's pawns on e6 and g6 attack f5 only.
TWO_KNIGHTS = "7k/8/4p1p1/1N3N2/8/8/8/K7 w - - 0 1"
# A queen capture fits three moves in check here, and K - Kt 2 can be played after only one of them.
THREE_CAPTURES = "1q6/2kp4/pp5p/3p1p2/p2Q4/3NP1NP/PPP2B2/1K6 w - - 0 31"
# Here a queen capture fits four moves, of which three give check and Qxa4 does not; K - Kt 2 can be
# played after Qxc3+ and after Qxa4, and Q - Q 1 only after Qxa4.
FOUR_CAPTURES = "1q6/2kp4/pp5p/5p2/p2Q4/2pNP1NP/PP3B2/1K6 w - - 0 32"


def _settled_note(fit: str, next_move: str, san: str) -> str:
    return (
        f"the next move, {next_move!r}, settled which of the moves that fit ({fit}) was meant: "
        f"it can be played only after {san}"
    )


def test_a_move_that_fits_several_is_the_one_after_which_the_next_move_can_be_played() -> None:
    board = chess.Board(TWO_ROOKS)
    assert read_move(board, "R - Q 1").candidates == BOTH_ROOKS
    first, second = read_line(board, "1. R - Q 1; R x R")
    assert (first.san, first.move) == ("Rhd1", chess.Move.from_uci("h1d1"))
    assert first.error is None and first.candidates == ()
    assert first.notes == (_settled_note("Rad1, Rhd1", "R x R", "Rhd1"),)
    assert second.san == "Rxa1"


def test_the_next_move_settles_across_rows_and_within_a_row() -> None:
    board = chess.Board(TWO_ROOKS)
    for text in ("1. R - Q 1 R x R", "1. R - Q 1,\nR x R", "1. R - Q 1; 1... R x R"):
        readings = read_line(board, text)
        assert [reading.san for reading in readings] == ["Rhd1", "Rxa1"], text
        assert len(readings[0].notes) == 1, text


def test_the_next_move_settles_a_move_that_fits_three() -> None:
    board = chess.Board(THREE_CAPTURES)
    readings = read_line(board, "31. P - Q B 4, P x P; 32. Q x P ch, K - Kt 2")
    assert [reading.san for reading in readings] == ["c4", "dxc4", "Qxc4+", "Kb7"]
    assert readings[2].notes == (_settled_note("Qxb6+, Qxc4+, Qxd7+", "K - Kt 2", "Qxc4+"),)


def test_only_moves_that_agree_with_the_marks_are_tried() -> None:
    board = chess.Board(FOUR_CAPTURES)
    assert read_move(board, "Q x P").candidates == ("Qxa4", "Qxb6+", "Qxc3+", "Qxd7+")
    assert read_move(board, "Q x P ch").candidates == ("Qxa4", "Qxb6+", "Qxc3+", "Qxd7+")
    reading, _ = read_line(board, "32. Q x P ch, K - Kt 2")
    assert reading.san == "Qxc3+"
    assert reading.notes == (_settled_note("Qxb6+, Qxc3+, Qxd7+", "K - Kt 2", "Qxc3+"),)


def test_a_mark_that_rules_out_the_only_move_the_next_move_fits_leaves_the_error() -> None:
    board = chess.Board(FOUR_CAPTURES)
    unmarked, _ = read_line(board, "32. Q x P, Q - Q 1")
    assert unmarked.san == "Qxa4"
    marked, *_ = read_line(board, "32. Q x P ch, Q - Q 1")
    assert marked.move is None
    assert marked.error == "more than one legal move fits"
    assert marked.candidates == ("Qxa4", "Qxb6+", "Qxc3+", "Qxd7+")


def test_no_move_agreeing_with_every_mark_leaves_the_error() -> None:
    # "ch" leaves three checks, of which K - Kt 2 settles one; with "mate" too, no move agrees with
    # every mark, so the next move is not tried.
    board = chess.Board(FOUR_CAPTURES)
    assert read_line(board, "32. Q x P ch, K - Kt 2")[0].san == "Qxc3+"
    reading, *_ = read_line(board, "32. Q x P ch mate, K - Kt 2")
    assert reading.move is None
    assert reading.candidates == ("Qxa4", "Qxb6+", "Qxc3+", "Qxd7+")
    # Neither rook move gives check; R x R can be played after Rhd1 only.
    reading, *_ = read_line(chess.Board(TWO_ROOKS), "1. R - Q 1 ch; R x R")
    assert reading.move is None and reading.candidates == BOTH_ROOKS


def test_a_mark_settles_the_move_before_the_next_move_is_tried() -> None:
    # Only the check mark leaves Nbd6; P - R 3 can be played after Nfd6 only, so after Nbd6+ it fits
    # no legal move.
    board = chess.Board(DISCOVERED_CHECK)
    assert board.is_valid()
    reading, second = read_line(board, "1. Kt - Q 6 ch; P - R 3")
    assert reading.san == "Nbd6+"
    assert reading.notes == (
        "the printed check mark settled which of the moves that fit was meant",
    )
    assert second.error == "no legal move fits"
    unmarked, _ = read_line(board, "1. Kt - Q 6; P - R 3")
    assert unmarked.san == "Nfd6"


@pytest.mark.parametrize(
    "text",
    [
        "1. R - Q 1; K - B 1",  # can be played after both moves
        "1. R - Q 1; P - K 4",  # can be played after neither
        "1. R - Q 1; P - K 9",  # is no move
        "1. R - Q 1; R x R x R",  # is no move
        "1. R - Q 1; 1. R x R",  # its number marks the other side
        "1. R - Q 1; 1... CastlesQ R - Q 1",  # is a row that splits in two ways
    ],
)
def test_a_move_stays_refused_where_the_next_move_does_not_settle_it(text: str) -> None:
    reading, *_ = read_line(chess.Board(TWO_ROOKS), text)
    assert reading.move is None
    assert reading.error == "more than one legal move fits"
    assert reading.candidates == BOTH_ROOKS


def test_a_next_move_that_fits_several_moves_can_be_played() -> None:
    # After Nbd6 two pawns capture the knight on f5; after Nfd6 none captures a knight.
    first, second = read_line(chess.Board(TWO_KNIGHTS), "1. Kt - Q 6; P x Kt")
    assert first.san == "Nbd6"
    assert second.candidates == ("exf5", "gxf5")
    assert playable(second)


def test_only_the_next_move_is_tried() -> None:
    # K - B 1 can be played after both rook moves; only after Rhd1 can the move after it, R x R.
    reading, *_ = read_line(chess.Board(TWO_ROOKS), "1. R - Q 1; K - B 1; R x R")
    assert reading.move is None and reading.candidates == BOTH_ROOKS


def test_the_last_move_of_a_line_is_settled_by_the_move_after_the_line_if_given() -> None:
    board = chess.Board(TWO_ROOKS)
    (alone,) = read_line(board, "R - Q 1")
    assert alone.move is None and alone.candidates == BOTH_ROOKS
    (read,) = read_line(board, "R - Q 1", lambda after: read_move(after, "R x R"))
    assert read.san == "Rhd1"
    assert read.notes == (_settled_note("Rad1, Rhd1", "R x R", "Rhd1"),)


def test_a_line_without_a_next_move_to_try_leaves_the_move_refused() -> None:
    board = chess.Board(TWO_ROOKS)
    (first,) = read_line(board, "R - Q 1; R x R", try_next=False)
    assert first.move is None and first.candidates == BOTH_ROOKS
    (alone,) = read_line(board, "R - Q 1", lambda _: None)
    assert alone.move is None and alone.candidates == BOTH_ROOKS


def test_a_next_move_named_by_its_wing_is_read_on_the_game_so_far() -> None:
    # The knight on g5 came from b1, so the moves played make it the Q Kt; it can go to f7 only
    # once the pawn there has moved, so P - B 3 is f6, not c6.
    swap = ["Kt - Q B 3", "P - Q R 3", "Kt - K 4", "P - Q R 4", "Kt - K Kt 5"]
    first, second = read_line(chess.Board(), ", ".join([*swap, "P - B 3", "Q Kt - K B 7"]))[-2:]
    assert (first.san, second.san) == ("f6", "Nf7")


def test_a_wing_naming_two_pieces_is_named_in_the_refusal_from_a_fen() -> None:
    board = chess.Board("r4r1k/1bbq2pp/p3p3/1pPp1p1n/1P1P4/2N1B1P1/2Q1PPBP/R2R2K1 w - - 0 19")
    board.push_san("Rd3")
    board.push_san("Rac8")
    reading = read_move(board, "Q R - Q 1")
    assert reading.candidates == ("Rad1", "Rdd1")
    assert reading.wing_name == "Q R"


def test_a_wing_naming_two_captured_pieces_is_named_in_the_refusal_from_a_fen() -> None:
    # Two knights that began on the queen's wing; one rook captures either.
    board = chess.Board("6k1/3n4/8/8/1n1R4/8/6PP/6K1 w - - 0 1")
    reading = read_move(board, "R x Q Kt")
    assert reading.candidates == ("Rxb4", "Rxd7")
    assert reading.wing_name == "Q Kt"


@pytest.mark.parametrize(
    ("fen", "text", "candidates"),
    [
        # One rook, two squares.
        ("6k1/8/8/8/8/8/6PP/3R2K1 w - - 0 1", "Q R - B 1", ("Rc1", "Rf1")),
        # One rook, two pawns.
        ("6k1/8/8/8/p7/8/6PP/R2p2K1 w - - 0 1", "Q R x P", ("Rxa4", "Rxd1")),
        # Two rooks, one captured knight.
        ("1n5R/8/8/8/8/k7/6PP/1R4K1 w - - 0 1", "R x Q Kt", ("Rbxb8", "Rhxb8")),
        # No wing is named.
        (TWO_ROOKS, "R - Q 1", BOTH_ROOKS),
    ],
)
def test_a_wing_that_names_one_piece_is_not_named_in_the_refusal(
    fen: str, text: str, candidates: tuple[str, ...]
) -> None:
    reading = read_move(chess.Board(fen), text)
    assert reading.candidates == candidates
    assert reading.wing_name == ""
