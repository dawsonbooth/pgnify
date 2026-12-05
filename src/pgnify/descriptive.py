"""Moves printed in English descriptive notation, read as the legal move they mean.

A move such as "Kt x B P" or "Q R - Q 1" names a piece and a square by the mover's own side of the
board. This module reads the printed text into a pattern and tests each legal move against it.
One fit gives the move in SAN; several are narrowed by the printed marks and then by the next
move; none, or several left, give an error that says so. Legality in the position decides which
move a printed move is.

A caller passes a board that carries its move stack: a qualified piece ("K Kt", "Q R") is named
by the wing it stood on where the board's moves began, which is read from that stack."""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import cache

import chess

_DASHES = re.compile("[\u2010-\u2015\u2212]")
_PROMOTION_MARKS = (
    re.compile(r"\(\s*(Q|R|B|Kt|N)\s*\)"),
    re.compile(r"=\s*(Q|R|B|Kt|N)\b"),
    re.compile(r"\bqueen(?:s|ing)\b", re.IGNORECASE),
)
_ANNOTATION = re.compile(r"[!?]+")
_CHECK_MARKS = (
    ("dis", re.compile(r"(?<![A-Za-z])dis\.?\s*ch\.?(?![A-Za-z])", re.IGNORECASE)),
    ("dbl", re.compile(r"(?<![A-Za-z])(?:dbl|double)\.?\s*ch\.?(?![A-Za-z])", re.IGNORECASE)),
    ("ch", re.compile(r"(?<![A-Za-z])ch\.?(?![A-Za-z])|\+\+?", re.IGNORECASE)),
)
_MATE = re.compile(r"(?<![A-Za-z])mate\b|#", re.IGNORECASE)
_EN_PASSANT = re.compile(r"(?<![A-Za-z])e\.\s*p\.?|\ben passant\b", re.IGNORECASE)
_CASTLES_START = re.compile(r"\s*castles?\b", re.IGNORECASE)
_EMPTY_BRACKETS = re.compile(r"\(\s*\)")
O_O = re.compile(r"[O0](-[O0]){1,2}")
_CASTLES = re.compile(r"castles?(?:\(?(K|Q)R?\)?)?", re.IGNORECASE)
_TOKEN = re.compile(r"Kt|N|K|Q|R|B|P|x|-|[1-8()]")
# A move number, then its periods: one marks White's move; a run of them, spaced or not, or an
# ellipsis, alone or after one period, marks Black's.
_MOVE_NUMBER = re.compile(r"(\d+)(?!\s*-)\s*((?:\.\s*){2,}|(?:\.\s*)?…|\.)?\s*")
# A move number printed after a move on the same line, as in "P - K 4 2. P - Q 4".
_NUMBER_AFTER = re.compile(r" (?=\d+(?:\.|…))")
# A split falls within the first 48 characters of the text left to split.
_LONGEST_TEXT = 48
# The most characters of a text that is no move an error quotes.
_LONGEST_QUOTE = 60
# How an error begins that says the text is no move in the notation at all.
_NOT_A_MOVE = "not a move in English descriptive notation"
# The error of a move that fits no legal move.
NO_FIT = "no legal move fits"
# The error of a move that fits more than one.
SEVERAL_FIT = "more than one legal move fits"
# A word that ends a game's moves. Only "resigns" is read in lower case: a lower-case "wins" or
# "draws" is more often the annotator's verb, as in "21.Rxf7 wins.".
RESULT = re.compile(r"\b(?:[Rr]esigns|Draws?|Wins)\b\.?")
# A mark or annotation with more of a move after it; a mark may only end a move.
_MID_MARK = re.compile(
    r"(?:(?<![A-Za-z])(?i:ch\.?|mate|e\.\s*p\.?)|[!?]+|=\s*(?:Q|R|B|Kt|N)\b"
    r"|\(\s*(?:Q|R|B|Kt|N)\s*\)).*(?:\b(?:Kt|K|Q|R|B|P|N|O)\b|(?i:\bcastles?\b))"
)
_PROMOTIONS = {
    "Q": chess.QUEEN,
    "R": chess.ROOK,
    "B": chess.BISHOP,
    "Kt": chess.KNIGHT,
    "N": chess.KNIGHT,
}
_KINDS = {"K": chess.KING, "Q": chess.QUEEN, "R": chess.ROOK, "B": chess.BISHOP, "Kt": chess.KNIGHT}
# The file each name stands for. Q, K and a wing's pieces name one file; a bare R, Kt or B names
# the file on both wings.
_FILE_NAMES = {"R": (0, 7), "Kt": (1, 6), "B": (2, 5), "Q": (3,), "K": (4,)}
_WING_FILES = {
    "Q": {"R": 0, "Kt": 1, "B": 2},
    "K": {"R": 7, "Kt": 6, "B": 5},
}
# The pieces a wing qualifier may name: each comes in a pair, one on either wing.
_WING_PIECES = ("R", "Kt", "B")
_INITIAL = chess.Board().epd()
_CHECK_NAMES = {"ch": "check", "dis": "dis. ch", "dbl": "dbl. ch"}
_CHECK_KIND_NOTES = {
    "dbl": "printed as a double check, but the move gives a single check",
    "dis": "printed as a discovered check, but the moved piece alone gives it",
}
_WING_ERROR = (
    "no legal move fits with the wing read as where the piece stood when the moves began; "
    "candidates lists the moves that fit without the wing"
)


