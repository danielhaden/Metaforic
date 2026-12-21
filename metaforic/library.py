"""The library panel: a folder tree of books (PDFs and Markdown) and translation projects, for
switching between books."""

from pathlib import Path

from PySide6.QtCore import QDir, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QFileSystemModel,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from metaforic import config
from metaforic.journal import is_journal
from metaforic.project import NEW_PROJECT, Project, is_own_file, is_project, project_for
from metaforic.typeset import is_markdown

TREE_FONT_SCALE = 0.85  # a touch smaller than the system font, to fit long titles
NEW_FOLDER = "New Folder"
BOOK_FILES = "Books (*.pdf *.md *.markdown);;All files (*)"


def is_pdf(path: Path) -> bool:
    """By content, since some books in the library have no extension."""
    if path.suffix.lower() == ".pdf":
        return True
    if path.suffix:
        return False
    try:
        with path.open("rb") as f:
            return f.read(5) == b"%PDF-"
    except OSError:
        return False


def is_book(path: Path) -> bool:
    return is_markdown(path) or is_pdf(path)


class BookFilter(QSortFilterProxyModel):
    """Folders and books only, with projects in bold."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._checked: dict[str, bool] = {}
        self._projects: dict[str, bool] = {}

    def is_project(self, path: str) -> bool:
        if path not in self._projects:
            self._projects[path] = is_project(Path(path))
        return self._projects[path]

    def forget(self, path: Path) -> None:
        """Look again at whether a folder is a project."""
        self._projects.pop(str(path), None)

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:
        model: QFileSystemModel = self.sourceModel()
        index = model.index(row, 0, parent)
        if model.isDir(index):
            # A project's notes folder is the app's business, not a shelf,
            # and the journal has its own tab.
            return not (is_journal(model.filePath(index)) or model.fileName(index) == "notes"
                        and self.is_project(model.filePath(parent)))
        path = model.filePath(index)
        if path not in self._checked:
            self._checked[path] = is_book(Path(path))
        return self._checked[path] and not is_own_file(Path(path))

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if role in (Qt.ItemDataRole.FontRole, Qt.ItemDataRole.ToolTipRole):
            source = self.mapToSource(index)
            model = self.sourceModel()
            if model.isDir(source) and self.is_project(model.filePath(source)):
                if role == Qt.ItemDataRole.ToolTipRole:
                    return "Translation project"
                font = QFont(model.data(source, Qt.ItemDataRole.FontRole) or QFont())
                font.setBold(True)
                return font
        return super().data(index, role)

    def flags(self, index: QModelIndex):
        # Folders can be renamed in place; books can't, since their notes,
        # glossary, and text cache are kept under their names.
        flags = super().flags(index)
        if not self.sourceModel().isDir(self.mapToSource(index)):
            flags &= ~Qt.ItemFlag.ItemIsEditable
        return flags


def unused_name(folder: Path, name: str = NEW_FOLDER) -> str:
    """name, or "name 2", "name 3"… whichever isn't taken in folder."""
    candidate, n = name, 1
    while (folder / candidate).exists():
        n += 1
        candidate = f"{name} {n}"
    return candidate


