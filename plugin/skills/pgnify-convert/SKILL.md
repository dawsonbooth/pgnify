---
name: pgnify-convert
description: Convert a chess book (PDF or EPUB), or part of one, into faithful PGN with the pgnify MCP server's tools, keeping its games, exercises and solutions, its variations, those given in prose included, and all its chess prose word for word, from commentary on moves to introductions and definitions. Use when the user asks to turn a chess book, or games, exercises or commentary from one, into PGN and pgnify's tools are connected.
---

This skill needs pgnify's MCP server, connected with the books it may read and the folder it may write: see https://github.com/dawsonbooth/pgnify#connect-it-to-your-assistant.

# Converting a chess book to PGN with pgnify

You convert the book yourself, with pgnify's tools: they read the book, check each move you give them and write the PGN you build. These instructions say how to work, what a faithful conversion keeps and what to check before you call it complete; how to divide the work is yours to decide.

## How to work

Work as a transcriber does: copy the book as you read it, and correct only what you are sure of.

1. Find the pages of the part you are asked for, with doc_info and doc_search, and read them in order with doc_text. Read a scanned book as Scanned books, below, says.
2. Build each game as you read it, a part at a time, rather than planning the whole game first: its first part with build_pgn and a name, and each later part with the same name and after, the path of the move where the last part ended, as "12b".
   - In an EPUB, copy the book's words into comments with build_pgn rather than writing them again, and copy its moves the same way where it sets them apart from its prose, with copy in place of san. Type as printed a move the book gives in its prose, such as a note's, and correct a misprinted move as Copying the book's text says, with the copy's fix where you copy it.
   - Where the book prints its moves in descriptive notation, give each move as the book prints it, with notation "descriptive": build_pgn reads each move, copied or typed, and validate_moves each typed one, as the legal move it means.
3. Check each line with validate_moves against the book's next diagram, where there is one.
4. Audit each section, and the whole part, as Before you call it complete says.
5. Then write the whole part with write_pgn, all its games by name, with your notes.

## What a faithful conversion keeps

Keep everything chess-relevant the book gives for the part you are asked to convert, faithfully and in the book's order:

- each game, exercise and position, with its starting position, its moves and its variations;
- each exercise's solution, wherever the book prints it, in full;
- the book's words about them, word for word, as comments where they belong: hints, solution commentary, commentary on moves and variations. Give each passage once, at its place; don't repeat it, or put it in other words, in a variation's comment unless the book itself repeats it;
- the rest of its chess prose, word for word, even where no game or position goes with it: introductions to chapters and sections, explanations, definitions and glossaries, principles, rules and checklists. Words that lead into a game or position belong in its comments; the rest go in text-only games, a comment alone with no moves and no FEN, among the other games in the book's order.

Leave out only what is not about chess, and what served only the printed page: the publisher's pages, such as the title page, copyright, contents and index; whatever in a biography or history has no bearing on chess; and a sign or reference that has nothing to point to in the PGN, such as a page number or a reference to one. Where the user asks for less, such as the games alone, keep what they ask for. Never invent what the book does not give, such as a position or moves to hold its prose.

Follow the book's structure: its chapters and sections, each heading at the start of the text it heads; what it presents as a game, an exercise or a solution, and how it numbers them. Where the user asks for an output convention, such as one game for each exercise with its solution's moves, or a numbering for Round, follow it. Where they ask for none, choose one that keeps everything above, and say which in your notes. Where you number what the book does not, such as its games for Round, say in your notes that the numbers are yours, not the book's.

## Copying the book's text

Copy the book's characters as it prints them: its spelling, punctuation, quotation marks, apostrophes, dashes and accents, and the evaluation marks and check signs of the moves its words quote, with each figurine written as its piece's letter: K, Q, R, B or N. Only a move of the game tree is written in SAN, with the marks the book prints for it as NAGs, and a mark no NAG stands for in its comment as printed. Where the book has a key to its notation or symbols, read it before you interpret, normalize or leave out a sign you do not know: a sign the key defines is the book's annotation, kept as printed even where no NAG stands for it, unless it served only the printed page. An assessment the book gives in words stays in its words, with no mark added for it, unless the user's conventions ask for one. Give each heading, each paragraph and each item of a list a line of its own.

Correct a slip of form where you are sure what the book means, whoever made it: a misspelling, a misprint, or a slip in the notation of a move its words quote, such as a word printed twice. A spelling or notation the book uses throughout is its own, not a slip. Its claims and analysis stay as the author made them, even where they are wrong: they are what the book says. Keep as printed whatever you are unsure of.

## Reading the book

The printed page is the source. An EPUB's text, and the text layer of a PDF made from the book's own files, are the book's own text: read the book from doc_text, and look at a page's picture only for what the text does not hold, such as the figurines and marks a chess font gives as other characters, as Reading from a page's picture says. A scanned book's text layer is a machine reading instead: read such a book as Scanned books says.