@dataclass(frozen=True)
class Reading:
    """One printed move, as read.

    text is the move as printed. A move that reads has its san and its move; one that does not has
    an error and, when more than one legal move fits or a wing fits none, the candidates in SAN.
    notes name a mark that settled which of several moves was meant, a mark the position
    contradicts, and a hyphen left out; annotation is the "!" or "?" printed with the move.
    wing_name is the wing-qualified name, as "Q R", of a move that fits several and is made by, or
    captures, different pieces that name stands for: more than one such piece stood on that wing
    where the moves began, which happens only where they began elsewhere than the initial
    position."""

    text: str
    san: str | None = None
    move: chess.Move | None = None
    error: str | None = None
    candidates: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    annotation: str = ""
    wing_name: str = ""


@dataclass(frozen=True)
class _Piece:
    """A piece as printed: its kind; for a pawn the files it may stand on, for another piece the
    wing its qualifier names; and the files and rank of the square it stands on, if the move
    prints one."""

    kind: chess.PieceType
    files: tuple[int, ...] | None = None
    wing: str | None = None
    on_files: tuple[int, ...] | None = None
    on_rank: int | None = None


@dataclass(frozen=True)
class _Marks:
    check: str | None = None
    mate: bool = False
    en_passant: bool = False
    promotion: chess.PieceType | None = None
    annotation: str = ""


@dataclass(frozen=True)
class _Castle:
    wing: str | None


@dataclass(frozen=True)
class _Step:
    mover: _Piece
    capture: bool
    target: _Piece | None = None
    files: tuple[int, ...] = ()
    rank: int = 0
    unhyphenated: bool = False


# The next move of a line: given the board after the move it follows, its reading, or None if the
# line has no next move. It can settle a move that fits several.
Next = Callable[[chess.Board], Reading | None]


def playable(reading: Reading) -> bool:
    """Whether a reading is of a move that can be played: it has its move, or more than one legal
    move fits it."""
    return reading.move is not None or reading.error == SEVERAL_FIT


class _UnreadableError(ValueError):
    pass


