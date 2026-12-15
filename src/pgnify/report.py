"""Checks of a conversion's output, without a model. A verified problem is a mechanical fact that
needs fixing, such as an illegal move or text a PGN reader would drop. A representation
limitation is what PGN cannot hold as the book gives it, kept another way, such as a diagram
without kings, which no game can start from. A possible issue is an observation for a person to
judge, such as an uncertain square or a diagram never read. A comparison with a book's text
layer that, by the file's own properties, appears to be a machine reading of scanned pages is a
possible issue of lower confidence, kept and labelled apart: that evidence says where the text
comes from, not that it is wrong. The model's own account, the notes it gave write_pgn, is quoted
separately and never verified."""

import json
import shutil
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

import chess
import chess.pgn
import pymupdf

from pgnify.chess_tools import check_pgn, nodes, ranges, read_games, render_board
from pgnify.coverage import SHORTEST, scope_pages
from pgnify.coverage import coverage as book_coverage
from pgnify.diagram_tools import problems
from pgnify.outputs import own_folder, read_notes, read_records
from pgnify.prose import BookProse, bare, book_prose, passages, sentences, shortened
from pgnify.text_layer import SCANNED_PAGE, TextLayer, text_layer

CAVEAT = (
    "A report without verified problems does not mean the conversion is complete or faithful. "
    "Without a reference PGN to compare with, pgnify cannot tell whether every game, exercise, "
    "variation or passage of the book was found; it reports only what it can check."
)
# Said with the possible issues of a file whose comments are compared with its book's text.
MACHINE_READING = (
    "Comments are compared with the book's text layer, which in a scanned book is a machine "
    "reading of the page: a comment copied faithfully from the printed page differs from it "
    "wherever that reading is wrong, so a comment named here may be right. The printed page "
    "decides."
)
# The basis of a comparison with a text layer that appears to be a machine reading, which makes
# what it finds of lower confidence.
OCR_DERIVED = "a text layer that appears OCR-derived"
# Said where a book's file has no text layer at all, so its comments were not compared.
NO_TEXT_LAYER = (
    "Comments were not compared with the book's words: its file has no text layer, so whether "
    "they hold the words its pages print is unknown."
)
# The lower-confidence comment-text findings report.md shows as examples; report.json has all.
EXAMPLES = 10
# A passage repeated in one game's comments is reported when it has at least this many words.
MIN_REPEATED_WORDS = 5
# A picture smaller than this on either side, in pixels, is taken for a figurine, not a diagram.
MIN_DIAGRAM_SIDE = 64
# The words of a finding's quotation, and the characters of a tool's error, that report.md
# shows.
QUOTED_WORDS = 14
ERROR_SHOWN = 300
INITIAL = "the initial position"
# The kinds of a PGN file's findings, in the order a report gives them, with their headings.
KINDS = (
    ("problem", "Verified problems"),
    ("limitation", "Representation limitations: what PGN cannot hold as the book gives it"),
    ("issue", "Possible issues, for a person to judge"),
)


@dataclass
class Finding:
    """A verified problem, a representation limitation or a possible issue, of one game or of
    the whole file."""

    kind: Literal["problem", "limitation", "issue"]
    what: str
    game: int | None = None
    # What a comparison rests on, where that lowers its confidence; None for any other finding.
    basis: str | None = None


def check(
    text: str,
    book: BookProse | None = None,
    readings: list[dict[str, Any]] | None = None,
    machine_read: bool = False,
) -> dict[str, Any]:
    """Check PGN text of one or more games and, given book, the book's prose from book_prose,
    compare their comments with it; with machine_read, the book's text layer appears to be a
    machine reading, and what the comparison finds is of lower confidence. Given readings, the
    server's log entries of the diagram reader's readings of the book's pictures, a FEN tag that
    is no position is a representation limitation where a reading backs it, and a Diagram tag
    that no reading backs is a possible issue. Returns a summary of each game, and the
    findings."""
    checked = check_pgn(text)
    games = read_games(text)
    findings: list[Finding] = []
    if not games:
        findings.append(Finding("problem", "no game could be read from the file"))
    for index, (game, counted) in enumerate(zip(games, checked["games"], strict=True), start=1):
        # A FEN tag that keeps a diagram as the book prints it is no fault of the conversion.
        backed = _backed_fen(game.headers, index, readings)
        findings += [
            Finding("problem", error, index)
            for error in counted["errors"]
            if not (backed and error.startswith("FEN tag "))
        ]
        findings += _diagram_tag(game.headers, index, readings) + ([backed] if backed else [])
    findings += [
        Finding("problem", f"text a PGN reader drops, at {dropped}")
        for dropped in checked["dropped"]
    ]
    for index, game in enumerate(games, start=1):
        if uncertain := game.headers.get("Uncertain", "").split():
            findings.append(
                Finding(
                    "issue",
                    f"its position marks {' '.join(uncertain)} as uncertain: compare with the "
                    "book's diagram",
                    index,
                )
            )
        if game.headers.get("FEN") and not game.variations:
            findings.append(
                Finding(
                    "issue",
                    "it is a position without moves: if the book gives moves, they may be in "
                    "its comments",
                    index,
                )
            )
        findings += _comment_issues(game, index, book, machine_read)
    summaries = [
        _summary(game, counted, index)
        for index, (game, counted) in enumerate(zip(games, checked["games"], strict=True), 1)
    ]
    return {"games": summaries, "findings": [asdict(finding) for finding in findings]}


