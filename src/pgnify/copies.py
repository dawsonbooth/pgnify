"""Comments copied from the book: a comment may name passages of a page's text, and build_pgn
copies each exactly, instead of the model writing the book's words again. The model chooses what
to copy and where; the tool copies the passage named, or fails and copies nothing. COPIES says how
a copy is given and made, and the server serves this build_pgn under its name.

A copy begins where its from words stand on its page, once, and ends where its to words next end,
which on an EPUB may be on the next page. It reads the page's text as doc_text gives it, from the
text layer or the EPUB's own text, never an OCR reading. build_pgn's pieces, which the model
gives, say which letter each figurine of the book is; they are applied to every comment."""

import difflib
import itertools
import re
import unicodedata
from collections.abc import Mapping
from pathlib import Path
from types import TracebackType
from typing import Any, Required, TypedDict, cast, get_type_hints

import pymupdf

from pgnify import chess_tools, doc_tools
from pgnify.paragraphs import paragraph_starts

SOFT_HYPHEN = "\u00ad"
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
# A figurine printed as a Unicode character.
_UNICODE_FIGURINE = re.compile("[\u2654-\u265f]")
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
# A picture's id as doc_text prints it.
_IDENTIFIER = re.compile(doc_tools.PICTURE_ID)
_LETTERS = "KQRBN"