def read_move(board: chess.Board, text: str, following: Next | None = None) -> Reading:
    """Read one move, as the side to move prints it, on a board. The board is not changed.

    A piece's qualifier ("K Kt", "Q R") names the piece by the wing it stood on where the board's
    moves began, so the board must carry its move stack; a pawn's names the file it stands on. A
    captured piece is named by its wing as a moving piece is, and a captured pawn by its file as
    a pawn is. A square in brackets after a piece, as "R (Q 2) - K 2" or "Kt x P (K 3)", is the
    square the piece stands on, counted from the mover's side. A printed promotion piece is part
    of the move. When more than one legal move fits, a printed "e. p.", check, dis. ch, dbl. ch or
    mate that leaves exactly one of them settles it, and the notes say so; a mark that leaves none
    or several of them changes nothing. Where marks leave several, following, the next move,
    decides: each move that agrees with every printed mark is tried, and if the next move can be
    played after exactly one of them, that is the move; the notes name the moves that fit and the
    next move. If no move agrees with the marks, or the next move can be played after none or after
    several, or there is no next move, the error lists the moves that fit. A mark the position
    contradicts is left in notes, and so is a missing hyphen, as in "P K 4". From a board whose
    moves began elsewhere than the initial position, a wing qualifier that fits no move is dropped
    to list the moves that fit without it, as candidates of the error."""
    try:
        core, marks = _split_marks(text)
        pattern = _pattern(core)
    except _UnreadableError:
        shown = text.strip()
        if len(shown) > _LONGEST_QUOTE:
            shown = shown[:_LONGEST_QUOTE] + "\u2026"
        return Reading(text, error=f"{_NOT_A_MOVE}: {shown}")
    origins = _origins(board)
    found = [move for move in board.legal_moves if _fits(board, move, pattern, marks, origins)]
    found, settled = _settled(board, found, marks)
    if not found:
        if board.root().epd() != _INITIAL and (unqualified := _unqualified(pattern)) is not None:
            moves = [
                move
                for move in board.legal_moves
                if _fits(board, move, unqualified, marks, origins)
            ]
            if moves:
                return Reading(
                    text,
                    error=_WING_ERROR,
                    candidates=tuple(sorted({board.san(move) for move in moves})),
                )
        return Reading(text, error=NO_FIT)
    sans = tuple(sorted({board.san(move) for move in found}))
    if len(found) > 1 and following is not None:
        found, settled = _settled_by_next(board, found, marks, following)
    if len(found) > 1:
        return Reading(
            text, error=SEVERAL_FIT, candidates=sans, wing_name=_wing_name(pattern, found)
        )
    move = found[0]
    return Reading(
        text,
        san=board.san(move),
        move=move,
        notes=(*settled, *_notes(board, move, marks), *_hyphen_notes(pattern)),
        annotation=marks.annotation,
    )


def read_line(
    board: chess.Board, text: str, following: Next | None = None, try_next: bool = True
) -> list[Reading]:
    """Read a printed line of moves from a board, each on the board the moves before it make.

    Moves are numbered or not, as "1 R - Q 7, K - R 1; 2 K - Kt 2." and "3... K - Kt 5"; a comma
    or a semicolon ends a move; and a move may run across a line break. A number with one period
    or none before a move marks White's move, and one with a run of periods, "3..." or "3. . .",
    marks Black's; it must mark the side to move. Two moves printed side by side, as in
    "1. P - K 4      P - K 4", read as White's and Black's, unless the row splits into moves in
    more than one way: then it is refused, naming the splits. A row splits at spaces and between
    any two characters, as a table's cells run together in "12. Kt x BP x Kt"; it is read when
    exactly one way of splitting it gives moves by their form alone, never by legality.
    "Resigns", "Draw" and "Wins" end a row's moves. A move that fits several legal moves is read
    as read_move reads it, with the next move of the line as following; the line's last move has
    the following given, if any. Without try_next, no move is settled by the next move. The board,
    with its move stack, is not changed. Reading stops at the first move that does not read."""
    board = board.copy()
    entries = _entries(text)
    readings: list[Reading] = []
    for index, entry in enumerate(entries):
        next_move = _next_entry(entries[index + 1]) if index + 1 < len(entries) else following
        reading = _read_entry(board, entry, next_move if try_next else None)
        readings.append(reading)
        if reading.move is None:
            return readings
        board.push(reading.move)
    return readings


