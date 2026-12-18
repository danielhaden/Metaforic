"""Reading a page's words afresh, with macOS's own text recognition.

The text layer a scanned PDF carries is whatever OCR produced when it was
scanned, and on Projektive Geometrie that drops the umlauts ("beschaftigen",
"Urphinomene"). Apple's Vision framework, told to expect German, reads the
rendered page correctly: on-device, no API key. It is macOS-only, so this
module reports its absence rather than failing when it's reached for.

Adapted from Hermit's ocr module, going one level finer: selection needs a box
for every word, not just every line.
"""

from dataclasses import dataclass

from PySide6.QtCore import QBuffer, QIODevice, QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtPdf import QPdfDocument

# Vision reads a rendered page, so the render has to be legible. 1700px across
# is plenty for book type and takes about half a second a page.
RENDER_WIDTH = 1700
LANGUAGES = ["de-DE"]

try:  # macOS only
    import Quartz
    from Foundation import NSData, NSMakeRange
    from Vision import (
        VNImageRequestHandler,
        VNRecognizeTextRequest,
        VNRequestTextRecognitionLevelAccurate,
    )

    _ERROR = ""
except Exception as error:  # pragma: no cover - depends on the platform
    Quartz = None
    _ERROR = f"{type(error).__name__}: {error}"


@dataclass
class Word:
    text: str
    rect: tuple[float, float, float, float]  # x0, top, x1, bottom; page points
    line: int  # index of its line on the page, in reading order
    ends: bool = False  # last before a line break that was meant, as in verse

    def to_json(self) -> list:
        data = [self.text, [round(v, 2) for v in self.rect], self.line]
        return data + [True] if self.ends else data

    @classmethod
    def from_json(cls, data: list) -> "Word":
        text, rect, *rest = data
        return cls(text, tuple(rect), *rest)


def available() -> bool:
    return Quartz is not None


def describe() -> str:
    if available():
        return "Text recognition available (Apple Vision)"
    return "Text recognition needs macOS and the Vision framework" + (
        f" ({_ERROR})" if _ERROR else ""
    )


def _png_of(document: QPdfDocument, page: int, width: int) -> bytes:
    """Render a page onto white, as a PNG.

    A PDF that doesn't paint its own background renders transparent, which
    saves as black and gives Vision a blank page, so compose onto white first.
    """
    size = document.pagePointSize(page)
    height = round(width * size.height() / size.width()) if size.width() else width
    rendered = document.render(page, QSize(width, height))
    canvas = QImage(rendered.size(), QImage.Format.Format_RGB32)
    canvas.fill(Qt.GlobalColor.white)
    painter = QPainter(canvas)
    painter.drawImage(0, 0, rendered)
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    canvas.save(buffer, "PNG")
    return bytes(buffer.data())


def recognise_page(document: QPdfDocument, page: int) -> list[Word]:
    """The words on one page, in reading order, positioned in page points."""
    if not available():
        raise RuntimeError(describe())
    png = _png_of(document, page, RENDER_WIDTH)
    data = NSData.dataWithBytes_length_(png, len(png))
    source = Quartz.CGImageSourceCreateWithData(data, None)
    image = source and Quartz.CGImageSourceCreateImageAtIndex(source, 0, None)
    if image is None:
        return []

    request = VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(VNRequestTextRecognitionLevelAccurate)
    request.setRecognitionLanguages_(LANGUAGES)
    request.setUsesLanguageCorrection_(True)
    handler = VNImageRequestHandler.alloc().initWithCGImage_options_(image, {})
    handler.performRequests_error_([request], None)

    size = document.pagePointSize(page)

    def to_page(box) -> tuple[float, float, float, float]:
        # Vision: fractions of the image, origin bottom left, y growing up.
        x0 = box.origin.x * size.width()
        x1 = (box.origin.x + box.size.width) * size.width()
        top = (1.0 - box.origin.y - box.size.height) * size.height()
        bottom = (1.0 - box.origin.y) * size.height()
        return (x0, top, x1, bottom)

    lines = []
    for observation in request.results() or []:
        candidates = observation.topCandidates_(1)
        if candidates:
            lines.append((to_page(observation.boundingBox()), candidates[0]))
    lines.sort(key=lambda item: (round(item[0][1]), item[0][0]))

    words: list[Word] = []
    for index, (line_rect, candidate) in enumerate(lines):
        text = str(candidate.string())
        start = 0
        for token in text.split(" "):
            if token:
                box, _ = candidate.boundingBoxForRange_error_(NSMakeRange(start, len(token)), None)
                rect = to_page(box.boundingBox()) if box is not None else line_rect
                # Word boxes come back a little short; give them the line's height.
                words.append(Word(token, (rect[0], line_rect[1], rect[2], line_rect[3]), index))
            start += len(token) + 1
    return words