def check_file(pgn: Path, book: Path | None = None) -> dict[str, Any]:
    """check() on a PGN file, against its book when one is given."""
    text = pgn.read_text(encoding="utf-8", errors="replace")
    layer = text_layer(book) if book else None
    prose = book_prose(book) if book and layer and layer.with_text else None
    result = check(text, prose, machine_read=bool(layer and layer.machine_read))
    return {
        "file": str(pgn),
        "book": str(book) if book else None,
        **result,
        "text_layer": _layer(layer),
        "caveat": CAVEAT,
    }


def _layer(layer: TextLayer | None) -> dict[str, Any] | None:
    """What report.json says of where a book's text layer comes from."""
    if layer is None:
        return None
    return {
        "machine_read": layer.machine_read,
        "evidence": layer.evidence(),
        "tool": layer.tool,
        "pages": layer.pages,
        "pages_with_text": len(layer.with_text),
        "pages_over_scans": len(layer.over_scans),
    }


def report(
    folder: Path, images: bool = False, coverage: str | None = None, state: Path | None = None
) -> dict[str, Any]:
    """Report on the PGN files `pgnify serve` wrote in folder: check each at the top of the folder,
    and each in a subfolder that the records name, against its book; for each book, what the logs
    show across every session and PGN file written from it; and the model's account, quoted
    apart. Writes report.md and report.json into the folder, and with images saves each doubtful
    game's diagram beside a drawing of its position in report-images/. With coverage, "all" or
    pages such as 46-103, it also gives for each book the text on those pages that no comment of
    its PGN files holds, as possible omissions; pages need the PGN files of one book. state is
    pgnify's own folder, ~/.local/state/pgnify/ by default."""
    pages = scope_pages(coverage) if coverage is not None else None
    folder = folder.resolve()
    local = folder / ".pgnify"
    kept = local.is_dir()
    own = (state or own_folder()).resolve()
    # The records are those in the folder's .pgnify/, if it has one, and those in pgnify's own
    # folder for files at or inside the folder, by each file's full real path. They are kept by the
    # file's path in the folder, and for a file in both, the later written wins.
    records: dict[str, dict[str, Any]] = {}
    sources = [(name, record) for name, record in read_records(local).items()] if kept else []
    for key, record in read_records(own).items():
        path = Path(key)
        if path.is_absolute() and path.is_relative_to(folder):
            sources.append((path.relative_to(folder).as_posix(), record))
    for name, record in sources:
        if name not in records or record.get("written", "") >= records[name].get("written", ""):
            records[name] = record
    # Every PGN file at the top of the folder, and each file in a subfolder that the records
    # name: a subfolder is never walked, as it may hold any number of PGN files that are not
    # pgnify's.
    top = [path for path in folder.iterdir() if path.suffix.lower() == ".pgn" and path.is_file()]
    in_folders = [
        folder / name
        for name in records
        if "/" in name
        and not Path(name).is_absolute()
        and ".." not in Path(name).parts
        and (folder / name).is_file()
        and (folder / name).resolve().is_relative_to(folder)
    ]
    found = [(path, path.relative_to(folder).as_posix()) for path in [*top, *in_folders]]
    local_log = _log(local / "log.jsonl") if kept else []
    log = [*local_log, *_log(own / "log.jsonl")]
    prose_of: dict[Path, BookProse | None] = {}
    layer_of: dict[Path, TextLayer] = {}
    outputs = []
    # By book key: the book's name, and the PGN files written from it with their games.
    names: dict[str, str] = {}
    paths: dict[str, Path | None] = {}
    written: dict[str, list[tuple[str, Sequence[chess.pgn.Game], list[dict[str, Any]]]]] = {}
    for pgn, name in sorted(found, key=lambda item: item[0].relative_to(folder).parts):
        record = records.get(name) or next(
            (kept for other, kept in records.items() if other.casefold() == name.casefold()), {}
        )
        book = Path(record["book_path"]) if record.get("book_path") else None
        book = book if book and book.is_file() else None
        if book and book not in prose_of:
            layer_of[book] = text_layer(book)
            # A file with no text layer at all gives nothing to compare the comments with.
            prose_of[book] = book_prose(book) if layer_of[book].with_text else None
        text = pgn.read_text(encoding="utf-8", errors="replace")
        key = record.get("book_key")
        entries = [entry for entry in log if _of_book(entry, key)] if key else []
        layer = layer_of.get(book) if book else None
        result = check(
            text,
            prose_of[book] if book else None,
            _readings(entries) if key else None,
            machine_read=bool(layer and layer.machine_read),
        )
        result["findings"] += [asdict(f) for f in _doubtful_starts(entries, result["games"])]
        if key:
            names[key] = record.get("book") or key
            paths[key] = paths.get(key) or book
            written.setdefault(key, []).append((name, read_games(text), result["games"]))
        outputs.append(
            {
                "file": name,
                "book": record.get("book"),
                "book_found": book is not None,
                **result,
                "text_layer": _layer(layer),
                "images": _images(folder, [folder, own], pgn, entries, result["games"])
                if images
                else [],
                "model_account": read_notes(pgn),
            }
        )
    if pages is not None and len(written) > 1:
        raise ValueError(
            f"the folder holds PGN files of {len(written)} books, so name no pages: coverage of "
            "pages needs one book's PGN files, and of all pages takes every book"
        )
    books = []
    for key, files in written.items():
        entries = [entry for entry in log if _of_book(entry, key)]
        games = [game for _, read, _ in files for game in read]
        summaries = [summary for _, _, counted in files for summary in counted]
        books.append(
            {
                "book": names[key],
                "files": [name for name, _, _ in files],
                "read": _read_summary(entries),
                "findings": [
                    asdict(finding)
                    for finding in _log_issues(entries, summaries, _positions(games))
                ],
                "text_layer": _layer(layer_of.get(paths[key])) if paths[key] else None,
                **(
                    {"coverage": _coverage(paths[key], games, coverage, pages, layer_of)}
                    if coverage
                    else {}
                ),
            }
        )
    # Tool errors that belong to no PGN file come only from the folder's .pgnify/ log, since
    # pgnify's own log holds every session's calls, and its errors would belong to other
    # conversions. A book's findings use both logs, so they cover its conversions written to other
    # folders too.
    elsewhere = [
        entry
        for entry in local_log
        if "error" in entry and not any(_of_book(entry, k) for k in written)
    ]
    reported = {
        "folder": str(folder),
        "caveat": CAVEAT,
        "outputs": outputs,
        "books": books,
        "findings": [asdict(finding) for finding in _errors(elsewhere)],
    }
    text = json.dumps(reported, indent=1, ensure_ascii=False) + "\n"
    (folder / "report.json").write_text(text, encoding="utf-8")
    (folder / "report.md").write_text(markdown(reported), encoding="utf-8")
    return reported