@dataclass(frozen=True)
class _Entry:
    """A move of a printed line: its text; the side its move number marks, if it begins a row that
    has a number; and the error of its row, if the row splits into moves in more than one way."""

    text: str
    marked: chess.Color | None
    error: str | None


def _entries(text: str) -> list[_Entry]:
    return [
        _Entry(move, _split_number(row.number)[0] if index == 0 else None, row.error)
        for row in split_line(text)
        for index, move in enumerate(row.moves)
    ]


def _next_entry(entry: _Entry) -> Next:
    """Reads the entry as the next move of the one before it, with no move after it."""
    return lambda board: _read_entry(board, entry, None)


def _read_entry(board: chess.Board, entry: _Entry, following: Next | None) -> Reading:
    """The reading of an entry on a board: the error of its row, or of a move number that marks
    the other side, else read_move's."""
    if entry.error is not None:
        return Reading(entry.text, error=entry.error)
    if entry.marked is not None and entry.marked != board.turn:
        return Reading(
            entry.text,
            error=(
                f"the move number marks {chess.COLOR_NAMES[entry.marked].capitalize()}'s "
                f"move, but {chess.COLOR_NAMES[board.turn].capitalize()} is to move"
            ),
        )
    return read_move(board, entry.text, following)


@dataclass(frozen=True)
class Row:
    """A row of a printed line: the move number printed before it ("" for none), its moves, the
    error of a row that splits into moves in more than one way (its moves are then the row, whole),
    and the text after a result word that ends it ("" for none)."""

    number: str
    moves: list[str]
    error: str | None
    after_result: str


def split_line(text: str) -> list[Row]:
    """The rows a printed line holds, split into moves by their form alone, never by legality, as
    read_line reads them. A row with no moves and nothing after a result word is left out. A text
    that is no move stays whole, for read_move to refuse; is_move tells whether a text is one."""
    rows: list[Row] = []
    for segment in re.split(r"[;,]", re.sub(r"\s+", " ", text)):
        for row in _split_rows(segment):
            number = read_number(row)
            printed, rest = (number.printed, number.rest) if number else ("", row.strip())
            before, *after = RESULT.split(rest, maxsplit=1)
            moves, error = split_moves(before.strip()) if before.strip(" .") else ([], None)
            words = "".join(after).strip()
            words = words if words.strip(" .") else ""
            if moves or words:
                rows.append(Row(printed, moves, error, words))
    return rows


def marked_side(text: str) -> chess.Color | None:
    """The side that the first move number of a printed line marks, as read_line reads it, or None
    when the line begins with no move number."""
    return _split_number(re.split(r"[;,]", re.sub(r"\s+", " ", text))[0])[0]


@dataclass(frozen=True)
class Number:
    """A move number at the start of a text: as printed, its value, the side it marks, as
    read_number reads it, and the rest of the text."""

    printed: str
    value: int
    marked: chess.Color
    rest: str


def read_number(text: str) -> Number | None:
    """The move number that text begins with, or None. After the number, a run of periods, spaced
    or not, or "…", alone or after one period as in "12. …", marks Black's move; one period or none
    marks White's. A number followed by a hyphen is no number, as the "0" of "0 - 0"; "10-0" has
    the number 1, before "0-0"."""
    text = text.lstrip()
    number = _MOVE_NUMBER.match(text)
    if number is None:
        return None
    periods = number.group(2) or "."
    marked = chess.BLACK if "…" in periods or periods.count(".") > 1 else chess.WHITE
    return Number(
        text[: number.end()].strip(), int(number.group(1)), marked, text[number.end() :].strip()
    )


