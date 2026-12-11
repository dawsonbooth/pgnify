"""Chess tools for the model: plain functions on python-chess, each returning a JSON-serialisable
dict. python-chess decides legality and reads and writes PGN; these functions parse the model's
movetext, read figurines from legality, build games from specs and find text python-chess
drops."""

import difflib
import hashlib
import io
import itertools
import json
import re
from collections.abc import Callable, Collection, Iterator, Mapping
from pathlib import Path
from typing import Any, NamedTuple, Required, TypedDict

import chess
import chess.pgn
import chess.svg
import pymupdf

from pgnify import descriptive, doc_tools
from pgnify.outputs import locked, replace_json, replace_text

_MOVE_NUMBER_PREFIX = re.compile(r"^\d*(\.+|…)")
_SUFFIX = re.compile(r"(!!|\?\?|!\?|\?!|!|\?)$")
# What may end a copy's last move: the bracket that closes a line the book prints in brackets, and
# the punctuation that ends its sentence.
_CLOSING = re.compile(r"\)?[.,;]?$")
_UNICODE_FIGURINE = re.compile("[\u2654-\u265f]")
_SUFFIX_NAGS = {"!": 1, "?": 2, "!!": 3, "??": 4, "!?": 5, "?!": 6}
_SIDES = {chess.WHITE: "White", chess.BLACK: "Black"}
_RESULTS = ("1-0", "0-1", "1/2-1/2", "*")
_RESULTS_TEXT = "1-0, 0-1, 1/2-1/2 or *"
_NAG = re.compile(r"^(\$\d+|[!?]{1,2})$")
_TOKEN = re.compile(r"[{}();]|[^\s{}();]+")
_GAME_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}")
# Where the figurines' file keeps the pieces the model gave; no game can have this name.
_GIVEN = "@given"
# Where it keeps, for each game, the pieces it was built with for pictures its moves allow more
# than one for: no game can have this name either.
_BUILT = "@built"
_BOOK_KEYS = (_GIVEN, _BUILT)
# A copy's error shows at most _SHOWN_NOT_MOVES of its texts that are no move, each cut to
# _SHOWN_NOT_MOVE_LENGTH characters.
_SHOWN_NOT_MOVES = 8
_SHOWN_NOT_MOVE_LENGTH = 40
# A path in a game, as errors name it: "12b", "3w/v1/3b".
_GAME_PATH = re.compile(r"\d+[wb](?:/v\d+/\d+[wb])*")
# A figurine as the model gives it: by its picture's id, [0ebed3], or as doc_text prints it,
# [picture 3: 0ebed3].
_PICTURE = re.compile(rf"\[(?:picture \d+: )?({doc_tools.PICTURE_ID})\]")
# A figurine separated from the rest of its move by blanks, as doc_text lays out "2 [0ebed3] c3",
# the move that doc_text writes as a letter joined to its square. In a move the blanks may include a
# line break; in a comment, whose lines are joined where the book sets them, they do not.
_SPACED_IN_A_MOVE = re.compile(rf"(\[{doc_tools.PICTURE_ID}\])(\s*)(?={doc_tools.SQUARE})")
_SPACED_IN_A_COMMENT = re.compile(rf"(\[{doc_tools.PICTURE_ID}\])([ \t]*)(?={doc_tools.SQUARE})")
# A line of pictures alone, as [id].
_PICTURES_ALONE = re.compile(rf"\s*(?:{_PICTURE.pattern}\s*)+")
_PIECES = "KQRBN"
_FEN_FIELDS = (
    "placement",
    "side_to_move",
    "castling",
    "en_passant",
    "halfmove_clock",
    "fullmove_number",
)
_NEITHER_SIDE = (
    "the position was given as a placement alone and neither side to move plays this line, "
    "so White was assumed"
)
_PICTURE_IN_A_MOVE = (
    "a picture cannot stand in a move in descriptive notation, which a book prints with letters: "
    "give the move's letters"
)
_GIVE_SAN = "; give the move meant in SAN"
_RUN_TOGETHER = "moves run together: give the moves apart, each as its own san"
_RUN_TOGETHER_DESCRIPTIVE = (
    "moves run together in descriptive notation: give the moves apart, each as its own san, "
    'with notation "descriptive"'
)
_READS_AS_DESCRIPTIVE = (
    "{subject} reads as descriptive notation, as {sans}: "
    'give notation "descriptive", or give {sans}'
)
# What a move begins with after its number: a letter, a picture's "[", or castling's "0" before
# its dash.
_MOVE_START = re.compile(r"[A-Za-z\[]|0\s*[-\u2010-\u2015\u2212]")
_VARIATION_RULE = (
    "A variation replaces the move it is given on: its first move is made instead of that move, "
    "by the same side, and both sides then move in turn."
)
_MARKS_WHITE = "a number with one period or none"
_MARKS_BLACK = 'a run of periods or "…"'
_LEFT_OUT = "a move before it may be left out or given twice"
_FROM_A_LATER_POSITION = (
    "moves before it may be left out, or the game starts from a later position, which start_fen "
    "gives"
)
_START_FEN = "start_fen's side to move or its move number may be wrong"
_COUNT_FROM_ONE = "the count began at move 1, because the first move gave no number"
_STARTS_LATER = "the game may start from a later position, which start_fen gives"
_SAVED_COUNT = (
    "the saved game may count its moves from the wrong number, which only a build without after "
    "can change"
)
_TELL_APART = "; give the moves the numbers the book prints, which tell these apart"
_PART_VARIATION = " (the v numbers in this path count the part's own variations, not the game's)"


def validate_moves(
    start: str, moves: list[str] | str, figurines: str | None = None, notation: str | None = None
) -> dict[str, Any]:
    """Replay moves from a position, in SAN or, with notation, as a book prints them in descriptive
    notation, and report where they stop being legal.

    start: "start" for the initial position, or a FEN. Given a placement alone, the side to
    move is the one the line's first move number marks (1. for White, 1... for Black); without
    one, it is deduced as the only side that can play the whole line, or White is assumed when
    both sides can or neither can.
    moves: a line of PGN movetext, as one string or a list: SAN moves with move numbers (1., 1...,
    1\u2026, 1. \u2026 or 1), suffix annotations (! ? !! ?? !? ?!), NAGs ($1) and a final result, as
    PGN allows. A capture may be printed with the multiplication sign, "e\u00d7d5" or
    "N\u00d7e7+", which is read as the "x" of SAN. A move number marking the other side's move is
    an error, and so is a capture, check or mate mark that the move contradicts. validate_moves
    checks only the side a move number marks; build_pgn also checks its value. A number without
    periods marks White's move in build_pgn and on a descriptive item of validate_moves, and no
    side on a SAN one. Give a piece the book prints as a picture by the picture's id, as build_pgn
    takes it: "2 [0ebed3]c3".

    notation, optional: "descriptive" for a book that prints its moves in English descriptive
    notation, such as "P - K 4", "Kt x B ch" and "Castles". Give the moves as the book prints them,
    with their numbers, as a string or as a list, each item a move or a row of moves; pgnify reads
    each as the one legal move it means. Two moves the layout runs together, as "12. Kt \u00d7 BP
    \u00d7 Kt", are split where exactly one split gives moves by their form alone. When a move fits
    several legal moves, pgnify tries the next move after each of those that agree with the printed
    marks; the next move is the move given after the one that fits several, which for a list
    item's last move is the first move of the next item. If the next move can be played after
    exactly one of them, that one is the move, and a note names the moves that fit and the next
    move. A move that still reads as more than one, or as no legal move, is an error with the legal
    moves, and with candidates when several fit or when a wing fits none: give that move in SAN, as
    a list item of its own. A piece named by its wing, as "K Kt" or "Q R", is the one that stood on
    that wing where the moves began: give a game's moves from where the book begins it, the
    initial position or the diagram it starts from, since from a position in the middle of a game
    such a name is read by where the pieces stand in it.

    Returns ok; start_fen, the position replayed from, in full; side_to_move, "w" or "b", and
    side_to_move_basis: "given" by the FEN, "notation", "deduced" or "assumed"; plies, each with
    its SAN and the FEN after it and, with notation, its printed text and notes: a mark or the next
    move that settled which move was meant, a mark the position contradicts, or a hyphen left out;
    final_fen, the position reached; error, null when every move replays, else the index of the
    first move that does not, the move, why, and the legal moves there in SAN and, for a castling
    that is not legal, the castling on the other side, if that is legal there, and, with notation,
    the candidates, the moves in SAN that fit; and pictures, when the line gives any, each picture
    read with its piece, as far as the line is legal.
    """
    check_notation(notation)
    if notation is not None:
        return _validate_descriptive(start, moves)
    text = moves if isinstance(moves, str) else " ".join(moves)
    line = _movetext(_given_pictures(text).split())
    sans = [san for san, _ in line]
    known = read_figurines(figurines)
    board, basis = _start(start, sans, line[0][1] if line else None, known)
    labels = [f"index {index}" for index in range(len(sans))]
    readings, reaches = _readings([(board, sans)], known)
    reading = _Reading(readings, [(sans, labels)], reaches)
    start_fen = board.fen()
    found = reading.given(sans)
    result: dict[str, Any] = {
        "ok": True,
        "start_fen": start_fen,
        "side_to_move": _side(board),
        "side_to_move_basis": basis,
        "plies": [],
        "final_fen": start_fen,
        "error": None,
        **({"pictures": found} if found else {}),
    }
    for index, (san, marked) in enumerate(line):
        try:
            if marked is not None and marked != board.turn:
                raise ValueError(_wrong_side(marked, board.turn, san))
            move = _parse(board, reading.move(san, labels[index]))
        except ValueError as error:
            unplayable = _unplayable(board, san, error)
            if basis == "assumed" and not any(
                _plays(chess.Board(start_fen), side, sans, known)
                for side in (chess.WHITE, chess.BLACK)
            ):
                unplayable["message"] += f" ({_NEITHER_SIDE})"
            if not isinstance(moves, str) and (item := _item_of(moves, line, index)):
                unplayable["message"] += _other_reading(board, item, one_move=False)
            if isinstance(error, chess.IllegalMoveError):
                unplayable["message"] += _other_castling(board, san)
            result |= {"ok": False, "error": {"index": index, **unplayable}}
            break
        played = board.san(move)
        board.push(move)
        result["plies"].append({"san": played, "fen": board.fen()})
    result["final_fen"] = board.fen()
    return result


def _movetext(tokens: list[str]) -> list[tuple[str, chess.Color | None]]:
    """A line of PGN movetext as its moves, each with the side its move number marks, as
    descriptive.read_number reads it: White by one period, Black by more, or by an ellipsis, "2…"
    or "2. …", else None. A number may stand alone, its ellipsis apart or not, or be glued to its
    move after a period or an ellipsis. Move numbers, NAGs, suffix annotations and a final result
    are PGN syntax, not moves; any other token is passed on as a move, for python-chess to accept
    or refuse."""
    joined = _joined_numbers(tokens)
    line: list[tuple[str, chess.Color | None]] = []
    marked = None
    for index, token in enumerate(joined):
        if _NAG.match(token) or (token in _RESULTS and index == len(joined) - 1):
            continue
        if _number_alone(token):
            marked = _side_marked(token)
            continue
        if (number := _numbered(token)) and (side := _side_marked(number.printed)) is not None:
            marked, token = side, number.rest
        line.append((_SUFFIX.sub("", token), marked))
        marked = None
    return line


def _side_marked(number: str) -> chess.Color | None:
    """The side a move number marks: by a period or an ellipsis after it, else no side."""
    read = descriptive.read_number(number)
    return read.marked if read and any(sign in read.printed for sign in ".…") else None


def _joined_numbers(tokens: list[str]) -> list[str]:
    """The tokens, each move number alone joined to the periods or ellipsis printed apart after
    it."""
    joined: list[str] = []
    for token in tokens:
        if joined and _number_alone(joined[-1]) and token.startswith((".", "…")):
            joined[-1] += f" {token}"
        else:
            joined.append(token)
    return joined


class NotMoveError(ValueError):
    """A copied passage that holds text that is no move."""


def split_copied_moves(text: str, notation: str | None) -> list[str]:
    """The moves a copied passage prints, split by form alone, never by legality, each as its text
    with the number printed before it, and with the picture marks a san takes, joined to the rest
    of the move within their line only. With notation, the passage's lines are split as
    descriptive.split_line splits a printed line; without, they are one SAN movetext, as _san_moves
    reads it. ValueError names the text that is no move, with its likely cause, two moves run
    together, and a row that splits into moves in more than one way. The error for text that is no
    move is a NotMoveError."""
    found: list[tuple[str, str]] = []
    not_moves: list[str] = []
    tokens: list[str] = []
    # Joined as in a comment, within its line: a picture that ends a line is no piece of the next
    # line's move.
    lines = [_given_pictures(line, comment=True) for line in text.split("\n")]
    for line in lines:
        if _PICTURES_ALONE.fullmatch(line):
            not_moves.append(line.strip())
        elif notation is None:
            tokens += line.split()
        else:
            for row in descriptive.split_line(line):
                if row.error is not None:
                    raise ValueError(
                        f"{row.error}. A copy cannot be split there: give those moves as moves "
                        "of their own, each with its san"
                    )
                found += [
                    (row.number if index == 0 else "", move) for index, move in enumerate(row.moves)
                ]
                not_moves += [
                    move
                    for move in row.moves
                    if not (
                        _PICTURE.search(move)
                        or descriptive.is_move(move)
                        or _sanlike(_SUFFIX.sub("", move))
                    )
                ]
                if row.after_result:
                    not_moves.append(row.after_result)
    runs: list[tuple[str, str, str]] = []
    if notation is None:
        found, more, runs = _san_moves(tokens)
        not_moves += more
    if not_moves or runs:
        said = [_no_move(not_moves, lines, notation)] if not_moves else []
        said += [
            f"{run!r} is two moves run together, {first!r} and {second!r}: give them as moves of "
            "their own, each with its san"
            for run, first, second in runs
        ]
        message = ". ".join(said)
        if not_moves:
            raise NotMoveError(message)
        raise ValueError(message)
    return [f"{number} {move}".strip() for number, move in found]


