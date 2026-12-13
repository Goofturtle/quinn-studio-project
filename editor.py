"""Editable Paint-style workspace for Quinn.

Shapes, text, and freehand strokes are separate canvas objects. Imported AI
images are movable image objects, but their pixels are not vector-editable.
"""
import json
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QAction, QColor, QBrush, QImage, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QColorDialog, QFileDialog, QGraphicsEllipseItem,
    QGraphicsLineItem, QGraphicsPathItem, QGraphicsPixmapItem,
    QGraphicsRectItem, QGraphicsScene, QGraphicsTextItem, QGraphicsView,
    QInputDialog, QMainWindow, QMessageBox, QToolBar,
)


class EditorBridge(QObject):
    open_requested = Signal()
    design_requested = Signal(object)
    image_requested = Signal(str)
    message_requested = Signal(str)


bridge = EditorBridge()
_window = None


def open_editor():
    bridge.open_requested.emit()


def send_design(objects):
    bridge.design_requested.emit(objects)


def send_image(path):
    bridge.image_requested.emit(str(path))


def send_message(message):
    bridge.message_requested.emit(message)


class CanvasView(QGraphicsView):
    def __init__(self, scene, parent=None):
        super().__init__(scene, parent)
        self.tool = "select"
        self.color = QColor("#20243A")
        self.background = QColor("white")
        self.start = None
        self.preview = None
        self.path = None
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setBackgroundBrush(QBrush(QColor("#e9eaf0")))

    def set_tool(self, tool):
        self.tool = tool
        self.setDragMode(
            QGraphicsView.RubberBandDrag if tool == "select"
            else QGraphicsView.NoDrag
        )
        self.setCursor(Qt.ArrowCursor if tool == "select" else Qt.CrossCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.tool in ("pencil", "rect", "ellipse", "line"):
            self.start = self.mapToScene(event.position().toPoint())
            if self.tool == "pencil":
                self.path = QPainterPath(self.start)
                self.preview = QGraphicsPathItem(self.path)
                self.preview.setPen(QPen(self.color, 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            elif self.tool == "rect":
                self.preview = QGraphicsRectItem()
                self.preview.setPen(QPen(self.color, 3))
                self.preview.setBrush(Qt.NoBrush)
            elif self.tool == "ellipse":
                self.preview = QGraphicsEllipseItem()
                self.preview.setPen(QPen(self.color, 3))
                self.preview.setBrush(Qt.NoBrush)
            else:
                self.preview = QGraphicsLineItem()
                self.preview.setPen(QPen(self.color, 3, Qt.SolidLine, Qt.RoundCap))
            self.scene().addItem(self.preview)
            event.accept()
            return
        if event.button() == Qt.LeftButton and self.tool == "text":
            pos = self.mapToScene(event.position().toPoint())
            value, ok = QInputDialog.getText(self, "Add text", "Text:")
            if ok and value:
                item = QGraphicsTextItem(value)
                item.setDefaultTextColor(self.color)
                item.setTextInteractionFlags(Qt.TextEditorInteraction)
                item.setFlag(item.GraphicsItemFlag.ItemIsMovable, True)
                item.setFlag(item.GraphicsItemFlag.ItemIsSelectable, True)
                item.setPos(pos)
                self.scene().addItem(item)
            event.accept()
            return
        if event.button() == Qt.LeftButton and self.tool == "eraser":
            item = self.itemAt(event.position().toPoint())
            if item:
                self.scene().removeItem(item)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.preview is not None and self.start is not None:
            pos = self.mapToScene(event.position().toPoint())
            rect = QRectF(self.start, pos).normalized()
            if self.tool == "pencil":
                self.path.lineTo(pos)
                self.preview.setPath(self.path)
            elif self.tool == "rect":
                self.preview.setRect(rect)
            elif self.tool == "ellipse":
                self.preview.setRect(rect)
            elif self.tool == "line":
                self.preview.setLine(self.start.x(), self.start.y(), pos.x(), pos.y())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.preview is not None:
            self.preview.setFlag(self.preview.GraphicsItemFlag.ItemIsMovable, True)
            self.preview.setFlag(self.preview.GraphicsItemFlag.ItemIsSelectable, True)
            self.preview = None
            self.start = None
            self.path = None
            event.accept()
            return
        super().mouseReleaseEvent(event)


class EditorWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Quinn Studio")
        self.resize(1100, 760)
        self.scene = QGraphicsScene(self)
        self.scene.setSceneRect(0, 0, 1000, 650)
        self.view = CanvasView(self.scene, self)
        self.setCentralWidget(self.view)
        self.current_color = QColor("#20243A")
        self.history = []
        self.history_index = -1
        self._make_toolbar()
        self._remember()
        bridge.design_requested.connect(self.add_design)
        bridge.image_requested.connect(self.add_image)
        bridge.message_requested.connect(self.show_message)

    def _make_toolbar(self):
        bar = QToolBar("Tools", self)
        bar.setMovable(False)
        self.addToolBar(bar)
        tools = [
            ("Select", "select"), ("Pencil", "pencil"), ("Eraser", "eraser"),
            ("Rectangle", "rect"), ("Circle", "ellipse"), ("Line", "line"),
            ("Text", "text"),
        ]
        for label, tool in tools:
            action = QAction(label, self)
            action.triggered.connect(lambda checked=False, t=tool: self.choose_tool(t))
            bar.addAction(action)
        bar.addSeparator()
        color_action = QAction("Color", self)
        color_action.triggered.connect(self.choose_color)
        bar.addAction(color_action)
        undo = QAction("Undo", self)
        undo.setShortcut("Ctrl+Z")
        undo.triggered.connect(self.undo)
        bar.addAction(undo)
        redo = QAction("Redo", self)
        redo.setShortcut("Ctrl+Y")
        redo.triggered.connect(self.redo)
        bar.addAction(redo)
        save = QAction("Save project", self)
        save.setShortcut("Ctrl+S")
        save.triggered.connect(self.save_project)
        bar.addAction(save)
        load = QAction("Open project", self)
        load.triggered.connect(self.load_project)
        bar.addAction(load)
        export = QAction("Export PNG", self)
        export.triggered.connect(self.export_png)
        bar.addAction(export)
        clear = QAction("Clear", self)
        clear.triggered.connect(self.clear_canvas)
        bar.addAction(clear)

    def choose_tool(self, tool):
        self.view.set_tool(tool)
        self.statusBar().showMessage(f"Tool: {tool}")

    def choose_color(self):
        color = QColorDialog.getColor(self.current_color, self, "Choose drawing color")
        if color.isValid():
            self.current_color = color
            self.view.color = color

    def _remember(self):
        snapshot = self.serialize_scene()
        if self.history_index >= 0 and self.history[self.history_index] == snapshot:
            return
        self.history = self.history[:self.history_index + 1]
        self.history.append(snapshot)
        self.history_index = len(self.history) - 1
        self.history = self.history[-30:]
        self.history_index = len(self.history) - 1

    def undo(self):
        if self.history_index > 0:
            self.history_index -= 1
            self.restore_scene(self.history[self.history_index])

    def redo(self):
        if self.history_index < len(self.history) - 1:
            self.history_index += 1
            self.restore_scene(self.history[self.history_index])

    def add_shape(self, spec):
        kind = spec.get("type", "rect")
        x, y = float(spec.get("x", 100)), float(spec.get("y", 100))
        w, h = float(spec.get("width", 140)), float(spec.get("height", 80))
        color = QColor(str(spec.get("color", "#20243A")))
        pen = QPen(color, float(spec.get("stroke_width", 3)))
        if kind == "rect":
            item = QGraphicsRectItem(QRectF(x, y, w, h))
            item.setPen(pen)
            item.setBrush(Qt.NoBrush)
        elif kind == "ellipse":
            item = QGraphicsEllipseItem(QRectF(x, y, w, h))
            item.setPen(pen)
            item.setBrush(Qt.NoBrush)
        elif kind == "line":
            item = QGraphicsLineItem(x, y, x + w, y + h)
            item.setPen(pen)
        elif kind == "text":
            item = QGraphicsTextItem(str(spec.get("text", "Text")))
            item.setDefaultTextColor(color)
            item.setPos(x, y)
        else:
            return
        item.setFlag(item.GraphicsItemFlag.ItemIsMovable, True)
        item.setFlag(item.GraphicsItemFlag.ItemIsSelectable, True)
        self.scene.addItem(item)

    def add_design(self, objects):
        if not isinstance(objects, list):
            return
        for spec in objects[:100]:
            if isinstance(spec, dict):
                self.add_shape(spec)
        self._remember()
        self.show()
        self.raise_()
        self.activateWindow()
        self.statusBar().showMessage("AI design added — select and move individual objects.")

    def add_image(self, path):
        pixmap = QPixmap(path)
        if pixmap.isNull():
            self.show_message(f"Could not open image: {path}")
            return
        item = QGraphicsPixmapItem(pixmap)
        item._source_path = str(path)
        item.setScale(min(1.0, 650 / max(1, pixmap.height())))
        item.setFlag(item.GraphicsItemFlag.ItemIsMovable, True)
        item.setFlag(item.GraphicsItemFlag.ItemIsSelectable, True)
        self.scene.addItem(item)
        self._remember()
        self.show()
        self.raise_()
        self.activateWindow()
        self.statusBar().showMessage("Image inserted. You can move and resize it.")

    def show_message(self, message):
        self.statusBar().showMessage(message, 7000)

    def clear_canvas(self):
        self.scene.clear()
        self._remember()

    def serialize_scene(self):
        result = []
        for item in self.scene.items():
            spec = {"x": item.pos().x(), "y": item.pos().y()}
            if isinstance(item, QGraphicsRectItem):
                r = item.rect()
                spec.update(type="rect", x=r.x(), y=r.y(), width=r.width(), height=r.height(),
                            color=item.pen().color().name(), stroke_width=item.pen().widthF())
            elif isinstance(item, QGraphicsEllipseItem):
                r = item.rect()
                spec.update(type="ellipse", x=r.x(), y=r.y(), width=r.width(), height=r.height(),
                            color=item.pen().color().name(), stroke_width=item.pen().widthF())
            elif isinstance(item, QGraphicsLineItem):
                line = item.line()
                spec.update(type="line", x=line.x1(), y=line.y1(),
                            width=line.x2()-line.x1(), height=line.y2()-line.y1(),
                            color=item.pen().color().name(), stroke_width=item.pen().widthF())
            elif isinstance(item, QGraphicsTextItem):
                spec.update(type="text", text=item.toPlainText(),
                            color=item.defaultTextColor().name())
            elif isinstance(item, QGraphicsPixmapItem):
                # Preserve imported images in exported PNG; project saves image path if available.
                spec.update(type="image", path=getattr(item, "_source_path", ""),
                            scale=item.scale())
            elif isinstance(item, QGraphicsPathItem):
                # Freehand path serialization is intentionally deferred in this starter version.
                continue
            else:
                continue
            result.append(spec)
        return result

    def restore_scene(self, specs):
        self.scene.clear()
        for spec in specs:
            if spec.get("type") == "image":
                path = spec.get("path")
                if path and Path(path).exists():
                    self.add_image_no_history(path, spec.get("x", 0), spec.get("y", 0), spec.get("scale", 1))
            else:
                self.add_shape(spec)

    def add_image_no_history(self, path, x, y, scale):
        item = QGraphicsPixmapItem(QPixmap(path))
        item.setPos(x, y)
        item.setScale(scale)
        item.setFlag(item.GraphicsItemFlag.ItemIsMovable, True)
        item.setFlag(item.GraphicsItemFlag.ItemIsSelectable, True)
        item._source_path = path
        self.scene.addItem(item)

    def save_project(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save Quinn project", "", "Quinn project (*.json)")
        if not path:
            return
        data = {"canvas": [1000, 650], "objects": self.serialize_scene()}
        Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
        self.statusBar().showMessage(f"Saved: {path}", 5000)

    def load_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Quinn project", "", "Quinn project (*.json)")
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            self.restore_scene(data.get("objects", []))
            self.history = []
            self.history_index = -1
            self._remember()
        except Exception as exc:
            QMessageBox.warning(self, "Open failed", str(exc))

    def export_png(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export canvas", "quinn-design.png", "PNG image (*.png)")
        if not path:
            return
        image = QImage(1000, 650, QImage.Format_ARGB32)
        image.fill(Qt.white)
        painter = QPainter(image)
        self.scene.render(painter, QRectF(0, 0, 1000, 650), self.scene.sceneRect())
        painter.end()
        image.save(path)
        self.statusBar().showMessage(f"Exported: {path}", 5000)


class EditorManager(QObject):
    @__import__("PySide6.QtCore", fromlist=["Slot"]).Slot()
    def show_editor(self):
        global _window
        if _window is None:
            _window = EditorWindow()
        _window.show()
        _window.raise_()
        _window.activateWindow()


_manager = EditorManager()
bridge.open_requested.connect(_manager.show_editor)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    _manager.show_editor()
    sys.exit(app.exec())
