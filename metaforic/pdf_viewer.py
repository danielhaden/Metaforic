"""The PDF reading pane."""

import math
from bisect import bisect_right
from pathlib import Path

from PySide6.QtCore import QPointF, Signal
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView

ZOOM_STEP = 1.2
ZOOM_MIN = 0.1
ZOOM_MAX = 8.0


class PdfViewer(QPdfView):
    """A continuous-scroll PDF view that owns its document."""

    page_changed = Signal(int)  # zero-based page index
    zoom_changed = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.document = QPdfDocument(self)
        self.setDocument(self.document)
        self.setPageMode(QPdfView.PageMode.MultiPage)
        self.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.setPageSpacing(12)
        self.path: Path | None = None
        self._tops_key = None
        self._tops: list[int] = []

        self.pageNavigator().currentPageChanged.connect(self.page_changed)
        self.zoomFactorChanged.connect(self._emit_zoom)
        self.zoomModeChanged.connect(self._emit_zoom)

    def load(self, path: Path) -> str | None:
        """Open `path`, returning an error message, or None on success."""
        error = self.document.load(str(path))
        if error != QPdfDocument.Error.None_:
            self.path = None
            return _ERRORS.get(error, "The file could not be opened.")
        self.path = path
        return None

    @property
    def page_count(self) -> int:
        return self.document.pageCount()

    @property
    def current_page(self) -> int:
        return self.pageNavigator().currentPage()

    def title(self) -> str:
        meta = self.document.metaData(QPdfDocument.MetaDataField.Title)
        if meta:
            return str(meta)
        return self.path.stem if self.path else ""

    # Scroll position

    def page_tops(self) -> list[int]:
        """Where each page starts in scroll coordinates, plus where a page after
        the last would start.

        QPdfView doesn't expose its layout, so this repeats its arithmetic,
        rounding included: each page's size at screen resolution is rounded to
        whole pixels, then scaled for the zoom mode and rounded again.
        """
        margins = self.documentMargins()
        res = self.logicalDpiX() / 72
        mode = self.zoomMode()
        avail_w = self.viewport().width() - margins.left() - margins.right()
        avail_h = self.viewport().height() - margins.top() - margins.bottom()
        # Notes ask for this on every scroll step; it only changes with layout.
        key = (self.path, self.page_count, res, mode, self.zoomFactor(),
               avail_w, avail_h, margins.top(), self.pageSpacing())
        if key == self._tops_key:
            return self._tops

        tops = []
        y = margins.top()
        for page in range(self.page_count):
            size = self.document.pagePointSize(page)
            if mode == QPdfView.ZoomMode.Custom:
                height = _qround(size.height() * res * self.zoomFactor())
            else:
                w, h = _qround(size.width() * res), _qround(size.height() * res)
                factor = avail_w / w
                if mode == QPdfView.ZoomMode.FitInView:
                    factor = min(factor, avail_h / h)
                height = _qround(h * factor)
            tops.append(y)
            y += height + self.pageSpacing()
        tops.append(y)
        self._tops_key, self._tops = key, tops
        return tops

    def y_for(self, position: float) -> float:
        """Scroll coordinate of a point in the book.

        A point is pages from the top: 20.45 is 45% of the way down page 21.
        """
        tops = self.page_tops()
        if len(tops) < 2:
            return 0.0
        page = min(max(int(position), 0), len(tops) - 2)
        fraction = min(max(position - page, 0.0), 1.0)
        height = tops[page + 1] - tops[page] - self.pageSpacing()
        return tops[page] + fraction * height

    def position_at(self, y: float) -> float:
        """The point in the book at scroll coordinate `y`."""
        tops = self.page_tops()
        if len(tops) < 2:
            return 0.0
        page = min(max(bisect_right(tops, y) - 1, 0), len(tops) - 2)
        height = tops[page + 1] - tops[page] - self.pageSpacing()
        # The spacing below a page counts as that page's bottom edge.
        fraction = (y - tops[page]) / height
        return page + min(max(fraction, 0.0), 0.999)

    def position(self) -> float:
        return self.position_at(self.verticalScrollBar().value())

    def set_position(self, position: float) -> None:
        self.verticalScrollBar().setValue(round(self.y_for(position)))

    # Navigation

    def go_to(self, page: int) -> None:
        if not self.page_count:
            return
        page = max(0, min(page, self.page_count - 1))
        nav = self.pageNavigator()
        nav.jump(page, QPointF(), nav.currentZoom())

    def next_page(self) -> None:
        self.go_to(self.current_page + 1)

    def previous_page(self) -> None:
        self.go_to(self.current_page - 1)

    # Zoom

    def effective_zoom(self) -> float:
        """The zoom actually on screen; zoomFactor() stays put in the fit modes."""
        mode = self.zoomMode()
        if mode == QPdfView.ZoomMode.Custom or not self.page_count:
            return self.zoomFactor()
        # QPdfView sizes a page at zoom 1.0 as its point size at the screen's DPI.
        page = self.document.pagePointSize(self.current_page) * (self.logicalDpiX() / 72)
        margins = self.documentMargins()
        width = self.viewport().width() - margins.left() - margins.right()
        factor = width / page.width()
        if mode == QPdfView.ZoomMode.FitInView:
            height = self.viewport().height() - margins.top() - margins.bottom()
            factor = min(factor, height / page.height())
        return factor

    def zoom_in(self) -> None:
        self._set_custom_zoom(self.effective_zoom() * ZOOM_STEP)

    def zoom_out(self) -> None:
        self._set_custom_zoom(self.effective_zoom() / ZOOM_STEP)

    def actual_size(self) -> None:
        self._set_custom_zoom(1.0)

    def fit_width(self) -> None:
        self.setZoomMode(QPdfView.ZoomMode.FitToWidth)

    def fit_page(self) -> None:
        self.setZoomMode(QPdfView.ZoomMode.FitInView)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.zoomMode() != QPdfView.ZoomMode.Custom:
            self._emit_zoom()

    def _emit_zoom(self, *_) -> None:
        self.zoom_changed.emit(self.effective_zoom())

    def _set_custom_zoom(self, factor: float) -> None:
        self.setZoomMode(QPdfView.ZoomMode.Custom)
        self.setZoomFactor(max(ZOOM_MIN, min(factor, ZOOM_MAX)))


_ERRORS = {
    QPdfDocument.Error.FileNotFound: "The file was not found.",
    QPdfDocument.Error.InvalidFileFormat: "The file is not a valid PDF.",
    QPdfDocument.Error.IncorrectPassword: "The PDF is password-protected.",
    QPdfDocument.Error.UnsupportedSecurityScheme: "The PDF uses unsupported encryption.",
}


def _qround(x: float) -> int:
    """Qt's qRound: halves round away from zero (Python's round() goes to even)."""
    return math.floor(x + 0.5)
