#!/usr/bin/env python3
"""
SnapScale Qt edition — the same tested image pipeline as snapscale.py,
with a modern Qt (PySide6) interface: true anti-aliased vector rendering,
squircle controls via QSS, a frameless window, native drag-and-drop.

Run:  python snapscale_qt.py [image-path]
"""

import colorsys
import json
import math
import os
import sys

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QCursor,
    QFont,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

import snapscale as core

Image = core.Image
THEMES = core.THEMES
RADIUS = 10  # the one corner radius used by every control, popup, and sheet


def load_settings_data():
    path = settings_path()
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def settings_path():
    if getattr(sys, "frozen", False):
        base = os.path.dirname(os.path.abspath(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "snapscale_settings.json")


def app_qss(t):
    return f"""
* {{ font-family: "Segoe UI"; font-size: 10pt; color: {t['text']}; }}
QMainWindow, QWidget {{ background: {t['panel']}; }}
QPushButton {{
    background: {t['panel2']}; border: 2px solid {t['line']}; border-radius: {RADIUS}px;
    padding: 6px 12px; min-height: 20px; text-align: center;
}}
QPushButton:hover {{ background: {t['hover']}; }}
QPushButton:pressed {{ background: {t['hover']}; }}
QPushButton[accent="true"], QPushButton[active="true"] {{
    background: {t['accent']}; color: #ffffff; border-color: {t['accent']}; font-weight: 600;
}}
QPushButton[accent="true"]:hover, QPushButton[active="true"]:hover {{ background: {t['accent_dark']}; }}
QPushButton:disabled {{ color: {t['muted']}; background: {t['trough']}; }}
QPushButton#winClose:hover {{ background: #e81123; color: #ffffff; }}
QLineEdit {{
    background: {t['inset']}; border: 2px solid {t['line']}; border-radius: {RADIUS}px;
    padding: 6px 10px; selection-background-color: {t['accent']};
}}
QLineEdit:focus {{ border-color: {t['accent']}; }}
QLineEdit:disabled {{ background: {t['trough']}; color: {t['muted']}; }}
QComboBox {{
    background: {t['inset']}; border: 2px solid {t['line']}; border-radius: {RADIUS}px;
    padding: 6px 10px; min-height: 22px; text-align: left;
}}
QComboBox:hover {{ border-color: {t['accent']}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox QAbstractItemView {{
    background: {t['panel']}; border: 2px solid {t['line']}; border-radius: 10px;
    outline: none; padding: 4px; selection-background-color: {t['accent']};
    selection-color: #ffffff;
}}
QComboBox QAbstractItemView::item {{ padding: 6px 10px; border-radius: 7px; min-height: 20px; }}
QSlider::groove:horizontal {{ height: 6px; background: {t['trough']}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {t['accent']}; border-radius: 3px; }}
QSlider::handle:horizontal {{
    width: 18px; height: 18px; margin: -6px 0; border-radius: 9px;
    background: #ffffff; border: 2px solid {t['line']};
}}
QSlider::handle:horizontal:disabled {{ background: {t['trough']}; }}
QRadioButton::indicator {{
    width: 16px; height: 16px; border-radius: 8px;
    border: 2px solid {t['line']}; background: {t['inset']};
}}
QRadioButton::indicator:checked {{
    background: {t['accent']}; border-color: {t['accent']};
}}
QRadioButton::indicator:disabled {{ background: {t['trough']}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
    background: {t['scroll_thumb']}; border-radius: 5px; min-height: 24px; min-width: 24px;
}}
QScrollBar::handle:hover {{ background: {t['muted']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; background: transparent; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QLabel[section="true"] {{ font-size: 9pt; font-weight: 600; color: {t['muted']}; }}
QLabel[muted="true"] {{ color: {t['muted']}; }}
QLabel[title="true"] {{ font-size: 15pt; font-weight: 700; }}
QFrame[card="true"] {{ background: {t['card']}; border: 2px solid {t['line']}; border-radius: {RADIUS}px; }}
QMessageBox {{ background: {t['panel']}; }}
"""


class TitleBar(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self._win = window
        self._drag = None
        self.setFixedHeight(54)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag = event.globalPosition().toPoint() - self._win.pos()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag is not None and event.buttons() & Qt.LeftButton:
            self._win.move(event.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, event):
        self._drag = None

    def mouseDoubleClickEvent(self, event):
        self._win._toggle_maximize()


class PreviewCanvas(QWidget):
    """Anti-aliased preview: smooth pixmap scaling, pan, crop drag, wheel."""

    def __init__(self, window):
        super().__init__(window)
        self._win = window
        self.setMinimumSize(200, 200)
        self._pixmap = None
        self._draw_rect = QRectF()
        self._pan = QPointF(0, 0)
        self._pan_start = None
        self._crop_start = None
        self._crop_now = None

    def set_pixmap(self, pixmap):
        self._pixmap = pixmap
        self.update()

    def reset_view(self):
        self._pan = QPointF(0, 0)
        self._crop_now = None

    def _image_rect(self):
        if self._pixmap is None or self._pixmap.isNull():
            return QRectF()
        avail_w = max(1, self.width() - 32)
        avail_h = max(1, self.height() - 32)
        scale = min(avail_w / self._pixmap.width(), avail_h / self._pixmap.height()) * self._win.zoom
        dw = max(1, self._pixmap.width() * scale)
        dh = max(1, self._pixmap.height() * scale)
        x = (self.width() - dw) / 2 + self._pan.x()
        y = (self.height() - dh) / 2 + self._pan.y()
        return QRectF(x, y, dw, dh)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        t = THEMES[self._win.theme_name]
        painter.fillRect(self.rect(), QColor(t["preview_bg"]))
        if self._pixmap is not None and not self._pixmap.isNull():
            rect = self._image_rect()
            self._draw_rect = rect
            painter.drawPixmap(rect, self._pixmap, QRectF(self._pixmap.rect()))
            painter.setPen(QPen(QColor("#9aa5b5"), 1))
            painter.drawRect(rect)
            if self._win.crop_frac is not None:
                painter.setPen(QPen(QColor(t["accent"]), 2))
                painter.drawRect(rect)
            if self._crop_now is not None:
                painter.setPen(QPen(QColor(t["accent"]), 2))
                painter.setBrush(QColor(t["accent"]))
                painter.drawRect(self._crop_now)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or self._pixmap is None:
            return
        if self._win.crop_mode:
            self._crop_start = event.position()
            self._crop_now = QRectF(event.position(), event.position())
        else:
            self._pan_start = (event.position(), QPointF(self._pan))
        event.accept()

    def mouseMoveEvent(self, event):
        if self._crop_start is not None:
            self._crop_now = QRectF(self._crop_start, event.position()).normalized()
            self.update()
        elif self._pan_start is not None:
            start_pos, start_pan = self._pan_start
            self._pan = start_pan + (event.position() - start_pos)
            self.update()

    def mouseReleaseEvent(self, event):
        if self._crop_start is not None and self._crop_now is not None:
            rect = self._draw_rect
            if rect.width() > 4 and rect.height() > 4:
                x0 = core.clamp((self._crop_now.left() - rect.left()) / rect.width(), 0.0, 1.0)
                y0 = core.clamp((self._crop_now.top() - rect.top()) / rect.height(), 0.0, 1.0)
                x1 = core.clamp((self._crop_now.right() - rect.left()) / rect.width(), 0.0, 1.0)
                y1 = core.clamp((self._crop_now.bottom() - rect.top()) / rect.height(), 0.0, 1.0)
                rel = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
                if rel[2] - rel[0] > 0.01 and rel[3] - rel[1] > 0.01:
                    self._win.crop_frac = core.compose_crop(self._win.crop_frac, rel)
                    self._win._stage_cache = None
                    self._win._set_crop_mode(False)
                    self._win.set_status("Cropped. Clear crop in the sidebar to undo.")
                    self._win.schedule_render(30)
            self._crop_start = None
            self._crop_now = None
            self.update()
        self._pan_start = None

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta == 0:
            delta = event.pixelDelta().y() * 8
        if event.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier):
            self._win.on_zoom_wheel(delta)
        else:
            self._win.on_wheel_resize(delta)
        event.accept()


class BloomWheel(QWidget):
    """Painted bloom color wheel with arc brightness slider (anti-aliased)."""

    CW, CH = 340, 300
    CX, CY = 170, 150
    R = 128
    ARC_R = 148

    def __init__(self, dialog):
        super().__init__(dialog)
        self._dlg = dialog
        self.setFixedSize(self.CW, self.CH)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        dlg = self._dlg
        rgb = dlg._rgb255()
        pastel = QColor(int(rgb[0] * 0.25 + 255 * 0.75), int(rgb[1] * 0.25 + 255 * 0.75),
                        int(rgb[2] * 0.25 + 255 * 0.75))
        pen = QPen(pastel, 14)
        p.setPen(pen)
        p.drawEllipse(QPointF(self.CX, self.CY), 133, 133)
        # smooth hue disc: conic gradient (hue clockwise from top) faded to
        # white at the center by a radial saturation overlay.
        disc = QRectF(self.CX - self.R, self.CY - self.R, 2 * self.R, 2 * self.R)
        conic = QConicalGradient(QPointF(self.CX, self.CY), -90)
        for i in range(13):
            conic.setColorAt(i / 12, QColor.fromHsvF((i / 12) % 1.0, 1.0, 1.0))
        p.setPen(Qt.NoPen)
        p.setBrush(conic)
        p.drawEllipse(disc)
        radial = QRadialGradient(QPointF(self.CX, self.CY), self.R)
        radial.setColorAt(0.0, QColor(255, 255, 255, 255))
        radial.setColorAt(0.55, QColor(255, 255, 255, 120))
        radial.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(radial)
        p.drawEllipse(disc)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(core.THEMES[dlg.theme]["line"]), 1))
        p.drawEllipse(disc)
        # brightness arc (left, top = bright)
        for adeg in range(230, 129, -3):
            vseg = core.clamp((adeg - 130) / 100.0, 0.05, 1.0)
            col = QColor.fromHsvF(dlg._h, max(dlg._s, 0.45), vseg)
            a1 = math.radians(adeg)
            a2 = math.radians(adeg - 3)
            p.setPen(QPen(col, 9))
            p.drawLine(QPointF(self.CX + self.ARC_R * math.cos(a1), self.CY + self.ARC_R * math.sin(a1)),
                       QPointF(self.CX + self.ARC_R * math.cos(a2), self.CY + self.ARC_R * math.sin(a2)))
        adeg = math.radians(130 + 100 * dlg._v)
        ax = self.CX + self.ARC_R * math.cos(adeg)
        ay = self.CY + self.ARC_R * math.sin(adeg)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 60))
        p.drawEllipse(QPointF(ax + 1, ay + 2), 9, 9)
        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(QColor(core.THEMES[dlg.theme]["line"]), 1))
        p.drawEllipse(QPointF(ax, ay), 9, 9)
        # center disc = current color
        p.setBrush(QColor(*rgb))
        p.setPen(QPen(QColor("#ffffff"), 3))
        p.drawEllipse(QPointF(self.CX, self.CY), 24, 24)
        # selection marker
        if dlg._s * self.R > 26:
            ang = dlg._h * 2 * math.pi - math.pi / 2
            mx = self.CX + dlg._s * self.R * math.cos(ang)
            my = self.CY + dlg._s * self.R * math.sin(ang)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.drawEllipse(QPointF(mx, my), 10, 10)
            p.setBrush(QColor(*rgb))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(mx, my), 3, 3)
        p.end()

    def mousePressEvent(self, event):
        self._apply(event.position())
        event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self._apply(event.position())

    def _apply(self, pos):
        dx = pos.x() - self.CX
        dy = pos.y() - self.CY
        dist = math.hypot(dx, dy)
        if abs(dist - self.ARC_R) <= 16:
            ang = math.degrees(math.atan2(dy, dx)) % 360
            if 130 <= ang <= 230:
                self._dlg._set_hsv(v=core.clamp((ang - 130) / 100.0, 0.0, 1.0))
                return
        hue = (math.degrees(math.atan2(dx, -dy)) % 360) / 360.0
        self._dlg._set_hsv(h=hue, s=core.clamp(dist / self.R, 0.0, 1.0))