def markdown(reported: dict[str, Any]) -> str:
    lines = [f"# pgnify report: {reported['folder']}", "", reported["caveat"], ""]
    if not reported["outputs"]:
        lines += ["No PGN file in the folder.", ""]
    for output in reported["outputs"]:
        lines += [f"## {_inline(output['file'])}", ""]
        if output["book"]:
            moved = "" if output["book_found"] else ", which is no longer where it was"
            lines += [
                f"From the book {_inline(output['book'])}{moved}. What the server's log shows "
                "for the book is under its own heading.",
                "",
            ]
        lines += ["| Game | Label | Start | Plies | Variations | Comments | Uncertain |"]
        lines += ["|---|---|---|---|---|---|---|"]
        for game in output["games"]:
            lines.append(
                f"| {game['game']} | {_cell(game['label'])} | {_cell(game['start'])} | "
                f"{game['plies']} | {game['variations']} | {game['comments']} | "
                f"{_cell(' '.join(game['uncertain']))} |"
            )
        lines.append("")
        layer = output.get("text_layer")
        for kind, heading in KINDS:
            found = [finding for finding in output["findings"] if finding["kind"] == kind]
            # Representation limitations are rare, and get a section only when there are some.
            if kind == "limitation" and not found:
                continue
            lower = [finding for finding in found if finding.get("basis")]
            found = [finding for finding in found if not finding.get("basis")]
            lines += [f"### {heading}", ""]
            if kind == "issue" and output["book_found"] and layer:
                if not layer["pages_with_text"]:
                    lines += [NO_TEXT_LAYER, ""]
                elif not layer["machine_read"]:
                    lines += [MACHINE_READING, ""]
            apart = f", apart from {len(lower)} of lower confidence below" if lower else ""
            lines += [_line(finding) for finding in found] or [f"None found{apart}."]
            lines.append("")
            if lower:
                lines += _lower_confidence(lower, layer)
        if output["images"]:
            lines += ["### Diagrams beside their positions", ""]
            lines += ["| Game | The book's diagram | The game's position |", "|---|---|---|"]
            for shown in output["images"]:
                diagram = f"![]({shown['book']})" if shown["book"] else "not found"
                lines.append(f"| {shown['game']} | {diagram} | ![]({shown['position']}) |")
            lines.append("")
        lines += ["### The model's own account, not verified", ""]
        if output["model_account"]:
            lines += [f"> {line}" if line else ">" for line in output["model_account"].splitlines()]
        else:
            lines.append(
                "The model gave no notes. That says nothing either way about whether the "
                "conversion is complete."
            )
        lines.append("")
    for book in reported["books"]:
        files = ", ".join(_inline(name) for name in book["files"])
        lines += [
            f"## {_inline(book['book'])}: what the server's log shows",
            "",
            "From every session's calls on this book in this folder. The diagrams read from it "
            f"are matched against the games of all its PGN files here, {files}: a diagram that "
            "a game reaches shows that one of these files has its position, not that any one "
            "conversion is complete.",
            "",
        ]
        lines += [f"- {name}: {_inline(value)}" for name, value in book["read"].items()] or [
            "The server's log holds no call on this book."
        ]
        lines += ["", "### Possible issues in the log, for a person to judge", ""]
        lines += [_line(finding) for finding in book["findings"]] or ["None found."]
        lines.append("")
        if "coverage" in book:
            lines += _coverage_lines(book["book"], book["coverage"], files)
    if reported["findings"]:
        lines += ["## Tool errors outside these PGN files", ""]
        lines += [_line(finding) for finding in reported["findings"]]
        lines.append("")
    return "\n".join(lines)