def _san_moves(
    tokens: list[str],
) -> tuple[list[tuple[str, str]], list[str], list[tuple[str, str, str]]]:
    """The moves that the tokens of a copy of SAN print, each with the number printed before it,
    the text that is no move, and each text of two moves run together with the two. A suffix
    annotation standing apart goes with the move before it. A number is read as a typed san's, by
    _numbered and descriptive.read_number, alone or glued to its move, its ellipsis apart or not.
    A PGN result that ends the tokens is left out, and so is a word descriptive.RESULT finds, with a
    number just before it; any token after the word is no move. The "(" that may begin the first
    token and the ")", full stop, comma or semicolon that may end the last, as _unframed cuts them
    off, are left out; a bracket, comma or semicolon elsewhere, or a full stop outside a move
    number, is no move."""
    tokens, opening, closing = _unframed(tokens)
    joined: list[str] = []
    for token in _joined_numbers(tokens):
        if joined and not _number_alone(joined[-1]) and _SUFFIX.fullmatch(token):
            joined[-1] += token
        else:
            joined.append(token)
    # A NAG is PGN's notation, which a book does not print.
    not_moves = [token for token in joined if _NAG.match(token)]
    joined = [token for token in joined if not _NAG.match(token)]
    found: list[tuple[str, str]] = []
    runs: list[tuple[str, str, str]] = []
    number = ""
    for index, token in enumerate(joined):
        if token in _RESULTS and index == len(joined) - 1:
            continue
        if _number_alone(token):
            number = token
            continue
        move = token
        if glued := _numbered(token):
            number, move = glued.printed, glued.rest
        if descriptive.RESULT.fullmatch(move):
            number = ""
            not_moves += joined[index + 1 :]
            break
        found.append((number, move))
        number = ""
        if _sanlike(_SUFFIX.sub("", _PICTURE.sub("N", move))):
            continue
        if pair := _run_together(move):
            runs.append((move, *pair))
        else:
            first, last = index == 0 and move == token, index == len(joined) - 1
            not_moves.append((opening if first else "") + move + (closing if last else ""))
    if number:
        not_moves.append(number)
    return found, not_moves, runs


def _unframed(tokens: list[str]) -> tuple[list[str], str, str]:
    """The tokens of a copy of SAN, then the "(" that begins the first and the ")" and full stop,
    comma or semicolon that end the last, each cut off, or "" where there is none. Only one of
    each is cut: "Nf3))" loses its last ")" alone. A first token "(" is left whole, and so is a
    last token that is nothing but these, as ").", or a move number alone, as "12."."""
    if not tokens:
        return tokens, "", ""
    tokens = list(tokens)
    opening = "(" if tokens[0].startswith("(") and len(tokens[0]) > 1 else ""
    tokens[0] = tokens[0][len(opening) :]
    last = tokens[-1]
    closing = ""
    if not _number_alone(last):
        bare = _CLOSING.sub("", last)
        closing = last[len(bare) :] if bare else ""
        tokens[-1] = last[: len(last) - len(closing)]
    return tokens, opening, closing


def _number_alone(token: str) -> bool:
    """Whether the token is a move number and nothing more, as _numbered reads a number."""
    number = descriptive.read_number(token)
    return number is not None and number.value >= 1 and not number.rest


def _run_together(text: str) -> tuple[str, str] | None:
    """The two moves that the text is, run together, as printed, when exactly one split between
    two characters gives two moves of SAN's form, each read as a san takes its pictures, else
    None. A piece's move takes no promotion, so "Kf3N" is no move of its own."""

    def is_one_move(part: str) -> bool:
        san = _SUFFIX.sub("", _PICTURE.sub("N", part))
        match = chess.SAN_REGEX.match(_capture_x(san))
        return _sanlike(san) and not (match and match[1] and match[5])

    splits = [
        (text[:at], text[at:])
        for at in range(1, len(text))
        if is_one_move(text[:at]) and is_one_move(text[at:])
    ]
    return splits[0] if len(splits) == 1 else None


def _no_move(not_moves: list[str], lines: list[str], notation: str | None) -> str:
    """The error for a copy that holds text that is no move: the texts, at most _SHOWN_NOT_MOVES of
    them, each cut to _SHOWN_NOT_MOVE_LENGTH characters, and how many more; what to do; and the
    likely cause where the form of any of the texts tells it."""
    texts = list(dict.fromkeys(not_moves))
    shown = ", ".join(
        repr(
            text
            if len(text) <= _SHOWN_NOT_MOVE_LENGTH
            else text[:_SHOWN_NOT_MOVE_LENGTH].rstrip() + "…"
        )
        for text in texts[:_SHOWN_NOT_MOVES]
    )
    if len(texts) > _SHOWN_NOT_MOVES:
        shown += f", and {len(texts) - _SHOWN_NOT_MOVES} more"
    said = (
        f"holds text that is no move: {shown}. Where the copy gives moves the book sets apart from "
        "its prose, copy only the moves, as several copies where words stand between them, or "
        "type the moves as printed; trim words at the copy's start or end with from and to"
    )
    if any(_PICTURES_ALONE.fullmatch(text) or _PICTURE.fullmatch(text) for text in not_moves):
        said += (
            ". A picture alone, such as a diagram, is no move: end the copy before it and begin "
            "the next copy after it"
        )
    if any(_UNICODE_FIGURINE.search(text) for text in not_moves):
        said += ". A figurine printed as a character is no move: give its letter in pieces"
    if notation is None and _is_descriptive(lines):
        said += '. The moves read as descriptive notation: give notation "descriptive"'
    return said


def _is_descriptive(lines: list[str]) -> bool:
    """Whether every line is moves in descriptive notation, by form."""
    rows = [row for line in lines for row in descriptive.split_line(line)]
    return bool(rows) and all(
        row.error is None and all(map(descriptive.is_move, row.moves)) and not row.after_result
        for row in rows
    )


class _Unnumbered(str):
    """A move without its number, which keeps the text as given, number and all, in printed."""

    printed: str

    def __new__(cls, move: str, printed: str) -> "_Unnumbered":
        unnumbered = super().__new__(cls, move)
        unnumbered.printed = printed
        return unnumbered


# The move after the one a variation replaces: the position before it, its path, its text as given
# and the move played there, if it reads.
_Beside = tuple[chess.Board, str, str, chess.Move | None]
# A place where a variation would be legal: the path and text of the move, and the SAN the variation
# reads as there, "" for a variation in SAN.
_Place = tuple[str, str, str]


def _printed(san: str) -> str:
    """The move as the model gave it, with its number if it had one."""
    return getattr(san, "printed", san)


def _numbered(text: str) -> descriptive.Number | None:
    """The move number that text begins with, if a move follows it (_MOVE_START) and its value
    is 1 or more."""
    number = descriptive.read_number(text)
    if number is None or number.value < 1 or not _MOVE_START.match(number.rest):
        return None
    return number


def _item_of(
    items: list[str], line: list[tuple[str, chess.Color | None]], index: int
) -> str | None:
    """The item of items that begins with the move at index of line, else None."""
    seen = 0
    for item in items:
        moves = _movetext(_given_pictures(item).split())
        if index < seen + len(moves):
            return item if index == seen and moves[0][0] == line[index][0] else None
        seen += len(moves)
    return None


def _start(
    start: str, sans: list[str], marked: chess.Color | None, known: dict[str, str]
) -> tuple[chess.Board, str]:
    """The position to replay sans from, and the basis of its side to move: given by a full FEN;
    from a placement alone, the side the line's first move number marks (notation), else the
    only side that can play the whole line in a position that can occur (deduced), else White
    (assumed), when both sides can or neither can."""
    if start == "start":
        return chess.Board(), "given"
    board = chess.Board(start)
    if len(start.split()) > 1:
        return board, "given"
    if marked is not None:
        board.turn = marked
        return board, "notation"
    sides = [side for side in (chess.WHITE, chess.BLACK) if _plays(board, side, sans, known)]
    if len(sides) == 1:
        board.turn = sides[0]
        return board, "deduced"
    return board, "assumed"


def _plays(board: chess.Board, side: chess.Color, sans: list[str], known: dict[str, str]) -> bool:
    board = board.copy()
    board.turn = side
    if not board.is_valid():
        return False
    return any(played == len(sans) for played, _ in _leaves(board, sans, known))


def _side(board: chess.Board) -> str:
    return "w" if board.turn == chess.WHITE else "b"


def _validate_descriptive(start: str, moves: list[str] | str) -> dict[str, Any]:
    """validate_moves for moves in descriptive notation: each item of moves, or the string whole,
    is read on the board the moves before it make, which carries their stack."""
    items = [moves] if isinstance(moves, str) else list(moves)
    board, basis, neither = _start_descriptive(start, items)
    start_fen = board.fen()
    result: dict[str, Any] = {
        "ok": True,
        "start_fen": start_fen,
        "side_to_move": _side(board),
        "side_to_move_basis": basis,
        "plies": [],
        "final_fen": start_fen,
        "error": None,
    }
    for index, item in enumerate(items):
        for reading in _read_item(board, item, following=_next_item(items, index + 1)):
            if reading.move is None:
                error = _unread(board, reading)
                if neither:
                    error["message"] += f" ({_NEITHER_SIDE})"
                result |= {"ok": False, "error": {"index": len(result["plies"]), **error}}
                result["final_fen"] = board.fen()
                return result
            board.push(reading.move)
            result["plies"].append(
                {
                    "san": reading.san,
                    "fen": board.fen(),
                    "printed": reading.text,
                    "notes": list(reading.notes),
                }
            )
    result["final_fen"] = board.fen()
    return result


def _start_descriptive(start: str, items: list[str]) -> tuple[chess.Board, str, bool]:
    """The position to read items from, the basis of its side to move, as _start gives them for
    SAN, and whether it is assumed because neither side reads items. From a placement alone, the
    side is the one the first move number marks (notation), else the only side that reads and
    plays every item (deduced), else White (assumed)."""
    if start == "start":
        return chess.Board(), "given", False
    board = chess.Board(start)
    if len(start.split()) > 1:
        return board, "given", False
    marked = descriptive.marked_side(items[0]) if items else None
    if marked is not None:
        board.turn = marked
        return board, "notation", False
    sides = _place(board, items)
    return board, "deduced" if len(sides) == 1 else "assumed", not sides


def _reading_sides(board: chess.Board, items: list[str]) -> list[chess.Color]:
    """The sides to move from which every item reads and plays on the board, as printed moves or
    as SAN with its numbers and marks left unchecked, so that a wrong mark decides nothing. A move
    that fits several is settled by the next move only where no side reads without it, so that a
    line that reads for one side keeps that side."""
    for try_next in (False, True):
        sides = []
        for side in (chess.WHITE, chess.BLACK):
            played = board.copy()
            played.turn = side
            if played.is_valid() and _plays_items(played, items, try_next):
                sides.append(side)
        if sides:
            return sides
    return []


def _place(board: chess.Board, items: list[str]) -> list[chess.Color]:
    """Give the board of a placement alone the side to move that reads items, the only side that
    does, else White; returns the sides that do."""
    sides = _reading_sides(board, items)
    board.turn = sides[0] if len(sides) == 1 else chess.WHITE
    return sides


def _plays_items(board: chess.Board, items: list[str], try_next: bool) -> bool:
    """Whether every item reads and plays on the board, unchecked as _reading_sides says; without
    try_next, no move is settled by the next move."""
    for index, item in enumerate(items):
        following = _next_item(items, index + 1, strict=False)
        readings = _read_item(board, item, strict=False, following=following, try_next=try_next)
        for reading in readings:
            if reading.move is None:
                return False
            board.push(reading.move)
    return True


def _unread(board: chess.Board, reading: descriptive.Reading) -> dict[str, Any]:
    """The error of a printed move that does not read, as the tools give it: the move, why, the
    legal moves there in SAN, and the candidates, the moves in SAN that fit, if any."""
    error = _unplayable(board, reading.text, ValueError(reading.error))
    if reading.error == descriptive.NO_FIT:
        error["message"] += _other_castling(board, reading.text)
    if reading.candidates:
        error["message"] += _from_start(reading.wing_name) if reading.wing_name else _GIVE_SAN
        error["candidates"] = list(reading.candidates)
    return error


def _from_start(wing_name: str) -> str:
    """What to do about a wing name that stands for more than one piece."""
    return (
        f'; "{wing_name}" names a piece by the wing it stood on in the position these moves start '
        "from, and more than one stood there: give the game's moves from where the book begins "
        "it, so that they show which piece it is, or give this move in SAN"
    )


def _picture_refusal(text: str) -> descriptive.Reading | None:
    """The refusal of text that holds a picture, which a move in descriptive notation cannot."""
    if _PICTURE.search(text):
        return descriptive.Reading(text, error=_PICTURE_IN_A_MOVE)
    return None


def _annotated(reading: descriptive.Reading) -> descriptive.Reading:
    """The reading, or its refusal if its printed "!" or "?" is not one that has a NAG."""
    if reading.annotation and reading.annotation not in _SUFFIX_NAGS:
        message = f"the printed {reading.annotation!r} is not one of ! ? !! ?? !? ?!"
        return descriptive.Reading(reading.text, error=message)
    return reading


def _read_item(
    board: chess.Board,
    item: str,
    strict: bool = True,
    following: descriptive.Next | None = None,
    try_next: bool = True,
) -> list[descriptive.Reading]:
    """The moves of one item of a line in descriptive notation, a move or a row with its number,
    each read on the board the moves before it make; the board is not changed. An item of SAN
    moves reads as SAN, which is tried first. Reading stops at the first move that does not
    read. Not strict, the side a SAN move's number marks and its capture, check and mate marks
    are not checked. A move that fits several legal moves is settled by the next move, the item's
    own or, for its last, following; without try_next, by none."""
    if refusal := _picture_refusal(item):
        return [refusal]
    readings = _san_readings(board, item, strict)
    if readings is None:
        readings = [
            _annotated(reading)
            for reading in descriptive.read_line(board, item, following, try_next)
        ]
    return readings