class LibraryPanel(QWidget):
    book_chosen = Signal(Path)
    book_beside = Signal(Path)  # to read alongside the open one
    pair_chosen = Signal(Path, Path)  # two books to read side by side
    root_changed = Signal(Path)

    def __init__(self, root: Path, parent=None):
        super().__init__(parent)
        self.root: Path | None = None
        self._current: Path | None = None

        self.model = QFileSystemModel(self)
        self.model.setFilter(QDir.Filter.AllDirs | QDir.Filter.Files | QDir.Filter.NoDotAndDotDot)
        self.model.setReadOnly(False)  # for making and renaming folders
        self.proxy = BookFilter(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

        self.tree = QTreeView()
        self.tree.setModel(self.proxy)
        self.tree.setHeaderHidden(True)
        for column in range(1, self.model.columnCount()):
            self.tree.hideColumn(column)  # size, type, date
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        # ⌘- or shift-click a second book to open the two side by side.
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        # Names are edited only from the context menu, never by a stray click.
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(
            lambda pos: self.context_menu(pos).exec(self.tree.viewport().mapToGlobal(pos))
        )
        font = self.tree.font()
        font.setPointSizeF(font.pointSizeF() * TREE_FONT_SCALE)
        self.tree.setFont(font)
        self.tree.clicked.connect(self._on_activated)
        self.tree.activated.connect(self._on_activated)
        self.model.directoryLoaded.connect(lambda _: self._show_current())

        self.folder_label = QLabel()
        self.folder_label.setStyleSheet("font-weight: bold;")
        choose = QToolButton()
        choose.setText("…")
        choose.setToolTip("Choose Library Folder")
        choose.setAutoRaise(True)
        choose.clicked.connect(self.choose_root)

        header = QHBoxLayout()
        header.setContentsMargins(8, 6, 4, 2)
        header.addWidget(self.folder_label, 1)
        header.addWidget(choose)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(header)
        layout.addWidget(self.tree)

        self.set_root(root)

    def set_root(self, root: Path) -> None:
        self.root = root
        self.folder_label.setText(root.name or str(root))
        self.folder_label.setToolTip(str(root))
        source = self.model.setRootPath(str(root))
        self.tree.setRootIndex(self.proxy.mapFromSource(source))
        self._show_current()

    def choose_root(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose Library Folder", str(self.root))
        if folder:
            self.set_root(Path(folder))
            self.root_changed.emit(Path(folder))

    def show_book(self, path: Path) -> None:
        """Select the open book in the tree, once its folder has loaded."""
        self._current = path
        self._show_current()

    def _show_current(self) -> None:
        if self._current is None:
            return
        index = self.proxy.mapFromSource(self.model.index(str(self._current)))
        if index.isValid():
            self.tree.setCurrentIndex(index)
            self.tree.scrollTo(index)

    def context_menu(self, pos) -> QMenu:
        """The tree's right-click menu for the item at pos (viewport coordinates)."""
        index = self.tree.indexAt(pos)
        menu = QMenu(self)
        if index.isValid() and not self._is_dir(index):
            book = self._path(index)
            pair = self.selected_books()
            if len(pair) == 2 and book in pair:
                menu.addAction(f"Open “{pair[0].stem}” and “{pair[1].stem}” Side by Side",
                               lambda: self.pair_chosen.emit(*pair))
            menu.addAction("Open", lambda: self.book_chosen.emit(book))
            menu.addAction("Open Beside", lambda: self.book_beside.emit(book))
            menu.addSeparator()
        where = self._folder_for(index)
        menu.addAction("New Folder", lambda: self.new_folder(where))
        project = project_for(where / "_") if self.root is not None else None
        if project is None:
            menu.addAction("New Project", lambda: self.new_project(where))
        else:
            menu.addAction(f"Add Book to “{project.title}”…",
                           lambda: self.add_book(project))
        if index.isValid() and self._is_dir(index):
            folder = self._path(index)
            rename = menu.addAction("Rename Folder", lambda: self.tree.edit(index))
            if self._current is not None and self._current.is_relative_to(folder):
                rename.setEnabled(False)  # it holds the open book
                rename.setToolTip("Holds the open book")
        return menu

    def new_project(self, parent: Path) -> Path | None:
        """Make a project folder in parent and start editing its name."""
        return self.new_folder(parent, NEW_PROJECT, make=Project.create)

    def add_book(self, project: Project) -> Path | None:
        """Copy a book the user picks into the project, and open it."""
        start = config.DEFAULT_BOOK.parent if config.DEFAULT_BOOK.parent.is_dir() else Path.home()
        name, _ = QFileDialog.getOpenFileName(
            self, f"Add Book to {project.title}", str(start), BOOK_FILES
        )
        if not name:
            return None
        source = Path(name)
        if not is_book(source):
            QMessageBox.warning(self, "Not a Book", f"{source.name} isn't a PDF or Markdown file.")
            return None
        if source.is_relative_to(project.root):
            copy = source  # already in it
        else:
            copy = project.add_book(source)
        self.book_chosen.emit(copy)
        return copy

    def new_folder(self, parent: Path, name: str = NEW_FOLDER, make=None) -> Path | None:
        """Make a folder in parent and start editing its name; make, if
        given, fills the folder in before it's shown."""
        source_parent = self.model.index(str(parent))
        if make is not None:
            folder = parent / unused_name(parent, name)
            make(folder)
            self.proxy.forget(folder)
            source = self.model.index(str(folder))
            if not source.isValid():  # the model hasn't seen it yet
                self.model.fetchMore(source_parent)
                source = self.model.index(str(folder))
            self._select_and_rename(source_parent, source)
            return folder
        source = self.model.mkdir(source_parent, unused_name(parent, name))
        if not source.isValid():
            return None
        self._select_and_rename(source_parent, source)
        return Path(self.model.filePath(source))

    def _select_and_rename(self, source_parent: QModelIndex, source: QModelIndex) -> None:
        index = self.proxy.mapFromSource(source)
        self.tree.expand(self.proxy.mapFromSource(source_parent))
        self.tree.setCurrentIndex(index)
        self.tree.scrollTo(index)
        self.tree.edit(index)

    def _folder_for(self, index: QModelIndex) -> Path:
        """Where a new folder goes: in the folder clicked, beside the book
        clicked, or at the top when the click wasn't on an item."""
        if not index.isValid():
            return self.root
        path = self._path(index)
        return path if self._is_dir(index) else path.parent

    def _path(self, index: QModelIndex) -> Path:
        return Path(self.model.filePath(self.proxy.mapToSource(index)))

    def _is_dir(self, index: QModelIndex) -> bool:
        return self.model.isDir(self.proxy.mapToSource(index))

    def selected_books(self) -> list[Path]:
        """The selected books, top to bottom as the tree shows them."""
        indexes = [i for i in self.tree.selectionModel().selectedRows() if not self._is_dir(i)]
        indexes.sort(key=lambda i: self.tree.visualRect(i).top())
        return [self._path(i) for i in indexes]

    def _on_activated(self, index: QModelIndex) -> None:
        # A click that's adding to the selection only selects.
        modifiers = QApplication.keyboardModifiers()
        if modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
                        | Qt.KeyboardModifier.MetaModifier):
            return
        source = self.proxy.mapToSource(index)
        if self.model.isDir(source):
            return
        path = Path(self.model.filePath(source))
        if path != self._current:
            self.book_chosen.emit(path)