def _lower_confidence(found: list[dict[str, Any]], layer: dict[str, Any] | None) -> list[str]:
    """report.md's summary of comment text that a text layer that appears OCR-derived lacks: how
    many passages, in how many games, and examples from as many games as it shows."""
    games = sorted({finding["game"] for finding in found if finding["game"] is not None})
    # An example from each game first, then the rest in order.
    firsts = {finding["game"]: finding for finding in reversed(found)}
    examples = [firsts[game] for game in games][:EXAMPLES]
    examples += [finding for finding in found if finding not in examples][
        : EXAMPLES - len(examples)
    ]
    evidence = layer["evidence"] if layer else ""
    textless = layer["pages"] - layer["pages_with_text"] if layer else 0
    # A comment from a page with no text is compared with text that does not hold it.
    have = "has" if textless == 1 else "have"
    blank = (
        f" {counted(textless, 'page')} of the book's {layer['pages']} {have} no text at all, and "
        "a comment that holds what such a page prints is counted here too."
        if layer and textless
        else ""
    )
    return [
        "### Comment text against a text layer that appears OCR-derived: lower confidence",
        "",
        f"The book's text layer appears to be a machine reading of scanned pages: {evidence}. "
        "That is evidence of where its text comes from, not that the text is wrong. A comment "
        "copied faithfully from the printed page differs from such a layer wherever the layer "
        "misreads the page, so each passage counted here may be the layer's error rather than "
        "the comment's; the printed page decides. "
        f"{counted(len(found), 'comment passage')}, in {counted(len(games), 'game')} "
        f"({_numbers(games)}), {'is' if len(found) == 1 else 'are'} not word for word in the text "
        f"layer.{blank} "
        + (
            f"{len(examples)} of them, from {'different games' if len(games) > 1 else 'its game'}:"
            if len(examples) < len(found)
            else "They are:"
        ),
        "",
        *[_line(finding) for finding in sorted(examples, key=lambda f: f["game"] or 0)],
        "",
        f"All {len(found)} are in report.json, each with its basis.",
        "",
    ]


def _coverage(
    book: Path | None,
    games: Sequence[chess.pgn.Game],
    scope: str,
    pages: list[int] | None,
    layer_of: dict[Path, TextLayer],
) -> dict[str, Any]:
    """The book's text on the pages of the scope that no comment of the games holds, each
    possible omission of lower confidence where its pages' text appears to be a machine reading."""
    if book is None:
        return {"scope": scope, "book_found": False}
    comments = [
        text
        for game in games
        for node in nodes(game)
        for text in (node.starting_comment, node.comment)
        if text
    ]
    found = asdict(book_coverage(book, comments, pages))
    layer = layer_of.get(book) or text_layer(book)
    for omission in found["omissions"]:
        pages_of = range(omission["first_page"], omission["last_page"] + 1)
        machine_read = any(layer.machine_read_page(page) for page in pages_of)
        omission["basis"] = OCR_DERIVED if machine_read else None
    return {"scope": scope, "book_found": True, **found, "evidence": layer.evidence()}


def _coverage_lines(book: str, found: dict[str, Any], files: str) -> list[str]:
    """report.md's section on a book's possible omissions."""
    lines = [f"## {_inline(book)}: its text that no comment holds", ""]
    if not found["book_found"]:
        return [*lines, "The book is no longer where it was, so its text was not compared.", ""]
    pages = "every page" if found["scope"] == "all" else f"pages {_inline(found['scope'])}"
    # Where the pages named fall in the book, to check them against the part asked for.
    sections = "" if found["scope"] == "all" else "; ".join(map(_inline, found["sections"]))
    textless = found["textless"]
    held = (
        f" The comments hold {found['held']:,} of the {found['words']:,} words there."
        if len(textless) < len(found["pages"])
        else ""
    )
    lines += [
        f"Asked for with --coverage: the book's words on {pages}"
        + (f" ({sections})" if sections else "")
        + f" that no comment of {files} holds, compared word for word as comments are, in runs "
        f"of {SHORTEST} words or more.{held}",
        "",
    ]
    if textless:
        lines += [
            f"**Not assessed:** the pages without text, {_page_ranges(textless)}, "
            f"{len(textless):,} of the {len(found['pages']):,} asked for. They hold pictures or "
            "nothing, as a cover, a blank page or a scanned page without a text layer does, which "
            "give nothing to compare the comments with: whether the comments hold what those "
            "pages show is unknown, and their words are neither held nor missing here.",
            "",
        ]
    lines += [
        "These are possible omissions, for a person to judge. They show textual coverage only: "
        "words held may be at the wrong move or in the wrong game, and words left out may have "
        "been left out on purpose, such as the publisher's pages. Text of other parts of the "
        "book on the same pages shows here too, and on a scan, the text layer's misreadings.",
        "",
    ]
    ordinary = [omission for omission in found["omissions"] if not omission.get("basis")]
    lower = [omission for omission in found["omissions"] if omission.get("basis")]
    if ordinary or not lower:
        lines += ["### Possible omissions, for a person to judge", ""]
        lines += [_omission_line(omission) for omission in ordinary]
    if not found["omissions"]:
        if len(textless) == len(found["pages"]):
            lines.append("Not assessed: none of these pages has text.")
        else:
            lines.append("None found" + (" on the pages with text." if textless else "."))
    if lower:
        if ordinary:
            lines.append("")
        lines += [
            "### Possible omissions on pages whose text appears OCR-derived: lower confidence",
            "",
            "On these pages the text layer appears to be a machine reading of scanned pages "
            f"({found.get('evidence', '')}): a run listed here may be the layer's misreading, "
            "such as a diagram's labels read as words, rather than words the comments leave "
            "out. Each is listed, and each is of lower confidence; the printed page decides.",
            "",
            *[_omission_line(omission) for omission in lower],
        ]
    lines += [
        "",
        f"Not listed: {counted(found['shorter_runs'], 'shorter run')} of words no comment holds, "
        f"{found['shorter_words']:,} words, mostly headings, captions and labels; and "
        f"{found['furniture']:,} words of text the book repeats, such as navigation labels.",
        "",
    ]
    return lines