def _split_number(segment: str) -> tuple[chess.Color | None, str]:
    """A segment's move number, as the side it marks, None when the segment has no number, and the
    rest of the segment."""
    number = read_number(segment)
    if number is None:
        return None, segment.strip()
    return number.marked, number.rest


def is_move(text: str) -> bool:
    """Whether the text has the form of one move in descriptive notation, legal or not."""
    try:
        _pattern(_split_marks(text)[0])
    except _UnreadableError:
        return False
    return True


@cache
def _is_part(text: str) -> bool:
    return is_move(text) and not _MID_MARK.search(text)


@cache
def _splits(text: str) -> tuple[tuple[str, ...], ...]:
    """The ways to split text into moves printed side by side, stopping once more than one is
    found: each part reads as a move, and a mark ends a part. A split falls at a space or
    between any two characters that are not spaces, as a table's cells run together, but never
    just before a period, which ends a mark."""
    found: list[tuple[str, ...]] = [(text,)] if _is_part(text) else []
    splits_at = [
        (at, at + 1 if text[at] == " " else at)
        for at in range(1, min(len(text), _LONGEST_TEXT))
        if text[at] == " " or (text[at - 1] != " " and text[at] != ".")
    ]
    for at, rest_at in splits_at:
        if len(found) > 1:
            break
        if _is_part(text[:at]):
            found += [(text[:at], *rest) for rest in _splits(text[rest_at:])]
    return tuple(found)


def _split_rows(segment: str) -> list[str]:
    """The segment split before each move number that follows a run of moves, as in
    "1. P - K 4 P - K 4 2. Kt - K B 3 Kt - Q B 3"."""
    rows, start = [], 0
    for found in _NUMBER_AFTER.finditer(segment):
        if _splits(_split_number(segment[start : found.start()])[1]):
            rows.append(segment[start : found.start()])
            start = found.end()
    return [*rows, segment[start:]]


def split_moves(text: str) -> tuple[list[str], str | None]:
    """The moves a segment holds, and an error when it splits into them in more than one way:
    the segment itself when it reads as a move, else the moves printed side by side in it. A
    segment that splits no way is left whole, for read_move to refuse."""
    if is_move(text):
        return [text], None
    splits = _splits(text)
    if len(splits) == 1:
        return list(splits[0]), None
    if not splits:
        return [text], None
    ways = "; ".join(" | ".join(repr(move) for move in way) for way in splits)
    return [text], (
        f"the row splits into moves in more than one way: {ways}; give its moves apart, as a "
        "list or separated by commas"
    )


def _split_marks(text: str) -> tuple[str, _Marks]:
    """The move's text without its marks, and the marks."""
    core = _DASHES.sub("-", text).replace("\u00d7", "x")
    promotion = None
    for pattern in () if _CASTLES_START.match(core) else _PROMOTION_MARKS:
        if found := pattern.search(core):
            promotion = _PROMOTIONS[found.group(1) if found.groups() else "Q"]
            core = pattern.sub(" ", core)
    check = None
    for name, pattern in _CHECK_MARKS:
        if pattern.search(core):
            check = check or name
            core = pattern.sub(" ", core)
    mate = bool(_MATE.search(core))
    core = _MATE.sub(" ", core)
    en_passant = bool(_EN_PASSANT.search(core))
    core = _EN_PASSANT.sub(" ", core)
    annotation = "".join(_ANNOTATION.findall(core))
    core = _ANNOTATION.sub(" ", core)
    core = _EMPTY_BRACKETS.sub(" ", core)
    core = "".join(core.split()).strip(".,;").replace("X", "x")
    return core, _Marks(check, mate, en_passant, promotion, annotation)


def castling_wing(text: str) -> str | None:
    """The wing, "K" or "Q", that text names as a castling, as read_move reads it; None for a
    castling that names no wing, and for text that is no castling."""
    try:
        pattern = _pattern(_split_marks(text)[0])
    except _UnreadableError:
        return None
    return pattern.wing if isinstance(pattern, _Castle) else None


