"""Comments copied from the book: a comment may name passages of a page's text, and build_pgn
copies each exactly, instead of the model writing the book's words again. The model chooses what
to copy and where; the tool copies the passage named, or fails and copies nothing. COPIES says how
a copy is given and made, and the server serves this build_pgn under its name.

A copy begins where its from words stand on its page, once, and ends where its to words next end,
which on an EPUB may be on the next page. In an EPUB it may instead name paragraphs by the numbers
doc_text gives them, and take them whole, from and to only trimming their ends. It reads the page's
text as doc_text gives it, from the text layer or the EPUB's own text, never an OCR reading.
build_pgn's pieces, which the model gives, say which letter each figurine of the book is; they are
applied to every comment.

A move may also give a copy in place of its san, and build_pgn copies the moves the passage prints
before it reads them: the move stands for those moves in turn, as MOVE_COPIES says."""

import difflib
import itertools
import json
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from types import TracebackType
from typing import Any, NamedTuple, Required, TypedDict, cast, get_type_hints

import pymupdf

from pgnify import chess_tools, doc_tools
from pgnify.doc_tools import SOFT_HYPHEN
from pgnify.paragraphs import ONLY_PICTURES, Numbers, paragraph_numbers
from pgnify.prose import LINE_END_HYPHEN

# A copied passage longer than twice this many words is shown by its first and last words.
_SHOWN = 5
# What an error shows of the page's text: the characters before and after the place where the
# words looked for nearly stand, and at most this many places where they stand more than once.
_BEFORE, _AFTER = 40, 80
_PLACES = 5
# The longest mark of a picture, in characters, which a window leaves room for.
_MARK_ROOM = 30
# A picture's mark in a page's text, or a figurine printed as a character.
_FIGURINE = re.compile(rf"{doc_tools.MARK.pattern}|[\u2654-\u265f]")
# The marks of the pictures a line ends with.
_PICTURES_AT_END = re.compile(rf"(?:{doc_tools.MARK.pattern} ?)+$")
# The Unicode categories of a character pieces can take for a figurine: other, currency and
# modifier symbols, and private-use codes, as a chess font's are; not a mathematical sign such as
# \u00b1, which the book's marks use.
_SYMBOLS = ("So", "Sc", "Sk", "Co")
# The quotes a copy's words may give for each other: the book's own are copied.
_QUOTES = {
    **dict.fromkeys("'\u2018\u2019", "['\u2018\u2019]"),
    **dict.fromkeys('"\u201c\u201d', '["\u201c\u201d]'),
}
# The advice where a copy would cross, or end at, a page that ends with a picture.
_ADVICE = (
    "Give to as the words before the picture, or as the picture to keep it; give what the page "
    "break splits, such as a move, as a text part; and begin the next copy with from on the "
    "words that follow."
)
# A paragraph's number as doc_text prints it.
_QUOTED_NUMBER = re.compile(r"\u00b6\s*\d")
# A picture's id as doc_text prints it.
_IDENTIFIER = re.compile(doc_tools.PICTURE_ID)
_LETTERS = "KQRBN"

Copy = TypedDict(
    "Copy",
    {
        "page": Required[int],
        "paragraph": int | list[int],
        "from": str,
        "to": str,
        "fix": list[list[str]],
    },
    total=False,
)
"""A passage of the book's text to copy, as COPIES describes it."""

_FIELDS = get_type_hints(Copy)
# A part is described to the model as text or any object, and a copy's fields are checked by
# _copy. Typed as a Copy, a copy missing a field would get pydantic's errors for every branch of
# the union, among them "should be a string", which reads as the fix.
Comment = str | list[str | dict[str, Any]]


class CopyingMoveSpec(TypedDict, total=False):
    """A move in a line: its SAN, or a copy of the book's moves in its place; the comment after
    it, which may copy from the book, its NAGs, and the variations that replace it: a list of
    lines, each a list of moves from the position before it."""

    san: str
    copy: dict[str, Any]
    comment: Comment
    nags: list[int]
    variations: list[list["CopyingMoveSpec"]]


class CopyingGameSpec(TypedDict, total=False):
    """A game: its headers, the FEN it starts from if not the initial position, a comment
    before the first move, which may copy from the book, its main line, and its result."""

    headers: dict[str, str]
    start_fen: str
    comment: Comment
    moves: list[CopyingMoveSpec]
    result: str


COPIES = (
    """A comment may also be a list of parts, each text or a copy of the book's words: {page,
paragraph, from, to, fix}. In an EPUB, paragraph is a number doc_text gives on the page, or [first,
last]: the copy takes those paragraphs whole, the last to its end even where it runs on over the
next pages. from and to are then optional: from trims the start of the first paragraph, and to the
end of the last. Without paragraph, as in a PDF, from is the words the copy begins with, standing
once on the page, and to is the words it ends with, at the first place after from that has them, on
that page or, in an EPUB, the next. from and to are whole words, with punctuation, as doc_text
shows them. Where a page ends with a picture, the layout may have printed a figurine there twice,
or apart from its square. No copy runs on past such a page, and a copy of a paragraph that ends
there names its end with to, unless the paragraph is a picture alone. """
    + _ADVICE
    + """
A picture whose piece is known is a letter in doc_text and in the copy: quote it as the letter,
"Nf3", or as its mark, "[picture 1: 0ebed3] f3", in from, to or a fix's printed; the copy has the
letter. A copy may not begin or end inside such a move: from begins at the piece or before it, and
to ends after the move's square. A picture whose piece is not known stays a mark.
Spaces and line breaks between words do not matter, and ' and \u2019 match alike in from and to, as
" and \u201c \u201d do; the copy keeps the book's own characters. doc_text's numbers, such as
\u00b63, are not the book's text: give them as paragraph. In an EPUB, each paragraph begins a line
of the copy; in a PDF, put a "\\n" text part between paragraphs. A copy that cannot be made is an
error, and nothing is copied. fix, optional, is a list of [printed, written]: each printed, once in
the passage, within one line, and anywhere, even inside a word, is replaced by written, which may be
empty. Parts are joined with spaces, except at a line break a text part begins or ends with; two
copies in a row, the first ending a paragraph and the second beginning one, go on lines of their
own. The result also has copied (each copy's path, first and last five words, word count), fixed,
and repeated (a copy overlapping an earlier one)."""
)

MOVE_COPIES = """A move may give copy, a copy as above, in place of san, exactly one of the two:
pgnify copies the book's moves, so that they need not be typed again. One copy may give a run of
moves, as paragraphs [4, 20] that print one each, or "1.e4 e5 2.Nf3 Nc6": with notation
"descriptive" they are split as the book prints them, with their numbers and rows, else as SAN
movetext, in which a capture's multiplication sign, "e\u00d7d5", is read as "x". The comment, nags
and variations of the move go on the last of them. A number printed before a move is checked as a
typed one is. A copy of SAN may begin with "(" set against its first move, and end with ")", a
full stop, comma or semicolon, or ")" and one of those, set against its last, as in
"(1.Nd1? Rxd1)." or a move that ends a sentence; these are left out. A bracket, comma or semicolon
elsewhere, or a full stop outside a move number, is no move. A result that ends the copy, such as
"Resigns", or 1-0 in SAN, is left out: the game's result goes in result. A copy with words between
its moves is refused, naming them: copy only the moves, as one copy for each run, or type them as
printed, and put the words in the comment of the move before. The result also has copied_moves
(each copy's first move's path, how many moves it gave, its first and last five words, and its
fixes). write_pgn counts the moves of a copy with a fix as typed."""