def _numbers(numbers: list[int]) -> str:
    """Numbers as "1, 3-5", consecutive ones as a range."""
    return ", ".join(
        str(first) if first == last else f"{first}-{last}" for first, last in ranges(numbers)
    )


def _omission_line(omission: dict[str, Any]) -> str:
    first, last = omission["first_page"], omission["last_page"]
    where = f"p. {first}" if first == last else f"pp. {first}-{last}"
    again = (
        ", a passage the book gives more often than the comments hold it"
        if omission["repeated"]
        else ""
    )
    return f"- {where}, {omission['words']} words{again}: «{_inline(omission['excerpt'])}»"


def _page_ranges(pages: list[int]) -> str:
    """Pages as "p. 5" or "pp. 5-10, 12", consecutive pages as a range."""
    runs: list[list[int]] = []
    for page in pages:
        if runs and page == runs[-1][-1] + 1:
            runs[-1].append(page)
        else:
            runs.append([page])
    named = ", ".join(f"{run[0]}" if len(run) == 1 else f"{run[0]}-{run[-1]}" for run in runs)
    return f"p. {named}" if len(pages) == 1 else f"pp. {named}"


def as_text(checked: dict[str, Any]) -> str:
    """check_file's result as plain text, for `pgnify check`."""
    lines = [f"{checked['file']}: {counted(len(checked['games']), 'game')}"]
    for kind, heading in KINDS:
        found = [finding for finding in checked["findings"] if finding["kind"] == kind]
        if kind == "limitation" and not found:
            continue
        lower = [finding for finding in found if finding.get("basis")]
        found = [finding for finding in found if not finding.get("basis")]
        apart = f", apart from {len(lower)} of lower confidence below" if lower else ""
        listed = [_line(finding) for finding in found] or [f"- none found{apart}"]
        lines += ["", f"{heading}:", *listed]
        if lower:
            layer = checked.get("text_layer") or {}
            lines += [
                "",
                f"Comment text against a text layer that appears OCR-derived, lower confidence "
                f"({layer.get('evidence', '')}): a passage here may be the layer's misreading "
                "rather than the comment's; the printed page decides.",
                *[_line(finding) for finding in lower],
            ]
    layer = checked.get("text_layer")
    if checked.get("book") and layer and not layer["pages_with_text"]:
        lines += ["", NO_TEXT_LAYER]
    return "\n".join([*lines, "", checked["caveat"]])