def _next_item(items: list[str], start: int, strict: bool = True) -> descriptive.Next:
    """The next move after items[start - 1]: on a board, the first move of the first item from
    start that has one, read as _read_item reads it with no move after it; None if none has."""

    def read(board: chess.Board) -> descriptive.Reading | None:
        for item in items[start:]:
            if readings := _read_item(board, item, strict, try_next=False):
                return readings[0]
        return None

    return read


def _san_readings(board: chess.Board, item: str, strict: bool) -> list[descriptive.Reading] | None:
    """The moves of an item whose moves all have the shape of SAN, each as SAN reads it; the last
    reading is the error of a move that is not legal or whose number or marks are wrong. None
    when a move of the item is not SAN-shaped."""
    line = _movetext(item.split())
    if not all(_sanlike(san) for san, _ in line):
        return None
    board = board.copy()
    readings = []
    for san, marked in line:
        try:
            if strict and marked is not None and marked != board.turn:
                raise ValueError(_wrong_side(marked, board.turn, san))
            move = _parse(board, san, marks=strict)
        except ValueError as error:
            why = str(error)
            if isinstance(error, chess.IllegalMoveError):
                why += _other_castling(board, san)
            return [*readings, descriptive.Reading(san, error=why)]
        readings.append(descriptive.Reading(san, san=board.san(move), move=move))
        board.push(move)
    return readings


def _wrong_side(marked: chess.Color, turn: chess.Color, san: str) -> str:
    """The error for a move number before san that marks the side marked when turn is to move."""
    return (
        f"the move number before {san!r} marks {_SIDES[marked]}'s move, "
        f"but {_SIDES[turn]} is to move"
    )


def read_figurines(
    figurines: str | None, besides: str | None = None, withdrawn: Collection[str] = ()
) -> dict[str, str]:
    """The piece each figurine is known as in the file figurines: see figurine_readings."""
    return figurine_readings(saved_figurines(figurines), besides, withdrawn)[0]


def saved_figurines(figurines: str | None) -> dict[str, Any]:
    """The file figurines whole: the pieces each saved game read its pictures as, by the game's
    name, those the model gave, under _GIVEN, and those each game was built with, under _BUILT."""
    if not (figurines and Path(figurines).exists()):
        return {}
    # Under the file's lock, as on Windows a file cannot be replaced while another process reads
    # it.
    with locked(Path(figurines).with_name("lock")):
        return json.loads(Path(figurines).read_text(encoding="utf-8"))


def figurine_readings(
    saved: dict[str, Any], besides: str | None = None, withdrawn: Collection[str] = ()
) -> tuple[dict[str, str], dict[str, dict[str, list[str]]]]:
    """The pieces known for a book's pictures from its figurines file, as saved_figurines gave it,
    and the pictures left open. A picture is known as the piece the model gave for it, unless it is
    in withdrawn, else as the piece every saved game read it as, leaving out the game named
    besides. It is open when the games read it as different pieces and the model gave none; each
    such picture is returned with the games behind each reading, {picture: {piece: [games]}}. A
    build also takes the pieces it is given, and the reading of the game it adds to, over these."""
    given = given_pieces(saved, withdrawn)
    read = game_readings(saved, besides)
    known = {picture: next(iter(pieces)) for picture, pieces in read.items() if len(pieces) == 1}
    unsettled = {
        picture: pieces
        for picture, pieces in read.items()
        if len(pieces) > 1 and picture not in given
    }
    return known | given, unsettled


def given_pieces(saved: dict[str, Any], withdrawn: Collection[str] = ()) -> dict[str, str]:
    """The pieces the model gave for pictures, except those in withdrawn."""
    return {
        picture: piece
        for picture, piece in saved.get(_GIVEN, {}).items()
        if picture not in withdrawn
    }


def game_readings(
    saved: dict[str, Any], besides: str | None = None
) -> dict[str, dict[str, list[str]]]:
    """The pieces the saved games read each picture as, and which games, leaving out the game
    named besides: {picture: {piece: [games]}}."""
    read: dict[str, dict[str, list[str]]] = {}
    for name, pieces in saved.items():
        if name != besides and name not in _BOOK_KEYS:
            for picture, piece in pieces.items():
                read.setdefault(picture, {}).setdefault(piece, []).append(name)
    return read


def _built_with(saved: dict[str, Any], besides: str | None) -> dict[str, dict[str, list[str]]]:
    """The pieces the saved games were built with, for pictures their moves allow more than one
    piece for, and which games, leaving out the game named besides: {picture: {piece: [games]}}."""
    built: dict[str, dict[str, list[str]]] = {}
    for name, pieces in saved.get(_BUILT, {}).items():
        if name != besides:
            for picture, piece in pieces.items():
                built.setdefault(picture, {}).setdefault(piece, []).append(name)
    return built


def check_given(
    saved: dict[str, Any],
    given: dict[str, str],
    besides: str | None = None,
    withdrawn: Collection[str] = (),
) -> None:
    """ValueError if a piece given for a picture is not the piece the moves of saved games read it
    as, or a piece given or withdrawn is not the piece a game was built with, naming the games, but
    leaving out the game named besides, which a build replaces."""
    said = []
    read, built = game_readings(saved, besides), _built_with(saved, besides)
    for picture, piece in given.items():
        for reading, names in read.get(picture, {}).items():
            if reading != piece:
                said.append(
                    f"pieces gives the picture {picture} as {piece}, but the moves of "
                    f"{_named_games(names)} read it as {reading}: give {reading}, or build "
                    f"{'that game' if len(names) == 1 else 'those games'} again"
                )
        for was, names in built.get(picture, {}).items():
            if was != piece:
                said.append(
                    f"pieces gives the picture {picture} as {piece}, but {_named_games(names)} "
                    f"{'was' if len(names) == 1 else 'were'} built with it as {was}: build "
                    f"{'that game' if len(names) == 1 else 'those games'} again"
                )
    for picture in withdrawn:
        for was, names in built.get(picture, {}).items():
            said.append(
                f"pieces withdraws the picture {picture}, but {_named_games(names)} "
                f"{'was' if len(names) == 1 else 'were'} built with it as {was}: build "
                f"{'that game' if len(names) == 1 else 'those games'} again"
            )
    if said:
        raise ValueError("; ".join(said))


def _named_games(names: list[str]) -> str:
    return f"game {names[0]!r}" if len(names) == 1 else f"games {', '.join(map(repr, names))}"


def record_pieces(
    figurines: str,
    given: dict[str, str],
    withdrawn: Collection[str] = (),
    besides: str | None = None,
) -> None:
    """Record the pieces the model gave for pictures, over those it gave before, and withdraw those
    in withdrawn. ValueError if one is not the piece the moves of a saved game read, as
    check_given says: the check and the record are made under one lock, so that no game saved in
    between can contradict it."""
    file = Path(figurines)
    file.parent.mkdir(parents=True, exist_ok=True)
    # Under the file's lock, so that two sessions on one book lose none of each other's readings.
    with locked(file.with_name("lock")):
        games = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
        check_given(games, given, besides, withdrawn)
        before = games.get(_GIVEN, {})
        kept = {
            picture: piece for picture, piece in before.items() if picture not in withdrawn
        } | given
        if kept != before:
            replace_json(file, {**games, _GIVEN: kept})


def _record_figurines(
    figurines: str,
    name: str,
    read: dict[str, str],
    used: Collection[str] = (),
    built_with: dict[str, str] | None = None,
) -> None:
    """Record the piece each figurine was read as in the game saved as name, and the pieces it was
    built with. A game's reading of a picture its moves no longer use stays, as it was built; the
    pictures in used, those its moves use, are read as read says, or not at all."""
    file = Path(figurines)
    file.parent.mkdir(parents=True, exist_ok=True)
    # Under the file's lock, so that two sessions on one book lose none of each other's readings.
    with locked(file.with_name("lock")):
        games = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
        built = games.get(_BUILT, {})
        built_with = built_with or {}
        if not read and not built_with and name not in games and name not in built:
            return
        before = games.get(name, {})
        games[name] = {p: piece for p, piece in before.items() if p not in used} | read
        if built_with:
            built[name] = built_with
        else:
            built.pop(name, None)
        if built:
            games[_BUILT] = built
        else:
            games.pop(_BUILT, None)
        replace_json(file, games)


def _given_pictures(text: str, comment: bool = False) -> str:
    """The text with each picture marked as [id], and one that begins a move joined to the rest
    of the move, but not the piece of a promotion, "e8=[id]", to a square after it."""

    def joined(found: re.Match[str]) -> str:
        promotion = doc_tools.promotes(found.string[max(0, found.start() - 2) : found.start()])
        return found[1] + (found[2] if promotion else "")

    spaced = _SPACED_IN_A_COMMENT if comment else _SPACED_IN_A_MOVE
    return spaced.sub(joined, _PICTURE.sub(r"[\1]", text))


def _pictured(text: str, pieces: dict[str, str]) -> str:
    """The text with each picture that pieces reads written as the piece's letter."""
    return _PICTURE.sub(lambda picture: pieces.get(picture[1], picture[0]), text)


def _readings(
    lines: list[tuple[chess.Board, list[str]]], known: dict[str, str]
) -> tuple[list[dict[str, str]], list[int | None]]:
    """The ways to read the pictures in the lines as pieces, extending known, one piece to a
    picture: the lines in turn, each up to its last picture, played legally as far as any way
    left can play it; and, for each line that stops being legal under every way left, where it
    stops. The moves after a line's last picture decide nothing, since a mistake there could
    settle a picture wrongly. "12 [K]h2 f5 f4", written for 12.Kh2 f5 13.Kg3 f4, read on to f4
    as 13...f4 would take the king for a knight that leaves f3."""
    readings: list[dict[str, str]] = [known]
    reaches: list[int | None] = []
    for board, sans in lines:
        pictured = [index for index, san in enumerate(sans) if _PICTURE.search(san)]
        if not pictured:
            reaches.append(None)
            continue
        found = [
            leaf
            for reading in readings
            for leaf in _leaves(board, sans[: pictured[-1] + 1], reading)
        ]
        furthest = max(played for played, _ in found)
        readings = [reading for played, reading in found if played == furthest]
        reach = max(played for reading in readings for played, _ in _leaves(board, sans, reading))
        reaches.append(reach if reach < len(sans) else None)
    return readings, reaches


def _leaves(
    board: chess.Board, sans: list[str], reading: dict[str, str]
) -> Iterator[tuple[int, dict[str, str]]]:
    """Each way to read the pictures in sans that extends reading, with how many of the moves it
    plays legally from board."""
    stack = [(board.copy(stack=False), 0, reading)]
    while stack:
        board, played, reading = stack.pop()
        while played < len(sans):
            san = sans[played]
            new = [
                picture
                for picture in dict.fromkeys(_PICTURE.findall(san))
                if picture not in reading
            ]
            moves = []
            for pieces in itertools.product(_PIECES, repeat=len(new)):
                option = {**reading, **dict(zip(new, pieces, strict=True))}
                try:
                    moves.append((_parse(board, _pictured(san, option), marks=False), option))
                except ValueError:
                    continue
            if not moves:
                break
            for move, option in moves[1:]:
                branch = board.copy(stack=False)
                branch.push(move)
                stack.append((branch, played + 1, option))
            move, reading = moves[0]
            board.push(move)
            played += 1
        yield played, reading


class _Reading:
    """The pieces the pictures in a call's moves are read as. A picture is read when every
    remaining way of reading the pictures agrees on its piece. lines, each line's moves and
    their labels, and reaches, how far each line plays, tell where a line stops being legal."""

    def __init__(
        self,
        readings: list[dict[str, str]],
        lines: list[tuple[list[str], list[str]]],
        reaches: list[int | None],
    ) -> None:
        first = readings[0]
        self.pieces = {
            picture: piece
            for picture, piece in first.items()
            if all(reading[picture] == piece for reading in readings)
        }
        self.candidates = {
            picture: sorted({reading[picture] for reading in readings}) for picture in first
        }
        self.stops = [
            (sans, labels, reach)
            for (sans, labels), reach in zip(lines, reaches, strict=True)
            if reach is not None
        ]

    def move(self, san: str, label: str) -> str:
        """san, labelled label in errors, with its pictures written as their pieces, or
        ValueError for a picture not read."""
        read = _pictured(san, self.pieces)
        if unread := _PICTURE.search(read):
            picture, pieces = unread[1], self.candidates.get(unread[1], [])
            if len(pieces) > 1:
                raise ValueError(
                    f"the picture {picture} could be {_either(pieces)} here, and the moves do "
                    f"not settle which; give the piece's letter{self._stop(label)}"
                )
            raise ValueError(f"no piece in place of the picture {picture} makes this move legal")
        return read

    def _stop(self, label: str) -> str:
        """Where a line holding the move labelled label stops being legal, whatever the
        pieces."""
        for sans, labels, reach in self.stops:
            if label in labels[:reach]:
                return (
                    f"; under each, the line stops being legal at {labels[reach]}, "
                    f"{sans[reach]!r}, which may be the move to fix"
                )
        return ""

    def text(self, comment: str) -> str:
        """The comment with each picture that was read written as its piece's letter."""
        return _pictured(_given_pictures(comment, comment=True), self.pieces).replace(
            doc_tools.LINE, " "
        )

    def unread(self, comment: str) -> str | None:
        """Why the comment's pictures are not all read, or None when they are."""
        why = [
            f"{picture}, which could be {_either(self.candidates[picture])}"
            if len(self.candidates.get(picture, [])) > 1
            else f"{picture}, which no move reads as a piece"
            for picture in dict.fromkeys(_PICTURE.findall(comment))
            if picture not in self.pieces
        ]
        if not why:
            return None
        return (
            f"the comment gives the picture {'; and '.join(why)}: give each such piece by its "
            "letter, or leave out a picture that is not a piece"
        )

    def given(self, sans: list[str]) -> dict[str, str]:
        """The pictures in sans that were read, with their pieces."""
        return {
            picture: self.pieces[picture]
            for san in sans
            for picture in _PICTURE.findall(san)
            if picture in self.pieces
        }