PIECES = """pieces, optional: the piece of each figurine the book prints, as the book's key gives
them, an object such as {"0ebed3": "N", "♗": "B", "¢": "K"}. A key is a picture's id as doc_text
prints it, or one character the book prints for a piece, a Unicode figurine or a chess font's
code: a symbol or a private-use character, not ASCII, a letter, a digit, punctuation or a sign such
as ±, since prose and the book's marks use those; a value is K, Q, R, B or N. In every comment,
copied or typed, each such picture mark and character becomes its letter; in a move, a picture in
pieces is that piece, and a move not legal with it is an error.
Give the pieces of the pictures once, from the book's key, to doc_text before any build, or here.
When a build is ok, pgnify keeps for the book the pieces of the pictures its moves and comments
used, and a later letter replaces an earlier one. From then on doc_text, doc_search and copies show
those pictures as letters, and the tools take the letters. null for a picture withdraws the piece
given for it, never a game's reading. A piece is refused, naming the game, where a saved game's
moves settle the picture as another piece or the game was built with another piece: build that
game again. A game's reading of a picture changes only when the game is built again, with the
picture's mark in its moves or with a piece given or withdrawn for it. A character's letter is kept
for the build alone.
Give every figurine a copy may carry: pgnify has no table of figurines of its own. A comment that
still holds a Unicode figurine is listed in the result's figurines_left, {path, figurines}, and is
no error, since a book's key may quote its figurines. If the pieces could not be kept for the
book, pieces_not_kept says why; the build stands.
In a game built in parts, a part's pieces add to those its earlier parts gave, and a key given
again takes the later letter throughout the game; a part whose pieces read a saved move's picture
as another piece is refused. A build without after keeps none of the pieces earlier parts gave to
the game, but the pieces kept for the book stay."""


def build_pgn_description() -> str:
    """build_pgn's description, as served: the tool's, how a comment copies from the book, how a
    move copies, and the figurines' pieces."""
    docstring = (chess_tools.build_pgn.__doc__ or "").rstrip()
    return f"{docstring}\n\n{COPIES}\n\n{MOVE_COPIES}\n\n{PIECES}"


_MOVE_EXAMPLE = '{"san": "Nf3"}'
_COMMENT_EXAMPLE = '[{"page": 187, "paragraph": 5}]'
_VARIATIONS_EXAMPLE = '"variations": [[{"san": "Nf3"}, {"san": "Nc6"}]]'
_GAME_KEYS = tuple(get_type_hints(CopyingGameSpec))
_MOVE_KEYS = tuple(get_type_hints(CopyingMoveSpec))
# The most keys, and the longest text, an error shows of what the spec gave.
_SHOWN_KEYS = 6
_SHOWN_TEXT = 30


def read_spec(spec: Any) -> Any:
    """chess_tools.read_spec, then a check of the keys of the spec and the shape of its moves,
    before the server's own types check them: ValueError, in pgnify's words, where a key is not a
    game's or a move's, or a comment, a move, a copy, a line or a list of variations is not what
    CopyingGameSpec and CopyingMoveSpec describe."""
    whole = chess_tools.read_spec(spec)
    if not isinstance(whole, dict):
        return whole
    if unknown := [key for key in whole if key not in _GAME_KEYS]:
        said = f"the spec has keys that are not a game's: {_keys(unknown)}; a game has "
        said += ", ".join(_GAME_KEYS)
        if "name" in unknown:
            said += "; name is build_pgn's own argument, given beside spec, not in it"
        raise ValueError(said)
    _check_comment(whole.get("comment"), "the spec's comment")
    if "moves" in whole:
        _check_line(whole["moves"], "moves")
    return whole


def _check_comment(comment: Any, place: str) -> None:
    """ValueError if the comment, at place in the spec, is an object, as a copy given as the
    comment itself; any other shape is left to the server's types."""
    if isinstance(comment, dict):
        raise ValueError(
            f"{place} is {_given(comment)}, not a comment: a comment is text, or a list of parts, "
            f"each text or a copy of the book's words, as {_COMMENT_EXAMPLE}"
        )


def _keys(keys: Iterable[Any]) -> str:
    """The keys, as many as an error shows, joined."""
    shown = [str(key) for key in keys]
    return ", ".join(shown[:_SHOWN_KEYS]) + (", ..." if len(shown) > _SHOWN_KEYS else "")


def _given(value: Any) -> str:
    """What the spec gave, in words."""
    if isinstance(value, dict):
        return f"an object with {_keys(value)}" if value else "an empty object"
    if isinstance(value, list):
        return "a list"
    if isinstance(value, str):
        cut = "..." if len(value) > _SHOWN_TEXT else ""
        return f"the text {value[:_SHOWN_TEXT]!r}{cut}"
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return f"the number {value}"


def _check_line(line: Any, place: str) -> None:
    """ValueError if the line, at place in the spec (as moves[3].variations[0]), is not a list
    of moves, or a move in it is not a move."""
    if not isinstance(line, list):
        raise ValueError(f"{place} is {_given(line)}, not a list of moves, as [{_MOVE_EXAMPLE}]")
    for index, move in enumerate(line):
        _check_move(move, f"{place}[{index}]", _words_go(line, index, place))


def _words_go(line: list[Any], index: int, place: str) -> str:
    """Where the book's words go, for the entry at index of the line at place: for the main
    line's first entry, the spec's comment; for a variation's first, the comment of the move they
    follow, unnamed; for any other, the comment of the entry before it, named by its place and,
    where it has one, its san."""
    if index == 0:
        return (
            "the spec's comment, before its first move"
            if place == "moves"
            else "the comment of the move they follow"
        )
    before = line[index - 1]
    san = f" ({before['san']})" if isinstance(before.get("san"), str) else ""
    return f"the comment of the move they follow, {place}[{index - 1}]{san}"


def _key_hints(move: dict[str, Any], words_go: str) -> list[str]:
    """The hints for a move's moves and result, which belong elsewhere, and, for a move with no
    san or copy, for its comment and variations; words_go is where its comment's words go."""
    hints = []
    if "moves" in move:
        hints.append(
            "moves: a line of moves goes in the variations of the move it replaces, as "
            f"{_VARIATIONS_EXAMPLE}"
        )
    if "result" in move:
        hints.append("result: the game's result goes in the spec's result")
    if "san" not in move and "copy" not in move:
        if move.get("variations"):
            hints.append("a variation goes in the variations of the move it replaces")
        if "comment" in move:
            hints.append(f"the book's words go in {words_go}")
    return hints