def _pattern(core: str) -> _Castle | _Step:
    """The move's pattern, from its text without marks and spaces."""
    if O_O.fullmatch(core):
        return _Castle("K" if core.count("-") == 1 else "Q")
    if found := _CASTLES.fullmatch(core):
        return _Castle(found.group(1) and found.group(1).upper())
    tokens = _TOKEN.findall(core)
    if "".join(tokens) != core:
        raise _UnreadableError(core)
    tokens = ["Kt" if token == "N" else token for token in tokens]
    separators = [i for i, token in enumerate(tokens) if token in ("-", "x")]
    if not separators:
        return _unhyphenated(tokens, core)
    if len(separators) != 1:
        raise _UnreadableError(core)
    at = separators[0]
    mover = _piece(tokens[:at])
    rest = tokens[at + 1 :]
    if tokens[at] == "x":
        return _Step(mover, True, target=_piece(rest))
    if not rest or not rest[-1].isdigit() or any(token.isdigit() for token in rest[:-1]):
        raise _UnreadableError(core)
    return _Step(mover, False, files=_files(rest[:-1]), rank=int(rest[-1]))


def _unhyphenated(tokens: list[str], core: str) -> _Step:
    """The move of a plain step printed without its hyphen, as "P K 4", when the names split into
    a piece and a square in one way only."""
    if not tokens or not tokens[-1].isdigit() or any(token.isdigit() for token in tokens[:-1]):
        raise _UnreadableError(core)
    steps = []
    for at in range(1, len(tokens) - 1):
        try:
            mover = _piece(tokens[:at])
            files = _files(tokens[at:-1])
        except _UnreadableError:
            continue
        steps.append(_Step(mover, False, files=files, rank=int(tokens[-1]), unhyphenated=True))
    if len(steps) != 1:
        raise _UnreadableError(core)
    return steps[0]


def _piece(tokens: list[str]) -> _Piece:
    """A piece from its names, as "K Kt" or "Q B P": the last name is the piece and any before it
    qualify it. A square in brackets after them, as "R (Q 2)", is the square it stands on."""
    on_files, on_rank = None, None
    if tokens[-1:] == [")"] and "(" in tokens:
        at = tokens.index("(")
        *named, rank = tokens[at + 1 : -1]
        if not rank.isdigit():
            raise _UnreadableError(" ".join(tokens))
        on_files, on_rank = _files(named), int(rank)
        tokens = tokens[:at]
    if not tokens:
        raise _UnreadableError("no piece")
    *qualifier, name = tokens
    if name == "P":
        files = _files(qualifier) if qualifier else None
        return _Piece(chess.PAWN, files=files, on_files=on_files, on_rank=on_rank)
    if not qualifier and (name in ("Q", "K") or name in _WING_PIECES):
        return _Piece(_KINDS[name], on_files=on_files, on_rank=on_rank)
    if name in _WING_PIECES and qualifier in (["K"], ["Q"]):
        return _Piece(_KINDS[name], wing=qualifier[0], on_files=on_files, on_rank=on_rank)
    raise _UnreadableError(" ".join(tokens))


def _files(names: list[str]) -> tuple[int, ...]:
    """The files a square's or a pawn's file names stand for, as indices: "K B" is f alone, a
    bare "B" is c and f."""
    if len(names) == 1 and names[0] in _FILE_NAMES:
        return _FILE_NAMES[names[0]]
    if len(names) == 2 and names[0] in _WING_FILES and names[1] in _WING_FILES[names[0]]:
        return (_WING_FILES[names[0]][names[1]],)
    raise _UnreadableError(" ".join(names) or "no file")


