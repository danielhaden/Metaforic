from pathlib import Path

import pytest
from PySide6.QtCore import QElapsedTimer, Qt
from PySide6.QtWidgets import QAbstractItemView

from metaforic import config
from metaforic.library import LibraryPanel, is_pdf, unused_name
from metaforic.main_window import MainWindow

STUDY = config.LIBRARY_DIR  # before the tests' own takes its place


@pytest.fixture
def shelf(tmp_path):
    root = tmp_path / "shelf"
    (root / "Geometry").mkdir(parents=True)
    (root / "Coxeter.pdf").write_bytes(b"%PDF-1.4\n")
    (root / "Whicher (1971)").write_bytes(b"%PDF-1.5\n")  # no extension
    (root / "notes.txt").write_text("not a book")
    (root / "Kuhlewind (1984)").write_bytes(b"plain bytes")
    (root / "Geometry" / "Veblen.pdf").write_bytes(b"%PDF-1.4\n")
    return root


def wait_for(app, condition, ms=3000):
    timer = QElapsedTimer()
    timer.start()
    while not condition() and timer.elapsed() < ms:
        app.processEvents()
    return condition()


def names(panel, parent=None):
    parent = parent if parent is not None else panel.tree.rootIndex()
    return sorted(
        panel.proxy.index(row, 0, parent).data()
        for row in range(panel.proxy.rowCount(parent))
    )


def test_is_pdf_checks_content_without_extension(shelf):
    assert is_pdf(shelf / "Coxeter.pdf")
    assert is_pdf(shelf / "Whicher (1971)")
    assert not is_pdf(shelf / "notes.txt")
    assert not is_pdf(shelf / "Kuhlewind (1984)")


def test_tree_lists_folders_and_pdfs_only(app, shelf):
    panel = LibraryPanel(shelf)
    assert wait_for(app, lambda: len(names(panel)) == 3)
    assert names(panel) == ["Coxeter.pdf", "Geometry", "Whicher (1971)"]


def test_clicking_a_pdf_chooses_it(app, shelf):
    panel = LibraryPanel(shelf)
    assert wait_for(app, lambda: len(names(panel)) == 3)
    chosen = []
    panel.book_chosen.connect(chosen.append)
    root = panel.tree.rootIndex()
    for row in range(panel.proxy.rowCount(root)):
        panel._on_activated(panel.proxy.index(row, 0, root))
    assert chosen == [shelf / "Coxeter.pdf", shelf / "Whicher (1971)"]


def test_window_switches_books_from_library(app, tmp_path):
    if not config.DEFAULT_BOOK.is_file():
        pytest.skip("default book not in ~/biblio")
    shelf = tmp_path / "shelf"
    shelf.mkdir()
    (shelf / "Locher-Ernst.pdf").symlink_to(config.DEFAULT_BOOK)
    config.remember_library_root(shelf)

    window = MainWindow()
    window.show()
    panel = window.library
    assert panel.root == shelf
    assert wait_for(app, lambda: names(panel) == ["Locher-Ernst.pdf"])
    panel._on_activated(panel.proxy.index(0, 0, panel.tree.rootIndex()))
    assert window.viewer.path == shelf / "Locher-Ernst.pdf"
    assert window.viewer.page_count > 0


def test_hamburger_menu_switches_between_panels(app):
    window = MainWindow()
    window.show()
    assert window.side_menu.actions() == [window.library_action, window.glossary_action,
                                          window.conjugator_action]
    assert window.side_pane.currentWidget() is window.library
    window.glossary_action.trigger()
    assert window.side_pane.isVisible()
    assert window.side_pane.currentWidget() is window.glossary
    assert not window.library_action.isChecked()
    window.glossary_action.trigger()  # the one showing: hides the pane
    assert not window.side_pane.isVisible()
    window.library_action.trigger()
    assert window.side_pane.isVisible()
    assert window.side_pane.currentWidget() is window.library


def menu_texts(menu):
    return [a.text() for a in menu.actions()]


def menu_action(menu, text):
    return next(a for a in menu.actions() if a.text() == text)


def test_unused_name_counts_up(tmp_path):
    assert unused_name(tmp_path) == "New Folder"
    (tmp_path / "New Folder").mkdir()
    (tmp_path / "New Folder 2").mkdir()
    assert unused_name(tmp_path) == "New Folder 3"


def test_new_folder_goes_where_right_clicked(app, shelf):
    panel = LibraryPanel(shelf)
    panel.resize(300, 400)
    panel.show()
    assert wait_for(app, lambda: len(names(panel)) == 3)
    root = panel.tree.rootIndex()
    rows = {panel.proxy.index(r, 0, root).data(): panel.proxy.index(r, 0, root)
            for r in range(panel.proxy.rowCount(root))}

    # On empty space: at the top of the library.
    blank = panel.tree.viewport().rect().bottomLeft()
    blank.setY(blank.y() - 2)
    assert menu_texts(panel.context_menu(blank)) == ["New Folder", "New Project"]
    panel.context_menu(blank).actions()[0].trigger()
    assert (shelf / "New Folder").is_dir()
    assert panel.tree.state() == QAbstractItemView.State.EditingState
    assert panel._path(panel.tree.currentIndex()) == shelf / "New Folder"

    # On a folder: inside it. On a book: beside it.
    panel.tree.closePersistentEditor(panel.tree.currentIndex())
    pos = panel.tree.visualRect(rows["Geometry"]).center()
    assert menu_texts(panel.context_menu(pos)) == ["New Folder", "New Project", "Rename Folder"]
    panel.context_menu(pos).actions()[0].trigger()
    assert (shelf / "Geometry" / "New Folder").is_dir()
    pos = panel.tree.visualRect(rows["Coxeter.pdf"]).center()
    assert menu_texts(panel.context_menu(pos)) == ["Open", "Open Beside", "", "New Folder",
                                                    "New Project"]
    menu_action(panel.context_menu(pos), "New Folder").trigger()
    assert (shelf / "New Folder 2").is_dir()


