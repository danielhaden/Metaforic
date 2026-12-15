"""The library panel: a folder tree of PDFs for switching between books."""

from pathlib import Path

from PySide6.QtCore import QDir, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFileSystemModel,
    QHBoxLayout,
    QLabel,
    QMenu,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

TREE_FONT_SCALE = 0.85  # a touch smaller than the system font, to fit long titles
NEW_FOLDER = "New Folder"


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


class PdfFilter(QSortFilterProxyModel):
    """Folders and PDFs only."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._checked: dict[str, bool] = {}

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:
        model: QFileSystemModel = self.sourceModel()
        index = model.index(row, 0, parent)
        if model.isDir(index):
            return True
        path = model.filePath(index)
        if path not in self._checked:
            self._checked[path] = is_pdf(Path(path))
        return self._checked[path]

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
    root_changed = Signal(Path)

    def __init__(self, root: Path, parent=None):
        super().__init__(parent)
        self.root: Path | None = None
        self._current: Path | None = None

        self.model = QFileSystemModel(self)
        self.model.setFilter(QDir.Filter.AllDirs | QDir.Filter.Files | QDir.Filter.NoDotAndDotDot)
        self.model.setReadOnly(False)  # for making and renaming folders
        self.proxy = PdfFilter(self)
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
        menu.addAction("New Folder", lambda: self.new_folder(self._folder_for(index)))
        if index.isValid() and self._is_dir(index):
            folder = self._path(index)
            rename = menu.addAction("Rename Folder", lambda: self.tree.edit(index))
            if self._current is not None and self._current.is_relative_to(folder):
                rename.setEnabled(False)  # it holds the open book
                rename.setToolTip("Holds the open book")
        return menu

    def new_folder(self, parent: Path) -> Path | None:
        """Make a folder in parent and start editing its name."""
        source_parent = self.model.index(str(parent))
        source = self.model.mkdir(source_parent, unused_name(parent))
        if not source.isValid():
            return None
        index = self.proxy.mapFromSource(source)
        self.tree.expand(self.proxy.mapFromSource(source_parent))
        self.tree.setCurrentIndex(index)
        self.tree.scrollTo(index)
        self.tree.edit(index)
        return Path(self.model.filePath(source))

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

    def _on_activated(self, index: QModelIndex) -> None:
        source = self.proxy.mapToSource(index)
        if self.model.isDir(source):
            return
        path = Path(self.model.filePath(source))
        if path != self._current:
            self.book_chosen.emit(path)