def _check_move(move: Any, place: str, words_go: str) -> None:
    """ValueError if the move, at place in the spec, is not an object with a san or a copy and
    the keys of a move, or its copy or its variations are not what they should be; words_go names
    the comment the book's words go in."""
    if not isinstance(move, dict):
        example = json.dumps({"san": move}) if isinstance(move, str) else _MOVE_EXAMPLE
        raise ValueError(f"{place} is {_given(move)}, not a move: a move is an object, {example}")
    if "san" in move and "copy" in move:
        raise ValueError(
            f"{place} gives both san and copy: give one of the two; a move's copy gives the "
            "book's moves in place of its san, and a copy of the book's words goes in its comment, "
            f"as {_COMMENT_EXAMPLE}"
        )
    hints = _key_hints(move, words_go)
    if "san" not in move and "copy" not in move:
        has = f", only {_keys(move)}" if move else ", and is empty"
        raise ValueError(
            f"{place} has no san or copy{has}: "
            + ("; ".join(hints) or f"a move is an object with a san, {_MOVE_EXAMPLE}")
        )
    if unknown := [key for key in move if key not in _MOVE_KEYS]:
        said = f"{place} has keys that are not a move's: {_keys(unknown)}; a move has "
        raise ValueError("; ".join([said + ", ".join(_MOVE_KEYS), *hints]))
    if "copy" in move and not isinstance(move["copy"], dict):
        raise ValueError(
            f"{place}.copy is {_given(move['copy'])}, not a copy: a copy is an object, "
            '{"page": 187, "paragraph": [5, 14]}'
        )
    _check_comment(move.get("comment"), f"{place}.comment")
    if "variations" not in move:
        return
    variations = move["variations"]
    owner = f" (on {move['san']})" if isinstance(move.get("san"), str) else ""
    if not isinstance(variations, list):
        raise ValueError(
            f"{place}.variations{owner} is {_given(variations)}, not a list of lines: "
            f"variations is a list of lines, each a list of moves, as {_VARIATIONS_EXAMPLE}"
        )
    for number, variation in enumerate(variations):
        where = f"{place}.variations[{number}]"
        if isinstance(variation, list):
            _check_line(variation, where)
            continue
        said = (
            f"{where}{owner} is {_given(variation)}, not a list of moves: a variation is a "
            f"list of moves and variations is a list of those lists, as {_VARIATIONS_EXAMPLE}"
        )
        if isinstance(variation, dict):
            said += "; give the line's moves as the list"
            if "comment" in variation:
                said += ", and the book's words in the comment of the move they follow"
        raise ValueError(said)


def build_pgn(
    spec: CopyingGameSpec | str,
    name: str | None = None,
    store: str | None = None,
    figurines: str | None = None,
    book: str | None = None,
    pieces: Mapping[str, str | None] | None = None,
    after: str | None = None,
    notation: str | None = None,
) -> dict[str, Any]:
    """build_pgn, copying the passages the spec's comments name from the book at the path book,
    and reading the figurines as PIECES says. With after, the spec is a part of the game saved as
    name, merged into it and built whole, its pieces added to those the game's builds gave and
    its pictures read as the saved game read them. With notation, the spec's moves are read as
    chess_tools.build_pgn reads them, a part's before it is merged. ValueError for pieces that
    are not as PIECES says, and for a part that cannot be added."""
    chess_tools.check_notation(notation)
    these, characters, withdrawn = split_pieces(pieces)
    recorded = chess_tools.saved_figurines(figurines)
    chess_tools.check_given(recorded, these, besides=name, withdrawn=withdrawn)
    pictures = these
    others = chess_tools.figurine_readings(recorded, besides=name, withdrawn=withdrawn)[0]
    # The build expands copies and merges parts in its spec, so it works on a copy of the caller's.
    whole = deepcopy(read_spec(spec))
    # The comments the part gives, which a merge puts into the game as they are: those are read
    # afresh, and a check kept for a comment the part does not give still holds.
    part_comments = _comment_ids(whole)
    replaced: list[tuple[str, Any]] = []
    saved: dict[str, str] = {}
    checks: dict[tuple[str, int, str], list[str]] = {}
    game_pieces = {key: letter for key, letter in (pieces or {}).items() if letter is not None}
    if after is not None:
        record = chess_tools.saved_game(name, store)
        # A piece the game's earlier parts were given is dropped when this part withdraws it.
        earlier = {k: v for k, v in record["pieces"].items() if k not in withdrawn}
        game_pieces = {**earlier, **game_pieces}
        pictures, characters, _ = split_pieces(game_pieces)
        _keep_saved_moves(pictures, record["pictures"])
        saved = record["pictures"]
        checks = {
            _check_key(item["path"], item["part"], item["copy"]): item["check"]
            for item in record["checks"]
        }
    # What the saved game read holds, so that a part changes no saved move.
    known = others | saved | pictures
    kept = {
        picture: piece
        for picture, piece in chess_tools.given_pieces(recorded, withdrawn).items()
        if picture not in pictures
    }
    with _Pages(book, known) as pages:
        copier = _Copier(pages, characters, checks, part_comments)
        copier.expand_copies(whole, notation)
        if after is None:
            notated = chess_tools.read_notation(whole, notation, known=known)
        else:
            notated = chess_tools.read_notation(
                whole, notation, chess_tools.SavedPart(record, after, known)
            )
            whole, replaced = chess_tools.merge_part(record, whole, after, known)
        built = chess_tools.with_saved_pictures(
            chess_tools.build_game(whole, known, copier.text), saved
        )
        listed = chess_tools.replaced_comments(replaced, _Copier(pages, characters).text, known)
    readers = chess_tools.game_readings(recorded, besides=name)
    errors = [_with_pieces(error, pictures, kept, readers) for error in built["errors"]]
    built = chess_tools.with_read_errors(
        {**built, "ok": built["ok"] and not copier.errors, "errors": copier.errors + errors},
        notated,
    )
    copied_moves = copier.copied_moves(whole, known)
    if name is None:
        result = built
    else:
        assert store is not None, "a game saved by name needs a store"
        given = chess_tools.given_pictures(whole, known, built) if built["ok"] else []
        result = chess_tools.save_built(
            built,
            name,
            store,
            figurines,
            {"spec": whole, "pieces": game_pieces, "given": given, "checks": copier.checks},
            listed,
            {*these, *withdrawn},
        )
    for key in ("copied", "fixed", "repeated", "figurines_left"):
        if found := getattr(copier, key):
            result[key] = found
    if copied_moves:
        result["copied_moves"] = copied_moves
    if notated.readings:
        result["readings"] = notated.readings
    if built["ok"] and figurines:
        used = (
            set(cast(dict[str, str], result.get("pictures", {}))) | copier.pictures | pages.lettered
        )
        keep_pieces(result, figurines, {p: these[p] for p in these if p in used}, withdrawn, name)
    return result


def _comment_ids(node: Any) -> set[int]:
    """The identity of each comment given as a list of parts anywhere in a spec."""
    if isinstance(node, dict):
        found = {id(node["comment"])} if isinstance(node.get("comment"), list) else set()
        return found.union(*(_comment_ids(value) for value in node.values()))
    if isinstance(node, list):
        return set().union(*(_comment_ids(value) for value in node))
    return set()


def _check_key(path: str, part: int, copy: Mapping[str, Any]) -> tuple[str, int, str]:
    """Where a copy of paragraphs stands in a game, and what it says, for its saved check."""
    return path, part, json.dumps(copy, sort_keys=True)


def keep_pieces(
    result: dict[str, Any],
    figurines: str,
    given: dict[str, str],
    withdrawn: list[str],
    besides: str | None = None,
) -> None:
    """Record the pieces given for the book, and withdraw those withdrawn, unless a game's moves or
    build contradict them. If that cannot be done, the result gets pieces_not_kept, with the
    reason; the build stands."""
    try:
        chess_tools.record_pieces(figurines, given, withdrawn, besides)
    except (OSError, ValueError) as error:
        result["pieces_not_kept"] = f"the pieces could not be kept for the book: {error}"