def test_folders_rename_but_books_dont(app, shelf):
    panel = LibraryPanel(shelf)
    assert wait_for(app, lambda: len(names(panel)) == 3)
    root = panel.tree.rootIndex()
    rows = {panel.proxy.index(r, 0, root).data(): panel.proxy.index(r, 0, root)
            for r in range(panel.proxy.rowCount(root))}
    assert not panel.proxy.flags(rows["Coxeter.pdf"]) & Qt.ItemFlag.ItemIsEditable
    assert panel.proxy.setData(rows["Geometry"], "Projective Geometry")
    assert (shelf / "Projective Geometry" / "Veblen.pdf").is_file()


def test_folder_holding_the_open_book_keeps_its_name(app, shelf):
    panel = LibraryPanel(shelf)
    panel.resize(300, 400)
    panel.show()
    panel.show_book(shelf / "Geometry" / "Veblen.pdf")
    assert wait_for(app, lambda: len(names(panel)) == 3)
    root = panel.tree.rootIndex()
    geometry = next(panel.proxy.index(r, 0, root) for r in range(panel.proxy.rowCount(root))
                    if panel.proxy.index(r, 0, root).data() == "Geometry")
    menu = panel.context_menu(panel.tree.visualRect(geometry).center())
    assert not menu_action(menu, "Rename Folder").isEnabled()


def test_library_defaults_to_study_folder():
    assert STUDY == Path.home() / "study"
    assert config.library_root() == config.LIBRARY_DIR


def test_file_menu_chooses_the_library_folder(app, shelf, monkeypatch):
    window = MainWindow()
    window.show()
    window.glossary_action.trigger()
    monkeypatch.setattr("metaforic.library.QFileDialog.getExistingDirectory",
                        lambda *args: str(shelf))
    file_menu = window.menuBar().actions()[0].menu()
    assert window.choose_library_action in file_menu.actions()
    window.choose_library_action.trigger()
    assert window.side_pane.currentWidget() is window.library
    assert window.library.root == shelf
    assert config.library_root() == shelf


def test_sidebar_folds_away_and_comes_back(app):
    window = MainWindow()
    window.resize(1400, 800)
    window.show()
    wait_for(app, lambda: False, 100)
    window.glossary_action.trigger()
    assert window.side_pane.currentWidget() is window.glossary
    assert window.sidebar_button.text() == "«"

    window.sidebar_button.click()
    assert window.side_pane.isHidden() and not window.sidebar_action.isChecked()
    assert window.sidebar_button.text() == "»"
    assert window.side_group.checkedAction() is None

    window.sidebar_action.trigger()  # back with the panel it had
    assert not window.side_pane.isHidden()
    assert window.side_pane.currentWidget() is window.glossary
    assert window.splitter.sizes()[0] >= 120

    # Dragged shut, it counts as folded away.
    window.splitter.moveSplitter(0, 1)
    window._on_splitter_moved()
    assert window.side_pane.isHidden() and window.sidebar_button.text() == "»"
    window.sidebar_button.click()
    assert window.splitter.sizes()[0] >= 120


def test_two_selected_books_open_side_by_side(app, shelf):
    from PySide6.QtCore import QItemSelectionModel
    panel = LibraryPanel(shelf)
    panel.resize(300, 400)
    panel.show()
    assert wait_for(app, lambda: len(names(panel)) == 3)
    root = panel.tree.rootIndex()
    rows = {panel.proxy.index(r, 0, root).data(): panel.proxy.index(r, 0, root)
            for r in range(panel.proxy.rowCount(root))}
    selection = panel.tree.selectionModel()
    for name in ("Whicher (1971)", "Coxeter.pdf"):
        selection.select(rows[name], QItemSelectionModel.SelectionFlag.Select
                         | QItemSelectionModel.SelectionFlag.Rows)
    assert panel.selected_books() == [shelf / "Coxeter.pdf", shelf / "Whicher (1971)"]
    pairs = []
    panel.pair_chosen.connect(lambda a, b: pairs.append((a, b)))
    menu = panel.context_menu(panel.tree.visualRect(rows["Whicher (1971)"]).center())
    assert menu_texts(menu)[0] == "Open “Coxeter” and “Whicher (1971)” Side by Side"
    menu.actions()[0].trigger()
    assert pairs == [(shelf / "Coxeter.pdf", shelf / "Whicher (1971)")]


def test_window_opens_a_pair_with_the_first_as_main(app, tmp_path):
    if not config.DEFAULT_BOOK.is_file():
        pytest.skip("default book not in ~/biblio")
    first, second = tmp_path / "Deutsch.pdf", tmp_path / "English.pdf"
    first.symlink_to(config.DEFAULT_BOOK)
    second.symlink_to(config.DEFAULT_BOOK)
    window = MainWindow()
    window.show()
    assert window.open_side_by_side(first, second)
    assert window.main.path == first and window.beside.path == second
    assert window.beside.isVisible() and window.active is window.main