def counted(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _line(finding: dict[str, Any]) -> str:
    where = f"Game {finding['game']}: " if finding["game"] else ""
    return f"- {where}{_inline(finding['what'])}"


def _inline(text: object) -> str:
    """Text collapsed onto one line, so that text from a PGN file, the log or a file name cannot
    start a heading or a quotation in report.md."""
    return " ".join(str(text).split())


def _cell(text: object) -> str:
    return _inline(text).replace("|", "\\|")


def _summary(game: chess.pgn.Game, counts: dict[str, Any], index: int) -> dict[str, Any]:
    headers = game.headers
    label = " ".join(
        part for part in (headers.get("Event", "?"), headers.get("Round", "?")) if part != "?"
    )
    return {
        "game": index,
        "label": label or "?",
        "start": _start(headers),
        # The placement of a diagram that is no position, which the game keeps in a tag.
        "diagram": headers.get("Diagram"),
        "plies": counts["plies"],
        "variations": counts["variations"],
        "comments": counts["comments"],
        "uncertain": headers.get("Uncertain", "").split(),
    }


def _start(headers: chess.pgn.Headers) -> str:
    """The placement a game starts from, or "?" for a blank FEN tag."""
    if "FEN" not in headers:
        return INITIAL
    fen = headers["FEN"].split()
    return fen[0] if fen else "?"


def _readable(placement: str) -> bool:
    """Whether python-chess can set up a board from the placement."""
    try:
        chess.BaseBoard(placement)
    except ValueError:
        return False
    return True


def _positions(games: Sequence[chess.pgn.Game]) -> set[str]:
    """The placement of every position the games start from or reach, variations included. A
    game whose FEN tag is no position, a verified problem already, reaches none."""
    positions = set()
    for game in games:
        try:
            game.board()
        except ValueError:
            continue
        positions |= {node.board().board_fen() for node in nodes(game)}
    return positions


def _diagram_tag(
    headers: chess.pgn.Headers, index: int, readings: list[dict[str, Any]] | None
) -> list[Finding]:
    """What a game's Diagram tag holds: a diagram that is no position, a representation
    limitation where the diagram reader gave it as the placement or turned_placement of a
    picture of the book, and otherwise a possible issue, since nothing shows that the book
    prints it so; else a fault of the tag. readings None means no log to look in."""
    if "Diagram" not in headers:
        return []
    placement = headers["Diagram"]
    if not _readable(placement):
        return [Finding("problem", f"its Diagram tag {placement!r} is no placement", index)]
    if not (faults := problems(placement)):
        return [
            Finding(
                "issue",
                "its Diagram tag holds a position a game can start from: SetUp and FEN would "
                "show it",
                index,
            )
        ]
    if picture := _picture_read_as(placement, readings):
        return [
            Finding(
                "limitation",
                f"its Diagram tag keeps {picture}'s diagram, as the diagram reader gave it, which "
                f"is no position ({', '.join(faults)}): no game can start from it, so PGN "
                "readers show the game without it",
                index,
            )
        ]
    unread = ", and no diagram the reader read in this book has it" if readings is not None else ""
    return [
        Finding(
            "issue",
            f"its Diagram tag holds a placement that is no position ({', '.join(faults)}){unread}: "
            "compare it with the book's diagram",
            index,
        )
    ]


def _backed_fen(
    headers: chess.pgn.Headers, index: int, readings: list[dict[str, Any]] | None
) -> Finding | None:
    """A representation limitation, if the game's FEN tag is no position but keeps the placement
    or turned_placement the diagram reader gave for a picture of the book. A FEN tag that no
    reading backs stays the verified problem check_pgn finds."""
    placement = _start(headers)
    if placement == INITIAL or not _readable(placement) or not (faults := problems(placement)):
        return None
    if (picture := _picture_read_as(placement, readings)) is None:
        return None
    return Finding(
        "limitation",
        f"its FEN tag keeps {picture}'s diagram, as the diagram reader gave it, which is no "
        f"position ({', '.join(faults)}): PGN readers that need a legal position will not open "
        "the game, which a Diagram tag in place of SetUp and FEN avoids",
        index,
    )


def _picture_read_as(placement: str, readings: list[dict[str, Any]] | None) -> str | None:
    """The picture of the book that the diagram reader read as the placement, or whose
    turned_placement it is, if any."""
    for entry in readings or []:
        result = entry["result"]
        if placement in (result.get("placement"), result.get("turned_placement")):
            return _where(entry)
    return None


def _comment_issues(
    game: chess.pgn.Game, index: int, book: BookProse | None, machine_read: bool = False
) -> list[Finding]:
    """Comment text that no reading of the book's prose holds word for word, of lower confidence
    where the book's text layer appears to be a machine reading, and passages a game gives more
    often than the book does."""
    findings = []
    seen: Counter[str] = Counter()
    for node in nodes(game):
        for comment in (node.starting_comment, node.comment):
            # A line of a comment, such as a heading or a list item, is a sentence's end.
            for passage in (part for line in comment.split("\n") for part in passages(line)):
                for sentence in sentences(passage):
                    plain = bare(sentence)
                    if len(plain.split()) < 2:  # a label such as "HINT" is no passage
                        continue
                    seen[plain] += 1
                    if book is not None and not book.holds(plain):
                        quoted = shortened(sentence, QUOTED_WORDS)
                        findings.append(
                            Finding(
                                "issue",
                                f"comment text not word for word in the book: «{quoted}»",
                                index,
                                OCR_DERIVED if machine_read else None,
                            )
                        )
    for plain, count in seen.items():
        repeated = count > 1 and len(plain.split()) >= MIN_REPEATED_WORDS
        if repeated and (book is None or book.count(plain) < count):
            quoted = shortened(plain, QUOTED_WORDS)
            findings.append(
                Finding(
                    "issue", f"a passage given {count} times in its comments: «{quoted}»", index
                )
            )
    return findings


def _log(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    entries = []
    # Lines end only at "\n": the log keeps other line separators as they are, inside its JSON.
    for line in path.read_text(encoding="utf-8", errors="replace").split("\n"):
        if not line.strip():
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


def _doubtful_starts(entries: list[dict[str, Any]], games: list[dict[str, Any]]) -> list[Finding]:
    """The diagrams read from the book with doubts or problems that one of games, one PGN
    file's, starts from, each given with its game. A game that keeps the reading's placement or
    turned_placement unchanged already has that placement's problems as a representation
    limitation, so only doubts are said."""
    findings = []
    for entry in _readings(entries):
        result = entry["result"]
        if not result["ok"] or not (found := _match(result, games)):
            continue
        # The doubts and problems are those of the orientation the game starts from.
        game, orientation = found
        held = next(summary for summary in games if summary["game"] == game)
        exact = orientation["placement"] in (held["start"], held["diagram"])
        if said := _said({**orientation, "problems": []} if exact else orientation):
            findings.append(Finding("issue", f"{_where(entry)} was read with {said}", game))
    return findings


def _log_issues(
    entries: list[dict[str, Any]], games: list[dict[str, Any]], positions: set[str]
) -> list[Finding]:
    """What the server's log shows a person should look at, for one book. games are the games
    of every PGN file written from it, and positions the placements they start from or reach,
    in their moves or their variations."""
    findings = []
    readings = _readings(entries)
    read = {_picture(entry["arguments"]["image_path"]) for entry in readings}
    found = [(entry["page"], entry["on_page"]) for entry in readings if "on_page" in entry]
    for entry in readings:
        result, where = entry["result"], _where(entry)
        if not result["ok"]:
            findings.append(
                Finding("issue", f"the diagram reader read no board in {where}: {result['reason']}")
            )
            continue
        if said := _said(result):
            if _match(result, games) is None:
                findings.append(
                    Finding(
                        "issue",
                        f"{where} was read with {said}; no game in this book's PGN files starts "
                        "from its reading",
                    )
                )
        elif not positions.intersection(
            orientation["placement"] for orientation in _orientations(result)
        ):
            findings.append(
                Finding(
                    "issue",
                    f"{where} was read as {result['placement']}, a placement no game in this "
                    "book's PGN files starts from or reaches: a game may be missing, or a game "
                    "corrects the reading",
                )
            )
    for entry in entries:
        if entry["tool"] != "doc_images" or "result" not in entry:
            continue
        result = entry["result"]
        page_width, page_height = result["page_size"]
        for image in result["images"]:
            if _picture(image["path"]) in read or any(
                page == result["page"] and _overlap(image["box"], box) > 0.5 for page, box in found
            ):
                continue
            if min(image["width"], image["height"]) < MIN_DIAGRAM_SIDE:
                continue
            x0, y0, x1, y1 = image["box"]
            if (x1 - x0) * (y1 - y0) >= SCANNED_PAGE * page_width * page_height:
                continue
            findings.append(
                Finding(
                    "issue",
                    f"page {result['page']}'s picture {_picture(image['path'])}, {image['width']} "
                    f"by {image['height']} pixels, was extracted but never read: a diagram left "
                    "out, or not a diagram",
                )
            )
    saved: dict[str, bool] = {}
    for entry in entries:
        if entry["tool"] == "build_pgn" and entry["arguments"]["name"]:
            name = entry["arguments"]["name"]
            saved[name] = saved.get(name, False) or bool(entry.get("result", {}).get("saved"))
    for name, was_saved in saved.items():
        if not was_saved:
            findings.append(
                Finding(
                    "issue",
                    f"a game was built as {name!r} and never saved, as each build had errors",
                )
            )
    return findings + _errors(entries)


def _readings(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The log's entries of diagrams the reader answered for, a board or a reason why none. Each
    board read_diagram found on a page is an entry of its own, as if its part of the page's
    picture had been read, with where it is: which board of which page, and its box on it."""
    readings = []
    for entry in entries:
        if entry["tool"] != "read_diagram" or "result" not in entry:
            continue
        result = entry["result"]
        if "boards" not in result:
            readings.append(entry)
            continue
        for number, board in enumerate(result["boards"], start=1):
            kept = ("placement", "flipped", "board", "doubts", "problems")
            readings.append(
                {
                    **entry,
                    "arguments": {"image_path": result["path"], "box": board["board"]},
                    "result": {
                        "ok": True,
                        **{key: board[key] for key in kept},
                        # A log written before read_diagram gave turned_placement has none.
                        "turned_placement": board.get("turned_placement"),
                    },
                    "where": f"board {number} found on page {result['page']}",
                    "page": result["page"],
                    "on_page": board["box"],
                }
            )
    return readings


def _where(reading: dict[str, Any]) -> str:
    """Where a reading's diagram is: a board found on a page, or the picture read."""
    return reading.get("where") or _picture(reading["arguments"]["image_path"])


def _overlap(a: list[float], b: list[float]) -> float:
    """The two boxes' intersection over the smaller one's area."""
    width = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return width * height / smaller if smaller else 0.0


def _said(result: dict[str, Any]) -> str:
    """A reading's doubts and problems, in words, or "" when it has neither."""
    said = []
    if result["doubts"]:
        said.append("doubts on " + ", ".join(_doubt(doubt) for doubt in result["doubts"]))
    if result["problems"]:
        said.append("problems: " + ", ".join(result["problems"]))
    return "; ".join(said)


def _errors(entries: list[dict[str, Any]]) -> list[Finding]:
    """The tools' errors among the log's entries, each once, with how many times it came."""
    errors = Counter(f"{entry['tool']}: {entry['error']}" for entry in entries if "error" in entry)
    return [
        Finding(
            "issue", f"tool error{f', {count} times' if count > 1 else ''}: {error[:ERROR_SHOWN]}"
        )
        for error, count in errors.items()
    ]


def _doubt(doubt: dict[str, Any]) -> str:
    piece, second = doubt["piece"] or "empty", doubt["second"] or "empty"
    return f"{doubt['square']} ({piece} at {doubt['confidence']}, else {second})"


def _picture(path: str) -> str:
    """A picture's path from books/ onward, so that the paths doc_images returned and the paths
    read_diagram was given compare equal."""
    return path[path.index("books/") :] if "books/" in path else path


def _orientations(reading: dict[str, Any]) -> list[dict[str, Any]]:
    """The reading, and where it gives a turned_placement, the reading turned round to it: its
    doubts on the squares turned, and the problems of turned_placement."""
    turned = reading.get("turned_placement")
    if not turned:
        return [reading]
    doubts = [
        {**doubt, "square": chess.square_name(63 - chess.parse_square(doubt["square"]))}
        for doubt in reading["doubts"]
    ]
    return [
        reading,
        {**reading, "placement": turned, "doubts": doubts, "problems": problems(turned)},
    ]


def _match(
    reading: dict[str, Any], games: list[dict[str, Any]]
) -> tuple[int, dict[str, Any]] | None:
    """The game whose position, or whose Diagram tag, comes from a diagram's reading, if any, with
    the orientation of the reading it comes from."""
    orientations = _orientations(reading)
    fitting = [
        (game["game"], orientation)
        for game in games
        for orientation in orientations
        if orientation["placement"] in (game["start"], game.get("diagram"))
    ]
    fitting += [
        (game["game"], orientation)
        for game in games
        for orientation in orientations
        if _fits(game, orientation)
    ]
    return fitting[0] if fitting else None


def _fits(game: dict[str, Any], reading: dict[str, Any]) -> bool:
    """Whether a game starts from the reading's placement but for squares the reading doubts or
    the game marks uncertain, as the conversion instructions leave a doubtful square empty."""
    if game["start"] == INITIAL or not _readable(game["start"]):
        return False
    allowed = set(game["uncertain"]) | {doubt["square"] for doubt in reading["doubts"]}
    start, read = chess.BaseBoard(game["start"]), chess.BaseBoard(reading["placement"])
    differing = {
        chess.square_name(square)
        for square in chess.SQUARES
        if start.piece_at(square) != read.piece_at(square)
    }
    return differing <= allowed


def _read_summary(entries: list[dict[str, Any]]) -> dict[str, Any]:
    if not entries:
        return {}
    answered = [entry for entry in entries if "result" in entry]
    texts = [entry for entry in answered if entry["tool"] == "doc_text"]
    pages = sorted({page for entry in texts for page in entry["result"]["pages"]})
    by_ocr = [entry for entry in texts if entry["arguments"].get("ocr")]
    read_by_ocr = sorted({page for entry in by_ocr for page in entry["result"]["pages"]})
    summary = {"pages read": _pages(pages) or "none"}
    if read_by_ocr:
        summary["pages read by OCR"] = _pages(read_by_ocr)
    return summary | {
        "searches": sum(entry["tool"] == "doc_search" for entry in answered),
        "diagrams read": len(_readings(answered)),
        "games saved": len(
            {
                entry["arguments"]["name"]
                for entry in answered
                if entry["tool"] == "build_pgn" and entry["result"].get("saved")
            }
        ),
        "tool calls": len(entries),
    }


def _pages(pages: list[int]) -> str:
    return ", ".join(
        str(first) if first == last else f"{first}-{last}" for first, last in ranges(pages)
    )


def _images(
    folder: Path,
    pictures: list[Path],
    pgn: Path,
    entries: list[dict[str, Any]],
    games: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """For each game whose position is marked uncertain or was read with doubts, the picture its
    position was read from, beside a drawing of the position, saved in report-images/."""
    readings = [
        orientation
        for entry in _readings(entries)
        if entry["result"]["ok"]
        for orientation in _orientations(
            entry["result"]
            | {"image_path": entry["arguments"]["image_path"], "found": "on_page" in entry}
        )
    ]
    shown = []
    target = folder / "report-images" / pgn.relative_to(folder).with_suffix("")
    for game in games:
        # A diagram that is no position, kept in a Diagram tag, is drawn as the game's start.
        start = game.get("diagram") or game["start"]
        if start == INITIAL or not _readable(start):
            continue
        source = next(
            (reading for reading in readings if reading["placement"] == start), None
        ) or next((reading for reading in readings if _fits(game, reading)), None)
        doubtful = source is not None and bool(source["doubts"] or source["problems"])
        if not (game["uncertain"] or doubtful):
            continue
        target.mkdir(parents=True, exist_ok=True)
        position = target / f"game-{game['game']}-position.png"
        render_board(start, position)
        drawn: dict[str, Any] = {
            "game": game["game"],
            "position": position.relative_to(folder).as_posix(),
            "book": None,
        }
        # The log gives a picture's path from the folder the server kept it in.
        picture = next(
            (
                found
                for base in pictures
                if source and (found := base / source["image_path"]).is_file()
            ),
            None,
        )
        if source and picture:
            copied = target / f"game-{game['game']}-book{picture.suffix}"
            if source["found"]:
                _cut(picture, source["board"], copied)
            else:
                shutil.copyfile(picture, copied)
            drawn["book"] = copied.relative_to(folder).as_posix()
        shown.append(drawn)
    return shown


def _of_book(entry: dict[str, Any], key: str) -> bool:
    """Whether a log entry concerns the book whose folder is key: by the book it was logged
    with, or, for read_diagram, by the book folder its picture is in."""
    if entry["tool"] == "read_diagram" and "image_path" in entry["arguments"]:
        return f"/books/{key}/" in f"/{entry['arguments']['image_path']}"
    return entry.get("book", {}).get("key") == key


def _cut(picture: Path, box: list[int], target: Path) -> None:
    """Save the part of the picture box covers, in its pixels: a board found on a page."""
    whole = pymupdf.Pixmap(str(picture))
    part = pymupdf.IRect(box) & whole.irect
    cut = pymupdf.Pixmap(whole.colorspace, part, whole.alpha)
    cut.copy(whole, part)
    cut.set_origin(0, 0)
    cut.save(str(target))