def split_pieces(
    pieces: Mapping[str, str | None] | None,
) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """The pieces the model gives, as the pictures' ids with their letters, the characters with
    theirs, and the ids of the pictures it withdraws a piece for with null, or ValueError saying
    what is wrong with them."""
    if pieces is None:
        return {}, {}, []
    if not isinstance(pieces, dict):
        raise ValueError("pieces is an object of figurines and their letters, as PIECES says")
    said = []
    for key, letter in pieces.items():
        if not (isinstance(key, str) and (_IDENTIFIER.fullmatch(key) or len(key) == 1)):
            said.append(f"{key!r} is neither a picture's id, 6 hex digits, nor one character")
        elif not _IDENTIFIER.fullmatch(key) and (
            key.isascii() or unicodedata.category(key) not in _SYMBOLS
        ):
            # Such a character stands in prose too, and every comment's would become a letter.
            said.append(
                f"no key may be {key!r}, since prose or the book's marks may use it: give that "
                "figurine's letter by a fix"
            )
        if letter is None and not (isinstance(key, str) and _IDENTIFIER.fullmatch(key)):
            said.append(f"only a picture's piece can be withdrawn with null, not {key!r}'s")
        elif letter is not None and letter not in tuple(_LETTERS):
            said.append(f"the letter for {key!r} is {letter!r}, not one of K, Q, R, B or N")
    if said:
        raise ValueError("pieces: " + "; ".join(said))
    pictures = {
        key: letter
        for key, letter in pieces.items()
        if _IDENTIFIER.fullmatch(key) and letter is not None
    }
    characters = {
        key: letter
        for key, letter in pieces.items()
        if not _IDENTIFIER.fullmatch(key) and letter is not None
    }
    return pictures, characters, [key for key, letter in pieces.items() if letter is None]


def _keep_saved_moves(pictures: dict[str, str], read: dict[str, str]) -> None:
    """ValueError when pictures, the letters the pieces give, read a picture as another piece than
    read, the pieces the saved game's moves read the pictures as."""
    changed = [
        f"pieces gives the picture {picture} as {letter}, where the saved game read it as "
        f"{read[picture]}"
        for picture, letter in pictures.items()
        if picture in read and read[picture] != letter
    ]
    if changed:
        raise ValueError(
            "; ".join(changed) + ": a part cannot change a saved move, so leave each such picture "
            "out of pieces, or build the game again without after"
        )


def _with_pieces(
    error: dict[str, Any],
    pictures: dict[str, str],
    kept: dict[str, str],
    readers: dict[str, dict[str, list[str]]],
) -> dict[str, Any]:
    """The error with what the pieces add to it: for a move that is not legal, which of its
    pictures pieces gave, which were given for the book earlier (kept), and which a saved game's
    moves read (readers, {picture: {piece: [games]}}); for a picture no move reads, that pieces can
    give its letter."""
    if "legal_moves" not in error:
        return {
            **error,
            "message": error["message"].replace(
                "give each such piece by its letter",
                "give each such piece's letter in pieces or in the comment",
            ),
        }
    moved = list(dict.fromkeys(chess_tools._PICTURE.findall(error.get("move", ""))))
    given = [f"{picture} as {pictures[picture]}" for picture in moved if picture in pictures]
    earlier = [f"{picture} as {kept[picture]}" for picture in moved if picture in kept]
    message = error["message"]
    if given:
        message += f" (pieces gives the picture {', '.join(given)})"
    if earlier:
        message += (
            f" (the picture {', '.join(earlier)} is kept for this book from pieces given "
            "earlier: give pieces with its right letter, or null to withdraw it)"
        )
    for picture in moved:
        if picture in pictures or picture in kept:
            continue
        for piece, games in readers.get(picture, {}).items():
            message += (
                f" (the picture {picture} is read as {piece} by the moves of "
                f"{', '.join(map(repr, games))}: build "
                f"{'that game' if len(games) == 1 else 'those games'} again to change it)"
            )
    return {**error, "message": message}


# Where a passage begins or ends: a page, and an offset in the text of its lines joined.
Place = tuple[int, int]


class Line(NamedTuple):
    """A line of an EPUB's page: its text; whether it begins a block of the markup; and whether the
    markup has white space between it and the line before, as Numbers.spaced says, else None. A
    PDF's lines begin no block and have no such mark."""

    text: str
    begins: bool
    spaced: bool | None = None


class Passage(NamedTuple):
    """A passage copied: its text, where it begins and ends, the fixes made in it, and the text as
    the page has it, before the fixes and the letters."""

    text: str
    begin: Place
    end: Place
    fixed: list[tuple[str, str]]
    plain: str


def copy_passage(pages: "_Pages", copy: Copy) -> Passage:
    """The passage the copy names in the pages of a book, as COPIES describes it, or ValueError
    saying why it cannot be copied."""
    if "paragraph" in copy:
        return _copy_paragraphs(pages, copy)
    number = copy["page"]
    page = pages.page(number)
    known = pages.known
    text, extents = _joined([page], epub=pages.epub)
    found = _find(text, copy["from"], "begins", known)
    if not found:
        message = (
            f"page {number} does not hold {copy['from']!r} as whole words, where the copy "
            f"begins; the nearest text is: {_window(text, _nearest(text, copy['from']), known)}"
        )
        raise ValueError(_quoted_number_note(message, copy["from"]))
    if len(found) > 1:
        raise ValueError(
            f"page {number} holds {copy['from']!r} {len(found)} times, where the copy begins: "
            f"give more of its words; they stand at {_around(text, found, known)}"
        )
    begin, after = found[0]
    _not_inside_a_move(text, begin, "begins", known)
    if pages.epub and number > 1 and begin == extents[0][0]:
        # A move may be split by the page break, its piece the last picture of the page before.
        before, spans = _joined([pages.page(number - 1), page])
        _not_inside_a_move(before, begin + spans[1][0], "begins", known, [spans[0][1]])
    ends = [end for _, end in _find(text, copy["to"], "ends", known) if end >= after]
    following = None
    if not ends and pages.epub:
        try:
            following = pages.page(number + 1)
        except ValueError:
            pass
        else:
            text, extents = _joined([page, following], epub=pages.epub)
            ends = [end for _, end in _find(text, copy["to"], "ends", known) if end >= after]
    if not ends:
        message = (
            f"{f'pages {number} and {number + 1} hold' if following else f'page {number} holds'} "
            f"no {copy['to']!r} as whole words ending at or after where the copy begins; the "
            f"nearest text is: {_window(text, _nearest(text, copy['to'], begin), known)}"
        )
        if not pages.epub:
            message += (
                f"{'' if message.endswith('…') else '.'} A copy in a PDF stays on its page: end "
                f"this copy with its last words on page {number}, and copy the rest from page "
                f"{number + 1} as a copy of its own"
            )
        raise ValueError(_quoted_number_note(message, copy["to"]))
    end = min(ends)
    _not_inside_a_move(text, end, "ends", known, [extents[0][1]] if following else [])
    if pages.epub and end == extents[0][1] and following is None:
        try:
            later = pages.page(number + 1)
        except ValueError:
            pass
        else:
            both, parts = _joined([page, later])
            _not_inside_a_move(both, end, "ends", known, [parts[0][1]])
    if end > extents[0][1] and (pictures := _ending_pictures(page)):
        raise ValueError(
            f"page {number} ends with {doc_tools.letter_pictures(pictures, known)}: in an EPUB's "
            f"layout a picture at the end of a page is a diagram or another picture, a figurine "
            f"whose move goes on at the top of page {number + 1}, or a figurine that page "
            f"{number + 1} prints again there. {_ADVICE}"
        )
    passage, fixed = _fixed_and_lettered(pages, text[begin:end], copy)
    last = (number, end) if end <= extents[0][1] else (number + 1, end - extents[1][0])
    return Passage(passage, (number, begin), last, fixed, text[begin:end])


def _fixed_and_lettered(
    pages: "_Pages", passage: str, copy: Copy
) -> tuple[str, list[tuple[str, str]]]:
    """The passage with the copy's fixes made, then the pictures known written as letters."""
    passage, fixed = _fixed(passage, copy.get("fix", []), pages.known)
    applied: dict[str, str] = {}
    passage = doc_tools.letter_pictures(passage, pages.known, applied)
    pages.lettered |= set(applied)
    return passage, fixed


