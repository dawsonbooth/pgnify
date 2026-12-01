"""The conversion instructions are one text, given word for word by the MCP prompt, the skill and
`pgnify instructions`."""

import re

import pytest
from support import ROOT

from pgnify import instructions

SKILL = ROOT / "plugin" / "skills" / "pgnify-convert" / "SKILL.md"


def test_the_skill_gives_the_instructions_word_for_word() -> None:
    skill = SKILL.read_text()
    assert skill.startswith("---\nname: pgnify-convert\ndescription: ")
    assert skill.endswith(instructions.text())


def test_the_instructions_leave_the_output_convention_to_the_user() -> None:
    assert "Where the user asks for an output convention" in instructions.text()


# Each rule a scanned book's validation showed a model needs: two-bar marks read as one-bar from
# a whole page; notes lost where they ran on at the top of a column; assessments in words made
# into marks; and a claim that nothing was missing when four paragraphs were.
@pytest.mark.parametrize(
    "rule",
    [
        "Wherever you read a page from its picture, read every evaluation mark from a close-up",
        "text at the top of a column or a page may continue",
        "assessment the book gives in words stays in its words",
        "or the whole part you were asked for, complete, audit it against the book",
        "which material you checked against the book, while converting or in the audit",
        "nothing is missing only where the audit shows it",
    ],
    ids=[
        "marks-from-close-ups",
        "column-continuations",
        "no-marks-from-words",
        "audit",
        "checked-apart-from-converted",
        "claims",
    ],
)
def test_the_instructions_keep_the_rules_a_scanned_books_validation_showed_were_needed(
    rule: str,
) -> None:
    assert rule in instructions.text()


# What the tools cannot settle, what the model corrects and what it leaves out are left to its
# judgement; what it is unsure of stays as printed.
@pytest.mark.parametrize(
    "rule",
    [
        "What the tools cannot settle, such as what a scanned page prints, a possible misprint or "
        "a sign that may have served only the printed page, is yours to judge",
        "Correct a slip of form where you are sure what the book means, whoever made it",
        "Its claims and analysis stay as the author made them",
        "what served only the printed page",
        "Keep as printed whatever you are unsure of",
        "what you corrected, with what the book printed",
    ],
    ids=[
        "tools-cannot-settle",
        "slips-of-form",
        "claims-as-made",
        "page-only",
        "unsure-as-printed",
        "noted",
    ],
)
def test_the_instructions_leave_corrections_and_omissions_to_judgement(rule: str) -> None:
    assert rule in instructions.text()


def test_the_instructions_read_a_born_digital_book_from_its_text_and_copy_its_words() -> None:
    text = instructions.text()
    assert "are the book's own text: read the book from doc_text" in text
    assert "look at a page's picture only for what the text does not hold" in text
    assert "In an EPUB, copy the book's words into comments with build_pgn" in text


# Models took the skill for a tool that converts, and followed the way of working only where it
# stood out: they gave their own SAN, typed notes and built each game in one call.
def test_the_instructions_begin_with_the_model_converting_and_the_way_to_work() -> None:
    text = instructions.text()
    assert text.split("\n\n")[1].startswith("You convert the book yourself, with pgnify's tools")
    assert text.split("\n## ")[1].startswith("How to work\n")


def test_the_instructions_direct_building_a_game_a_part_at_a_time() -> None:
    text = instructions.text()
    assert (
        "Build each game as you read it, a part at a time, rather than planning the whole game "
        "first" in text
    )
    assert "each later part with the same name and after" in text


# write_pgn writes the file with the games it is given, and a later write replaces it: written a
# section at a time, the file would keep only the last section.
def test_the_instructions_write_the_whole_part_at_the_end() -> None:
    assert "Then write the whole part with write_pgn, all its games by name" in instructions.text()


# A model told to type a move only where it could not copy one kept trying to copy moves out of a
# note's sentences.
def test_the_instructions_copy_the_moves_set_apart_and_type_those_in_prose() -> None:
    text = instructions.text()
    assert (
        "copy its moves the same way where it sets them apart from its prose, "
        "with copy in place of san" in text
    )
    assert "Type as printed a move the book gives in its prose, such as a note's" in text


# A model that gave a note as a move and left a move in a comment sent the game again and again at
# the refusals they caused, often unchanged.
def test_the_instructions_check_the_spec_around_a_refused_move() -> None:
    assert (
        "When build_pgn refuses a move, check your spec around it too: a note given as a move "
        "belongs in the comment of the move before it, and a move of the line left in a comment is "
        "given as a move of its own." in instructions.text()
    )


def test_the_instructions_give_descriptive_moves_to_the_tools_as_printed() -> None:
    assert (
        "Where the book prints its moves in descriptive notation, give each move as the book "
        'prints it, with notation "descriptive"' in instructions.text()
    )


def test_the_instructions_write_figurines_in_comments_as_letters() -> None:
    assert (
        "with each figurine written as its piece's letter: K, Q, R, B or N" in instructions.text()
    )


def test_a_request_puts_the_part_book_and_conventions_before_the_instructions() -> None:
    asked = instructions.request("pocket-primer.epub", "Chapter 1", "one game for each exercise")
    assert asked.startswith("Convert Chapter 1 of the book pocket-primer.epub into PGN")
    assert "Output conventions: one game for each exercise" in asked
    assert asked.endswith(instructions.text())


def test_each_section_the_instructions_point_to_is_there() -> None:
    text = instructions.text()
    headings = set(re.findall(r"^## (.+)$", text, re.MULTILINE))
    named = re.findall(r"\bas ([A-Z][^.,:;]*?)(?:, below,)? says", text)
    assert named
    assert set(named) <= headings