Copy = TypedDict(
    "Copy",
    {
        "page": Required[int],
        "from": Required[str],
        "to": Required[str],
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
    """A move in a line: its SAN, the comment after it, which may copy from the book, its NAGs,
    and the variations that replace it: a list of lines, each a list of moves from the position
    before it."""

    san: Required[str]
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


COPIES = """A comment may also be a list of parts, each text or a copy of the book's words: {page,
from, to, fix}. from is the words the passage begins with, whole, with punctuation, as doc_text
shows them, standing on the page once; to is the words it ends with, the first place after from
that has them, on that page or, in an EPUB only, the next: in a PDF, or where an EPUB's page ends
with a picture, a copy stays on its page, and the next page's part is a copy of its own.
A picture whose piece is known is a letter in doc_text and in the copy: quote it as the letter,
"Nf3", or as its mark, "[picture 1: 0ebed3] f3", in from, to or a fix's printed; the copy has the
letter. A copy may not begin or end inside such a move: from begins at the piece or before it, and
to ends after the move's square. A picture whose piece is not known stays a mark.
Spaces and line breaks between words do not matter, and ' and \u2019 match alike in from and to, as
" and \u201c \u201d do; the copy keeps the book's own characters. In an EPUB, a paragraph, heading
or list item begins a line; a PDF has no such marks, so between a PDF's paragraphs put a "\\n" text
part. A copy that cannot be made is an error, and nothing is copied. fix, optional, is a list of
[printed, written]: each printed, once in the passage, within one line, and anywhere, even inside a
word, is replaced by written, which may be empty. Parts are joined with spaces, except at a line
break a text part begins or ends with. The result also has copied (each copy's path, first and last
five words, word count), fixed, and repeated (a copy overlapping an earlier one)."""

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
    """build_pgn's description, as served: the tool's, how a comment copies from the book, and
    the figurines' pieces."""
    return f"{(chess_tools.build_pgn.__doc__ or '').rstrip()}\n\n{COPIES}\n\n{PIECES}"


def build_pgn(
    spec: CopyingGameSpec | str,
    name: str | None = None,
    store: str | None = None,
    figurines: str | None = None,
    book: str | None = None,
    pieces: Mapping[str, str | None] | None = None,
    after: str | None = None,
) -> dict[str, Any]:
    """build_pgn, copying the passages the spec's comments name from the book at the path book,
    and reading the figurines as PIECES says. With after, the spec is a part of the game saved as
    name, merged into it and built whole, its pieces added to those the game's builds gave and
    its pictures read as the saved game read them. ValueError for pieces that are not as PIECES
    says, and for a part that cannot be added."""
    these, characters, withdrawn = split_pieces(pieces)
    recorded = chess_tools.saved_figurines(figurines)
    chess_tools.check_given(recorded, these, besides=name, withdrawn=withdrawn)
    pictures = these
    others = chess_tools.figurine_readings(recorded, besides=name, withdrawn=withdrawn)[0]
    whole = chess_tools.read_spec(spec)
    replaced: list[tuple[str, Any]] = []
    saved: dict[str, str] = {}
    game_pieces = {key: letter for key, letter in (pieces or {}).items() if letter is not None}
    if after is not None:
        record = chess_tools.saved_game(name, store)
        # A piece the game's earlier parts were given is dropped when this part withdraws it.
        earlier = {k: v for k, v in record["pieces"].items() if k not in withdrawn}
        game_pieces = {**earlier, **game_pieces}
        pictures, characters, _ = split_pieces(game_pieces)
        _keep_saved_moves(pictures, record["pictures"])
        saved = record["pictures"]
    # What the saved game read holds, so that a part changes no saved move.
    known = others | saved | pictures
    kept = {
        picture: piece
        for picture, piece in chess_tools.given_pieces(recorded, withdrawn).items()
        if picture not in pictures
    }
    if after is not None:
        whole, replaced = chess_tools.merge_part(record, whole, after, known)
    with _Pages(book, known) as pages:
        copier = _Copier(pages, characters)
        built = chess_tools.with_saved_pictures(
            chess_tools.build_game(whole, known, copier.text), saved
        )
        listed = chess_tools.replaced_comments(replaced, _Copier(pages, characters).text, known)
    readers = chess_tools.game_readings(recorded, besides=name)
    errors = [_with_pieces(error, pictures, kept, readers) for error in built["errors"]]
    built = {
        **built,
        "ok": built["ok"] and not copier.errors,
        "errors": copier.errors + errors,
    }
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
            {"spec": whole, "pieces": game_pieces, "given": given},
            listed,
            {*these, *withdrawn},
        )
    for key in ("copied", "fixed", "repeated", "figurines_left"):
        if found := getattr(copier, key):
            result[key] = found
    if built["ok"] and figurines:
        used = (
            set(cast(dict[str, str], result.get("pictures", {}))) | copier.pictures | pages.lettered
        )
        keep_pieces(result, figurines, {p: these[p] for p in these if p in used}, withdrawn, name)
    return result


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


def copy_passage(pages: "_Pages", copy: Copy) -> tuple[str, Place, Place, list[tuple[str, str]]]:
    """The passage the copy names in the pages of a book, as COPIES describes it, where it begins
    and ends, and the fixes made in it, or ValueError saying why it cannot be copied."""
    number = copy["page"]
    page = pages.page(number)
    known = pages.known
    text, extents = _joined([page], epub=pages.epub)
    found = _find(text, copy["from"], "begins", known)
    if not found:
        raise ValueError(
            f"page {number} does not hold {copy['from']!r} as whole words, where the copy "
            f"begins; the nearest text is: {_window(text, _nearest(text, copy['from']), known)}"
        )
    if len(found) > 1:
        raise ValueError(
            f"page {number} holds {copy['from']!r} {len(found)} times, where the copy begins: "
            f"give more of its words; they stand at {_around(text, found, known)}"
        )
    begin, after = found[0]
    _not_inside_a_move(text, begin, "begins", known)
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
        raise ValueError(message)
    end = min(ends)
    _not_inside_a_move(text, end, "ends", known)
    if end > extents[0][1] and (pictures := _ending_pictures(page)):
        raise ValueError(
            f"page {number} ends with {doc_tools.letter_pictures(pictures, known)}: in an EPUB's "
            f"layout a picture at the end of a page is a diagram or another picture, a figurine "
            f"whose move goes on at the top of page {number + 1}, or a figurine that page "
            f"{number + 1} prints again there. End this copy with its last words on page "
            f"{number}, and copy the rest from page {number + 1} as a copy of its own; a fix can "
            "leave out a figurine printed twice"
        )
    # The fixes are made on the page's words as they stand, and the pictures known are written as
    # letters after. A page that ends with a picture is not copied over, so none is joined across
    # a page break.
    passage, fixed = _fixed(text[begin:end], copy.get("fix", []), known)
    applied: dict[str, str] = {}
    passage = doc_tools.letter_pictures(passage, known, applied)
    pages.lettered |= set(applied)
    last = (number, end) if end <= extents[0][1] else (number + 1, end - extents[1][0])
    return passage, (number, begin), last, fixed


def _not_inside_a_move(text: str, at: int, where: str, known: dict[str, str]) -> None:
    """ValueError if a copy that where, begins or ends, at the place at in the text would cut a
    move in two: its piece is a picture whose letter is known, and its square follows the picture.
    The message names the move as the copy would give it."""
    picture = doc_tools.ENDING.search(text[:at])
    square = doc_tools.BEGINNING.match(text[at:])
    if (
        picture
        and picture[1] in known
        and square
        and not doc_tools.promotes(text[: picture.start()])
    ):
        move = known[picture[1]] + square[1]
        quote = "from its piece" if where == "begins" else "to its end"
        raise ValueError(
            f"the copy {where} inside the move {move!r}, whose piece is a picture: quote the "
            f"move whole, {quote}"
        )


def _ending_pictures(page: list[tuple[str, bool]]) -> str | None:
    """The marks of the pictures the last line of the page's text ends with, if it ends with
    any: alone, several together, or after the line's words."""
    last = next((" ".join(line.split()) for line, _ in reversed(page) if line.strip()), "")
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
        self.read: dict[int, list[tuple[str, bool]]] = {}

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

    def page(self, number: int) -> list[tuple[str, bool]]:
        """The lines of a page's text, each with whether it begins a block, a paragraph, a heading
        or an item of a list, as doc_text marks an EPUB's blocks; a PDF has no such marks."""
        assert self.path is not None, "a copy reads a book"
        if number not in self.read:
            if self.doc is None:
                self.doc = pymupdf.open(self.path)
            lines = doc_tools.lines_of(self.doc, number)
            begun = paragraph_starts(self.path).get(number, frozenset()) if self.epub else ()
            self.read[number] = [(line, index in begun) for index, line in enumerate(lines)]
        return self.read[number]


class _Copier:
    """Turns a comment given as parts into text, keeping what it copied and what went wrong,
    writing each of the characters in the pieces given as its letter, and listing the comments
    that still hold a Unicode figurine. pictures holds the pictures its comments mark."""

    def __init__(self, pages: _Pages, characters: dict[str, str]):
        self.pages = pages
        self.characters = str.maketrans(characters)
        self.errors: list[dict[str, Any]] = []
        self.copied: list[dict[str, Any]] = []
        self.fixed: list[dict[str, str]] = []
        self.repeated: list[dict[str, str]] = []
        self.seen: list[tuple[Place, Place, str]] = []
        self.figurines_left: list[dict[str, Any]] = []
        self.pictures: set[str] = set()

    def text(self, comment: Comment, path: str) -> str:
        text = self._text(comment, path)
        self.pictures |= set(chess_tools._PICTURE.findall(text))
        if left := list(dict.fromkeys(_UNICODE_FIGURINE.findall(text))):
            self.figurines_left.append({"path": path, "figurines": left})
        return text

    def _text(self, comment: Comment, path: str) -> str:
        if isinstance(comment, str):
            return comment.translate(self.characters)
        parts = []
        for index, part in enumerate(comment, start=1):
            if isinstance(part, str):
                parts.append(part.translate(self.characters))
                continue
            if self.pages.path is None:
                self.errors.append({"path": path, "message": "name the book to copy from"})
                continue
            try:
                passage, begin, end, fixes = copy_passage(self.pages, _copy(part))
            except ValueError as error:
                self.errors.append({"path": path, "message": f"comment part {index}: {error}"})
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
            parts.append(passage)
        return _assembled(parts)


def _copy(part: dict[str, Any]) -> Copy:
    """The part as a copy, or ValueError saying what it lacks or has wrong."""
    said = []
    if missing := [field for field in _FIELDS if field in Copy.__required_keys__ - set(part)]:
        said.append(f"it has no {', '.join(missing)}")
    if unknown := sorted(set(part) - set(_FIELDS)):
        said.append(f"not a field of a copy: {', '.join(unknown)}")
    said += [
        f"{field} should be {'a number' if kind is int else 'text'}"
        for field, kind in _FIELDS.items()
        if field in part and kind in (int, str) and not _is(part[field], kind)
    ]
    fix = part.get("fix", [])
    if not isinstance(fix, list) or not all(
        isinstance(pair, list) and len(pair) == 2 and all(isinstance(word, str) for word in pair)
        for pair in fix
    ):
        said.append("fix should be a list of [printed, written] pairs of text")
    if said:
        raise ValueError("a copy is {page, from, to, fix}, fix optional: " + "; ".join(said))
    return cast(Copy, part)


def _is(value: Any, kind: type) -> bool:
    return isinstance(value, kind) and not isinstance(value, bool)


def _joined(
    pages: list[list[tuple[str, bool]]], epub: bool = True
) -> tuple[str, list[tuple[int, int]]]:
    """The lines of the pages as one text, and where each page's lines begin and end in it. Lines
    are joined by a space, but directly after a hyphen or a soft hyphen, the soft hyphens
    removed, and after an ellipsis before a picture or a figurine, as in "2...[picture 5: f4c1b7]",
    where the book's markup has no space; a line that begins a block begins a line of the text,
    and a page break is joined as a line break is. The lines of a PDF, which marks no paragraphs,
    are joined by doc_tools.LINE, which no figurine is joined across."""
    text, glue = "", ""
    extents = []
    for page in pages:
        begin = None
        for line, begins in page:
            piece = " ".join(line.split())
            clean = piece.replace(SOFT_HYPHEN, "")
            if not clean:
                continue
            if text:
                if begins:
                    text += "\n"
                elif glue == " " and text.endswith(("...", "…")) and _FIGURINE.match(clean):
                    pass
                else:
                    text += glue if epub or glue != " " else doc_tools.LINE
            if begin is None:
                begin = len(text)
            text += clean
            glue = "" if piece.endswith(SOFT_HYPHEN) or clean.endswith("-") else " "
        extents.append((len(text) if begin is None else begin, len(text)))
    return text, extents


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
    """Where the words stand in the text, whole, each as its start and end, overlapping ones
    included, or ValueError when there are no words. Between words, white space may be of any
    amount, and none after a hyphen, where a line broke; a quote may be of either kind of its
    sort, straight or curved."""
    parts = words.replace(SOFT_HYPHEN, "").split()
    if not parts:
        raise ValueError(f"no words given for where the copy {where}")
    pattern = "".join(
        (r"\s*" if parts[index - 1].endswith("-") else r"\s+" if index else "")
        + _word(part, known, finding=True)
        for index, part in enumerate(parts)
    )
    return [match.span(1) for match in re.finditer(rf"(?<!\S)(?=({pattern})(?!\S))", text)]


def _fixed(
    passage: str, fixes: list[list[str]], known: dict[str, str]
) -> tuple[str, list[tuple[str, str]]]:
    """The passage with each printed text of the fixes replaced by what is written for it, or
    ValueError when one does not occur in it exactly once, runs over a line break, or two occur
    in the same place. A space beside an empty written text goes with it."""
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