def _quoted_number_note(message: str, words: str) -> str:
    """The error message, with a note added if the words quote a paragraph's number, which is
    doc_text's and not the book's text."""
    if not _QUOTED_NUMBER.search(words):
        return message
    stop = "" if message.endswith("…") else "."
    return (
        f"{message}{stop} A number such as \u00b63 or (continues \u00b67 of page 18) is "
        "doc_text's, not the book's text: name a paragraph by its number in paragraph, and quote "
        "only the book's words in from and to"
    )


def _copy_paragraphs(pages: "_Pages", copy: Copy) -> Passage:
    """copy_passage for a copy that names paragraphs: from the start of the first to the end of the
    last, which runs on over the pages after where the page ends inside it, trimmed by the
    words of from and to where they are given."""
    number = copy["page"]
    known = pages.known
    pages.page(number)  # No such page is an error of its own.
    if (numbers := pages.numbers(number)) is None:
        why = (
            "a PDF marks no paragraphs"
            if not pages.epub
            else "this EPUB's markup cannot be read, so doc_text gives no numbers"
        )
        raise ValueError(
            f"paragraph names a paragraph by the number doc_text gives it, and {why}: name the "
            "passage by from and to"
        )
    first, last = _span(copy["paragraph"])
    if not numbers.lines:
        if not (continued := numbers.continues):
            raise ValueError(f"page {number} begins no paragraph; name the passage by from and to")
        raise ValueError(
            f"page {number} begins no paragraph; its text continues paragraph {continued.number} "
            f"of page {continued.page}, which {{page: {continued.page}, paragraph: "
            f"{continued.number}}} copies whole"
        )
    if not 1 <= first <= last <= len(numbers.lines):
        raise ValueError(
            f"page {number} has the paragraphs 1 to {len(numbers.lines)}, not {_named(first, last)}"
        )
    line = {at: index for index, at in numbers.lines.items()}
    covered = [number]
    shown = [pages.page(number)]
    text, extents, begun = _blocks(shown, pages.epub)
    begin_at, last_at = begun[0][line[first]], begun[0][line[last]]
    # The last paragraph runs on, over as many pages as it takes, to where the next block begins.
    while (stop := _next_block(begun, last_at)) is None:
        try:
            following = pages.page(covered[-1] + 1)
        except ValueError:
            break
        covered.append(covered[-1] + 1)
        shown.append(following)
        text, extents, begun = _blocks(shown, pages.epub)
    last_end = len(text) if stop is None else stop - 1
    breaks = [last for _, last in extents[:-1]]
    next_block = _next_block(begun, begin_at)
    first_end = len(text) if next_block is None else next_block - 1
    begin = after = begin_at
    if "from" in copy:
        words = copy["from"]
        within = text[begin_at:first_end]
        found = _find(within, words, "begins", known)
        where = f"paragraph {first} of page {number}"
        if not found:
            message = (
                f"{where} does not hold {words!r} as whole words, where the copy begins; the "
                f"nearest text is: {_window(within, _nearest(within, words), known)}"
            )
            raise ValueError(_quoted_number_note(message, words))
        if len(found) > 1:
            raise ValueError(
                f"{where} holds {words!r} {len(found)} times, where the copy begins: give more of "
                f"its words; they stand at {_around(within, found, known)}"
            )
        begin, after = found[0][0] + begin_at, found[0][1] + begin_at
        _not_inside_a_move(text, begin, "begins", known, breaks)
    end = last_end
    if "to" in copy:
        words = copy["to"]
        within = text[last_at:last_end]
        ends = [
            at + last_at for _, at in _find(within, words, "ends", known) if at + last_at >= after
        ]
        if not ends:
            message = (
                f"paragraph {last} of page {number} holds no {words!r} as whole words ending at "
                f"or after where the copy begins; the nearest text is: "
                f"{_window(within, _nearest(within, words), known)}"
            )
            raise ValueError(_quoted_number_note(message, words))
        end = min(ends)
        _not_inside_a_move(text, end, "ends", known, breaks)
    for index, page in enumerate(shown):
        pictures = _ending_pictures(page)
        if not pictures:
            continue
        shown_pictures = doc_tools.letter_pictures(pictures, known)
        if begin < extents[index][1] < end:
            raise ValueError(
                f"paragraph {last} of page {number} runs on past page {covered[index]}, which "
                f"ends with {shown_pictures}: the layout may have printed a figurine there twice, "
                f"or apart from its square. {_ADVICE}"
            )
        if (
            end == extents[index][1]
            and "to" not in copy
            and not (index == 0 and _is_picture_line(shown[0], line[last], text[last_at:end]))
        ):
            raise ValueError(
                f"paragraph {last} of page {number} ends where page {covered[index]} ends, with "
                f"{shown_pictures}, which the layout may print there for the next page, or apart "
                f"from its square. {_ADVICE}"
            )
    passage, fixed = _fixed_and_lettered(pages, text[begin:end], copy)
    return Passage(
        passage,
        _place(covered, extents, begin, False),
        _place(covered, extents, end, True),
        fixed,
        text[begin:end],
    )


def _is_picture_line(page: list[Line], line: int, paragraph: str) -> bool:
    """Whether the paragraph that begins at the line and runs to the page's end is one line of
    pictures alone, as a diagram is."""
    lines = [each.text for each in page[line:] if each.text.strip()]
    return len(lines) == 1 and ONLY_PICTURES.fullmatch(paragraph) is not None


def _named(first: int, last: int) -> str:
    """The paragraph or paragraphs a copy names, in words."""
    return f"paragraph {first}" if first == last else f"paragraphs {first} to {last}"


def _span(paragraph: Any) -> tuple[int, int]:
    """The first and last number of the paragraphs a copy names, a number or [first, last]."""
    if isinstance(paragraph, list):
        return paragraph[0], paragraph[1]
    return paragraph, paragraph


def _next_block(begun: list[dict[int, int]], after: int) -> int | None:
    """The offset where the first block that begins after the offset begins, on any of the pages,
    or None."""
    return min((at for page in begun for at in page.values() if at > after), default=None)


def _place(covered: list[int], extents: list[tuple[int, int]], offset: int, ending: bool) -> Place:
    """The page, of those covered, that the offset in their joined text falls on, and the offset
    in that page's own text. A passage's end that is a page's end falls on that page."""
    for page, (first, last) in zip(covered, extents, strict=True):
        if offset < last or (ending and offset == last):
            return page, offset - first
    raise AssertionError("the offset is past the pages' text")


def _not_inside_a_move(
    text: str, at: int, where: str, known: dict[str, str], breaks: Sequence[int] = ()
) -> None:
    """ValueError if a copy that where, begins or ends, at the place at in the text would cut a
    move in two: its piece is a picture whose letter is known, and its square follows the picture.
    The message names the move as the copy would give it. Where a page break, at one of the offsets
    in breaks, parts the picture from its square, no copy can quote the move whole, and the message
    says how to copy around it."""
    picture = doc_tools.ENDING.search(text[:at])
    square = doc_tools.BEGINNING.match(text[at:])
    if (
        picture
        and picture[1] in known
        and square
        and not doc_tools.promotes(text[: picture.start()])
    ):
        move = known[picture[1]] + square[1]
        said = f"the copy {where} inside the move {move!r}, whose piece is a picture"
        if any(picture.start() < page <= at + square.start(1) for page in breaks):
            raise ValueError(f"{said}, which a page break parts from its square. {_ADVICE}")
        quote = "from its piece" if where == "begins" else "to its end"
        raise ValueError(f"{said}: quote the move whole, {quote}")