class ColorPickerDialog(QDialog):
    PRESETS = ["#2563eb", "#16a34a", "#f59e0b", "#ef4444",
               "#8b5cf6", "#06b6d4", "#111827", "#ffffff"]

    def __init__(self, parent, rgb, title, theme="light", close_pixmap=None):
        super().__init__(parent)
        self.theme = theme
        self.result = None
        r, g, b = (core.clamp(int(c), 0, 255) / 255 for c in rgb[:3])
        self._h, self._s, self._v = colorsys.rgb_to_hsv(r, g, b)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        t = THEMES[theme]
        outer = QWidget(self)
        outer.setStyleSheet(
            f"background: {t['panel']}; border: 2px solid {t['line']}; border-radius: {RADIUS}px;")
        outer_layout = QVBoxLayout(outer)
        outer_layout.setContentsMargins(18, 12, 18, 16)
        outer_layout.setSpacing(8)
        header = QHBoxLayout()
        title_lbl = QLabel("Color Picker")
        title_lbl.setStyleSheet(f"font-size: 15pt; font-weight: 700; color: {t['text']}; background: transparent;")
        header.addWidget(title_lbl)
        header.addStretch(1)
        close_btn = QPushButton()
        close_btn.setObjectName("winClose")  # same close affordance as the main window
        if close_pixmap is not None:
            close_btn.setIcon(QIcon(close_pixmap))
            close_btn.setIconSize(close_btn.iconSize() if not close_pixmap.isNull() else close_btn.iconSize())
            from PySide6.QtCore import QSize
            close_btn.setIconSize(QSize(16, 16))
        else:
            close_btn.setText("✕")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setFixedSize(34, 34)
        close_btn.clicked.connect(self._cancel)
        header.addWidget(close_btn)
        outer_layout.addLayout(header)
        self._wheel = BloomWheel(self)
        wheel_row = QHBoxLayout()
        wheel_row.addStretch(1)
        wheel_row.addWidget(self._wheel)
        wheel_row.addStretch(1)
        outer_layout.addLayout(wheel_row)
        presets_row = QHBoxLayout()
        presets_row.setSpacing(10)
        presets_row.addStretch(1)
        for hexcol in self.PRESETS:
            dot = QPushButton()
            dot.setFixedSize(24, 24)
            dot.setCursor(Qt.PointingHandCursor)
            dot.setStyleSheet(
                f"background: {hexcol}; border: 2px solid {t['line']}; border-radius: 12px; padding: 0;")
            dot.clicked.connect(lambda _checked=False, hc=hexcol: self._set_from_hex(hc))
            presets_row.addWidget(dot)
        presets_row.addStretch(1)
        outer_layout.addLayout(presets_row)
        bottom = QHBoxLayout()
        self._preview = QLabel()
        self._preview.setFixedSize(54, 38)
        bottom.addWidget(self._preview)
        self._hex = QLineEdit()
        self._hex.setFixedWidth(110)
        self._hex.setAlignment(Qt.AlignCenter)
        self._hex.returnPressed.connect(self._commit_hex)
        self._hex.editingFinished.connect(self._commit_hex)
        bottom.addWidget(self._hex)
        bottom.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self._cancel)
        ok_btn = QPushButton("OK")
        ok_btn.setProperty("accent", "true")
        ok_btn.setStyleSheet(
            f"background: {t['accent']}; color: #ffffff; border: 2px solid {t['accent']};"
            f"border-radius: {RADIUS}px; padding: 6px 14px;")
        ok_btn.clicked.connect(self._ok)
        bottom.addWidget(cancel_btn)
        bottom.addWidget(ok_btn)
        outer_layout.addLayout(bottom)
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(14, 14, 14, 14)
        root_layout.addWidget(outer)
        self._outer = outer
        from PySide6.QtWidgets import QGraphicsDropShadowEffect
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 70))
        outer.setGraphicsEffect(shadow)
        self.resize(400, 520)
        self._hex.setText(core.rgb_to_hex(self._rgb255()))
        self._refresh_preview()
        self._drag = None
        header_widget = header.widget() if False else title_lbl
        title_lbl.installEventFilter(self)
        header.parentWidget().installEventFilter(self)

    def _rgb255(self):
        r, g, b = colorsys.hsv_to_rgb(self._h, self._s, self._v)
        return (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))

    def _set_hsv(self, h=None, s=None, v=None):
        if h is not None:
            self._h = core.clamp(float(h) % 1.0, 0.0, 1.0)
        if s is not None:
            self._s = core.clamp(float(s), 0.0, 1.0)
        if v is not None:
            self._v = core.clamp(float(v), 0.0, 1.0)
        self._hex.setText(core.rgb_to_hex(self._rgb255()))
        self._wheel.update()
        self._refresh_preview()

    def _set_from_hex(self, hexcol):
        rgb = core.hex_to_rgb(hexcol)
        if rgb:
            r, g, b = (c / 255 for c in rgb)
            h, s, v = colorsys.rgb_to_hsv(r, g, b)
            self._set_hsv(h=h, s=s, v=v)

    def _commit_hex(self):
        rgb = core.hex_to_rgb(self._hex.text())
        if rgb is None:
            self._hex.setText(core.rgb_to_hex(self._rgb255()))
            return
        r, g, b = (c / 255 for c in rgb)
        self._h, self._s, self._v = colorsys.rgb_to_hsv(r, g, b)
        self._hex.setText(core.rgb_to_hex(rgb))
        self._wheel.update()
        self._refresh_preview()

    def _refresh_preview(self):
        t = THEMES[self.theme]
        self._preview.setStyleSheet(
            f"background: {core.rgb_to_hex(self._rgb255())}; "
            f"border: 2px solid {t['line']}; border-radius: {RADIUS}px;")

    def _cancel(self):
        self.result = None
        self.reject()

    def _ok(self):
        self.result = core.rgb_to_hex(self._rgb255())
        self.accept()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            self._drag = event.globalPosition().toPoint() - self.pos()
            return False
        if event.type() == QEvent.MouseMove and self._drag is not None and (event.buttons() & Qt.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag)
            return True
        if event.type() == QEvent.MouseButtonRelease:
            self._drag = None
        return super().eventFilter(watched, event)