def _origins(board: chess.Board) -> dict[chess.Square, chess.Square]:
    """Where each piece on the board stood where its moves began, by replaying them from the
    first position; a promoted piece has none."""
    root = board.root()
    origins = {square: square for square in root.piece_map()}
    for move in board.move_stack:
        if root.is_castling(move):
            rank = chess.square_rank(move.from_square)
            kingside = chess.square_file(move.to_square) > chess.square_file(move.from_square)
            rook_from, rook_to = (7, 5) if kingside else (0, 3)
            origins[chess.square(rook_to, rank)] = origins.pop(chess.square(rook_from, rank))
        else:
            origins.pop(move.to_square, None)
            origin = origins.pop(move.from_square, None)
            if origin is not None and move.promotion is None:
                origins[move.to_square] = origin
        root.push(move)
    return origins


def _is_printed_piece(
    board: chess.Board,
    square: chess.Square,
    piece: _Piece,
    origins: dict[chess.Square, chess.Square],
) -> bool:
    """Whether the piece on the square is the one printed."""
    found = board.piece_at(square)
    if found is None or found.piece_type != piece.kind:
        return False
    if piece.on_files is not None:
        stands = (
            chess.square_rank(square) + 1
            if board.turn == chess.WHITE
            else 8 - chess.square_rank(square)
        )
        if chess.square_file(square) not in piece.on_files or stands != piece.on_rank:
            return False
    if piece.kind == chess.PAWN:
        return piece.files is None or chess.square_file(square) in piece.files
    if piece.wing is None:
        return True
    return square in origins and (chess.square_file(origins[square]) >= 4) == (piece.wing == "K")


def _wing_name(pattern: _Castle | _Step, moves: list[chess.Move]) -> str:
    """The name with its wing, as "Q R", that stands for more than one piece among the moves: the
    mover's if they start on different squares, else the captured piece's if they end on different
    squares; "" if neither."""
    if isinstance(pattern, _Castle):
        return ""
    if pattern.mover.wing and len({move.from_square for move in moves}) > 1:
        return _named(pattern.mover)
    if pattern.target and pattern.target.wing and len({move.to_square for move in moves}) > 1:
        return _named(pattern.target)
    return ""


def _named(piece: _Piece) -> str:
    """A piece's name with its wing, as "Q R"."""
    name = next(name for name in _WING_PIECES if _KINDS[name] == piece.kind)
    return f"{piece.wing} {name}"


def _unqualified(pattern: _Castle | _Step) -> _Step | None:
    """The pattern without the wings its pieces are qualified by; None when it has none."""
    if isinstance(pattern, _Castle):
        return None
    pieces = [pattern.mover, pattern.target]
    if not any(piece is not None and piece.wing is not None for piece in pieces):
        return None
    target = pattern.target and replace(pattern.target, wing=None)
    return replace(pattern, mover=replace(pattern.mover, wing=None), target=target)


def _fits(
    board: chess.Board,
    move: chess.Move,
    pattern: _Castle | _Step,
    marks: _Marks,
    origins: dict[chess.Square, chess.Square],
) -> bool:
    """Whether a legal move is the one printed."""
    if isinstance(pattern, _Castle):
        return board.is_castling(move) and (
            pattern.wing is None or board.is_kingside_castling(move) == (pattern.wing == "K")
        )
    if board.is_castling(move) or not _is_printed_piece(
        board, move.from_square, pattern.mover, origins
    ):
        return False
    if board.is_capture(move) != pattern.capture:
        return False
    if marks.promotion is not None and move.promotion not in (None, marks.promotion):
        return False
    if pattern.target is not None:
        square = move.to_square
        if board.is_en_passant(move):
            square = chess.square(
                chess.square_file(move.to_square), chess.square_rank(move.from_square)
            )
        return _is_printed_piece(board, square, pattern.target, origins)
    rank = pattern.rank - 1 if board.turn == chess.WHITE else 8 - pattern.rank
    return (
        chess.square_rank(move.to_square) == rank
        and chess.square_file(move.to_square) in pattern.files
    )