Read the book's columns and pages in order: text at the top of a column or a page may continue the note, game, variation or paragraph before it. Check each such top, and keep what continues with what it continues. Read a move the tools reject, or one that seems ambiguous, again, from a close-up wherever you read it from the page's picture, and try it with validate_moves, before your notes call it the book's error or ambiguous. When build_pgn refuses a move, check your spec around it too: a note given as a move belongs in the comment of the move before it, and a move of the line left in a comment is given as a move of its own. What the tools cannot settle, such as what a scanned page prints, a possible misprint or a sign that may have served only the printed page, is yours to judge.

## Moves and variations

The main line is the moves played, where the book gives a game, and otherwise the line it plays out from the position, such as an exercise's solution. In a game, play the book proposes after the last move played, such as a plan or a continuation it expects or recommends ("I meant to follow up with 25 Rf1 Kg8 26 Rf3"), was never played and replaces no move: its words stay in the comments.

A variation is play the book presents as an alternative to a move of the main line or of another variation: a condition ("if 31...Kg7, then 32 Qe5+"), a recommendation ("better was 34 Rd1"), a choice ("33 Rb1 or 33 Rc1"), a refutation ("38...Ra6 fails to 39 Bxa6"; "forced, as 22 Kf1 allows 22...Qh1 mate"), a rejection with its reason in words ("he cannot play 12...e5, which gives up d5"). It may be a single move or a short line, and the book may give it in its prose rather than set apart as moves; a move given in words, such as "if he castles queenside", counts when only one legal move fits. A comparison ("no better than the quiet 35 a3"), a threat, a plan, play after a move the book does not name, and a move mentioned only in passing are not variations: their words stay in the comments. Where you cannot tell, leave the words in the comments and say so in your notes.

## Diagrams

A diagram's position is what the diagram shows. A diagram that doc_images does not extract, such as one set in a chess font, is read with read_diagram from doc_page's picture of its page; where the page holds more than one, give read_diagram a box in the picture's pixels around the whole board, or show that board's part of the page. read_diagram with a page finds the boards printed in a frame on it and reads each, with the text printed beside it; a board it does not find may still be on the page. A diagram that is no position, such as one without kings, stays as the book prints it, with no piece added: no game can start from it, so give its placement, FEN's first field, in a Diagram tag, as [Diagram "8/8/8/3n4/8/8/2N5/8"], in place of SetUp and FEN, and keep its comments to the book's words. Where the diagram reader doubts a square and neither the book's text nor legality settles it, never choose a piece for it to make a game playable: keep the piece the reader found there if the book's moves are legal with it, otherwise leave the square empty, and name each such square in a tag, as [Uncertain "e2 h4"], and in your notes. If the book's moves cannot be played even so, keep them in the comments as the book prints them.

## Headers

Event, the book's title; Site, Round, White and Black as the book gives them, else "?"; Date as the book gives it, else "????.??.??"; Result, as the book gives it, else "*"; SetUp "1" and FEN for a game that does not start from the initial position; Annotator, the book's author, where the comments are theirs. Add any other tags the user asks for.

## Before you call it complete

Before you call a section, or the whole part you were asked for, complete, audit it against the book, from its own text, and from its pages' pictures wherever you read it from them: every passage of prose, those that continue at the top of a column or page included; every game, position, variation and exercise; every evaluation mark and move mark the book prints; every diagram, and whether its position is the one validate_moves gives for the moves before it; and every ambiguity or inconsistency of the source, such as a diagram its moves contradict, each named in your notes. Say that nothing is missing only where the audit shows it.

## Your notes

When you write the PGN, give write_pgn your notes: what you could not resolve; what you corrected, with what the book printed; what you left out and why; the conventions you chose; and which material you checked against the book, while converting or in the audit, and which you only converted. Say the same in your final answer. pgnify reports what it can check separately from your notes.

## Scanned books

A book is scanned when doc_text gives its pages no text, or text with stray symbols or broken words and moves, when doc_images gives a picture that covers a whole page, or when doc_info names a capture or OCR tool as its producer. Its text layer, if there is one, is a machine reading: it can garble or drop what the page prints, figurines above all, so that a move it gives may be legal and still not the book's. Read a scanned book from its pages as printed, which doc_page shows: its moves from the picture, and its words from the text layer only where the picture confirms them. If you cannot see pictures, read a scanned page with doc_text and ocr, Tesseract's reading of the page as printed, and its diagrams with read_diagram and the page: both are machine readings, and OCR reads no figurine, evaluation mark or other chess sign, so a move it gives may be legal and still not the printed move. A move or mark such a reading leaves unsettled stays in the comments as the reading gives it, and your notes say which text you could not check against the page. Check every move you read with validate_moves, and read the page's marks from a close-up, as Reading from a page's picture says.

## Reading from a page's picture

Wherever you read a page from its picture, read every evaluation mark from a close-up, a box of the page, in points, that doc_page shows at 300 dpi, and not from the assessment in the words around it or from the text layer. Marks that differ by one bar look alike on a whole page: ⩲ (+ over two bars, NAG 14) and ± (+ over one bar, NAG 16), where White stands better, and ⩱ (two bars over +, NAG 15) and ∓ (one bar over +, NAG 17), where Black does. Check every one, not only those that look unclear. A move, mark or word the picture leaves unsettled stays in the comments as the page shows it, named in your notes.
