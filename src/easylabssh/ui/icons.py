from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


ASSETS = Path(__file__).resolve().parents[1] / "assets" / "ui"
BUTTON_ICON_SIZE = QSize(26, 20)

# All sidebar and section glyphs share a 24-unit grid and the same stroke.
PATHS = {
    "add": "M5 12h14M12 5v14",
    "split": "M4 4h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1ZM12 4v16",
    "status": "M2 12h5l3-8 4 16 3-8h5",
    "files": "M2.5 7V5a1.5 1.5 0 0 1 1.5-1.5h5l2.5 3H20A1.5 1.5 0 0 1 21.5 8v10.5A1.5 1.5 0 0 1 20 20H4a1.5 1.5 0 0 1-1.5-1.5V7ZM3 9.5h18",
    "tasks": "M9 5H6A2 2 0 0 0 4 7v13a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1V7a2 2 0 0 0-2-2h-3M9 3h6v4H9ZM8.5 14l2.5 2.5 5-5",
    "settings": "M9.7 2.5h4.6l.5 2.6 2 .9 2.3-1.4 2.3 4-2.2 1.8v3.2l2.2 1.8-2.3 4-2.3-1.4-2 .9-.5 2.6H9.7l-.5-2.6-2-.9-2.3 1.4-2.3-4 2.2-1.8v-3.2L2.6 8.6l2.3-4L7.2 6l2-.9ZM15.3 12a3.3 3.3 0 1 1-6.6 0 3.3 3.3 0 1 1 6.6 0Z",
    "guide": "M12 6C9 4 6 3.5 2 4.5v14C6 17.5 9 18 12 20c3-2 6-2.5 10-1.5v-14C18 3.5 15 4 12 6Zm0 0v14",
    "cpu": "M5 5h14v14H5ZM9 9h6v6H9ZM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
    "memory": "M2 6h20v11H2ZM5 17v2m4-2v2m6-2v2m4-2v2M6 10v3m4-3v3m4-3v3m4-3v3",
    "devices": "M2 4h20v13H2ZM8 21h8m-4-4v4M6 8l3 2.5L6 13m6 0h5",
    "connect": "M5 13H3a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v2m8 4h2a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2h-6a2 2 0 0 1-2-2v-2M7 10l3 3-3 3m5 0h5",
    "sun": "M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0ZM12 1v3m0 16v3M1 12h3m16 0h3M4.2 4.2l2.1 2.1m11.4 11.4 2.1 2.1m-15.6 0 2.1-2.1M17.7 6.3l2.1-2.1",
    "moon": "M20.8 14.3A9.3 9.3 0 0 1 9.7 3.2a9.2 9.2 0 1 0 11.1 11.1Z",
}


def render_svg(data, width, height):
    pixmap = QPixmap(width * 2, height * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(data).render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return pixmap


def glyph(name, color="#c37150", size=20, *, padded=False):
    # Leave a little room between the stroke and the button caption.
    width = 31 if padded else 24
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} 24">'
           f'<path d="{PATHS[name]}" stroke="{color}" stroke-width="1.8" '
           'fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>')
    return render_svg(svg.encode(), round(size * width / 24), size)


def button_icon(name, colors):
    icon = QIcon(glyph(name, colors["secondary"], padded=True))
    icon.addPixmap(glyph(name, colors["accent"], padded=True), QIcon.Mode.Normal, QIcon.State.On)
    return icon