class ComboPopup(QWidget):
    """Rounded popup sheet for CustomComboBox (replaces the native menu)."""

    def __init__(self, combo, values, current, check_pixmap, theme_name):
        super().__init__(combo)
        self._combo = combo
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        t = THEMES[theme_name]
        outer = QWidget(self)
        outer.setStyleSheet(
            f"background: {t['panel']}; border: 2px solid {t['line']}; border-radius: {RADIUS}px;")
        layout = QVBoxLayout(outer)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(2)
        _spacer = QPixmap(16, 16)
        _spacer.fill(Qt.transparent)
        empty_icon = QIcon(_spacer)
        for value in values:
            selected = value == current
            btn = QPushButton(value)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedHeight(34)
            btn.setIcon(QIcon(check_pixmap) if selected else empty_icon)
            btn.setIconSize(btn.iconSize() if not check_pixmap.isNull() else btn.iconSize())
            from PySide6.QtCore import QSize
            btn.setIconSize(QSize(16, 16))
            color = t["accent"] if selected else t["text"]
            weight = "600" if selected else "400"
            btn.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; border-radius: {RADIUS - 3}px;"
                f" text-align: left; padding: 6px 10px; color: {color}; font-weight: {weight}; }}"
                f"QPushButton:hover {{ background: {t['hover']}; }}")
            btn.clicked.connect(lambda _checked=False, v=value: self._choose(v))
            layout.addWidget(btn)
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(10, 10, 10, 10)
        outer_layout.addWidget(outer)
        from PySide6.QtWidgets import QGraphicsDropShadowEffect
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(18)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 0, 0, 60))
        outer.setGraphicsEffect(shadow)
        self._outer = outer

    def _choose(self, value):
        self._combo.setCurrentText(value)
        self._combo._popup = None
        self.deleteLater()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.deleteLater()
        else:
            super().keyPressEvent(event)


class CustomComboBox(QComboBox):
    """QComboBox with a custom rounded popup sheet instead of the native menu."""

    def __init__(self, parent=None, check_provider=None, theme_getter=None):
        super().__init__(parent)
        self._check_provider = check_provider
        self._theme_getter = theme_getter or (lambda: "light")
        self._popup = None
        self.setCursor(Qt.PointingHandCursor)

    def showPopup(self):
        if not self.isEnabled():
            return
        if self._popup is not None and self._popup.isVisible():
            _old = self._popup
            self._popup = None
            _old.deleteLater()
            return
        check_pixmap = self._check_provider() if self._check_provider else QPixmap()
        if check_pixmap is None:
            check_pixmap = QPixmap()
        popup = ComboPopup(self, [self.itemText(i) for i in range(self.count())],
                           self.currentText(), check_pixmap, self._theme_getter())
        self._popup = popup
        popup.destroyed.connect(lambda *_a: setattr(self, "_popup", None))
        panel_w = max(self.width() - 20, popup.sizeHint().width())
        popup.setFixedWidth(panel_w + 20)
        popup.adjustSize()
        pos = self.mapToGlobal(QPoint(0, self.height() + 2))
        x = pos.x() - 10
        y = pos.y() - 10
        if y + popup.height() > self.screen().availableGeometry().bottom():
            y = self.mapToGlobal(QPoint(0, 0)).y() - popup.height() + 10 - 2
        popup.move(x, y)
        popup.show()
        popup.setFocus()