def _mark_tests(
    board: chess.Board, marks: _Marks
) -> list[tuple[str, Callable[[chess.Move], bool]]]:
    """What each printed mark requires of a move, with the mark's name."""
    tests: list[tuple[str, Callable[[chess.Move], bool]]] = []
    if marks.en_passant:
        tests.append(("e. p.", board.is_en_passant))
    if marks.check is not None:
        tests.append((_CHECK_NAMES[marks.check], lambda move: _gives(board, move, marks.check)))
    if marks.mate:
        tests.append(("mate", lambda move: _after(board, move).is_checkmate()))
    return tests


def _settled(
    board: chess.Board, moves: list[chess.Move], marks: _Marks
) -> tuple[list[chess.Move], list[str]]:
    """Narrow the moves that fit by each printed mark in turn; a mark that fits none of them
    leaves them as they are. Exactly one move left is returned with a note for each mark that
    narrowed; else the moves come back as they were, without notes."""
    kept, notes = moves, []
    for name, test in _mark_tests(board, marks):
        fitting = [move for move in kept if test(move)] if len(kept) > 1 else kept
        if fitting and len(fitting) < len(kept):
            kept = fitting
            notes.append(f"the printed {name} mark settled which of the moves that fit was meant")
    return (kept, notes) if len(kept) == 1 else (moves, [])


def _settled_by_next(
    board: chess.Board, moves: list[chess.Move], marks: _Marks, following: Next
) -> tuple[list[chess.Move], list[str]]:
    """The move, among those that agree with every printed mark, after which the next move can be
    played, with a note, if there is exactly one; else the moves as they were, without notes."""
    tests = _mark_tests(board, marks)
    agreeing = [move for move in moves if all(test(move) for _, test in tests)]
    readings = [(move, following(_after(board, move, stack=True))) for move in agreeing]
    kept = [
        (move, reading) for move, reading in readings if reading is not None and playable(reading)
    ]
    if len(kept) != 1:
        return moves, []
    fit = ", ".join(sorted({board.san(move) for move in agreeing}))
    ((move, reading),) = kept
    return [move], [
        f"the next move, {reading.text!r}, settled which of the moves that fit ({fit}) was "
        f"meant: it can be played only after {board.san(move)}"
    ]


def _after(board: chess.Board, move: chess.Move, stack: bool = False) -> chess.Board:
    """The board after a move, with its move stack if stack."""
    after = board.copy(stack=stack)
    after.push(move)
    return after


def _gives(board: chess.Board, move: chess.Move, check: str | None) -> bool:
    """Whether a move gives the kind of check printed: any, discovered or double."""
    checkers = _after(board, move).checkers()
    if check == "dbl":
        return len(checkers) > 1
    if check == "dis":
        return bool(checkers & ~chess.BB_SQUARES[move.to_square])
    return bool(checkers)


def _hyphen_notes(pattern: _Castle | _Step) -> tuple[str, ...]:
    if isinstance(pattern, _Step) and pattern.unhyphenated:
        return ("printed without the hyphen between the piece and its square",)
    return ()


def _notes(board: chess.Board, move: chess.Move, marks: _Marks) -> tuple[str, ...]:
    """What the position contradicts in the marks printed with a move that reads."""
    notes = []
    if marks.promotion is not None and move.promotion is None:
        notes.append("printed as a promotion, but the move does not promote")
    if marks.en_passant and not board.is_en_passant(move):
        notes.append("printed as en passant, but the move is not")
    if marks.check is not None:
        if not _gives(board, move, "ch"):
            notes.append("printed with check, but the move gives none")
        elif not _gives(board, move, marks.check):
            notes.append(_CHECK_KIND_NOTES[marks.check])
    if marks.mate and not _after(board, move).is_checkmate():
        notes.append("printed with mate, but the move does not mate")
    return tuple(notes)