def _either(pieces: list[str]) -> str:
    return ", ".join(pieces[:-1]) + " or " + pieces[-1]


def _parse(board: chess.Board, san: str, marks: bool = True) -> chess.Move:
    """The move san names, or ValueError. python-chess reads a SAN without its capture, check
    and mate marks and writes its own; a mark the move contradicts is refused here, so that the
    book's moves are not silently corrected. Without marks, as when pictures are read and the
    side to move deduced, the marks are left to the move's own check, so that a wrong mark
    decides neither the piece nor the side to move, and is reported at its move."""
    plain = _capture_x(san)
    move = board.parse_san(plain)
    if not move:
        raise ValueError(f"{san!r} is a null move")
    if not marks:
        return move
    if "x" in plain and not board.is_capture(move):
        raise ValueError(f"{san!r} marks a capture, but the move captures nothing")
    if san.endswith("+") and not board.gives_check(move):
        raise ValueError(f"{san!r} marks check, but the move gives no check")
    if san.endswith("#"):
        after = board.copy(stack=False)
        after.push(move)
        if not after.is_checkmate():
            raise ValueError(f"{san!r} marks mate, but the move does not mate")
    return move


def _unplayable(board: chess.Board, san: str, error: ValueError) -> dict[str, Any]:
    legal = sorted(board.san(move) for move in board.legal_moves)
    return {"move": san, "message": str(error), "legal_moves": legal}


def _other_castling(board: chess.Board, text: str) -> str:
    """The note to add to the refusal of text as a move that is not legal: if text is a castling
    on a wing, and the castling on the other wing is legal on board, that castling. "" for any
    other text, and where castling on text's own wing is legal."""
    wing = descriptive.castling_wing(text)
    castles = [move for move in board.legal_moves if board.is_castling(move)]
    if (
        wing is None
        or not castles
        or any(board.is_kingside_castling(move) == (wing == "K") for move in castles)
    ):
        return ""
    return (
        f"; castling on the other side, {board.san(castles[0])}, is legal here, though legality "
        "alone does not say the book means it"
    )


def _other_reading(board: chess.Board, text: str, *, one_move: bool) -> str:
    """The note to add to a move's refusal from what its text reads as instead: castling given
    with spaces, as the castling to give; with one_move, moves legal one after the other in SAN,
    as moves to give apart; else a descriptive reading from board, as moves to give apart in
    descriptive notation if one_move and it has more than one, otherwise as its SAN. "" for a
    text that is SAN in form, refused for another reason such as a wrong mark, and for one that
    reads as none of these. one_move: text is one move's san; else it is a list item, which may
    be a row."""
    number = _numbered(text)
    move, annotation = _split_suffix(number.rest if number else text)
    if _sanlike(move):
        return ""
    compact = "".join(move.split())
    if castles := descriptive.O_O.fullmatch(compact.rstrip("+#")):
        marks = compact[len(castles[0]) :] + (annotation or "")
        return f"; give castling as {'O-O-O' if castles[0].count('-') == 2 else 'O-O'}{marks}"
    if one_move:
        moves = [san for san, _ in _movetext(text.split())]
        if len(moves) > 1 and _in_turn(board, moves):
            return f"; {_RUN_TOGETHER}"
    readings = descriptive.read_line(board, text)
    if not readings or any(reading.move is None for reading in readings):
        return ""
    if one_move and len(readings) > 1:
        return f"; {_RUN_TOGETHER_DESCRIPTIVE}"
    return "; " + _READS_AS_DESCRIPTIVE.format(
        subject="it" if one_move else repr(text),
        sans=" ".join(str(reading.san) for reading in readings),
    )


def _in_turn(board: chess.Board, sans: list[str]) -> bool:
    """Whether the sans are legal one after the other from board, their marks left unchecked."""
    board = board.copy()
    for san in sans:
        try:
            board.push(_parse(board, san, marks=False))
        except ValueError:
            return False
    return True


def check_notation(notation: str | None) -> None:
    """ValueError unless notation is "descriptive", or left out for SAN."""
    if notation not in (None, "descriptive"):
        raise ValueError(f'notation must be "descriptive", or left out for SAN, not {notation!r}')


class SavedPart(NamedTuple):
    """A part of a saved game, to be merged into it: the game's record, the path after which the
    part is merged, and the pictures the game's moves are read with."""

    record: dict[str, Any]
    after: str
    known: dict[str, str]


class MoveReadings(NamedTuple):
    """The result of reading the moves of a spec before it is built, for their notation and their
    numbers: the errors, as the build gives them, the moves read with notes, each as {path,
    printed, san, notes}, and the note, by path, to add to the build's error at a move."""

    errors: list[dict[str, Any]]
    readings: list[dict[str, Any]]
    notes: dict[str, str]


def _capture_x(san: str) -> str:
    """The SAN with "\u00d7", the capture sign some books print, read as "x"."""
    return san.replace("\u00d7", "x")


def _sanlike(san: str) -> bool:
    """Whether the text has the shape of a SAN move, legal or not. A multiplication sign reads as
    "x", as in a book that prints "Q\u00d7d5"."""
    return bool(
        chess.SAN_REGEX.match(_capture_x(san)) or descriptive.O_O.fullmatch(san.rstrip("+#"))
    )


def _read_notation_move(
    board: chess.Board, text: str, following: descriptive.Next | None = None
) -> descriptive.Reading:
    """The move that text gives on the board, which carries its move stack, as the reader reads
    it: its san is SAN, and the printed "!" or "?" is its annotation. Text with the shape of SAN
    is SAN: it has its move if it is legal and is otherwise left for the build's own checks, which
    say why a SAN move is refused. A reading with an error for any other text that is no one
    move. following: the next move of its line, which settles it if it fits several legal
    moves."""
    if refusal := _picture_refusal(text):
        return refusal
    san = _split_suffix(text)[0]
    if _sanlike(san):
        try:
            return descriptive.Reading(text, san=text, move=_parse(board, san, marks=False))
        except ValueError:
            return descriptive.Reading(text, san=text)
    reading = descriptive.read_move(board, text, following)
    if reading.error is not None and not reading.candidates:
        moves, why = descriptive.split_moves(text)
        if len(moves) > 1 and why is None:
            return descriptive.Reading(text, error=_RUN_TOGETHER)
    return _annotated(reading)


def read_notation(
    spec: dict[str, Any],
    notation: str | None,
    part: SavedPart | None = None,
    known: dict[str, str] | None = None,
) -> MoveReadings:
    """Read the moves of a spec in place, before it is built or saved: their move numbers, and with
    notation, their text as SAN. Each move is read on the board where it is played, with the moves
    before it. A line stops at its first move that does not read, and that move and the rest of
    its line are left out of the spec. A whole game's start_fen, if a placement alone, becomes a
    full FEN: the side to move and move number its first move's number marks, else the side that
    reads the main line. With part, the spec is a part of the saved game, read from the board the
    saved line makes at part.after, and its variations are numbered by the part's own order.
    known, without part: the pieces the pictures in the moves are read as.

    A move that begins with its move number, in notation or not, loses the number where it is
    that of the move's place; where it is not, the move is an error and the rest of its line is
    left out."""
    moves = spec.get("moves", [])
    has_numbers = _numbered_in(moves)
    if notation is None and not has_numbers:
        return MoveReadings([], [], {})
    neither, side_note = False, ""
    known = part.known if part else (known or {})
    if part is None:
        board, prefix = chess.Board(), ""
        start_causes = _StartCauses.of(spec.get("start_fen") or "")
        if spec.get("start_fen"):
            board, neither, side_note = _start_of(
                spec, [move["san"] for move in moves], notation, known
            )
    elif part.after != "start":
        saved = part.record["spec"]
        board, prefix = _locate(saved, part.after, part.record["start"], part.known)[3:]
        start_causes = _StartCauses.after(part.after)
    else:
        saved = part.record["spec"]
        texts = [move["san"] for move in moves]
        board, prefix = part.record["start"].copy(), ""
        start_fen = saved.get("start_fen") or ""
        alone = start_fen != "start" and len(start_fen.split()) == 1
        if saved.get("moves"):
            start_causes = _StartCauses.after("start")
        elif alone:
            start_causes = _StartCauses.of(start_fen)
        else:
            # A part gives no start_fen: only a build without after changes where the count starts.
            start_causes = _StartCauses((_SAVED_COUNT,), (_SAVED_COUNT,))
        if alone and not saved.get("moves") and texts:
            # A first part with no moves leaves the side to move to the line that follows.
            board, neither, side_note = _start_of(saved, texts, notation, known)
    errors: list[dict[str, Any]] = []
    readings: list[dict[str, Any]] = []
    if has_numbers:
        _read_numbers(moves, board, 0, prefix, start_causes, errors)
    if notation is not None:
        _read_moves(board, moves, prefix, errors, readings)
    if neither and errors:
        min(errors, key=_path_order)["message"] += (
            f" ({_NEITHER_SIDE}: give start_fen with its side to move to settle it)"
        )
    if part is not None:
        for error in errors:
            if "/v" in error["path"][len(prefix) :]:
                error["message"] += _PART_VARIATION
    notes = {_move_path(board, 0): side_note} if side_note else {}
    return MoveReadings(errors, readings, notes)


def _numbered_in(line: list[Any]) -> bool:
    """Whether a move of the line or of its variations begins with a move number."""
    return any(
        _numbered(move["san"]) is not None
        or any(_numbered_in(variation) for variation in move.get("variations", []))
        for move in line
    )


class _StartCauses(NamedTuple):
    """What the start of a game may have set wrongly, for the causes named for a move number. first:
    for the game's first move, which no move comes before. later: for any other move. before:
    moves of a saved game come before the line, which is a part's."""

    first: tuple[str, ...]
    later: tuple[str, ...]
    before: bool = False

    @classmethod
    def of(cls, start_fen: str) -> "_StartCauses":
        """The causes a game's start_fen gives, "" for none."""
        if start_fen in ("", "start"):
            return cls((_FROM_A_LATER_POSITION,), (_STARTS_LATER,))
        if len(start_fen.split()) > 1:
            return cls((_START_FEN,), (_START_FEN,))
        return cls((_COUNT_FROM_ONE,), (_COUNT_FROM_ONE,))

    @classmethod
    def after(cls, path: str) -> "_StartCauses":
        """The causes a part of a saved game gives, merged after the move at path."""
        causes = (f"the part's after, {path!r}, may name the wrong move", _SAVED_COUNT)
        return cls(causes, causes, before=path != "start")


def _misplaced(
    numbered: descriptive.Number, place: tuple[int, chess.Color], causes: str
) -> str | None:
    """Why the number is not that of the move's place, None if it is. causes: what may have set the
    place wrongly."""
    value, side = place
    if (numbered.value, numbered.marked) == (value, side):
        return None
    number = f"the move number {numbered.printed} before {numbered.rest!r}"
    if numbered.value == value:
        how = _MARKS_WHITE if numbered.marked == chess.WHITE else _MARKS_BLACK
        return (
            f"{number} marks {_SIDES[numbered.marked]}'s move, as {how} does, and the move's own "
            f"is move {value} by {_SIDES[side]}: {causes}"
        )
    return f"{number} is not the move's own, move {value} by {_SIDES[side]}: {causes}"


def _read_numbers(
    line: list[Any],
    start: chess.Board,
    ply: int,
    prefix: str,
    start_causes: _StartCauses,
    errors: list[dict[str, Any]],
    replaces: bool = False,
    agreed: bool = False,
    replaced_agreed: bool = False,
) -> None:
    """Take the move number off each move of line that begins with one, in place, where it is
    that of the move's place: the move ply plies after start, with variations at the place of the
    move they replace. A move whose number is not that of its place is added to errors, and the
    line from that move is left out. start_causes: what the game's start may have set wrongly,
    for the causes named. agreed: a number before the line, on its path, agreed with its move's
    place. replaces: line is a variation, whose first move may be on the wrong move, and
    replaced_agreed: the move it replaces carried a number that agreed. Each move whose number
    agreed becomes an _Unnumbered."""
    line_agreed = False
    for index, move_spec in enumerate(line):
        path = f"{prefix}{_move_path(start, ply + index)}"
        agreed_here = False
        if (numbered := _numbered(move_spec["san"])) is not None:
            causes = _causes(
                start_causes,
                before=index > 0 or ply > 0 or start_causes.before,
                before_in_build=index > 0 or ply > 0,
                variation=replaces and not line_agreed,
                first_replaced=replaces and index == 0 and replaced_agreed,
                agreed=agreed,
            )
            if why := _misplaced(numbered, _move_place(start, ply + index), causes):
                errors.append({"path": path, "move": move_spec["san"], "message": why})
                del line[index:]
                return
            move_spec["san"] = _Unnumbered(numbered.rest, move_spec["san"])
            agreed = line_agreed = agreed_here = True
        for number, variation in enumerate(move_spec.get("variations", []), start=1):
            _read_numbers(
                variation,
                start,
                ply + index,
                f"{path}/v{number}/",
                start_causes,
                errors,
                replaces=True,
                agreed=agreed,
                replaced_agreed=agreed_here,
            )