class MainWindow(QMainWindow):
    def __init__(self, initial_path=None):
        super().__init__()
        self.setWindowTitle("SnapScale — Simple Image Tool")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self._maximized = False
        self._resize_drag = None

        # state
        self.original = None
        self.working = None
        self.source_path = None
        self.image_id = 0
        self._stage_key = None
        self._stage_cache = None
        self.out_w = 0
        self.out_h = 0
        self.syncing = False
        self.locked = True
        self.crop_frac = None
        self.crop_mode = False
        self.zoom = 1.0
        self.theme_name = "light"
        self._filters_expanded = False
        self.export_folder = ""
        self.prefix = ""
        self._target_cache = {}
        self._target_fit_result = None

        settings = load_settings_data()
        if isinstance(settings.get("export_folder"), str):
            self.export_folder = settings["export_folder"]
        if isinstance(settings.get("prefix"), str):
            self.prefix = settings["prefix"]
        if settings.get("theme") in THEMES:
            self.theme_name = settings["theme"]

        self._icon_sources = {}
        self._icon_cache = {}
        self._load_icons()
        if not self._window_icon.isNull():
            self.setWindowIcon(self._window_icon)
            _app = QApplication.instance()
            if _app is not None:
                _app.setWindowIcon(self._window_icon)
        self._icon_buttons = []

        self.resize(1180, 760)
        self.setMinimumSize(980, 620)
        self.setAcceptDrops(True)

        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.timeout.connect(self.render_preview)
        self._target_timer = QTimer(self)
        self._target_timer.setSingleShot(True)
        self._target_timer.timeout.connect(self._update_target_estimate)

        self._build_ui()
        self.apply_theme(self.theme_name, save=False)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

        sample_path = None
        assets_dir = core._asset_path("assets")
        if assets_dir and os.path.isdir(assets_dir):
            for cand in sorted(os.listdir(assets_dir)):
                if cand.lower().startswith("little bird color."):
                    sample_path = os.path.join(assets_dir, cand)
                    break
        if initial_path and os.path.isfile(initial_path):
            self.load_path(initial_path)
        elif sample_path:
            self.load_path(sample_path)
        else:
            self.load_image(core.make_demo_image(), "Built-in demo image — click Open to use your own")

    # ---------- settings / icons ----------
    def _settings_path(self):
        return settings_path()

    def _save_settings(self):
        data = {"export_folder": self.export_folder, "prefix": self.prefix,
                "theme": self.theme_name}
        try:
            with open(self._settings_path(), "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
        except Exception:
            pass

    def _load_icons(self):
        icons_dir = core._asset_path(os.path.join("assets", "icons", "lucide"))
        if icons_dir and os.path.isdir(icons_dir):
            for fname in sorted(os.listdir(icons_dir)):
                if fname.lower().endswith(".png"):
                    try:
                        self._icon_sources[os.path.splitext(fname)[0]] = \
                            core.Image.open(os.path.join(icons_dir, fname)).convert("RGBA")
                    except Exception:
                        pass
        self._app_pixmap = None
        self._window_icon = QIcon()
        ico_path = core._asset_path(os.path.join("assets", "snapscale.ico"))
        if ico_path:
            try:
                self._window_icon = QIcon(ico_path)
            except Exception:
                self._window_icon = QIcon()
        app_icon = core._asset_path(os.path.join("assets", "snapscale.png"))
        if app_icon:
            try:
                path = app_icon
                self._app_pixmap = QPixmap(path).scaled(24, 24, Qt.KeepAspectRatio,
                                                        Qt.SmoothTransformation)
                if self._window_icon.isNull():
                    self._window_icon = QIcon(QPixmap(path))
            except Exception:
                self._app_pixmap = None

    def _icon_pixmap(self, name, white=False):
        src = self._icon_sources.get(name)
        if src is None:
            return QPixmap()
        key = (name, bool(white))
        if key not in self._icon_cache:
            img = src.resize((16, 16), core.Image.LANCZOS)
            if white:
                wimg = core.Image.new("RGBA", img.size, (255, 255, 255, 0))
                wimg.putalpha(img.split()[3])
                img = wimg
            data = img.tobytes()
            qimg = QImage(data, img.width, img.height, img.width * 4, QImage.Format_RGBA8888).copy()
            self._icon_cache[key] = QPixmap.fromImage(qimg)
        return self._icon_cache[key]

    def _refresh_icons(self):
        for btn in self._icon_buttons:
            name = getattr(btn, "_icon_name", None)
            if not name:
                continue
            is_accent = btn.property("accent") in (True, "true") or btn.property("active") == "true"
            white = is_accent or self.theme_name == "dark"
            btn.setIcon(QIcon(self._icon_pixmap(name, white=white)))

    def _make_button(self, text, command=None, icon=None, accent=False, icon_only=False):
        btn = QPushButton(text)
        btn.setCursor(Qt.PointingHandCursor)
        if accent:
            btn.setProperty("accent", True)
        btn._icon_name = icon
        if icon:
            self._icon_buttons.append(btn)
        if icon_only:
            btn.setFixedSize(36, 32)
        if command is not None:
            btn.clicked.connect(command)
        return btn

    def _set_active(self, btn, on):
        btn.setProperty("active", "true" if on else "false")
        btn.setProperty("accent", "true" if on else "false")
        btn.style().unpolish(btn)
        btn.style().polish(btn)
        self._refresh_icons()

    # ---------- theme ----------
    def apply_theme(self, name, save=True):
        self.theme_name = name
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(app_qss(THEMES[name]))
        self._refresh_icons()
        if hasattr(self, "_theme_btn"):
            self._theme_btn.setText("Dark mode" if name == "light" else "Light mode")
            self._theme_btn._icon_name = "moon" if name == "light" else "sun"
            self._refresh_icons()
        self._apply_dwm_corner()
        if save:
            self._save_settings()
        if self.original is not None:
            self.render_preview()

    def toggle_theme(self):
        self.apply_theme("dark" if self.theme_name == "light" else "light")
        self.set_status(f"{self.theme_name.capitalize()} theme")

    def set_status(self, msg):
        if hasattr(self, "status_label"):
            self.status_label.setText(msg)

    # ---------- widget factories ----------
    def _section_label(self, text):
        lbl = QLabel(text.upper())
        lbl.setProperty("section", True)
        return lbl

    def _slider_row(self, label_text, lo, hi, initial, fmt, on_change):
        col = QWidget()
        col_layout = QVBoxLayout(col)
        col_layout.setContentsMargins(0, 0, 0, 0)
        col_layout.setSpacing(2)
        top = QHBoxLayout()
        lbl = QLabel(label_text)
        lbl.setProperty("muted", True)
        val = QLabel(fmt.format(initial))
        val.setProperty("muted", True)
        top.addWidget(lbl)
        top.addStretch(1)
        top.addWidget(val)
        slider = QSlider(Qt.Horizontal)
        slider.setRange(int(lo), int(hi))
        slider.setValue(int(initial))

        def _changed(v):
            val.setText(fmt.format(v))
            on_change(v)

        slider.valueChanged.connect(_changed)
        col_layout.addLayout(top)
        col_layout.addWidget(slider)
        return col, slider, val

    def _combo(self, values, current, on_change=None):
        combo = CustomComboBox(
            check_provider=lambda: self._icon_pixmap("check", white=(self.theme_name == "dark")),
            theme_getter=lambda: self.theme_name)
        combo.addItems(values)
        combo.setCurrentText(current)
        if on_change is not None:
            combo.currentTextChanged.connect(lambda _t: on_change())
        return combo

    # ---------- UI construction ----------
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # titlebar
        self.titlebar = TitleBar(self)
        tb = QHBoxLayout(self.titlebar)
        tb.setContentsMargins(10, 6, 10, 6)
        tb.setSpacing(8)
        if self._app_pixmap is not None:
            icon_lbl = QLabel()
            icon_lbl.setPixmap(self._app_pixmap)
            tb.addWidget(icon_lbl)
        title_lbl = QLabel("SnapScale")
        title_lbl.setProperty("title", True)
        tb.addWidget(title_lbl)
        tb.addWidget(self._make_button("Open image…  (Ctrl+O)", self.open_dialog, icon="open"))
        tb.addWidget(self._make_button("Paste", self.paste_clipboard, icon="paste"))
        tb.addWidget(self._make_button("Reset edits", self.reset_edits, icon="reset"))
        tb.addStretch(1)
        self._theme_btn = self._make_button("Dark mode", self.toggle_theme, icon="moon")
        tb.addWidget(self._theme_btn)
        tb.addWidget(self._make_button("Export / Save As  (Ctrl+S)", self.export_dialog,
                                       icon="export", accent=True))
        self._min_btn = self._make_button("", lambda: self.showMinimized(), icon="minus", icon_only=True)
        self._max_btn = self._make_button("", self._toggle_maximize, icon="fullscreen", icon_only=True)
        close_btn = self._make_button("", self.close, icon="close", icon_only=True)
        close_btn.setObjectName("winClose")
        tb.addWidget(self._min_btn)
        tb.addWidget(self._max_btn)
        tb.addWidget(close_btn)
        root_layout.addWidget(self.titlebar)

        content = QHBoxLayout()
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(0)

        # sidebar
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setFixedWidth(300)
        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(16, 12, 16, 16)
        side_layout.setSpacing(10)
        self._build_sidebar(side_layout)
        side_layout.addStretch(1)
        self.scroll.setWidget(side)
        content.addWidget(self.scroll)

        # preview column
        preview_col = QVBoxLayout()
        preview_col.setContentsMargins(0, 0, 0, 0)
        preview_col.setSpacing(4)
        self.canvas = PreviewCanvas(self)
        preview_col.addWidget(self.canvas, 1)
        self.info_label = QLabel("")
        self.info_label.setAlignment(Qt.AlignCenter)
        self.info_label.setStyleSheet("font-weight: 600;")
        preview_col.addWidget(self.info_label)
        hint = QLabel("Scroll: resize output   •   Shift+Scroll: zoom preview   •   Drag: pan when zoomed")
        hint.setAlignment(Qt.AlignCenter)
        hint.setProperty("muted", True)
        preview_col.addWidget(hint)
        content.addLayout(preview_col, 1)
        root_layout.addLayout(content, 1)

        # status bar
        self.status_label = QLabel("Ready")
        self.status_label.setProperty("muted", True)
        self.status_label.setContentsMargins(10, 4, 10, 6)
        root_layout.addWidget(self.status_label)

    def _build_sidebar(self, layout):
        layout.addWidget(self._section_label("Size & aspect"))
        # mode segmented buttons
        mode_row = QHBoxLayout()
        self.mode_dims_btn = self._make_button("Dimensions", lambda: self.set_size_mode("dimensions"),
                                               icon="ruler", accent=True)
        self.mode_dims_btn.setProperty("active", "true")
        self.mode_target_btn = self._make_button("File size", lambda: self.set_size_mode("target"),
                                                  icon="file-down")
        mode_row.addWidget(self.mode_dims_btn)
        mode_row.addWidget(self.mode_target_btn)
        mode_row.addStretch(1)
        layout.addLayout(mode_row)

        # target-size card
        self.target_card = QFrame()
        self.target_card.setProperty("card", True)
        card_layout = QVBoxLayout(self.target_card)
        card_layout.setContentsMargins(14, 12, 14, 12)
        card_layout.setSpacing(8)
        card_title = QLabel("FIT TO MAX FILE SIZE")
        card_title.setProperty("section", True)
        card_layout.addWidget(card_title)
        desc = QLabel("Aspect ratio is kept — SnapScale scales and tunes quality to fit.")
        desc.setProperty("muted", True)
        desc.setWordWrap(True)
        card_layout.addWidget(desc)
        size_row = QHBoxLayout()
        size_row.addWidget(QLabel("Max size"))
        self.target_value_edit = QLineEdit(str(500))
        self.target_value_edit.setFixedWidth(64)
        self.target_value_edit.setAlignment(Qt.AlignCenter)
        self.target_value_edit.editingFinished.connect(lambda: self.schedule_target_estimate(50))
        size_row.addWidget(self.target_value_edit)
        self.target_unit_combo = self._combo(["KB", "MB"], "KB",
                                              lambda: self.schedule_target_estimate(50))
        size_row.addWidget(self.target_unit_combo)
        size_row.addStretch(1)
        card_layout.addLayout(size_row)
        fmt_row = QHBoxLayout()
        fmt_row.addWidget(QLabel("Format"))
        self.target_format_combo = self._combo(["JPG", "WebP", "PNG"], "JPG",
                                               lambda: self.schedule_target_estimate(50))
        fmt_row.addWidget(self.target_format_combo)
        fmt_row.addStretch(1)
        card_layout.addLayout(fmt_row)
        strat_row = QHBoxLayout()
        strat_row.addWidget(QLabel("Strategy"))
        self.target_strategy_combo = self._combo(
            ["Balanced", "Keep resolution", "Keep quality"], "Balanced",
            lambda: self.schedule_target_estimate(50))
        strat_row.addWidget(self.target_strategy_combo)
        strat_row.addStretch(1)
        card_layout.addLayout(strat_row)
        self.target_info_label = QLabel("Set a maximum file size — the aspect ratio is kept automatically.")
        self.target_info_label.setProperty("muted", True)
        self.target_info_label.setWordWrap(True)
        card_layout.addWidget(self.target_info_label)
        layout.addWidget(self.target_card)

        # dimension controls (disabled in target mode)
        self._size_widgets = []
        wh_row = QHBoxLayout()
        wh_row.addWidget(QLabel("Width"))
        self.width_edit = QLineEdit()
        self.width_edit.setFixedWidth(72)
        self.width_edit.setAlignment(Qt.AlignCenter)
        self.width_edit.editingFinished.connect(lambda: self._commit_size_entry("w"))
        wh_row.addWidget(self.width_edit)
        wh_row.addWidget(QLabel("Height"))
        self.height_edit = QLineEdit()
        self.height_edit.setFixedWidth(72)
        self.height_edit.setAlignment(Qt.AlignCenter)
        self.height_edit.editingFinished.connect(lambda: self._commit_size_entry("h"))
        wh_row.addWidget(self.height_edit)
        wh_row.addStretch(1)
        layout.addLayout(wh_row)
        self._size_widgets += [self.width_edit, self.height_edit]

        lock_row = QHBoxLayout()
        self.lock_btn = self._make_button("Locked", self.toggle_lock, icon="lock", accent=True)
        self.lock_btn.setProperty("active", "true")
        lock_row.addWidget(self.lock_btn)
        keeps = QLabel("keeps ratio")
        keeps.setProperty("muted", True)
        lock_row.addWidget(keeps)
        lock_row.addStretch(1)
        layout.addLayout(lock_row)
        self._size_widgets.append(self.lock_btn)

        scale_col, self.scale_slider, _v = self._slider_row(
            "Scale of original size (%)", 10, 300, 100, "{:.0f}%",
            lambda v: self._on_scale_slider(v))
        layout.addWidget(scale_col)
        self._size_widgets.append(self.scale_slider)

        layout.addWidget(self._label_p("Preset widths (px)"))
        presets_row = QHBoxLayout()
        for label, w in (("1920", 1920), ("1280", 1280), ("800", 800), ("400", 400)):
            b = self._make_button(label, lambda _c=False, w=w: self.apply_preset_width(w))
            presets_row.addWidget(b)
            self._size_widgets.append(b)
        presets_row.addStretch(1)
        layout.addLayout(presets_row)
        square_btn = self._make_button("1080 x 1080 square", self.apply_preset_square)
        layout.addWidget(square_btn, 0, Qt.AlignLeft)
        self._size_widgets.append(square_btn)

        layout.addWidget(self._label_p("Resize mode (if unlocked)"))
        self.mode_combo = self._combo(core.RESIZE_MODES, "Stretch",
                                      lambda: self.schedule_render())
        layout.addWidget(self.mode_combo)
        self._size_widgets.append(self.mode_combo)

        # margin / pad color / quality (always enabled)
        margin_col, self.margin_slider, _v = self._slider_row(
            "Margin / padding around image (%)", 0, 50, 0, "{:.0f}%",
            lambda v: self.schedule_render())
        layout.addWidget(margin_col)
        self.margin_pct = 0
        self.margin_slider.valueChanged.connect(lambda v: setattr(self, "margin_pct", v))
        pad_row = QHBoxLayout()
        pad_row.addWidget(QLabel("Pad color"))
        self.pad_swatch = self._make_swatch("#ffffff", self._choose_pad_color)
        pad_row.addWidget(self.pad_swatch)
        pad_row.addStretch(1)
        pad_row.addWidget(self._make_button("Pick…", self._choose_pad_color, icon="pipette"))
        layout.addLayout(pad_row)
        self.pad_color_hex = "#ffffff"
        self.quality_pct = 90
        quality_col, self.quality_slider, _v = self._slider_row(
            "Export quality (JPG / WebP)", 40, 100, 90, "{:.0f}%",
            lambda v: setattr(self, "quality_pct", v))
        layout.addWidget(quality_col)

        # filters (collapsed by default)
        filter_header = QHBoxLayout()
        filter_header.addWidget(self._section_label("Filters"))
        filter_header.addStretch(1)
        self.filters_btn = self._make_button("Expand", self.toggle_filters,
                                             icon="chevron-down")
        filter_header.addWidget(self.filters_btn)
        layout.addLayout(filter_header)
        self.filters_widget = QWidget()
        filters_layout = QVBoxLayout(self.filters_widget)
        filters_layout.setContentsMargins(0, 0, 0, 0)
        self.filter_group = QButtonGroup(self)
        self.filter_radios = {}
        for value, label in core.FILTERS:
            rb = QRadioButton(label.replace("&", "&&"))
            rb.toggled.connect(lambda checked=False, v=value:
                               self._on_filter_changed(v) if checked else None)
            self.filter_group.addButton(rb)
            self.filter_radios[value] = rb
            filters_layout.addWidget(rb)
        self.filter_radios["none"].setChecked(True)
        thr_col, self.threshold_slider, _v = self._slider_row(
            "Threshold for Pure B&W (0–255)", 0, 255, 128, "{:.0f}",
            lambda v: self.schedule_render())
        filters_layout.addWidget(thr_col)
        self.filters_widget.setVisible(False)
        layout.addWidget(self.filters_widget)

        # adjust basics
        layout.addWidget(self._section_label("Adjust basics"))
        bright_col, self.brightness_slider, _v = self._slider_row(
            "Brightness", 50, 150, 100, "{:.0f}%", lambda v: self.schedule_render())
        layout.addWidget(bright_col)
        contrast_col, self.contrast_slider, _v = self._slider_row(
            "Contrast", 50, 150, 100, "{:.0f}%", lambda v: self.schedule_render())
        layout.addWidget(contrast_col)
        layout.addWidget(self._label_p("Rotate 90 degrees / flip"))
        rot_row = QHBoxLayout()
        rot_row.addWidget(self._make_button("Left", lambda: self.rotate_by(-90)))
        rot_row.addWidget(self._make_button("Right", lambda: self.rotate_by(90)))
        rot_row.addStretch(1)
        layout.addLayout(rot_row)
        flip_row = QHBoxLayout()
        flip_row.addWidget(self._make_button("Flip H", lambda: self.toggle_flip("h")))
        flip_row.addWidget(self._make_button("Flip V", lambda: self.toggle_flip("v")))
        flip_row.addStretch(1)
        layout.addLayout(flip_row)

        # crop & text
        layout.addWidget(self._section_label("Crop & text"))
        self.crop_btn = self._make_button("Crop: drag on image", self.toggle_crop_mode, icon="crop")
        layout.addWidget(self.crop_btn, 0, Qt.AlignLeft)
        layout.addWidget(self._make_button("Clear crop", self.clear_crop, icon="close"), 0, Qt.AlignLeft)
        layout.addWidget(QLabel("Text overlay"))
        self.text_edit = QLineEdit()
        self.text_edit.textChanged.connect(lambda _t: self.schedule_render(180))
        layout.addWidget(self.text_edit)
        text_size_col, self.text_size_slider, _v = self._slider_row(
            "Text size (% of width)", 2, 15, 6, "{:.0f}%", lambda v: self.schedule_render())
        layout.addWidget(text_size_col)
        layout.addWidget(QLabel("Text position"))
        self.text_pos_combo = self._combo(core.TEXT_POSITIONS, "Bottom center",
                                          lambda: self.schedule_render())
        layout.addWidget(self.text_pos_combo)
        text_color_row = QHBoxLayout()
        text_color_row.addWidget(QLabel("Text color"))
        self.text_swatch = self._make_swatch("#ffffff", self._choose_text_color)
        text_color_row.addWidget(self.text_swatch)
        text_color_row.addStretch(1)
        layout.addLayout(text_color_row)
        self.text_color_hex = "#ffffff"

        # export settings
        layout.addWidget(self._section_label("Export"))
        layout.addWidget(QLabel("Default export folder"))
        self.folder_label = QLabel("Same folder as original")
        self.folder_label.setProperty("muted", True)
        self.folder_label.setWordWrap(False)
        layout.addWidget(self.folder_label)
        folder_btns = QHBoxLayout()
        folder_btns.addWidget(self._make_button("Choose…", self._choose_export_folder, icon="open"))
        folder_btns.addWidget(self._make_button("Clear", self._clear_export_folder, icon="close"))
        folder_btns.addStretch(1)
        layout.addLayout(folder_btns)
        layout.addWidget(QLabel("File name prefix"))
        self.prefix_edit = QLineEdit(self.prefix)
        self.prefix_edit.editingFinished.connect(lambda: self._save_settings())
        layout.addWidget(self.prefix_edit)
        hint = QLabel("Added to every exported file name (e.g. small-).")
        hint.setProperty("muted", True)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self._update_folder_label()

        self._apply_size_mode_widgets()

    def _label_p(self, text):
        lbl = QLabel(text)
        lbl.setProperty("muted", True)
        return lbl

    def _make_swatch(self, hexcol, command):
        btn = QPushButton()
        btn.setFixedSize(34, 26)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(command)
        btn._swatch_hex = hexcol
        self._paint_swatch(btn, hexcol)
        return btn

    def _paint_swatch(self, btn, hexcol):
        t = THEMES[self.theme_name]
        btn.setStyleSheet(
            f"background: {hexcol}; border: 2px solid {t['line']}; border-radius: {RADIUS}px; padding: 0;")

    # ---------- image load ----------
    def load_path(self, path):
        try:
            with core.Image.open(path) as im:
                loaded = core._normalize_loaded(im)
        except Exception as exc:
            QMessageBox.critical(self, "SnapScale", f"Could not open that image:\n{exc}")
            return
        self.last_dir = os.path.dirname(os.path.abspath(path))
        self.load_image(loaded, path, source_path=path)

    def load_image(self, img, label, source_path=None):
        self.source_path = source_path
        self.original = img.copy()
        self.working = img.copy()
        self.working.thumbnail((core.MAX_WORKING_DIM, core.MAX_WORKING_DIM), core.Image.LANCZOS)
        self.image_id += 1
        self._stage_key = None
        self._stage_cache = None
        self._target_cache.clear()
        self._reset_edit_params()
        ow, oh = self.original.size
        self.set_output(ow, oh, update_scale=True)
        name = os.path.basename(label) if source_path else label
        self.setWindowTitle(f"SnapScale — {name}")
        self.set_status(
            f"Loaded {name}  •  {ow}×{oh}px  •  preview uses a fast working copy; export is full-res")
        self.canvas.reset_view()
        self.render_preview()

    def open_dialog(self):
        path, _filt = QFileDialog.getOpenFileName(
            self, "Open an image", getattr(self, "last_dir", ""), 
            "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff);;All files (*)")
        if path:
            self.load_path(path)

    def paste_clipboard(self):
        clipboard = QApplication.clipboard()
        qimg = clipboard.image()
        if not qimg.isNull():
            try:
                qimg = qimg.convertToFormat(QImage.Format_RGBA8888)
                w, h = qimg.width(), qimg.height()
                arr = bytes(qimg.bits()[:qimg.sizeInBytes()])
                pil_img = core.Image.frombytes("RGBA", (w, h), arr, "raw", "RGBA",
                                               qimg.bytesPerLine())
                self.load_image(pil_img, "image from clipboard")
                return
            except Exception:
                pass
        text = clipboard.text().strip()
        if text and os.path.isfile(text):
            self.load_path(text)
            return
        self.set_status("No image on the clipboard (copy an image first, then Ctrl+V)")

    # ---------- params / pipeline ----------
    def stage_params(self):
        return dict(
            rotate_cw=int(getattr(self, "_rotate_cw", 0)),
            flip_h=bool(getattr(self, "_flip_h", False)),
            flip_v=bool(getattr(self, "_flip_v", False)),
            crop_frac=self.crop_frac,
            brightness=float(self.brightness_slider.value()) if hasattr(self, "brightness_slider") else 100,
            contrast=float(self.contrast_slider.value()) if hasattr(self, "contrast_slider") else 100,
            filter_name=getattr(self, "_filter", "none"),
            threshold=int(self.threshold_slider.value()) if hasattr(self, "threshold_slider") else 128,
        )

    def get_stage(self, base):
        params = self.stage_params()
        key = (id(base), base.size, base.mode, self.image_id, tuple(sorted(params.items())))
        if self._stage_cache is not None and self._stage_key == key:
            return self._stage_cache
        result = core.render_stage(base, **params)
        self._stage_cache = result
        self._stage_key = key
        return result

    def _finish_params(self):
        return dict(
            mode=self.mode_combo.currentText() if hasattr(self, "mode_combo") else "Stretch",
            bg=core.hex_to_rgb(self.pad_color_hex) or (255, 255, 255),
            margin_pct=float(self.margin_slider.value()) if hasattr(self, "margin_slider") else 0,
            text=self.text_edit.text() if hasattr(self, "text_edit") else "",
            text_size_pct=float(self.text_size_slider.value()) if hasattr(self, "text_size_slider") else 6,
            text_color=core.hex_to_rgb(getattr(self, "text_color_hex", "#ffffff")) or (255, 255, 255),
            text_position=self.text_pos_combo.currentText() if hasattr(self, "text_pos_combo") else "Bottom center",
        )

    @property
    def _rotate_cw(self):
        return getattr(self, "_rotate_val", 0)

    @_rotate_cw.setter
    def _rotate_cw(self, value):
        self._rotate_val = int(value) % 360

    @property
    def _flip_h(self):
        return getattr(self, "_flip_h_val", False)

    @_flip_h.setter
    def _flip_h(self, value):
        self._flip_h_val = bool(value)

    @property
    def _flip_v(self):
        return getattr(self, "_flip_v_val", False)

    @_flip_v.setter
    def _flip_v(self, value):
        self._flip_v_val = bool(value)

    @property
    def _filter(self):
        return getattr(self, "_filter_val", "none")

    @_filter.setter
    def _filter(self, value):
        self._filter_val = value

    def stage_dims(self, base_size):
        w, h = base_size
        if int(self._rotate_cw) % 180 != 0:
            w, h = h, w
        if self.crop_frac:
            x0, y0, x1, y1 = self.crop_frac
            w = max(1, int(round(w * (x1 - x0))))
            h = max(1, int(round(h * (y1 - y0))))
        return w, h

    def current_aspect(self):
        if self.original is None:
            return 1.0
        w, h = self.stage_dims(self.original.size)
        return (h / w) if w else 1.0

    # ---------- size controls ----------
    def set_output(self, w, h, update_scale=False):
        w = core.clamp(int(round(w)), 1, 20000)
        h = core.clamp(int(round(h)), 1, 20000)
        self.out_w, self.out_h = w, h
        self.syncing = True
        try:
            if hasattr(self, "width_edit"):
                self.width_edit.setText(str(w))
                self.height_edit.setText(str(h))
            if update_scale and self.original is not None and hasattr(self, "scale_slider"):
                sw, _sh = self.stage_dims(self.original.size)
                if sw:
                    self.scale_slider.setValue(core.clamp(int(round(w * 100.0 / sw)), 10, 300))
        finally:
            self.syncing = False
        self._update_info()
        self.schedule_render(60)

    def _commit_size_entry(self, which):
        if self.syncing or self.original is None:
            return
        text = self.width_edit.text() if which == "w" else self.height_edit.text()
        try:
            value = int(float(text))
        except (TypeError, ValueError):
            self.width_edit.setText(str(self.out_w))
            self.height_edit.setText(str(self.out_h))
            return
        value = core.clamp(value, 1, 20000)
        aspect = self.current_aspect()
        if which == "w":
            new_h = core.locked_height(value, aspect) if self.locked else self.out_h
            self.set_output(value, new_h, update_scale=True)
        else:
            new_w = core.locked_width(value, aspect) if self.locked else self.out_w
            self.set_output(new_w, value, update_scale=True)

    def _on_scale_slider(self, value):
        if self.syncing or self.original is None:
            return
        pct = float(value)
        sw, sh = self.stage_dims(self.original.size)
        new_w = max(1, int(round(sw * pct / 100.0)))
        if self.locked:
            new_h = core.locked_height(new_w, sh / sw if sw else 1.0)
        else:
            new_h = max(1, int(round(sh * pct / 100.0)))
        self.syncing = True
        try:
            self.width_edit.setText(str(new_w))
            self.height_edit.setText(str(new_h))
        finally:
            self.syncing = False
        self.out_w, self.out_h = new_w, new_h
        self._update_info()
        self.schedule_render(60)

    def toggle_lock(self):
        self.locked = not self.locked
        self.lock_btn.setText("Locked" if self.locked else "Unlocked")
        self.lock_btn._icon_name = "lock" if self.locked else "unlock"
        self._set_active(self.lock_btn, self.locked)
        if self.locked and self.original is not None:
            self.set_output(self.out_w, core.locked_height(self.out_w, self.current_aspect()),
                            update_scale=True)
        self.set_status("Aspect ratio locked — changing width updates height (and vice versa)"
                        if self.locked else
                        "Aspect unlocked — width and height are independent (try Fit/Fill modes)")

    def apply_preset_width(self, w):
        if not self.locked:
            self.toggle_lock()
        self.set_output(w, core.locked_height(w, self.current_aspect()), update_scale=True)

    def apply_preset_square(self):
        if self.locked:
            self.toggle_lock()
        self.mode_combo.setCurrentText("Fit (pad)")
        self.set_output(1080, 1080, update_scale=True)

    def _update_info(self):
        if not hasattr(self, "info_label"):
            return
        if self.original is None:
            self.info_label.setText("")
            return
        ow, oh = self.original.size
        margin = float(self.margin_slider.value()) if hasattr(self, "margin_slider") else 0
        fw, fh = core.final_size(self.out_w, self.out_h, margin)
        margin_txt = f"  →  export {fw}x{fh}" if (fw, fh) != (self.out_w, self.out_h) else ""
        target_txt = ""
        if getattr(self, "size_mode", "dimensions") == "target":
            target_bytes, _fmt, _strat = self._target_settings()
            target_txt = f"   •   max {target_bytes / 1000:g} KB"
        self.info_label.setText(f"{ow}x{oh}  →  {self.out_w}x{self.out_h}px{margin_txt}{target_txt}   •   zoom {self.zoom:.0%}")

    # ---------- edits ----------
    def rotate_by(self, deg):
        self._rotate_cw = (int(self._rotate_cw) + deg) % 360
        self.crop_frac = None
        self._stage_cache = None
        self.set_output(self.out_w, self.out_h, update_scale=True)
        self.schedule_render(30)
        self.set_status(f"Rotated {'right' if deg > 0 else 'left'} ({self._rotate_cw}°). Crop cleared because orientation changed.")

    def toggle_flip(self, which):
        if which == "h":
            self._flip_h = not self._flip_h
        else:
            self._flip_v = not self._flip_v
        self.crop_frac = None
        self._stage_cache = None
        self.schedule_render(30)
        self.set_status("Flipped horizontally. Crop cleared." if which == "h" else "Flipped vertically. Crop cleared.")

    def _set_crop_mode(self, on):
        self.crop_mode = bool(on)
        self._set_active(self.crop_btn, self.crop_mode)
        self.canvas.setCursor(Qt.CrossCursor if self.crop_mode else Qt.ArrowCursor)

    def toggle_crop_mode(self):
        self._set_crop_mode(not self.crop_mode)
        self.set_status("Crop mode: drag a rectangle over the image" if self.crop_mode else "Crop mode off")

    def clear_crop(self):
        if self.crop_frac is not None:
            self.crop_frac = None
            self._stage_cache = None
            self.schedule_render(30)
            self.set_status("Crop cleared")

    def toggle_filters(self):
        self._filters_expanded = not self._filters_expanded
        self.filters_widget.setVisible(self._filters_expanded)
        self.filters_btn.setText("Collapse" if self._filters_expanded else "Expand")
        self.filters_btn._icon_name = "chevron-up" if self._filters_expanded else "chevron-down"
        self._refresh_icons()

    def _on_filter_changed(self, value):
        self._filter = value
        self.schedule_render()

    def _reset_edit_params(self):
        self.syncing = True
        try:
            self._rotate_cw = 0
            self._flip_h = False
            self._flip_v = False
            self.crop_frac = None
            self.crop_mode = False
            self.zoom = 1.0
            self._filter = "none"
            if hasattr(self, "filter_radios"):
                self.filter_radios["none"].setChecked(True)
            if hasattr(self, "threshold_slider"):
                self.threshold_slider.setValue(128)
            if hasattr(self, "brightness_slider"):
                self.brightness_slider.setValue(100)
                self.contrast_slider.setValue(100)
            if hasattr(self, "text_edit"):
                self.text_edit.setText("")
            if hasattr(self, "text_size_slider"):
                self.text_size_slider.setValue(6)
            self.text_color_hex = "#ffffff"
            if hasattr(self, "text_pos_combo"):
                self.text_pos_combo.setCurrentText("Bottom center")
            if hasattr(self, "margin_slider"):
                self.margin_slider.setValue(0)
            self.locked = True
            if hasattr(self, "mode_combo"):
                self.mode_combo.setCurrentText("Stretch")
            if hasattr(self, "lock_btn"):
                self.lock_btn.setText("Locked")
                self.lock_btn._icon_name = "lock"
                self._set_active(self.lock_btn, True)
            if hasattr(self, "crop_btn"):
                self._set_active(self.crop_btn, False)
            if hasattr(self, "mode_dims_btn"):
                self._target_cache.clear()
                self.set_size_mode("dimensions")
        finally:
            self.syncing = False
        self._stage_key = None
        self._stage_cache = None
        if hasattr(self, "canvas"):
            self.canvas.reset_view()

    def reset_edits(self):
        if self.original is None:
            return
        self._reset_edit_params()
        ow, oh = self.original.size
        self.set_output(ow, oh, update_scale=True)
        self.render_preview()
        self.set_status("All edits reset")

    # ---------- rendering ----------
    def schedule_render(self, delay=120):
        self._render_timer.start(int(delay))

    def _pil_to_pixmap(self, img):
        if img.mode == "RGBA":
            bg_rgb = core.hex_to_rgb(THEMES[self.theme_name]["preview_bg"]) or (20, 22, 36)
            bg = core.Image.new("RGB", img.size, bg_rgb)
            bg.paste(img, (0, 0), img.split()[3])
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")
        data = img.tobytes()
        qimg = QImage(data, img.width, img.height, img.width * 3, QImage.Format_RGB888).copy()
        return QPixmap.fromImage(qimg)

    def render_preview(self):
        if self.original is None or not hasattr(self, "canvas"):
            return
        rgb, alpha = self.get_stage(self.working)
        margin = float(self.margin_slider.value()) if hasattr(self, "margin_slider") else 0
        fw, fh = core.final_size(self.out_w, self.out_h, margin)
        scale = min(1.0, core.MAX_WORKING_DIM / max(fw, fh, 1))
        pw = max(1, int(round(self.out_w * scale)))
        ph = max(1, int(round(self.out_h * scale)))
        finish = self._finish_params()
        self._preview_img = core.render_finish(rgb, alpha, pw, ph,
                                               resample=core.Image.BICUBIC, **finish)
        self._update_info()
        self.canvas.set_pixmap(self._pil_to_pixmap(self._preview_img))

    # ---------- target file size ----------
    def _target_settings(self):
        try:
            value = float(self.target_value_edit.text())
            if value <= 0:
                value = 500.0
        except (TypeError, ValueError):
            value = 500.0
        multiplier = 1000 if self.target_unit_combo.currentText() == "KB" else 1000 * 1000
        fmt = {"JPG": "jpg", "WebP": "webp", "PNG": "png"}.get(
            self.target_format_combo.currentText(), "jpg")
        strategy = {"Balanced": "balanced", "Keep resolution": "resolution",
                    "Keep quality": "quality"}.get(self.target_strategy_combo.currentText(), "balanced")
        return int(value * multiplier), fmt, strategy

    def _compute_target_fit(self, base, fmt, resample):
        stage_rgb, stage_alpha = self.get_stage(base)
        src_w, src_h = stage_rgb.size
        finish = self._finish_params()
        finish["mode"] = "Stretch"

        def render(w, h):
            return core.render_finish(stage_rgb, stage_alpha, w, h, resample=resample, **finish)

        target, _fmt, strategy = self._target_settings()
        fit = core.fit_to_target_bytes(render, src_w, src_h, fmt, target, strategy,
                                       base_quality=int(
                                           self.quality_slider.value() if hasattr(self, "quality_slider") else 90))
        return fit, stage_rgb, stage_alpha, finish

    def schedule_target_estimate(self, delay=500):
        if getattr(self, "size_mode", "dimensions") != "target":
            return
        self._target_timer.start(int(delay))

    def _update_target_estimate(self):
        if self.original is None or getattr(self, "size_mode", "dimensions") != "target":
            return
        target, fmt, strategy = self._target_settings()
        try:
            finish_key = repr(sorted((k, repr(v)) for k, v in self._finish_params().items() if k != "mode"))
            stage_key = repr(sorted((k, repr(v)) for k, v in self.stage_params().items()))
            cache_key = (self.image_id, fmt, target, strategy,
                         int(self.quality_slider.value()) if hasattr(self, "quality_slider") else 90,
                         stage_key, finish_key)
            cached = self._target_cache.get(cache_key)
            if cached is not None:
                est_w, est_h, fit_q, fit_n = cached
            else:
                (fit_w, fit_h, fit_q, fit_n), s_rgb, _sa, _fin = self._compute_target_fit(
                    self.working, fmt, core.Image.BICUBIC)
                full_w, _fh = self.stage_dims(self.original.size)
                factor = full_w / max(1, s_rgb.size[0])
                est_w = max(1, int(round(fit_w * factor)))
                est_h = max(1, int(round(fit_h * factor)))
                self._target_cache[cache_key] = (est_w, est_h, fit_q, fit_n)
        except Exception as exc:
            self.target_info_label.setText(f"Could not estimate yet: {exc}")
            return
        self._target_fit_result = (est_w, est_h, fit_q, fit_n)
        q_txt = f" q{fit_q}" if fit_q else ""
        self.target_info_label.setText(
            f"Estimated {est_w}x{est_h}px • {fmt.upper()}{q_txt} • fits {target / 1000:g} KB (exact fit on export)")
        self.set_output(est_w, est_h, update_scale=True)

    def _apply_size_mode_widgets(self):
        target = getattr(self, "size_mode", "dimensions") == "target"
        if hasattr(self, "_size_widgets"):
            for wdg in self._size_widgets:
                wdg.setEnabled(not target)
        if hasattr(self, "target_card"):
            self.target_card.setVisible(target)

    def set_size_mode(self, mode):
        self.size_mode = mode
        target = mode == "target"
        if hasattr(self, "mode_dims_btn"):
            self._set_active(self.mode_dims_btn, not target)
            self._set_active(self.mode_target_btn, target)
        self._apply_size_mode_widgets()
        if target:
            self._target_cache.clear()
            self.schedule_target_estimate(150)
            self.set_status("File-size mode: set a maximum size — aspect ratio is kept automatically")
        else:
            self._target_fit_result = None

    # ---------- wheel / zoom ----------
    def on_wheel_resize(self, delta):
        if self.original is None:
            return
        new_w, new_h = core.wheel_resize_size(self.out_w, self.out_h, delta,
                                              self.locked, self.current_aspect())
        self.set_output(new_w, new_h, update_scale=True)

    def on_zoom_wheel(self, delta):
        factor = 1.2 if delta > 0 else (1 / 1.2)
        self.zoom = core.clamp(self.zoom * factor, 0.2, 10.0)
        self._update_info()
        if hasattr(self, "canvas"):
            self.canvas.update()

    # ---------- color helpers ----------
    def _choose_pad_color(self):
        self._pick_color(self.pad_color_hex, "Color Picker",
                         lambda h: (setattr(self, "pad_color_hex", h),
                                    self._paint_swatch(self.pad_swatch, h)))

    def _choose_text_color(self):
        self._pick_color(self.text_color_hex, "Color Picker",
                         lambda h: (setattr(self, "text_color_hex", h),
                                    self._paint_swatch(self.text_swatch, h)))

    def _pick_color(self, current_hex, title, apply_fn):
        rgb = core.hex_to_rgb(current_hex) or (255, 255, 255)
        dlg = ColorPickerDialog(self, rgb, title, theme=self.theme_name,
                                close_pixmap=self._icon_pixmap("close", white=(self.theme_name == "dark")))
        dlg.exec()
        if dlg.result:
            apply_fn(dlg.result)
            self.schedule_render(30)

    # ---------- export settings ----------
    def _update_folder_label(self):
        folder = getattr(self, "export_folder", "")
        text = folder or "Same folder as original"
        width = self.folder_label.width() if self.folder_label.width() > 80 else 252
        display = self.folder_label.fontMetrics().elidedText(text, Qt.ElideMiddle, width)
        self.folder_label.setText(display)
        self.folder_label.setToolTip(text)
        self.folder_label.setProperty("muted", not bool(folder))
        self.folder_label.style().unpolish(self.folder_label)
        self.folder_label.style().polish(self.folder_label)

    def _choose_export_folder(self):
        start = self.export_folder if self.export_folder and os.path.isdir(self.export_folder) \
            else getattr(self, "last_dir", "")
        chosen = QFileDialog.getExistingDirectory(self, "Default export folder", start)
        if chosen:
            self.export_folder = chosen
            self._update_folder_label()
            self._save_settings()
            self.set_status(f"Exports will go to {chosen} by default")

    def _clear_export_folder(self):
        self.export_folder = ""
        self._update_folder_label()
        self._save_settings()
        self.set_status("Exports will use the original image's folder")

    def _default_export_name(self, ext):
        prefix = core.sanitize_prefix(self.prefix_edit.text() if hasattr(self, "prefix_edit") else self.prefix)
        if self.source_path:
            stem = os.path.splitext(os.path.basename(self.source_path))[0]
            return f"{prefix}{stem}-snapscale{ext}"
        return f"{prefix}snapscale-output{ext}"

    # ---------- export ----------
    def export_dialog(self):
        if self.original is None:
            return
        default_ext = ".png"
        if getattr(self, "size_mode", "dimensions") == "target":
            _tb, fmt, _st = self._target_settings()
            default_ext = {"jpg": ".jpg", "webp": ".webp", "png": ".png"}.get(fmt, ".png")
        initial_dir = self.export_folder if self.export_folder and os.path.isdir(self.export_folder) \
            else getattr(self, "last_dir", "")
        path, _filt = QFileDialog.getSaveFileName(
            self, "Export image", os.path.join(initial_dir, self._default_export_name(default_ext)),
            "PNG (*.png);;JPEG (*.jpg *.jpeg);;WebP (*.webp);;BMP (*.bmp);;TIFF (*.tif *.tiff)")
        if path:
            self.save_to(path)

    def save_to(self, path):
        ext = os.path.splitext(path)[1].lower()
        img = None
        target_note = ""
        try:
            target_fmt = {".jpg": "jpg", ".jpeg": "jpg", ".webp": "webp",
                          ".png": "png"}.get(ext)
            if getattr(self, "size_mode", "dimensions") == "target" and target_fmt:
                QApplication.setOverrideCursor(Qt.WaitCursor)
                try:
                    (fit_w, fit_h, fit_q, _n), s_rgb, s_alpha, finish = \
                        self._compute_target_fit(self.original, target_fmt, core.Image.LANCZOS)
                finally:
                    QApplication.restoreOverrideCursor()
                img = core.render_finish(s_rgb, s_alpha, fit_w, fit_h,
                                         resample=core.Image.LANCZOS, **finish)
                data = core.encode_image_bytes(img, target_fmt, fit_q or 90)
                with open(path, "wb") as fh:
                    fh.write(data)
                target_bytes, _f, _s = self._target_settings()
                if len(data) <= target_bytes:
                    target_note = f"  •  fitted to ≤{target_bytes / 1000:g} KB"
                else:
                    target_note = f"  •  smallest possible is still over {target_bytes / 1000:g} KB"
            else:
                rgb, alpha = self.get_stage(self.original)
                img = core.render_finish(rgb, alpha, self.out_w, self.out_h,
                                         resample=core.Image.LANCZOS, **self._finish_params())
                quality = int(self.quality_slider.value()) if hasattr(self, "quality_slider") else 90
                if ext in (".jpg", ".jpeg", ".bmp"):
                    if img.mode == "RGBA":
                        bg = core.Image.new("RGB", img.size,
                                            core.hex_to_rgb(self.pad_color_hex) or (255, 255, 255))
                        bg.paste(img, (0, 0), img.split()[3])
                        img = bg
                    elif img.mode != "RGB":
                        img = img.convert("RGB")
                    if ext == ".bmp":
                        img.save(path, format="BMP")
                    else:
                        img.save(path, format="JPEG", quality=quality, optimize=True, progressive=True)
                elif ext == ".webp":
                    img.save(path, format="WEBP", quality=quality, method=4)
                elif ext in (".tif", ".tiff"):
                    img.save(path, format="TIFF")
                else:
                    img.save(path, format="PNG", optimize=True)
        except Exception as exc:
            QMessageBox.critical(self, "SnapScale", f"Could not save:\n{exc}")
            return False
        self.last_dir = os.path.dirname(os.path.abspath(path))
        try:
            size_kb = os.path.getsize(path) / 1000.0
            size_txt = f" ({size_kb:.0f} KB)" if size_kb >= 10 else f" ({size_kb:.1f} KB)"
        except OSError:
            size_txt = ""
        self.set_status(f"Saved {os.path.basename(path)}{size_txt}  •  {img.size[0]}×{img.size[1]}px{target_note}")
        return True

    # ---------- frameless helpers ----------
    def _apply_dwm_corner(self):
        # Windows 11: ask DWM for native rounded corners + themed border.
        if sys.platform != "win32":
            return
        try:
            import ctypes
            hwnd = int(self.winId())
            pref = ctypes.c_int(2)  # DWMWCP_ROUND
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
            rgb = core.hex_to_rgb(THEMES[self.theme_name]["line"]) or (0, 0, 0)
            cref = ctypes.c_int(rgb[2] << 16 | rgb[1] << 8 | rgb[0])
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 34, ctypes.byref(cref), ctypes.sizeof(cref))
        except Exception:
            pass

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_dwm_corner()
        QTimer.singleShot(0, self._apply_dwm_corner)

    def _toggle_maximize(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _edge_zone(self, pos):
        if self.isMaximized():
            return ""
        rect = self.frameGeometry()
        if not rect.contains(pos):
            return ""
        zone = ""
        if pos.x() <= rect.left() + 8:
            zone += "left"
        elif pos.x() >= rect.right() - 8:
            zone += "right"
        if pos.y() <= rect.top() + 8:
            zone = "top" + zone
        elif pos.y() >= rect.bottom() - 8:
            zone = "bottom" + zone
        return zone

    @staticmethod
    def _zone_cursor(zone):
        if not zone:
            return Qt.ArrowCursor
        if ("left" in zone and "top" in zone) or ("right" in zone and "bottom" in zone):
            return Qt.SizeFDiagCursor
        if ("right" in zone and "top" in zone) or ("left" in zone and "bottom" in zone):
            return Qt.SizeBDiagCursor
        if "left" in zone or "right" in zone:
            return Qt.SizeHorCursor
        return Qt.SizeVerCursor

    def _apply_edge_cursor(self, cursor, watched):
        prev = getattr(self, "_edge_widget", None)
        if prev is not None and prev is not watched:
            try:
                prev.unsetCursor()
            except Exception:
                pass
            self._edge_widget = None
        if watched is not None and hasattr(watched, "setCursor"):
            try:
                if cursor == Qt.ArrowCursor:
                    watched.unsetCursor()
                    self._edge_widget = None
                else:
                    watched.setCursor(cursor)
                    self._edge_widget = watched
            except Exception:
                pass

    def eventFilter(self, watched, event):
        # Edge resize for the frameless window (8px zones) with cursor feedback.
        if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton \
                and not self.isMaximized():
            pos = event.globalPosition().toPoint()
            zone = self._edge_zone(pos)
            if zone:
                self._resize_drag = (zone, pos, QRectF(self.frameGeometry()))
                self._apply_edge_cursor(self._zone_cursor(zone), watched)
                return True
        elif event.type() == QEvent.MouseMove:
            if self._resize_drag is not None:
                zone, start_pos, start_rect = self._resize_drag
                pos = event.globalPosition().toPoint()
                dx = pos.x() - start_pos.x()
                dy = pos.y() - start_pos.y()
                x, y = int(start_rect.x()), int(start_rect.y())
                w, h = int(start_rect.width()), int(start_rect.height())
                if "right" in zone:
                    w = max(980, int(start_rect.width()) + dx)
                if "left" in zone:
                    w = max(980, int(start_rect.width()) - dx)
                    x = int(start_rect.x()) + (int(start_rect.width()) - w)
                if "bottom" in zone:
                    h = max(620, int(start_rect.height()) + dy)
                if "top" in zone:
                    h = max(620, int(start_rect.height()) - dy)
                    y = int(start_rect.y()) + (int(start_rect.height()) - h)
                self.setGeometry(x, y, w, h)
                self._apply_edge_cursor(self._zone_cursor(zone), watched)
                return True
            if not self.isMaximized():
                pos = event.globalPosition().toPoint()
                self._apply_edge_cursor(self._zone_cursor(self._edge_zone(pos)), watched)
        elif event.type() == QEvent.MouseButtonRelease and self._resize_drag is not None:
            self._resize_drag = None
            self._apply_edge_cursor(Qt.ArrowCursor, watched)
            return True
        return super().eventFilter(watched, event)

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange and hasattr(self, "_max_btn"):
            self._max_btn._icon_name = "shrink" if self.isMaximized() else "fullscreen"
            self._refresh_icons()
        super().changeEvent(event)

    # ---------- drag & drop ----------
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path and os.path.isfile(path) and path.lower().endswith(core.IMAGE_EXTENSIONS):
                self.load_path(path)
                event.acceptProposedAction()
                return
        self.set_status("That doesn't look like a supported image (PNG/JPG/WebP/BMP/GIF/TIFF)")
        event.ignore()

    def keyPressEvent(self, event):
        mods = event.modifiers()
        if mods & Qt.ControlModifier:
            key = event.key()
            if key == Qt.Key_O:
                self.open_dialog()
                return
            if key == Qt.Key_S:
                self.export_dialog()
                return
            if key == Qt.Key_V:
                self.paste_clipboard()
                return
        if event.key() == Qt.Key_Escape:
            if self.crop_mode:
                self._set_crop_mode(False)
            return
        super().keyPressEvent(event)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    settings = load_settings_data()
    window = MainWindow(initial_path=(argv[0] if argv else None))
    # apply persisted theme (already loaded in __init__ state; restyle now)
    window.apply_theme(window.theme_name, save=False)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