def _ending_pictures(page: list[Line]) -> str | None:
    """The marks of the pictures the last line of the page's text ends with, if it ends with
    any: alone, several together, or after the line's words."""
    last = next((" ".join(line.text.split()) for line in reversed(page) if line.text.strip()), "")
    found = _PICTURES_AT_END.search(last)
    return found[0].strip() if found else None


class _Pages:
    """The pages of one book, each read once while the book is open, since opening a book lays it
    out, which takes longer than a copy. With no path, it holds no book. known gives the pieces of
    the pictures, which a copy writes as doc_text does, and lettered holds those it wrote."""

    def __init__(self, path: str | None, known: dict[str, str] | None = None):
        self.path = path
        self.known = known or {}
        self.lettered: set[str] = set()
        self.epub = path is not None and Path(path).suffix.lower() == ".epub"
        self.doc: pymupdf.Document | None = None
        self.read: dict[int, list[Line]] = {}

    def __enter__(self) -> "_Pages":
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self.doc:
            self.doc.close()
            self.doc = None

    def page(self, number: int) -> list[Line]:
        """The lines of a page's text, as Line gives them."""
        assert self.path is not None, "a copy reads a book"
        if number not in self.read:
            if self.doc is None:
                self.doc = pymupdf.open(self.path)
            numbers = self.numbers(number)
            lines = doc_tools.lines_of(self.doc, number, numbers.cuts if numbers else None)
            starts = numbers.lines if numbers else ()
            spaced = numbers.spaced if numbers else {}
            self.read[number] = [
                Line(line, index in starts, spaced.get(index)) for index, line in enumerate(lines)
            ]
        return self.read[number]

    def numbers(self, number: int) -> Numbers | None:
        """The numbers of the paragraphs that begin on the page, as doc_text gives them; None for a
        PDF, which marks no paragraphs, and for an EPUB whose markup cannot be read."""
        return paragraph_numbers(self.path).get(number) if self.epub and self.path else None

    def begins_block(self, place: Place) -> bool:
        """Whether a block begins at the place, a page and an offset in its text."""
        page, at = place
        if not self.epub:
            return False
        _, _, (starts,) = _blocks([self.page(page)])
        return at in starts.values()

    def ends_block(self, place: Place) -> bool:
        """Whether a block ends at the place, a page and an offset in its text: the next line of
        the text begins a block, on this page or, if the place is the end of the page's text, on
        the next that has any."""
        page, at = place
        if not self.epub:
            return False
        text = _blocks([self.page(page)])[0]
        if at < len(text):
            return text[at] == "\n"
        while True:
            page += 1
            try:
                text, _, (starts,) = _blocks([self.page(page)])
            except ValueError:
                return True
            if text:
                return 0 in starts.values()


class _Copier:
    """Turns a comment given as parts into text, keeping what it copied and what went wrong,
    writing each of the characters in the pieces given as its letter, and listing the comments
    that still hold a Unicode figurine. pictures holds the pictures its comments mark."""

    def __init__(
        self,
        pages: _Pages,
        characters: dict[str, str],
        saved: dict[tuple[str, int, str], list[str]] | None = None,
        part_comments: set[int] | None = None,
    ):
        self.pages = pages
        self.characters = str.maketrans(characters)
        # What each copy of paragraphs began and ended with when the game was saved.
        self.saved = saved or {}
        # The comments, by identity, that the part being built gave, which are read afresh.
        self.part_comments = part_comments or set()
        # What each copy of paragraphs begins and ends with now, to save.
        self.checks: list[dict[str, Any]] = []
        self.errors: list[dict[str, Any]] = []
        self.copied: list[dict[str, Any]] = []
        self.fixed: list[dict[str, str]] = []
        self.repeated: list[dict[str, str]] = []
        self.seen: list[tuple[Place, Place, str]] = []
        self.figurines_left: list[dict[str, Any]] = []
        self.pictures: set[str] = set()
        # The copies of moves made, in the order they were made, which the moves' copy_at name.
        self.move_copies: list[dict[str, Any]] = []

    def text(self, comment: Comment, path: str) -> str:
        text = self._text(comment, path, id(comment) in self.part_comments)
        self.pictures |= set(chess_tools._PICTURE.findall(text))
        if left := list(dict.fromkeys(chess_tools._UNICODE_FIGURINE.findall(text))):
            self.figurines_left.append({"path": path, "figurines": left})
        return text

    def _text(self, comment: Comment, path: str, fresh: bool) -> str:
        if isinstance(comment, str):
            return comment.translate(self.characters)
        parts = []
        # Whether the part before ended a paragraph of the book, being a copy.
        ended = False
        for index, part in enumerate(comment, start=1):
            if isinstance(part, str):
                parts.append(part.translate(self.characters))
                # A part with nothing in it leaves two copies in a row as they were.
                ended = ended and not part.strip(" \t")
                continue
            if self.pages.path is None:
                self.errors.append({"path": path, "message": "name the book to copy from"})
                continue
            try:
                if isinstance(part.get("copy"), dict):
                    raise ValueError(
                        'give the copy itself, as {"page": 187, "paragraph": 5}, not inside '
                        "copy: a copy goes in copy only in a move, in place of its san"
                    )
                copy = _copy(part)
                passage, begin, end, fixes, plain = copy_passage(self.pages, copy)
                if "paragraph" in copy:
                    self._check(path, index, copy, plain, fresh)
            except ValueError as error:
                self.errors.append({"path": path, "message": f"comment part {index}: {error}"})
                ended = False
                continue
            passage = passage.translate(self.characters)
            shown = _ends(passage)
            before = next(
                (where for first, last, where in self.seen if first < end and begin < last), None
            )
            if before is not None:
                self.repeated.append({"path": path, "also_at": before, "text": shown})
            self.seen.append((begin, end, path))
            self.copied.append({"path": path, "text": shown, "words": len(passage.split())})
            self.fixed += [
                {"path": path, "printed": printed, "written": written} for printed, written in fixes
            ]
            # Copies of the book's paragraphs, one after the other, are lines of their own.
            parts.append("\n" + passage if ended and self.pages.begins_block(begin) else passage)
            ended = self.pages.ends_block(end)
        return _assembled(parts)

    def expand_copies(self, spec: dict[str, Any], notation: str | None) -> None:
        """Replace each move of the spec's lines that gives a copy, in place, by the moves the
        copy prints, as chess_tools.split_copied_moves splits them: each keeps the number
        printed before it, and the comment, nags and variations of the copy's move go with the
        last. The moves of a copy with no fix are marked copied, and the first of each copy
        copy_at, its place in move_copies, for copied_moves. ValueError names each copy that
        cannot be made, by its move's place in the spec."""
        problems: list[str] = []
        self._expand(spec.get("moves", []), "moves", notation, problems)
        if problems:
            raise ValueError("; ".join(problems))

    def _expand(
        self, line: list[Any], place: str, notation: str | None, problems: list[str]
    ) -> None:
        expanded: list[dict[str, Any]] = []
        for index, move in enumerate(line):
            where = f"{place}[{index}]"
            for number, variation in enumerate(move.get("variations", [])):
                self._expand(variation, f"{where}.variations[{number}]", notation, problems)
            if "copy" not in move:
                expanded.append(move)
                continue
            try:
                expanded += self._move_copy(move, notation, _words_go(line, index, place))
            except ValueError as error:
                problems.append(f"{where}, a copy of moves: {error}")
        line[:] = expanded

    def _move_copy(
        self, move: dict[str, Any], notation: str | None, words_go: str
    ) -> list[dict[str, Any]]:
        """The moves a move that gives a copy stands for, or ValueError; where the copy holds text
        that is no move, the error adds words_go, the comment its words go in should the copy
        give the book's prose, such as a note."""
        if self.pages.path is None:
            raise ValueError("name the book to copy from")
        passage, _, _, fixes, _ = copy_passage(self.pages, _copy(move["copy"]))
        passage = passage.translate(self.characters)
        try:
            texts = chess_tools.split_copied_moves(passage, notation)
        except chess_tools.NotMoveError as error:
            example = json.dumps([move["copy"]], ensure_ascii=False)
            raise ValueError(
                f"{error}. Where the copy gives the book's prose, such as a note, even one that "
                f'quotes moves, its words go in {words_go}, as "comment": {example}'
            ) from None
        if not texts:
            raise ValueError("holds no moves")
        moves: list[dict[str, Any]] = [
            {"san": text, **({} if fixes else {"copied": True})} for text in texts
        ]
        moves[0]["copy_at"] = len(self.move_copies)
        moves[-1] |= {key: move[key] for key in ("comment", "nags", "variations") if key in move}
        entry: dict[str, Any] = {"moves": len(texts), "text": _ends(passage)}
        if fixes:
            entry["fixed"] = [
                {"printed": printed, "written": written} for printed, written in fixes
            ]
        self.move_copies.append(entry)
        return moves

    def copied_moves(self, spec: dict[str, Any], known: dict[str, str]) -> list[dict[str, Any]]:
        """The copies of moves made, in the game's order, each as the path of its first move in
        the spec's game, how many moves it gave, its text's first and last words, and its fixes.
        Each copy's copy_at is taken off its first move; copied stays, for write_pgn to count. A
        copy whose first move the build left out is not listed."""
        found: dict[int, str] = {}
        if self.move_copies:
            for path, move in chess_tools.moves_with_paths(spec, known):
                if "copy_at" in move:
                    found[move.pop("copy_at")] = path
        return [{"path": path, **self.move_copies[at]} for at, path in found.items()]

    def _check(self, path: str, index: int, copy: Copy, plain: str, fresh: bool) -> None:
        """Keep what a copy of paragraphs begins and ends with, its first and last five words, or
        ValueError if the game was saved with a copy as given that began and ended with others,
        since the book's paragraphs may be numbered differently now."""
        words = plain.split()
        check = [" ".join(words[:5]), " ".join(words[-5:])]
        kept = None if fresh else self.saved.get(_check_key(path, index, copy))
        squeezed = "".join(words)
        if kept and not (
            squeezed.startswith("".join(kept[0].split()))
            and squeezed.endswith("".join(kept[1].split()))
        ):
            where = "start" if path == "comment" else path
            first, last = _span(copy["paragraph"])
            raise ValueError(
                f"the comment at {where} copied page {copy['page']}, {_named(first, last)}, which "
                f'began with "{kept[0]}" and ended with "{kept[1]}" when the game was saved, and '
                "no longer does. Find the passage with doc_text, and give the comment again in a "
                f'part with after "{where}", naming the paragraph as doc_text numbers it now'
            )
        self.checks.append({"path": path, "part": index, "copy": copy, "check": kept or check})