def _causes(
    start_causes: _StartCauses,
    *,
    before: bool,
    before_in_build: bool,
    variation: bool,
    first_replaced: bool,
    agreed: bool,
) -> str:
    """What may have set the place of a move wrongly, for its number that is not its own. before:
    a move comes before it, in its line, in the lines it branches from or in the saved game.
    before_in_build: one of those moves is in this build, where its number can be given.
    variation: it is in a variation and no number before it in that variation agreed. A move that
    comes before it may be left out, unless first_replaced: it is the first of a variation and
    the move the variation replaces carried a number that agreed. agreed: a number before it on
    its path agreed, which leaves the start out."""
    causes = []
    if variation:
        causes.append("the variation may be on the wrong move")
    if before and not first_replaced:
        causes.append(_LEFT_OUT)
    if not agreed:
        causes += start_causes.later if before else start_causes.first
    # Numbers on moves of this build before it, or on the move a variation replaces, tell the
    # causes apart; a saved game's numbers are not kept.
    hint = _TELL_APART if len(causes) > 1 and (before_in_build or variation) else ""
    return ", or ".join(causes) + hint + (f". {_VARIATION_RULE}" if variation else "")


def _path_order(error: dict[str, Any]) -> list[int]:
    """The place of an error's path in the game's order: a move, then its variations, before the
    next move."""
    order: list[int] = []
    for number, side, variation in re.findall(r"(?:(\d+)([wb])|v(\d+))", error["path"]):
        order += [int(number), int(side == "b")] if number else [int(variation)]
    return order


def _read_moves(
    board: chess.Board,
    line: list[Any],
    prefix: str,
    errors: list[dict[str, Any]],
    readings: list[dict[str, Any]],
    replaces: bool = False,
    beside: _Beside | None = None,
) -> None:
    """Read the moves of line in place, each on the board before it, with its stack; prefix begins
    their paths. A variation is read from the board before the move it replaces. replaces: line is
    a variation. A move that does not read is added to errors, and the line from that move is left
    out; a move that reads with notes is added to readings. A move with the shape of SAN that is
    not legal ends the line unrecorded, since the build refuses it in SAN's words. A move that fits
    several legal moves is settled by the next move of its line, if it has one. beside, for a
    variation: the move after the one it replaces, as _add_line has it, to name in the error of a
    move that fits no legal move if the whole variation would read in place of it."""
    board = board.copy()
    texts = [move["san"] for move in line]
    for index, move_spec in enumerate(line):
        path = f"{prefix}{_move_path(board, 0)}"
        text = move_spec["san"]
        printed = _printed(text)
        following = _next_move(line[index + 1]["san"]) if index + 1 < len(line) else None
        read = _read_notation_move(board, text, following)
        if read.error is not None:
            error = _unread(board, read)
            if error["move"] == text:
                error["move"] = printed
            if replaces and read.error == descriptive.NO_FIT:
                place: _Place | None = None
                if not any(isinstance(given, _Unnumbered) for given in texts):
                    place = _place_after(beside, lambda there: _reads_through(there, texts))
                if index == 0:
                    error["message"] += f". {_VARIATION_RULE}"
                    if place:
                        error["message"] += f" {_given_instead(place)}"
                else:
                    error["message"] += _elsewhere(place)
            errors.append({"path": path, **error})
            del line[index:]
            return
        if read.move is None:
            return
        san = f"{read.san}{read.annotation}"
        move_spec["san"] = _Unnumbered(san, printed) if isinstance(text, _Unnumbered) else san
        if read.notes:
            readings.append(
                {
                    "path": path,
                    "printed": printed,
                    "san": move_spec["san"],
                    "notes": list(read.notes),
                }
            )
        if variations := move_spec.get("variations"):
            next_beside = _move_after(board, read.move, line, index, prefix)
            for number, variation in enumerate(variations, start=1):
                _read_moves(
                    board, variation, f"{path}/v{number}/", errors, readings, True, next_beside
                )
        board.push(read.move)


def _move_after(
    board: chess.Board, move: chess.Move, line: list[Any], index: int, prefix: str
) -> _Beside | None:
    """The move after the one at line[index], read as move on board, for the variations that
    replace it, as _add_line has it; None if the line ends there."""
    if index + 1 >= len(line):
        return None
    after = board.copy()
    after.push(move)
    following = _next_move(line[index + 2]["san"]) if index + 2 < len(line) else None
    played = _read_notation_move(after, line[index + 1]["san"], following).move
    given = _printed(line[index + 1]["san"])
    return after, f"{prefix}{_move_path(after, 0)}", given, played


def _place_after(
    beside: _Beside | None, reads: Callable[[chess.Board], tuple[chess.Move, str] | None]
) -> _Place | None:
    """The move after, if a variation would be legal in place of it, as its path, its text and the
    variation's moves in SAN there, as reads gives them: reads takes the position before the move
    and gives the variation's first move and its moves in SAN, or None if the variation does not
    read from it. A place where the first move is the one played there is no alternative to it,
    and is left out."""
    if beside is None:
        return None
    board, path, text, played = beside
    read = reads(board)
    if read is None or read[0] == played:
        return None
    return path, text, read[1]


def _reads_through(board: chess.Board, texts: list[str]) -> tuple[chess.Move, str] | None:
    """The first move of texts and all their moves in SAN, if they read as legal moves one after
    the other from board, which carries its move stack, as the build reads them; else None."""
    board = board.copy()
    first, sans = None, []
    for index, text in enumerate(texts):
        following = _next_move(texts[index + 1]) if index + 1 < len(texts) else None
        read = _read_notation_move(board, text, following)
        if read.move is None or read.san is None:
            return None
        san = _split_suffix(read.san)[0]
        try:
            # The reading leaves a SAN move's marks to the build: check them as the build does.
            _parse(board, san)
        except ValueError:
            return None
        first = read.move if first is None else first
        sans.append(san)
        board.push(read.move)
    return None if first is None else (first, " ".join(sans))


def _next_move(text: str) -> descriptive.Next:
    """The next move of a spec's line, given its text: read as _read_notation_move reads it, with
    no move after it."""
    return lambda board: _read_notation_move(board, text)


def _start_of(
    spec: dict[str, Any], texts: list[str], notation: str | None, known: dict[str, str]
) -> tuple[chess.Board, bool, str]:
    """The board of spec's start_fen, whether it is a placement alone that neither side to move
    reads the moves in texts from, and _side_note's note for the first move. A placement alone
    gets the side and the move number that the first move's number marks; without one, the side
    that reads texts, the only one that does, else White. spec's start_fen then becomes the full
    FEN, so that the build starts from the same board. Without notation, texts are SAN, as
    validate_moves reads them, with pictures read by known."""
    start = spec["start_fen"]
    board = chess.Board() if start == "start" else chess.Board(start)
    if start == "start" or len(start.split()) > 1:
        return board, False, ""
    number = _numbered(texts[0]) if texts else None
    neither, note = False, ""
    if number:
        board.turn, board.fullmove_number = number.marked, number.value
        note = _side_note(board, number, notation, known)
    elif notation is None:
        board = _start_board(spec, known, texts)
    else:
        neither = not _place(board, texts)
    if texts:
        spec["start_fen"] = board.fen()
    return board, neither, note


def _side_note(
    board: chess.Board, number: descriptive.Number, notation: str | None, known: dict[str, str]
) -> str:
    """The note for a first move that a placement alone gives the side its number marks: if the
    move, without its number, is not legal for that side but is for the other, that a placement
    alone takes its side to move from the number. Else ""."""
    if notation is None:
        move = _split_suffix(number.rest)[0]
        plays = [side for side in (chess.WHITE, chess.BLACK) if _plays(board, side, [move], known)]
    else:
        plays = _reading_sides(board, [number.rest])
    if board.turn in plays or not plays:
        return ""
    return (
        f"; the move number marks {_SIDES[board.turn]}'s move, and a placement alone takes its "
        f"side to move from it, but only {_SIDES[not board.turn]} can play this move"
    )


def with_read_errors(built: dict[str, Any], read: MoveReadings) -> dict[str, Any]:
    """The build with the errors of reading its moves added to its own, in the order of their
    paths, and not ok if it has any; the read's notes are added to the errors at their paths."""

    def noted(error: dict[str, Any]) -> dict[str, Any]:
        return {**error, "message": error["message"] + read.notes.get(error["path"], "")}

    if not read.errors:
        return {**built, "errors": [noted(error) for error in built["errors"]]}
    merged = sorted(map(noted, [*read.errors, *built["errors"]]), key=_path_order)
    return {**built, "ok": False, "errors": merged}


def check_fen(fen: str) -> dict[str, Any]:
    """Check a FEN, or a placement alone, and complete the fields it leaves out.

    Returns ok; fen, normalised and complete; side_to_move, "w" or "b"; status: invalid, normal,
    check, or how the game has ended, such as checkmate or stalemate; problems, why the position
    cannot occur, empty when it can; and assumed, the fields filled with defaults (side_to_move
    w, castling -, en_passant -, halfmove_clock 0, fullmove_number 1).
    """
    assumed = list(_FEN_FIELDS[len(fen.split()) :])
    try:
        board = chess.Board(fen)
    except ValueError as error:
        return {
            "ok": False,
            "fen": None,
            "side_to_move": None,
            "status": "invalid",
            "problems": [str(error)],
            "assumed": assumed,
        }
    problems = status_names(board.status())
    return {
        "ok": not problems,
        "fen": board.fen(),
        "side_to_move": _side(board),
        "status": "invalid" if problems else _status(board),
        "problems": problems,
        "assumed": assumed,
    }


def status_names(status: chess.Status) -> list[str]:
    """The faults python-chess's status flags name, such as "too_many_kings"."""
    return [flag.name.lower() for flag in chess.Status if flag in status]


def _status(board: chess.Board) -> str:
    outcome = board.outcome()
    if outcome is not None:
        return outcome.termination.name.lower()
    return "check" if board.is_check() else "normal"


def render_board(fen: str, png: str | Path) -> None:
    """Draw a position, from a FEN or a placement alone, as a PNG 400 pixels square, White at
    the bottom."""
    svg = chess.svg.board(chess.Board(fen), size=400)
    Path(png).parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open("svg", svg.encode()) as doc:
        doc[0].get_pixmap().save(str(png))


class MoveSpec(TypedDict, total=False):
    """A move in a line: its SAN, the comment after it, its NAGs, and the variations that
    replace it: a list of lines, each a list of moves from the position before it."""

    san: Required[str]
    comment: str
    nags: list[int]
    variations: list[list["MoveSpec"]]


class GameSpec(TypedDict, total=False):
    """A game: its headers, the FEN it starts from if not the initial position, a comment
    before the first move, its main line, and its result."""

    headers: dict[str, str]
    start_fen: str
    comment: str
    moves: list[MoveSpec]
    result: str


