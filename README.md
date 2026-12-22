# Metaforic

A desktop reader, translator and learning tool for German texts, built with
PySide6.

It reads PDFs and Markdown files: continuous scrolling, page navigation, zoom and
fit modes, a contents sidebar for PDFs that carry an outline, and it reopens
the last book where you left it. Every book keeps its own place, to the line,
and its zoom, whether you switch to another book or close the app; the place is
saved as you read, so it isn't lost if the app is stopped.

A Markdown file (`.md` or `.markdown`) is typeset as book pages when it's
opened, so notes, links, selection and word lookup work on it just as they do
on a PDF. Its words come from the file itself, with no text recognition. Lines
ended with two spaces, as in verse, stay together, and copy as lines. If
the file changes, it's laid out again the next time it's opened; notes and
links stay at the same place on the page, so a large edit can leave them beside
different text. The typeset pages can be rebuilt, and live with the book's
other files under `.metaforic/` in its project.

Drag across the page to select text, double-click to select a word, and
shift-click to extend; **Edit → Copy** (Ctrl+C) copies it. The text comes from
macOS's own text recognition (Vision, set to German), not the PDF's embedded
text layer, which on older scans loses umlauts. Pages are read in the
background as you reach them and cached in
`~/Library/Application Support/Metaforic/text/`, so each is read only once.
Copied text is reflowed: lines join into running text, words hyphenated across
a line break are rejoined, and indented or spaced lines start new paragraphs.

To highlight, select text and press H, or click **Highlight** in the toolbar,
whose arrow picks the color: yellow, green, blue or pink. Right-clicking a
selection offers the colors too, and right-clicking a highlight changes its
color or removes it. Highlights are saved at once, in the book's
`notes/<book id>/highlights.json` in a project, or under
`~/Library/Application Support/Metaforic/highlights/`; the PDF itself is never
changed.

Rest the pointer on a German word for about half a second and a card shows
its English translations from the offline Ding dictionary (TU Chemnitz).
Inflected words are traced back to forms Ding lists ("gegenseitigen" →
gegenseitig, "aufzusteigen" → aufsteigen), compounds Ding doesn't have fall
back to their last part, and a word hyphenated across a line is looked up
whole. Esc or moving away hides the card.