def _copy(part: dict[str, Any]) -> Copy:
    """The part as a copy, or ValueError saying what it lacks or has wrong."""
    said = []
    # A copy of paragraphs may leave out the words that trim its ends.
    required = Copy.__required_keys__ | (set() if "paragraph" in part else {"from", "to"})
    if missing := [field for field in _FIELDS if field in required - set(part)]:
        said.append(f"it has no {', '.join(missing)}")
    if unknown := sorted(set(part) - set(_FIELDS)):
        said.append(f"not a field of a copy: {', '.join(unknown)}")
    said += [
        f"{field} should be {'a number' if kind is int else 'text'}"
        for field, kind in _FIELDS.items()
        if field in part and kind in (int, str) and not _is(part[field], kind)
    ]
    if "paragraph" in part and not _is_paragraph_value(part["paragraph"]):
        said.append(
            "paragraph should be a number from 1 on, or [first, last], the last not before "
            "the first"
        )
    fix = part.get("fix", [])
    if not isinstance(fix, list) or not all(
        isinstance(pair, list) and len(pair) == 2 and all(isinstance(word, str) for word in pair)
        for pair in fix
    ):
        said.append("fix should be a list of [printed, written] pairs of text")
    if said:
        shape = (
            "{page, paragraph, from, to, fix}, from, to and fix optional"
            if "paragraph" in part
            else "{page, from, to, fix}, fix optional"
        )
        raise ValueError(f"a copy is {shape}: " + "; ".join(said))
    return cast(Copy, part)


def _is_paragraph_value(value: Any) -> bool:
    """Whether the value is a paragraph's number, or [first, last], numbers counted from 1, the
    last not before the first."""
    if isinstance(value, list):
        if len(value) != 2:
            return False
        numbers = value
    else:
        numbers = [value]
    return all(_is(number, int) and number >= 1 for number in numbers) and (
        numbers[0] <= numbers[-1]
    )


def _is(value: Any, kind: type) -> bool:
    return isinstance(value, kind) and not isinstance(value, bool)


def _joined(pages: list[list[Line]], epub: bool = True) -> tuple[str, list[tuple[int, int]]]:
    """The lines of the pages as one text, and where each page's lines begin and end in it. Lines
    are joined by a space, but directly after a soft hyphen, the soft hyphens removed, and where
    Line.spaced says the markup has no white space. Where it does not say, they are also joined
    directly after a hyphen that ends a line after a word, before a word on the next, as
    prose.LINE_END_HYPHEN reads it, and after an ellipsis before a picture or a figurine, as in
    "2...[picture 5: f4c1b7]"; a line that begins a block begins a line of the text, and a page
    break is joined as a line break is. The lines of a PDF, which marks no paragraphs, are joined
    by doc_tools.LINE, which no figurine is joined across."""
    text, extents, _ = _blocks(pages, epub)
    return text, extents


def _blocks(
    pages: list[list[Line]], epub: bool = True
) -> tuple[str, list[tuple[int, int]], list[dict[int, int]]]:
    """_joined, and for each page where each of its lines that begins a block begins in the text,
    by the line's index on the page."""
    text, glue, before = "", "", ""
    extents, begun = [], []
    for page in pages:
        begin = None
        starts = {}
        for index, (line, begins, spaced) in enumerate(page):
            piece = " ".join(line.split())
            clean = piece.replace(SOFT_HYPHEN, "")
            if not clean:
                continue
            if text:
                if begins:
                    text += "\n"
                else:
                    if spaced is None:
                        spaced = not (
                            LINE_END_HYPHEN.search(f"{before}\n{line}")
                            or (text.endswith(("...", "…")) and _FIGURINE.match(clean))
                        )
                    joint = glue if spaced else ""
                    text += joint if epub or joint != " " else doc_tools.LINE
            if begin is None:
                begin = len(text)
            if begins:
                starts[index] = len(text)
            text += clean
            glue, before = ("" if piece.endswith(SOFT_HYPHEN) else " "), line
        extents.append((len(text) if begin is None else begin, len(text)))
        begun.append(starts)
    return text, extents, begun