def build_pgn(
    spec: GameSpec | str,
    name: str | None = None,
    store: str | None = None,
    figurines: str | None = None,
    after: str | None = None,
    notation: str | None = None,
) -> dict[str, Any]:
    """Build one PGN game from a structured spec, checking every move.

    spec: headers (Event, Round, Annotator, ...; Date in PGN form, YYYY.MM.DD, with ? for each digit
    not known, as "1924.??.??" for a year alone); start_fen, which adds SetUp and FEN, a placement
    alone taking its side to move and its move number from the number of the main line's first
    move, where that move carries one, else its side as validate_moves deduces it from the main
    line; comment, before the first move, alone for a text-only game; moves, the main line, each
    move with its san (a suffix annotation such as "d5!" is read as its NAG; a capture's
    multiplication sign, "e\u00d7d5", is read as "x"; a capture, check or mate mark that the move
    contradicts is an error; a move may carry its number, as "17. Nf3" or "17...Nf6", which must
    be the move's own: one period or none marks White's move, a run of periods or "…", alone or
    after one period, Black's) and optionally comment, the book's commentary after that move, nags
    (1 !, 2 ?, 3 !!, 4 ??, 5 !?, 6 ?!) and variations, the lines that replace this move, a list of
    lines each a list of moves in the same form, whose moves may have variations of their own: a
    line's first move is made instead of this move, by the same side, from the position before
    it, and both sides then move in turn; and result, one of 1-0, 0-1, 1/2-1/2 and *, else the
    headers' Result, else *. For example, after 1.e4 e5, the move 2.Nf3 with a comment and two
    variations, 2.f4 exf4 and 2.Bc4: {"san": "Nf3", "comment": "...",
    "variations": [[{"san": "f4"}, {"san": "exf4"}], [{"san": "Bc4"}]]}. Within the first,
    Black's other reply 2...d5 is a variation of 2...exf4: [{"san": "f4"}, {"san": "exf4",
    "variations": [[{"san": "d5"}]]}]. The commentary on one move may give a line for the next:
    an alternative to White's 8th move, given in the commentary on Black's 7th, replaces White's
    8th move, so it goes on that move, not on the move whose commentary gives it. A line that
    would begin after a move the game does not have, or after its last move, replaces no move,
    so it cannot be a variation.

    notation, optional: "descriptive" for a book that prints its moves in English descriptive
    notation. Give each move's san as the book prints it, as "Kt x B ch": pgnify reads it as the
    one legal move it means and builds the game in SAN. A printed ! or ? becomes its NAG. Give two
    moves the layout runs together as two moves. When a move fits several legal moves, pgnify tries
    the next move of the same line after each of those that agree with the printed marks; in a
    variation, that is the variation's next move, never the main line's. If the next move can be
    played after exactly one of them, that one is the move, and its entry in readings notes the
    moves that fit and the next move. A move that still reads as more than one, or as no legal move,
    is an error with its path, and with candidates when several fit or when a wing fits none; give
    that move in SAN. A piece named by its wing, as "K Kt", is the one that stood on that wing where
    the game began, so build a game from where the book begins it, the initial position or the
    diagram it starts from, whole or in parts with after; a start_fen from the middle of a game
    names pieces by where they stand in it.

    A piece the book prints as a picture is given by the picture's id as doc_text marks it, in
    place of the piece's letter, in a san or a comment: "[0ebed3]c3", not by a letter worked out
    for it. The book's text does not say which piece a picture is; the tool reads it from the
    moves. A picture stands for one piece throughout the book: the piece under which the moves
    are legal, the main line first, then each variation, each line up to its last picture and as
    far as it is legal. Pieces read in a saved game carry over to calls for other games. A move
    whose picture could be more than one piece, or none, is an error that says so, and so is a
    comment's picture that no move reads; give that piece by its letter.

    name, optional: save the game under this name, for write_pgn to write from its names, instead
    of returning its PGN, so that its PGN need not be repeated. Saving under a name again without
    after replaces the game saved before, and with after adds to it. Build under the name from the
    first call. A game with errors is not saved, and the outline of a named build shows the game,
    so building it first without a name only means building it twice. A name is up to 40 letters,
    digits, dots, dashes and underscores, starting with a letter or digit.

    after, optional, with name: the spec is a part of the game saved under name, played from the
    position after one of its moves, so that a game can be built as it is read, a part at a time,
    instead of given whole in one call. after is the path of a move in the saved game, as errors
    give paths ("12b", "3w/v1/3b", "30w"), or "start" for the game's starting position. The part's
    moves merge into the saved game along their line: where the saved line goes on, the part's move
    must be the same move on the board, however it is written, and the two are one node; where the
    saved line ends, the rest of the part's line is added. A move that is not the saved continuation
    is refused, with a message that names the saved move: an alternative to it goes in that move's
    variations. For example, to give 12...Nf6 as an alternative to the saved 12...Nc6, the part
    after "12w" is {"moves": [{"san": "Nc6", "variations": [[{"san": "Nf6"}]]}]}. On a move both
    have, the comment and the nags the part gives replace the game's, even when empty, and what the
    part leaves out stays. A comment replaces the one there whole: to finish a note that runs onto
    the next page, give the whole note again, not only its rest. The part's variations on such a
    move merge with the game's: a line whose first move is the same move as a variation's first
    move goes into the first such variation that no earlier line of the part went into, and any
    other line is added after the variations already there. The part's comment replaces the
    comment on the move after names, or, with "start", the game's comment. If the game is saved,
    the result's replaced_comments lists each comment the part replaced that was not empty, with
    its path and first five words, so that a replacement not intended can be seen. A comment given
    again in the same form is not listed. A copy in a replaced comment is listed by the book's
    words, copied again from book; without book, only the comment's own text is listed. A part's
    result replaces the game's result. headers and start_fen belong to the game's first part, and
    a later part that gives either is refused. A game saved from a placement alone, with a move in
    its main line, keeps the side to move it was saved with: a part's move that is illegal for that
    side is an error at that move. The merged game reads each picture as the saved game read it,
    even where another game has since read it differently, so a part changes no saved move. The
    game is saved only if the whole merged game builds without errors, which name paths as the
    whole game numbers them; otherwise the game saved before stays as it was. The result is that
    of a named build of the merged game. The same part given twice gives the game it gave once. A
    part adds moves and lines but takes none away: to correct a move or change the side to move,
    build the game again without after. To give a first part again, give it with after "start" and
    without its headers and start_fen, since a build without after replaces the whole game.

    Returns ok; pgn, the game as built, up to any illegal move; errors, each with the path of the
    move that is not legal, whose number is not its own, or whose comment gives a picture no move
    reads ("comment" for the game's comment), the move, why, and, for a move that is not legal, the
    legal moves there, for a castling that is not legal, the castling on the other side, if that is
    legal there, and for a variation that is not legal, the move after the one it is given on,
    if the variation would be legal in place of that move; and pictures, when the moves give any,
    each picture read with its piece, as far as the moves are legal. A path names moves as the game
    numbers them: from the initial position "1b" is Black's first move and "3w/v1/3b" the second
    move of the first variation on White's third; from a FEN at move 30 with White to move, the
    first move is "30w". With a name, instead of pgn: saved, the name, or null if the game was not
    saved; replaced, whether it replaced a game saved before; outline, the game's moves with each
    comment cut to its first five words, to check where each comment sits; plies, variations and
    comments, as check_pgn counts them; and, when a part replaced comments, replaced_comments, each
    as {path, comment}. With notation, readings lists each move read with a note, as {path, printed,
    san, notes}.
    """
    check_notation(notation)
    whole = read_spec(spec)
    known = figurine_readings(saved_figurines(figurines), besides=name)[0]
    replaced: list[tuple[str, Any]] = []
    saved: dict[str, str] = {}
    if after is None:
        notated = read_notation(whole, notation, known=known)
    else:
        record = saved_game(name, store)
        saved = record["pictures"]
        known = known | saved
        notated = read_notation(whole, notation, SavedPart(record, after, known))
        whole, replaced = merge_part(record, whole, after, known)
    built = with_read_errors(with_saved_pictures(build_game(whole, known), saved), notated)
    if name is None:
        result = built
    else:
        assert store is not None, "a game saved by name needs a store"
        given = [] if not built["ok"] else given_pictures(whole, known, built)
        result = save_built(
            built,
            name,
            store,
            figurines,
            {"spec": whole, "pieces": {}, "given": given},
            replaced_comments(replaced, _typed, known),
        )
    if notated.readings:
        result["readings"] = notated.readings
    return result


def save_built(
    built: dict[str, Any],
    name: str,
    store: str,
    figurines: str | None,
    built_from: dict[str, Any],
    listed: list[dict[str, str]] | None = None,
    changed: Collection[str] = (),
) -> dict[str, Any]:
    """Save a built game under name in the folder store, for write_pgn to write, and say what
    was saved. built_from, the game's spec with its parts merged and its copies unresolved, and
    the pieces its builds were given, is recorded beside its PGN in <name>.spec.json, with the
    pictures it read and a hash of its PGN, for a later part of the game. The pieces its pictures
    were read as are recorded in the file figurines, for calls for other games. The three files
    are written one after another. If one cannot be written, the game's PGN and record are put
    back as they were, and the error's notes name any that could not be. listed, the comments a
    part replaced, is in the result as replaced_comments if the game is saved. built_from lists, as
    given, the pictures whose pieces the game's moves do not settle: the readings recorded for the
    game leave them out, since a piece only the model's pieces decided is no game's reading.
    changed, the pictures the build gave or withdrew a piece for, lose the game's earlier reading
    even if its moves no longer use them: building the game again with a piece is how a wrong
    reading is cleared."""
    _check_name(name)
    file = Path(store) / f"{name}.pgn"
    replaced = built["ok"] and file.exists()
    if built["ok"]:
        file.parent.mkdir(parents=True, exist_ok=True)
        text = built["pgn"].strip("\n") + "\n"
        record = {**built_from, "pictures": built.get("pictures", {}), "pgn": _hash(text)}
        record_file = _record_file(store, name)
        before = {
            path: path.read_text(encoding="utf-8") if path.exists() else None
            for path in (file, record_file)
        }
        try:
            replace_text(file, text)
            # Unsorted: a later build writes the headers in the order the record keeps them.
            replace_json(record_file, record, sort_keys=False)
            if figurines:
                pictures, given = built.get("pictures", {}), built_from.get("given", [])
                read = {p: piece for p, piece in pictures.items() if p not in given}
                built_with = {p: pictures[p] for p in given}
                _record_figurines(figurines, name, read, {*pictures, *changed}, built_with)
        except BaseException as error:
            # Each file is written whole or not at all, so the figurines' record, written last,
            # is as it was if it fails; the other two are put back, as far as they can be.
            for path, saved in before.items():
                try:
                    _put_back(path, saved)
                except OSError as failure:
                    error.add_note(f"{path.name} could not be put back as it was: {failure}")
            raise
    counts = check_pgn(built["pgn"])["games"]
    return {
        "ok": built["ok"],
        "saved": name if built["ok"] else None,
        "replaced": replaced,
        "outline": _outline(built["pgn"]),
        **({key: counts[0][key] for key in ("plies", "variations", "comments")} if counts else {}),
        **({"pictures": built["pictures"]} if "pictures" in built else {}),
        "errors": built["errors"],
        **({"replaced_comments": listed} if built["ok"] and listed else {}),
    }


def _put_back(path: Path, saved: str | None) -> None:
    """Put a file back as it was, whole: saved is its text, or None if it was not there."""
    if saved is None:
        path.unlink(missing_ok=True)
    elif path.read_text(encoding="utf-8") != saved:
        replace_text(path, saved)


def _check_name(name: str) -> None:
    if not _GAME_NAME.fullmatch(name):
        raise ValueError(
            f"{name!r} is not a game's name: up to 40 letters, digits, dots, dashes and "
            "underscores, starting with a letter or digit"
        )


def _record_file(store: str, name: str) -> Path:
    """The file beside the game saved as name that keeps what a part of it needs. It is not a PGN
    file, so no list of saved games holds it."""
    return Path(store) / f"{name}.spec.json"


def _hash(pgn: str) -> str:
    return hashlib.sha256(pgn.encode("utf-8")).hexdigest()


def _saved_names(store: str) -> str:
    """The names of the games saved in the folder store, sorted and joined, or "none"."""
    return ", ".join(sorted(file.stem for file in Path(store).glob("*.pgn"))) or "none"


def saved_game(name: str | None, store: str | None) -> dict[str, Any]:
    """The game saved as name in the folder store, for a part: its spec, with the pieces its
    builds were given, the pictures it read and the checks of its copies, and start, the board it
    starts from. ValueError for a part without a name, a name with no game saved, and a game with
    no record or whose PGN has changed since."""
    if name is None:
        raise ValueError(
            "after adds a part to the game saved under name, so give name; to build a game "
            "whole, leave after out"
        )
    assert store is not None, "a game saved by name needs a store"
    _check_name(name)
    file = Path(store) / f"{name}.pgn"
    if not file.is_file():
        raise ValueError(
            f"no game is saved as {name!r}; the games saved are: {_saved_names(store)}. Build the "
            "game's first part without after, or give the name of a game saved"
        )
    text = file.read_text(encoding="utf-8")
    try:
        record = json.loads(_record_file(store, name).read_text(encoding="utf-8"))
        unchanged = record["pgn"] == _hash(text)
        spec, pieces, pictures = record["spec"], record["pieces"], record["pictures"]
        checks = record.get("checks", [])
    except (OSError, ValueError, KeyError, TypeError):
        unchanged = False
    if not unchanged:
        raise ValueError(
            f"the game saved as {name!r} has no record of the spec it was built from, or its PGN "
            "has changed since it was saved: build it again without after, whole or as its first "
            "part"
        )
    start = read_games(text)[0].board()
    return {"spec": spec, "pieces": pieces, "pictures": pictures, "checks": checks, "start": start}


def merge_part(
    record: dict[str, Any], part: Any, after: str, known: dict[str, str]
) -> tuple[dict[str, Any], list[tuple[str, Any]]]:
    """The record's spec with the part merged into it after the move at after, as build_pgn
    describes, and the comments the part replaced, each as its path and the comment as the spec
    gave it. ValueError says why a part cannot be merged. Pictures are compared as known reads
    them. The merged spec holds the part's own comment objects, which build_pgn's checks of
    copied paragraphs rely on."""
    for field in ("headers", "start_fen"):
        if part.get(field):
            raise ValueError(
                f"a part cannot give {field}, which only the game's first part gives: leave "
                f"{field} out, or build the whole game again without after to change it"
            )
    spec = record["spec"]
    placement = spec.get("start_fen", "")
    if placement and len(placement.split()) == 1 and spec.get("moves"):
        # The merged game keeps the side to move the saved game shows, so that a part's move that
        # is not legal for it is found at its own place, and no saved move changes with the part;
        # a game with no move yet is left for the merged line to decide, as a whole build would.
        spec["start_fen"] = record["start"].fen()
    replaced: list[tuple[str, Any]] = []
    if after == "start":
        line, offset, board = spec.setdefault("moves", []), 0, record["start"].copy()
        prefix = ""
        if "comment" in part:
            _replace_comment(spec, part["comment"], "comment", replaced)
    else:
        node, line, index, board, prefix = _locate(spec, after, record["start"], known)
        offset = index + 1
        if "comment" in part:
            _replace_comment(node, part["comment"], after, replaced)
    _merge_line(line, offset, part.get("moves", []), board, prefix, known, replaced)
    if "result" in part:
        spec["result"] = part["result"]
    return spec, replaced


def _replace_comment(
    holder: dict[str, Any], comment: Any, path: str, replaced: list[tuple[str, Any]]
) -> None:
    """Set holder's comment. If the comment it held said anything and differs from the new one,
    add its path and that comment to replaced."""
    before = holder.get("comment", "")
    if before != comment and _says_anything(before):
        replaced.append((path, before))
    holder["comment"] = comment


def _says_anything(comment: Any) -> bool:
    """Whether a comment as a spec gives it says anything: text, or a list of parts one of which
    is a copy or text."""
    if isinstance(comment, str):
        return bool(comment.strip())
    return isinstance(comment, list) and any(
        isinstance(part, dict) or _says_anything(part) for part in comment
    )


def replaced_comments(
    replaced: list[tuple[str, Any]], comments: Callable[[Any, str], str], known: dict[str, str]
) -> list[dict[str, str]]:
    """The comments a part replaced, each as its path and its first five words. comments turns a
    spec's comment into text, and its pictures are read as known reads them."""
    return [
        {
            "path": path,
            "comment": _first_words(
                _pictured(_given_pictures(comments(before, path), comment=True), known).replace(
                    doc_tools.LINE, " "
                )
            ),
        }
        for path, before in replaced
    ]


def with_saved_pictures(built: dict[str, Any], saved: dict[str, str]) -> dict[str, Any]:
    """The build, its pictures those the saved game read updated with those the build read, so
    that a picture only a comment uses stays recorded."""
    if saved:
        built["pictures"] = {**saved, **built.get("pictures", {})}
    return built


def _possible_moves(board: chess.Board, san: str, known: dict[str, str]) -> list[chess.Move]:
    """The moves san can be on the board: with every picture read by known, at most one; with a
    picture known does not read, one for each piece under which the move is legal."""
    san = _split_suffix(san)[0]
    unknown = list(dict.fromkeys(p for p in _PICTURE.findall(san) if p not in known))
    moves: list[chess.Move] = []
    for pieces in itertools.product(_PIECES, repeat=len(unknown)):
        reading = {**known, **dict(zip(unknown, pieces, strict=True))}
        try:
            move = _parse(board, _pictured(san, reading), marks=False)
        except ValueError:
            continue
        if move not in moves:
            moves.append(move)
    return moves