With speech set up (below), the card has speaker buttons that say the word
aloud, as written and, when it differs, in its dictionary form
("aufzusteigen", "aufsteigen"). Pressing P while the card is showing says the
word as written, which is handy when reaching for the card would make it go
away; anywhere else P types as usual.
Speech uses [Piper](https://github.com/OHF-Voice/piper1-gpl), a neural voice
that runs offline: the voice loads in about a second the first time, then each
word takes a fifth of a second, and is kept so it plays instantly next time.

Ding is GPL and isn't bundled. Download `de-en.txt.gz` from
<https://ftp.tu-chemnitz.de/pub/Local/urz/ding/de-en-devel/> into
`~/Library/Application Support/Metaforic/dictionaries/`; Metaforic indexes it
on the next launch (about a second), or run
`.venv/bin/python -m metaforic.dictionary build`.

The « button under ☰ folds the sidebar away and » brings it back
(**View → Show Sidebar**, Ctrl+⌘S); dragging its edge shut folds it too.

On the left, the ☰ menu holds **Library** (Ctrl+Shift+L), a folder tree of the
PDFs and Markdown files in `~/study`, where project folders will live (it's made on first run if
missing); click a book to switch to it. **File → Choose Library Folder…** or the
**…** button picks a different folder. Books are recognised by content, so PDFs without a
`.pdf` extension are listed too. A project's own `glossary.md` and
`conjugations.md` are not. Right-click in the tree for **New Folder**
(inside the folder clicked, beside the book clicked, or at the top) and
**Rename Folder**. Books themselves aren't renamed there, since their notes and
glossary are kept under their file names, and the folder holding the open book
keeps its name while it's open.

### Projects

A translation project is a folder in the library that holds its books and
everything made from them. Right-click in the tree and choose **New Project**,
name it, then right-click it and choose **Add Book to “…”** to copy a book in
(the original stays where it was). Projects show in bold.

```
Locher-Ernst Übersetzung/
  metaforic.json         the project's books, each with a fixed id
  Projektive Geometrie.pdf
  glossary.md            one glossary for every book in the project
  links.tsv              links between passages and places in its books
  conjugations.md        verb tables, filled in by hand
  learning.json          how the glossary's flashcards are going
  notes/<book id>/Notes.txt   each book's margin notes
  .metaforic/            recognised text; it can be rebuilt
```

### Reading two books together

To read a book beside another, such as a German original and its English
translation, right-click the second in the library and choose **Open Beside**
(or **File → Open Beside…**, Ctrl+Shift+O). Or select both in the library
(⌘-click the second) and right-click one for **Open … Side by Side**: the upper
one opens as the main book, the lower beside it. Each book has its own notes margin.
The toolbar, menus, and glossary follow whichever book you last clicked, whose
name is in bold above it; ✕ closes a book beside.

Up to three books can be read side by side. **Open Beside** puts a book to the
right of those already open; with three open, it takes the place of the
right-most. **File → Close Book Beside** closes the active one if it's beside,
or else the right-most. With three, the notes margins can be hidden to give the
pages more room (right-click a page, **Hide Notes Margin**). Following links,
and scrolling with Follow Links on, keep every book beside level with the one
you're reading.

Within a project, passages in two books can be linked: a German sentence and
its translation, say. Select the passage and press L (or right-click it and
choose **Start Link from Selection**); it stays outlined while you select the
matching passage in the other book and press L again (or right-click, **Link to
Selection**). Linked passages are underlined, with a ⇄ badge at the page's edge:
click the badge, or right-click the passage and choose **Follow Link**, to bring
the other end level with it, opening its book beside if need be and tinting the
passage for a moment. Right-click either to remove the link. Places without a
selection can be linked too: **Start Link Here**, then **Link to Here**. While **View → Follow Links While
Scrolling** is on, scrolling either book keeps the other level with it,
matching the places between links proportionally. A project's links are kept in
its `links.tsv`.

A book added to a project brings its existing notes, highlights, recognised text,
and glossary terms with it. A book put into a project folder by hand joins the
project the first time it's opened. Books outside any project keep their files
in `~/Library/Application Support/Metaforic/` as before.

The ☰ menu's **Glossary** (Ctrl+Shift+G) is a list of German terms: the
project's, shared by all its books, or for a book outside a project, that
book's own. Select a term and write its notes underneath, translations,
examples, whatever you're learning, in Markdown; they save as you type. **+**
adds a term, **−** or Delete removes the selected ones, double-clicking a term
renames it, and the filter searches terms and notes alike. Right-click a term
to go back to where it was first found, opening its book if it's another one in
the project.

Right-click a word on the page and choose **Add … to Glossary** to add it in
its dictionary form ("Leibe" → Leib); with a short phrase selected, the phrase
is offered too.

A glossary is one Markdown file, each term a `##` heading with its notes below
(headings inside notes are kept at `###` and below so they can't start a new
term). A project's is its `glossary.md`, which can be copied into another
project; a lone book's is in `~/Library/Application Support/Metaforic/glossaries/`.
Glossaries from before were tab-separated (`.tsv`); they're converted the first
time they're opened, their English becoming the notes, and the old file is
left as it was.

### Learn

Tabs at the top of the window switch between **Translate**, the books with
their notes and panels, and **Learn**, flashcards made from the open book's
glossary (its project's, for a book in a project). A card shows the German
term; press Space (or **Show Answer**) to see your notes for it, then → for
**Got It** or ← for **Missed It**. P says the term aloud, if speech is set up,
and Esc ends the session early.

Cards move through five boxes. Got It moves a card up a box, and it isn't due
again until a day (box 2), three days, a week, or two weeks (box 5) have
passed; Missed It sends it back to box 1, due every time, and brings it round
once more before the session ends. **Study Due** goes through the cards due
today, **Study All** through every one. Terms whose notes are still empty are
left out unless **Only terms with notes** is unticked. A project's record is
kept in its `learning.json`.

The ☰ menu's **Conjugator** (Ctrl+Shift+K) holds verb tables you fill in
yourself. Right-click a word on the page and choose **Send … to Conjugator**:
it's added exactly as written (without surrounding punctuation) and its empty
table opens. Pick a voice (Aktiv, Vorgangspassiv, Zustandspassiv) and fill in
any of its tenses, each with a field per person: Indikativ (Präsens,
Präteritum, Perfekt, Plusquamperfekt, Futur I and II), Konjunktiv I (Präsens,
Perfekt, Futur I and II), Konjunktiv II (Präteritum, Plusquamperfekt, Futur I
and II), and for the active voice the imperative and the infinitives and
participles. Each tense's heading counts the forms filled in; everything saves
as you type. **+** adds a verb, **−** removes one, and double-clicking a verb
renames it. A project's verbs are kept in its `conjugations.md`, a Markdown
file listing only the forms filled in, so it can be read or copied anywhere.

To the right of the PDF is a notes margin. Each note is pinned to a point on
a page and moves with it as you scroll, like a comment in the margin of a
ledger. Double-click in the margin beside any line to start a note there, or
press Ctrl+N (**Notes → Add Note**) to add one at the pointer. Notes too close
together to fit stack downward, with a leader line back to their point.
Clearing a note's text, or **Delete Note** in its context menu, removes it.
Scrolling over the margin scrolls the pages.

To give the pages more room, right-click the margin (or a note, or the page)
and choose **Hide Notes Margin**; right-click the page and choose **Show Notes
Margin** to bring it back, or use **Notes → Show Notes Margin** (Ctrl+Shift+N).
Each book's reader remembers its own choice, and Add Note brings the margin
back.

Notes save automatically to one plain text file per book: in a project,
`notes/<book id>/Notes.txt`, and otherwise
`~/Library/Application Support/Metaforic/notes/<book file name>.txt`. A
project book's notes folder is there so a book can later have several sets of
notes, each its own file; for now each book has one. Each note
starts with a marker line giving its page and how far down the page it sits:

```
--- p. 21, 45.0% ---
Urphänomene: the ordering comes before the measuring.
```

To find a word in the book you're reading, right-click a page and choose
**Search in Text…** (or press Ctrl+F). A bar opens above the pages; matches are
marked as you type, the current one in orange, with a count. Enter goes to the
next, Shift+Enter to the one before, and Esc closes the bar. Right-clicking on a
word starts with that word. With a passage selected, only the passage is
searched, until **Selection only** is unticked. The menu beside the box also
finds words starting with, or containing, what you type. A scan whose own text
is missing or has lost its umlauts is read with text recognition as you search:
the count grows as pages are read, and each page is only read once.

The **Search** tab at the top (Go → Search Library, Ctrl+Shift+F) finds a word
in every book in the library. Files are listed under their projects with how
many matches each has; open one to see every match in its sentence, and click a
match to go to it in the book, marked in orange with the page's others in
yellow until you click or press Esc. Capitals don't matter. The menu beside the
box matches the exact word, words starting with it, or words containing it, and
several words are found when they stand in a row. **Markdown only** leaves out
PDFs, for books kept as both. Notes and glossaries aren't searched.

Books are indexed by themselves: when the app starts, when Search is opened,
and when files are added to the library folder while it's running. Only new and
changed books are read, in the background. A PDF is read from the text inside
it; one with none, or whose umlauts an old scan lost, is read with text
recognition, about a second a page, carrying on at the next start if it's
interrupted. The line under the results says what isn't searchable yet. The
index is `~/Library/Application Support/Metaforic/search.sqlite`; it only copies
from the books, so it can be deleted and is made again.

The **Journal** tab (Go → Journal, Ctrl+Shift+J) is a page a day for what you
read and how meditation went. It opens on today, and moves on to the new day
after midnight unless you've chosen another day; the calendar (days with an
entry are underlined) and the list of entries take you to earlier ones, but not
ahead of today. Writing is kept as you go. Each day is a Markdown file named
for it, `2026-12-21.md`, in `~/study/Journal` (File → Choose Journal Folder…
to keep it elsewhere), and a day you write nothing on has no file. The folder
is marked by a `.journal` file, so the library and Search leave it alone.

The **Site** tab (Go → Site, Ctrl+Shift+W) shows a website made with
[Pollen](https://docs.racket-lang.org/pollen/) while it's being written: at first
`~/projects/steiner-parallel`, Steiner's works in German beside a translation;
**Choose Site Folder…** shows another. Opening the tab runs Pollen's own server
on the folder, for this computer only, and the page reloads by itself whenever a
source changes. If the site fails to build, the tab shows Pollen's message and
tries again after the next change. Links off the site open in your browser, as
does **Open in Browser** for the page showing. The server stops when the app
closes. Needs Racket and Pollen (`raco pkg install pollen`).

## Mac app

```bash
.venv/bin/python tools/make_app.py
```

makes `~/Applications/Metaforic.app` (give another folder to put it elsewhere),
with the app's icon and name. It holds no copy of the code: it runs this
checkout's `.venv`, so your changes show the next time you open it, and it only
needs making again if the checkout moves. Its output goes to
`~/Library/Logs/Metaforic.log`.

## Setup

Needs Python 3.12+ and macOS (for text recognition).

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
```

For speech, install Piper (GPL) and put a German voice, both its `.onnx` and
`.onnx.json`, from [piper-voices](https://huggingface.co/rhasspy/piper-voices/tree/main/de/de_DE)
in `~/Library/Application Support/Metaforic/voices/`. Metaforic uses
`de_DE-thorsten-high` if it's there, else the first voice it finds.

```bash
uv pip install --python .venv/bin/python -e ".[speech]"
```

## Run

```bash
.venv/bin/python -m metaforic            # reopens the last book
.venv/bin/python -m metaforic path/to.pdf
```

On first launch it opens `~/biblio/Projektive Geometrie - Louis Locher-Ernst.pdf`.

## Test

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest
```

## Layout

- `metaforic/app.py`: entry point
- `metaforic/main_window.py`: window, menus, toolbar, contents sidebar
- `metaforic/pdf_viewer.py`: the PDF pane (`QPdfView` subclass)
- `metaforic/glossary.py`, `glossary_panel.py`: the glossary, its terms and notes
- `metaforic/conjugation.py`, `conjugator_panel.py`: verb tables filled in by hand
- `metaforic/learning.py`, `learn_view.py`: flashcards from the glossary, in boxes
- `metaforic/find_bar.py`, `metaforic/finder.py`: finding a word in the open book
- `metaforic/search_text.py`, `search_index.py`, `search_view.py`: finding words, the
  library's index, and the Search tab
- `metaforic/resources/`: the app icon, the R of Rudolf Steiner's signature
  (`signature-r.png` is the cleaned-up R it's made from; `Metaforic.icns` is
  for a Mac app bundle)
- `metaforic/journal.py`, `metaforic/journal_view.py`: the Journal tab
- `metaforic/site_view.py`: the Site tab, running Pollen's server
- `metaforic/project.py`: project folders, and where each book's files are kept
- `metaforic/reader.py`: a reader, one book with its notes margin; the window has two
- `metaforic/links.py`: links between books, and following one book with another
- `metaforic/library.py`: the library folder tree
- `metaforic/ocr.py`: German text recognition with Apple Vision
- `metaforic/typeset.py`: Markdown files, laid out as pages with their words
- `metaforic/text_layer.py`: background reading, caching, and reflowing copied text
- `metaforic/dictionary.py`: the Ding index and word lookups
- `metaforic/lookup_card.py`: the hover card
- `metaforic/speech.py`: saying words aloud with Piper
- `metaforic/highlights.py`: highlighted passages and their file
- `metaforic/margin.py`: the notes margin and its note cards
- `metaforic/notes.py`: the notes file format
- `metaforic/config.py`: library paths and saved settings