def _word(word: str, known: dict[str, str], finding: bool) -> str:
    """A pattern for a word of the words a copy quotes. A piece's letter at its start, or after a
    sign or a capture, may also be the mark of a picture known as that piece, with the blanks
    before the rest of the word: the page's words are matched as they are written in the text and
    as doc_text shows them, so that a quote made before the piece was known still holds. In the
    words a copy begins or ends with, finding, a quote may be of either kind of quote mark."""
    pattern = ""
    for index, char in enumerate(word):
        found = (
            [picture for picture, piece in known.items() if piece == char]
            if char in _LETTERS
            and (word[index - 1 : index] == "x" or not word[index - 1 : index].isalnum())
            else []
        )
        literal = (_QUOTES.get(char) if finding else None) or re.escape(char)
        if found:
            marks = doc_tools.MARK.pattern.replace(doc_tools.PICTURE_ID, "|".join(found))
            marks += "[ ]*" if index + 1 < len(word) else ""
            pattern += f"(?:{literal}|{marks})"
        else:
            pattern += literal
    return pattern


def _find(text: str, words: str, where: str, known: dict[str, str]) -> list[tuple[int, int]]:
    """Where the words stand in the text, or ValueError when there are no words. Each place is a
    start and an end, widened to the whole of the text's first and last word at it: from where the
    word the words begin with starts to where the word they end with stops, with the signs
    attached to them. Overlapping places are included, each once. Between words, white space may
    be of any amount, and none after a hyphen, where a line broke; a quote may be of either kind
    of its sort, straight or curved. The words stand where no letter or digit comes between them
    and the white space around those two words: "Pawn" stands in "Pawn," and in "\u201cPawn", not
    in "Pawns" or "well-Pawn". They never begin or end inside a picture's mark, whose numbers are
    doc_text's."""
    parts = words.replace(SOFT_HYPHEN, "").split()
    if not parts:
        raise ValueError(f"no words given for where the copy {where}")
    pattern = "".join(
        (r"\s*" if index and parts[index - 1].endswith("-") else r"\s+" if index else "")
        + _word(part, known, finding=True)
        for index, part in enumerate(parts)
    )
    marks = [mark.span() for mark in doc_tools.MARK.finditer(text)]
    found = []
    for match in re.finditer(rf"(?=({pattern}))", text):
        first, last = match.span(1)
        if any(start < at < stop for start, stop in marks for at in (first, last)):
            continue
        begin, end = first, last
        while begin and not text[begin - 1].isspace():
            begin -= 1
        while end < len(text) and not text[end].isspace():
            end += 1
        if not any(char.isalnum() for char in text[begin:first] + text[last:end]):
            found.append((begin, end))
    return list(dict.fromkeys(found))


def _fixed(
    passage: str, fixes: list[list[str]], known: dict[str, str]
) -> tuple[str, list[tuple[str, str]]]:
    """The passage with each printed text of the fixes replaced by what is written for it, or
    ValueError when one does not occur in it exactly once, runs over a line break, or two occur
    in the same place. A space beside an empty written text goes with it, and so does a line
    break, if the text would be left with an empty line or a line break at its start or end."""
    places = []
    for printed, written in fixes:
        parts = printed.split()
        if not parts:
            raise ValueError("a fix has no printed text to replace")
        pattern = r"\s+".join(_word(part, known, finding=False) for part in parts)
        found = [match.span(1) for match in re.finditer(rf"(?=({pattern}))", passage)]
        if not found:
            raise ValueError(
                f"fix {printed!r} does not occur in the passage; the nearest text is: "
                f"{_window(passage, _nearest(passage, printed), known)}"
            )
        if len(found) > 1:
            raise ValueError(
                f"fix {printed!r} occurs {len(found)} times in the passage: give more of its "
                f"words; they stand at {_around(passage, found, known)}"
            )
        if "\n" in passage[slice(*found[0])]:
            raise ValueError(
                f"fix {printed!r} runs over a line break of the passage, which it would delete: "
                "fix each line's words in a fix of its own"
            )
        places.append((found[0][0], _with_blanks(passage, *found[0], known), written))
    places.sort()
    for (_, last, _), (first, _, _) in itertools.pairwise(places):
        if first < last:
            raise ValueError("two fixes replace the same words of the passage")
    for first, last, written in reversed(places):
        if not written:
            before, after = passage[max(0, first - 1) : first], passage[last : last + 1]
            if after == " " and before in ("", " ", "\n"):
                last += 1
            elif before == " " and after in ("", "\n"):
                first -= 1
            elif after == "\n" and before in ("", "\n"):
                last += 1
            elif before == "\n" and after == "":
                first -= 1
        passage = passage[:first] + written + passage[last:]
    return passage, [(printed, written) for printed, written in fixes]


def _with_blanks(passage: str, first: int, last: int, known: dict[str, str]) -> int:
    """Where the words of a fix at first to last end, taking the blanks after a known picture it
    ends with, if its square follows, as the letter that takes its place is joined to it."""
    ending = doc_tools.ENDING.search(passage[first:last])
    blanks = re.match(r"[ ]*(?=" + doc_tools.SQUARE + ")", passage[last:])
    if (
        ending
        and ending[1] in known
        and blanks
        and not doc_tools.promotes(passage[: first + ending.start()])
    ):
        return last + blanks.end()
    return last


def _assembled(parts: list[str]) -> str:
    """The parts of a comment as one text: joined by a space, except where a part begins or ends
    with a line break, which stays as written, so that a text part "\\n\\n" between two copies
    sets each on a line of its own."""
    text = ""
    for part in parts:
        part = part.strip(" \t")
        if not part:
            continue
        if text and not text.endswith("\n") and not part.startswith("\n"):
            text += " "
        text += part
    return text.strip()


def _nearest(text: str, words: str, start: int = 0) -> int:
    """Where in the text from start the words come nearest to standing: where they would begin
    if the longest run of characters they share with it were theirs."""
    wanted = " ".join(words.split())
    match = difflib.SequenceMatcher(None, text[start:], wanted, autojunk=False).find_longest_match()
    return start + max(0, match.a - match.b)


def _window(text: str, at: int, known: dict[str, str]) -> str:
    """The text around the place at, on one line, a little over a hundred characters, cut short
    with an ellipsis where the text goes on, the pictures known written as letters. They are
    written before the text is cut, from a piece that begins and ends outside any mark, so that
    no mark is shown in part."""
    first, last = max(0, at - _BEFORE - _MARK_ROOM), at + _AFTER + _MARK_ROOM
    for mark in doc_tools.MARK.finditer(text):
        if mark.start() < first < mark.end():
            first = mark.start()
        if mark.start() < last < mark.end():
            last = mark.end()
        if mark.start() < at < mark.end():
            at = mark.start()
    piece = doc_tools.letter_pictures(text[first:last], known)
    here = len(doc_tools.letter_pictures(text[first:at], known))
    begin = max(0, here - _BEFORE)
    shown = " ".join(piece[begin : here + _AFTER].split())
    more = last < len(text) or here + _AFTER < len(piece)
    return ("…" if first or begin else "") + shown + ("…" if more else "")


def _around(text: str, found: list[tuple[int, int]], known: dict[str, str]) -> str:
    """Each place in the text, up to _PLACES of them, with the words around it."""
    shown = "; ".join(_window(text, first, known) for first, _ in found[:_PLACES])
    return shown + (f"; and {len(found) - _PLACES} more" if len(found) > _PLACES else "")


def _ends(text: str) -> str:
    words = text.split()
    if len(words) <= 2 * _SHOWN:
        return " ".join(words)
    return " ".join(words[:_SHOWN]) + " … " + " ".join(words[-_SHOWN:])