def _saved_move(board: chess.Board, san: str, known: dict[str, str]) -> chess.Move:
    """The move a saved game's san is on the board, as known reads its pictures."""
    return _parse(board, _pictured(_split_suffix(san)[0], known), marks=False)


def _locate(
    spec: dict[str, Any], after: str, start: chess.Board, known: dict[str, str]
) -> tuple[dict[str, Any], list[Any], int, chess.Board, str]:
    """The move of the saved spec that the path after names, its line and its place in it, the
    board after it, and the prefix of the paths of its line's moves."""
    if not _GAME_PATH.fullmatch(after):
        raise ValueError(
            f"after {after!r} is not a path: give a move's path as errors give it, such as "
            '"12b", "30w" or "3w/v1/3b", or "start" for the starting position'
        )
    segments = after.split("/")
    line, board, prefix = spec.get("moves", []), start.copy(), ""
    for position in range(0, len(segments), 2):
        segment = segments[position]
        first, last = _move_path(board, 0), _move_path(board, len(line) - 1)
        index = 0
        while index < len(line) and _move_path(board, 0) != segment:
            board.push(_saved_move(board, line[index]["san"], known))
            index += 1
        if index == len(line):
            there = f"the saved game's line {prefix.rstrip('/')}" if prefix else "its main line"
            has = f"has the moves {first} to {last}" if line else "has no moves"
            raise ValueError(f"the saved game has no move {prefix}{segment}: {there} {has}")
        node = line[index]
        if position + 1 < len(segments):
            number = int(segments[position + 1][1:])
            variations = node.get("variations", [])
            if not 1 <= number <= len(variations):
                if len(variations) > 1:
                    have = f"its variations are v1 to v{len(variations)}"
                else:
                    have = "its only variation is v1" if variations else "it has none"
                raise ValueError(
                    f"the saved game's move {prefix}{segment} has no variation v{number}: {have}"
                )
            line, prefix = variations[number - 1], f"{prefix}{segment}/v{number}/"
    board.push(_saved_move(board, node["san"], known))
    return node, line, index, board, prefix


def _merge_line(
    line: list[Any],
    offset: int,
    part: list[Any],
    board: chess.Board,
    prefix: str,
    known: dict[str, str],
    replaced: list[tuple[str, Any]],
) -> None:
    """Merge the moves of part into line from line's move at index offset: board is the position
    before that move, and prefix begins the paths of line's moves. replaced lists the comments the
    merge replaces."""
    for index, move in enumerate(part):
        if offset + index >= len(line):
            line.extend(part[index:])
            return
        node, path = line[offset + index], prefix + _move_path(board, 0)
        saved_move = _saved_move(board, node["san"], known)
        matches = _possible_moves(board, move["san"], known)
        if matches != [saved_move]:
            raise ValueError(
                _not_continued(board, path, saved_move, _printed(move["san"]), matches)
            )
        _merge_move(node, move, board, path, known, replaced)
        board.push(saved_move)


def _merge_move(
    node: dict[str, Any],
    part: dict[str, Any],
    board: chess.Board,
    path: str,
    known: dict[str, str],
    replaced: list[tuple[str, Any]],
) -> None:
    """Merge the part's move into the saved game's node, the same move, at path: board is the
    position before it. What the part gives replaces the node's; the node's variations are merged
    with the part's."""
    if "comment" in part:
        _replace_comment(node, part["comment"], path, replaced)
    # The merged node is marked as the part's move is: write_pgn counts copied, and copied_moves
    # finds each copy's first move by copy_at.
    for key in ("copied", "copy_at"):
        node.pop(key, None)
    node |= {key: part[key] for key in ("copied", "copy_at") if key in part}
    given = "nags" in part or _split_suffix(part["san"])[1] is not None
    nags = _nags(part if given else node)
    if nags or "nags" in node or "nags" in part:
        node["nags"] = nags
    node["san"] = _kept_picture(node["san"], _split_suffix(part["san"])[0], known)
    lines = [line for line in part.get("variations", []) if line]
    if not lines:
        return
    variations = node.setdefault("variations", [])
    # A line goes into the first variation from before the part that begins with its move and
    # that no earlier line of the part went into; any other is added after them.
    before, used = len(variations), set()
    for line in lines:
        matches = _possible_moves(board, line[0]["san"], known)
        for number, variation in enumerate(variations[:before], start=1):
            if (
                variation
                and number not in used
                and matches == [_saved_move(board, variation[0]["san"], known)]
            ):
                used.add(number)
                _merge_line(variation, 0, line, board.copy(), f"{path}/v{number}/", known, replaced)
                break
        else:
            variations.append(line)


def _kept_picture(saved: str, san: str, known: dict[str, str]) -> str:
    """The san a saved move has once the part gives it as san. A move saved with its piece as a
    picture stays so when the part gives it in letters, with the part's marks: the game's reading
    of the picture would leave the book with it. Else it is the part's."""
    picture = _PICTURE.match(saved)
    if picture and not _PICTURE.search(san) and san.startswith(known.get(picture[1], "\0")):
        return f"[{picture[1]}]{san[1:]}"
    return san


def _not_continued(
    board: chess.Board, path: str, saved_move: chess.Move, san: str, matches: list[chess.Move]
) -> str:
    """Why the part's san at path is not the saved game's move there."""
    expected = board.san(saved_move)
    if len(matches) > 1:
        return (
            f"the picture in {san!r} at {path} could be more than one piece, and the saved game "
            f"continues with {expected} there: give the piece's letter in the move, or in pieces"
        )
    why = "" if matches else ", which is not a legal move there"
    return (
        f"the saved game continues with {expected} at {path}, not {san!r}{why}: a part's move "
        f"there is {expected}, with an alternative in that move's variations; if the saved move "
        "is wrong, build the game again without after"
    )


def _outline(pgn: str) -> str:
    (game,) = read_games(pgn)
    for node in nodes(game):
        node.comment = _first_words(node.comment)
        node.starting_comment = _first_words(node.starting_comment)
    return " ".join(game.accept(_exporter(headers=False)).split())


def _first_words(comment: str) -> str:
    words = comment.split()
    return " ".join(words[:5]) + ("…" if len(words) > 5 else "")


def read_spec(spec: Any) -> Any:
    """A spec given as JSON text, read as the object it holds, or ValueError saying where the text
    breaks; anything else as it is. A model's spec reaches the tool as text when its JSON is
    broken, so the error calls the JSON malformed rather than the type wrong: "spec is text that
    is not JSON" was taken for a wrong type, and the same broken JSON sent again. A complete value
    followed by closing brackets and white space alone is read as that value."""
    if not isinstance(spec, str):
        return spec
    try:
        read = json.loads(spec)
    except json.JSONDecodeError as error:
        if error.msg == "Extra data" and not spec[error.pos :].strip("}] \t\n\r"):
            read = json.loads(spec[: error.pos])
        else:
            before, after = spec[max(0, error.pos - 30) : error.pos], spec[error.pos :][:30]
            raise ValueError(
                f"the spec's JSON is malformed: {error}: ...{before} <<here>> {after}..."
            ) from error
    if not isinstance(read, dict):
        raise ValueError("the spec's JSON is not an object")
    return read


def _as_given(comment: Any, path: str) -> str:
    return comment


def _typed(comment: Any, path: str) -> str:
    """The comment's text, leaving out any part of a list that is not text, such as a copy of a
    book this call has not opened."""
    if isinstance(comment, str):
        return comment
    return " ".join(part for part in comment if isinstance(part, str))


def build_game(
    spec: Any, known: dict[str, str], comments: Callable[[Any, str], str] = _as_given
) -> dict[str, Any]:
    """Build the game a spec gives, its pictures read as pieces extending known. comments
    turns each comment, as the spec gives it, into text, given the path of its move ("comment"
    for the game's own)."""
    spec = read_spec(spec)
    game = chess.pgn.Game()
    for name, value in spec.get("headers", {}).items():
        game.headers[name] = value
    moves = spec.get("moves", [])
    if spec.get("start_fen"):
        game.setup(_start_board(spec, known))
    lines = list(_spec_lines(moves, game.board()))
    readings, reaches = _readings([(game.board(), sans) for sans, _ in lines], known)
    reading = _Reading(readings, lines, reaches)
    comment = comments(spec.get("comment", ""), "comment")
    game.comment = reading.text(comment)
    result = spec.get("result") or spec.get("headers", {}).get("Result") or "*"
    if result not in _RESULTS:
        raise ValueError(f"result {result!r} is not one of {_RESULTS_TEXT}")
    game.headers["Result"] = result
    errors: list[dict[str, Any]] = []
    if why := reading.unread(comment):
        errors.append({"path": "comment", "message": why})
    _add_line(game, moves, "", errors, reading, comments=comments)
    pictures = reading.given([san for sans, _ in lines for san in sans])
    return {
        "ok": not errors,
        "pgn": game.accept(_exporter(headers=True)),
        "errors": errors,
        **({"pictures": pictures} if pictures else {}),
    }


def _start_board(
    spec: dict[str, Any], known: dict[str, str], texts: list[str] | None = None
) -> chess.Board:
    """The position a spec's game starts from, a placement alone taking the side that plays the
    moves of texts, else of the spec, each without a move number it begins with. read_notation
    has already made start_fen a full FEN wherever the first move carried a number."""
    if texts is None:
        texts = [move["san"] for move in spec.get("moves", [])]
    main = [
        _split_suffix(number.rest if (number := _numbered(text)) else text)[0] for text in texts
    ]
    return _start(spec["start_fen"], main, None, known)[0]


def moves_settle(spec: Any, known: dict[str, str], pictures: Collection[str]) -> dict[str, str]:
    """The pictures among those given whose piece the spec's moves alone settle, each with its
    piece: with no piece known for it, only one makes the moves legal, as far as they are. A
    picture a piece was given for, that the moves allow more than one piece for, is no reading of
    the game's moves."""
    spec = read_spec(spec)
    moves = spec.get("moves", [])
    start = _start_board(spec, known) if spec.get("start_fen") else chess.Board()
    lines = list(_spec_lines(moves, start))
    settled = {}
    for picture in pictures:
        without = {other: piece for other, piece in known.items() if other != picture}
        readings, reaches = _readings([(start, sans) for sans, _ in lines], without)
        if len(pieces := _Reading(readings, lines, reaches).candidates.get(picture, [])) == 1:
            settled[picture] = pieces[0]
    return settled


def given_pictures(spec: Any, known: dict[str, str], built: dict[str, Any]) -> list[str]:
    """The pictures a built game's moves read whose pieces they do not settle alone, which only
    the pieces known decided: the game's record lists them as given."""
    pictures = built.get("pictures", {})
    return sorted(set(pictures) - set(moves_settle(spec, known, pictures)))


