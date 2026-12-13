"""Quinn desktop buddy. Keep this file separate from the drawing editor.

pip install PySide6
python buddy.py
"""
import math
import sys
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QMenu, QWidget

COLORS = {
    "idle": "#9AA5CE", "listening": "#2EC4B6", "thinking": "#FFBF69",
    "speaking": "#FF7A6B", "yield": "#B8F2E6", "muted": "#777782"
}
INK = QColor("#1F2233")


class Buddy(QWidget):
    def __init__(self):
        super().__init__()
        self.state, self.level = "idle", 0.0
        self.muted = False
        self._mouth = self._lean = 0.0
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.resize(190, 190)
        area = QApplication.primaryScreen().availableGeometry()
        self.move(area.right() - 210, area.bottom() - 210)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)
        self.timer.start(33)

    def paintEvent(self, _):
        now = time.monotonic()
        state = "muted" if self.muted else self.state
        level = max(0.0, min(self.level, 1.0))
        self._mouth += ((level if state == "speaking" else 0.0) - self._mouth) * 0.5
        self._lean += ((-10.0 if state == "yield" else 0.0) - self._lean) * 0.35

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.translate(95, 95)
        p.rotate(self._lean)

        if state == "listening":
            halo = QColor(COLORS[state])
            halo.setAlpha(80)
            p.setBrush(halo)
            p.drawEllipse(QPointF(0, 0), 70 + 20 * level, 70 + 20 * level)

        breathe = 2 * math.sin(now * 2)
        p.setBrush(QColor(COLORS[state]))
        p.drawEllipse(QPointF(0, 0), 64 - breathe, 62 + breathe)

        p.setBrush(INK)
        thinking = state == "thinking"
        look = 6 * math.sin(now * 3) if thinking else 0
        height = 2 if state == "muted" or now % 4 < 0.12 else (13 if state == "yield" else 10)
        for x in (-21, 21):
            p.drawEllipse(QPointF(x + look, -16 if thinking else -12), 7.5, height)

        if state == "yield":
            p.drawEllipse(QPointF(0, 20), 6, 7)
        elif self._mouth > 0.05:
            p.drawEllipse(QPointF(0, 21), 13, 3 + 14 * self._mouth)
        else:
            pen = QPen(INK, 4)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(-14, 8, 28, 18), 200 * 16, 140 * 16)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.windowHandle():
            self.windowHandle().startSystemMove()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        mute = menu.addAction("Unmute" if self.muted else "Mute")
        leave = menu.addAction("Quit")
        choice = menu.exec(event.globalPos())
        if choice == mute:
            self.muted = not self.muted
        elif choice == leave:
            QApplication.quit()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    buddy = Buddy()
    buddy.show()
    sys.exit(app.exec())