def moves_with_paths(spec: Any, known: dict[str, str]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Each move of the spec's main line and variations, with its path, in the game's order."""
    start = _start_board(spec, known) if spec.get("start_fen") else chess.Board()
    return _walk(spec.get("moves", []), start, "", 0)


def _walk(
    line: list[Any], start: chess.Board, prefix: str, ply: int
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Each move of the line and of its variations, in the game's order, with its path."""
    for index, move in enumerate(line):
        path = prefix + _move_path(start, ply + index)
        yield path, move
        for number, variation in enumerate(move.get("variations", []), start=1):
            yield from _walk(variation, start, f"{path}/v{number}/", ply + index)


class _Exporter(chess.pgn.StringExporter):
    """python-chess's exporter, escaping each backslash and double quote in a tag's value, as
    the PGN standard requires."""

    def visit_header(self, tagname: str, tagvalue: str) -> None:
        super().visit_header(tagname, _escaped(tagvalue))


def _escaped(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _unescaped(value: str) -> str:
    """A tag's value as the PGN standard reads it, which python-chess's reader leaves escaped."""
    return re.sub(r'\\(["\\])', r"\1", value)


def _exporter(headers: bool) -> chess.pgn.StringExporter:
    return _Exporter(headers=headers, variations=True, comments=True)


def _spec_lines(
    line: list[MoveSpec],
    start: chess.Board,
    before: tuple[tuple[str, ...], tuple[str, ...]] = ((), ()),
    prefix: str = "",
    ply: int = 0,
) -> Iterator[tuple[list[str], list[str]]]:
    """The moves of each line in the spec from the game's start, with the path of each: this line
    first, then the variations on its moves in turn, each before the variations within it."""
    sans = [_split_suffix(move["san"])[0] for move in line]
    paths = [prefix + _move_path(start, ply + index) for index in range(len(line))]
    yield [*before[0], *sans], [*before[1], *paths]
    for index, move in enumerate(line):
        for number, variation in enumerate(move.get("variations", []), start=1):
            prefixes = ((*before[0], *sans[:index]), (*before[1], *paths[:index]))
            yield from _spec_lines(
                variation, start, prefixes, f"{paths[index]}/v{number}/", ply + index
            )


def _move_place(start: chess.Board, ply: int) -> tuple[int, chess.Color]:
    """The move number and side of the move ply plies after start."""
    half = ply + (start.turn == chess.BLACK)
    return start.fullmove_number + half // 2, chess.BLACK if half % 2 else chess.WHITE


def _move_path(start: chess.Board, ply: int) -> str:
    """The number and side of the move ply plies after start, such as "3w"."""
    number, side = _move_place(start, ply)
    return f"{number}{'b' if side == chess.BLACK else 'w'}"


def _split_suffix(san: str) -> tuple[str, str | None]:
    """The move with its pictures marked as [id], and its suffix annotation (! ? !! ?? !? ?!),
    if it has one."""
    san = _given_pictures(san)
    suffix = _SUFFIX.search(san)
    return (san[: suffix.start()], suffix[1]) if suffix else (san, None)


def _nags(move: Mapping[str, Any]) -> list[int]:
    """The move's nags, with the one its san's suffix annotation gives."""
    nags = list(move.get("nags", []))
    suffix = _split_suffix(move["san"])[1]
    if suffix and _SUFFIX_NAGS[suffix] not in nags:
        nags.append(_SUFFIX_NAGS[suffix])
    return nags


def _add_line(
    parent: chess.pgn.GameNode,
    line: list[MoveSpec],
    prefix: str,
    errors: list[dict[str, Any]],
    reading: _Reading,
    beside: _Beside | None = None,
    comments: Callable[[Any, str], str] = _as_given,
) -> None:
    """Add the moves of line after parent, each move's variations after it, recording each move
    that is not legal. beside, for a variation: the move after the one it replaces, as the position
    before it, its path, its san and the move played there, to name in the error if a move of the
    variation is not legal but the whole variation would be legal in place of it."""
    for index, move_spec in enumerate(line):
        board = parent.board()
        path = f"{prefix}{_move_path(board, 0)}"
        (san, suffix), nags = _split_suffix(move_spec["san"]), _nags(move_spec)
        try:
            move = _parse(board, reading.move(san, path))
        except ValueError as error:
            unplayable = _unplayable(board, _printed(move_spec["san"]), error)
            unplayable["message"] += _other_reading(board, san + (suffix or ""), one_move=True)
            if isinstance(error, chess.IllegalMoveError):
                unplayable["message"] += _other_castling(board, san)
            if not any(isinstance(move["san"], _Unnumbered) for move in line):
                place = _place_after(beside, lambda there: _plays_through(there, line, reading))
                unplayable["message"] += _elsewhere(place)
            errors.append({"path": path, **unplayable})
            return
        comment = comments(move_spec.get("comment", ""), path)
        child = parent.add_variation(move, comment=reading.text(comment), nags=nags)
        if why := reading.unread(comment):
            errors.append({"path": path, "move": _printed(move_spec["san"]), "message": why})
        next_beside: _Beside | None = None
        if move_spec.get("variations") and index + 1 < len(line):
            after = child.board()
            next_san = line[index + 1]["san"]
            try:
                # Only which move it is matters here: a wrong mark is reported at that move.
                played = _parse(
                    after, _pictured(_split_suffix(next_san)[0], reading.pieces), marks=False
                )
            except ValueError:
                played = None
            next_beside = (
                after,
                f"{prefix}{_move_path(after, 0)}",
                _printed(next_san),
                played,
            )
        for number, variation in enumerate(move_spec.get("variations", []), start=1):
            _add_line(
                parent, variation, f"{path}/v{number}/", errors, reading, next_beside, comments
            )
        parent = child


def _elsewhere(place: _Place | None) -> str:
    """What to add to the error of a variation that is not legal: with a place, PGN's branching and
    the place it names; without, nothing. Legality is all the tool can check, not whether the book
    means the line there."""
    return f". {_VARIATION_RULE} {_given_instead(place)}" if place else ""


def _given_instead(place: _Place) -> str:
    """The place where a line would be legal, with the SAN it reads as there if place gives one."""
    path, text, sans = place
    read = f" and read as {sans}" if sans else ""
    return (
        f"Given on {path} {text} instead, this line would be legal{read}, "
        "though legality alone does not say the book means it there"
    )


def _plays_through(
    board: chess.Board, line: list[MoveSpec], reading: _Reading
) -> tuple[chess.Move, str] | None:
    """The line's first move and "", as _place_after takes them, if the line plays through from
    board, else None: a line in SAN needs no reading."""
    board = board.copy(stack=False)
    first = None
    try:
        for move_spec in line:
            san = _split_suffix(move_spec["san"])[0]
            move = _parse(board, _pictured(san, reading.pieces))
            first = move if first is None else first
            board.push(move)
    except ValueError:
        return None
    return None if first is None else (first, "")


def check_pgn(pgn: str) -> dict[str, Any]:
    """Check PGN text of one or more games: what python-chess reads of it, and what it drops.

    python-chess's reader silently skips what it cannot read: commentary outside braces,
    comments after a semicolon, malformed tags, stray brackets; and a { never closed makes the
    rest of the text a comment.

    Returns ok, true when there is at least one game, no game has errors and nothing was
    dropped; dropped, each piece of text python-chess did not read, with its line; and games, in
    order, each with plies (on the main line), variations, comments, and errors: a FEN tag that
    is not a complete, possible FEN; a missing result, a Result tag that differs from it, or a
    result the final position contradicts, such as 1-0 after Black mates; parse errors and
    illegal moves. After an illegal move python-chess skips the rest of its line, so later
    errors and dropped text may follow from the first.
    """
    games, read = [], []
    for game in read_games(pgn):
        try:
            exported = game.accept(_exporter(headers=True))
        except ValueError:  # a FEN tag no board can be set up from: python-chess read its tags
            exported = "\n".join(
                f'[{name} "{_escaped(value)}"]' for name, value in game.headers.items()
            )
        read.append(exported)
        every = list(nodes(game))
        games.append(
            {
                "plies": len(list(game.mainline_moves())),
                "variations": sum(len(node.variations) - 1 for node in every if node.variations),
                "comments": sum(bool(node.comment) + bool(node.starting_comment) for node in every),
                "errors": _fen_tag_errors(game)
                + _result_errors(game)
                + [str(error) for error in game.errors],
            }
        )
    dropped = _dropped(pgn, "\n\n".join(read))
    ok = bool(games) and not dropped and not any(game["errors"] for game in games)
    return {"ok": ok, "dropped": dropped, "games": games}


def write_pgn(
    *,
    path: str,
    games: list[str] | None = None,
    names: list[str] | None = None,
    store: str | None = None,
    unsaved: str = "",
) -> dict[str, Any]:
    """Write games to the PGN file at path, a blank line between them, and check it as check_pgn
    does: either games, one PGN game per item, or names, games saved with build_pgn in the
    folder store, in order. An empty list, an empty game or a name not saved is refused with
    ValueError, and the file is left as it was; unsaved ends the error for a name not saved.

    Returns path; saved, how many games the file now holds; replaced, how many it held before;
    copied_counts, for each game written from a name, how many of its moves were copied from the
    book (copy in place of san, a copy with a fix counting as typed) and how many it has; and
    check_pgn's ok, dropped and games.
    """
    if games and names:
        raise ValueError("give games or names, not both")
    counts: list[dict[str, Any]] = []
    if names:
        assert store is not None, "games given by name need their store"
        where = Path(store)
        for name in names:
            if not (_GAME_NAME.fullmatch(name) and (where / f"{name}.pgn").is_file()):
                saved = _saved_names(store)
                raise ValueError(
                    f"no game saved as {name!r}; the games saved are: {saved}{unsaved}"
                )
        games = [(where / f"{name}.pgn").read_text(encoding="utf-8") for name in names]
        counts = _copied_counts(names, store)
    games = games or []
    out = Path(path).resolve()
    empty = next((number for number, game in enumerate(games, 1) if not game.strip()), None)
    if not games or empty is not None:
        problem = f"game {empty} is empty" if empty else "no games given"
        raise ValueError(f"{problem}, so nothing was written; {_still_held(out)}")
    before = _held(out)
    text = "\n\n".join(game.strip("\n") for game in games) + "\n"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    check = check_pgn(text)
    return {
        "path": str(out),
        "saved": len(check["games"]),
        "replaced": before,
        **check,
        **({"copied_counts": counts} if counts else {}),
    }


def _copied_counts(names: list[str], store: str) -> list[dict[str, Any]]:
    """For each game saved under a name, how many of its moves were copied from the book, as its
    record keeps them, and how many it has. A game with no readable record is left out."""
    counts = []
    for name in names:
        try:
            spec = json.loads(_record_file(store, name).read_text(encoding="utf-8"))["spec"]
            moves = [move for _, move in _walk(spec.get("moves", []), chess.Board(), "", 0)]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        copied = sum(bool(move.get("copied")) for move in moves)
        counts.append({"name": name, "copied": copied, "moves": len(moves)})
    return counts


def _held(out: Path) -> int:
    """How many games the PGN file holds, as python-chess reads it; none if it does not exist."""
    return len(read_games(out.read_text(encoding="utf-8"))) if out.exists() else 0


def _still_held(out: Path) -> str:
    before = _held(out)
    if before:
        return f"{out.name} still holds the {_games(before)} saved before"
    return "no games have been saved yet"


def _games(count: int) -> str:
    return f"{count} game" if count == 1 else f"{count} games"


class _ReadGame(chess.pgn.Game):
    """A game as python-chess reads it, with the Result tag as written and the result that ends
    the movetext, which python-chess silently reconciles."""

    result_tag: str | None = None
    result_token: str | None = None


class _Reader(chess.pgn.GameBuilder[_ReadGame]):
    """python-chess's reader, unescaping each tag's value, keeping what _ReadGame keeps, and the
    errors it meets in the game's errors without logging them."""

    def __init__(self) -> None:
        super().__init__(Game=_ReadGame)

    def visit_header(self, tagname: str, tagvalue: str) -> None:
        tagvalue = _unescaped(tagvalue)
        if tagname == "Result":
            self.game.result_tag = tagvalue
        super().visit_header(tagname, tagvalue)

    def visit_result(self, result: str) -> None:
        self.game.result_token = result
        super().visit_result(result)

    def handle_error(self, error: Exception) -> None:
        self.game.errors.append(error)


def read_games(text: str) -> list[_ReadGame]:
    """Every game in PGN text, as python-chess reads them; what it could not read is in each
    game's errors."""
    stream, games = io.StringIO(text), []
    while (game := chess.pgn.read_game(stream, Visitor=_Reader)) is not None:
        games.append(game)
    return games


def nodes(game: chess.pgn.GameNode) -> Iterator[chess.pgn.GameNode]:
    """Every node of a game, the game itself first, variations included."""
    stack: list[chess.pgn.GameNode] = [game]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(node.variations)


def ranges(numbers: list[int]) -> list[tuple[int, int]]:
    """Ascending numbers as runs of consecutive ones, each as its first and last."""
    found: list[tuple[int, int]] = []
    for number in numbers:
        if found and found[-1][1] == number - 1:
            found[-1] = (found[-1][0], number)
        else:
            found.append((number, number))
    return found


def _result_errors(game: _ReadGame) -> list[str]:
    if game.errors:  # python-chess skipped the rest of the line, the result with it
        return []
    if game.result_token is None:
        return [f"the movetext does not end with a result: {_RESULTS_TEXT}"]
    if game.result_tag not in (None, game.result_token):
        return [f"the movetext ends {game.result_token} but the Result tag says {game.result_tag}"]
    try:
        outcome = game.end().board().outcome()
    except ValueError:  # a FEN tag no board can be set up from, reported as such
        return []
    if outcome is not None and game.result_token not in ("*", outcome.result()):
        ended = outcome.termination.name.lower().replace("_", " ")
        return [
            f"the game ends in {ended}, so its result is {outcome.result()}, not "
            f"{game.result_token}"
        ]
    return []


def _dropped(text: str, read: str) -> list[str]:
    """Each run of words in text that python-chess's re-export of it lacks, with its line, and
    what python-chess reads otherwise than written. Tags, moves, move numbers, NAGs and results
    are left out of the comparison: python-chess reads each of those or reports an error, and
    its export may reorder them."""
    masked, misread = _scan(text)
    written = _words(masked)
    matcher = difflib.SequenceMatcher(
        None,
        [word for word, _ in written],
        [word for word, _ in _words(_scan(read)[0])],
        autojunk=False,
    )
    dropped = []
    for operation, first, last, _, _ in matcher.get_opcodes():
        if operation in ("delete", "replace"):
            start, end = written[first][1].start(), written[last - 1][1].end()
            dropped.append(f"line {text.count('\n', 0, start) + 1}: {text[start:end]}")
    return dropped + misread


def _scan(text: str) -> tuple[str, list[str]]:
    """Follow python-chess's reader over the lines of text: the text with the tags it reads as
    tags blanked out, and what it reads otherwise than written: tag lines inside a game's moves,
    which it skips, and a { never closed, which makes the rest of the text a comment."""
    kept, stray = [], []
    in_moves, opened = False, None
    for number, line in enumerate(text.splitlines(keepends=True), start=1):
        if opened is None:
            if not line.strip():
                in_moves = False
            elif chess.pgn.TAG_REGEX.match(line):
                if in_moves:
                    stray.append(number)
                kept.append(re.sub(r"[^\n]", " ", line))
                continue
            elif not line.startswith(("%", ";", "[")):
                in_moves = True
        for character in line:
            if opened is None and character == ";":
                break
            if opened is None and character == "{":
                opened = number
            elif opened is not None and character == "}":
                opened = None
        kept.append(line)
    misread = []
    for first, last in ranges(stray):
        if first == last:
            misread.append(
                f"line {first}: a tag inside a game's moves is not read as a tag; leave a blank "
                "line between games"
            )
        else:
            misread.append(
                f"lines {first} to {last}: tags inside a game's moves are not read as tags; "
                "leave a blank line between games"
            )
    if opened is not None:
        misread.append(f"line {opened}: {{ is never closed, so the rest became a comment")
    return "".join(kept), misread


def _words(text: str) -> list[tuple[str, re.Match[str]]]:
    return [
        (match.group(), match)
        for match in _TOKEN.finditer(text)
        if not _read_as_movetext(match.group())
    ]


def _read_as_movetext(token: str) -> bool:
    """Whether python-chess reads the token as a move, move number, NAG or result."""
    if token in _RESULTS or _NAG.match(token):
        return True
    core = _MOVE_NUMBER_PREFIX.sub("", token).rstrip("!?+#")
    if not core or core.isdigit():
        return True
    match = chess.pgn.MOVETEXT_REGEX.fullmatch(core)
    return bool(match and match.group(1))


def _fen_tag_errors(game: chess.pgn.Game) -> list[str]:
    if "FEN" not in game.headers:
        return []
    checked = check_fen(game.headers["FEN"])
    faults = checked["problems"] + [f"no {field}" for field in checked["assumed"]]
    return [f"FEN tag {game.headers['FEN']!r}: {', '.join(faults)}"] if faults else []
