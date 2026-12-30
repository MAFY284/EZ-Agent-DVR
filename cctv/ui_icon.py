"""Icono de la aplicación dibujado con Qt (sin archivos externos)."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)


def make_pixmap(size: int = 256) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    s = float(size)
    # Fondo redondeado con degradado azul/cian
    grad = QLinearGradient(0, 0, s, s)
    grad.setColorAt(0.0, QColor("#0ea5e9"))
    grad.setColorAt(1.0, QColor("#0f766e"))
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, s, s), s * 0.22, s * 0.22)
    p.fillPath(path, QBrush(grad))
    # Cuerpo de la cámara
    body = QRectF(s * 0.17, s * 0.34, s * 0.52, s * 0.34)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 240))
    p.drawRoundedRect(body, s * 0.07, s * 0.07)
    # Objetivo
    p.setBrush(QColor("#0b2540"))
    p.drawEllipse(QPointF(s * 0.36, s * 0.51), s * 0.105, s * 0.105)
    p.setBrush(QColor("#38bdf8"))
    p.drawEllipse(QPointF(s * 0.36, s * 0.51), s * 0.055, s * 0.055)
    # Indicador de grabación
    p.setBrush(QColor("#fb7185"))
    p.drawEllipse(QPointF(s * 0.60, s * 0.43), s * 0.028, s * 0.028)
    # Soporte / lente frontal
    p.setBrush(QColor(255, 255, 255, 235))
    p.drawRoundedRect(QRectF(s * 0.69, s * 0.43, s * 0.16, s * 0.16), s * 0.04, s * 0.04)
    p.setBrush(QColor("#0b2540"))
    p.drawEllipse(QPointF(s * 0.77, s * 0.51), s * 0.035, s * 0.035)
    # Base
    p.setBrush(QColor(255, 255, 255, 210))
    p.drawRoundedRect(QRectF(s * 0.33, s * 0.68, s * 0.20, s * 0.06), s * 0.02, s * 0.02)
    p.setBrush(QColor(255, 255, 255, 190))
    p.drawRoundedRect(QRectF(s * 0.24, s * 0.735, s * 0.38, s * 0.07), s * 0.035, s * 0.035)
    # Línea de escaneo decorativa
    pen = QPen(QColor(255, 255, 255, 90))
    pen.setWidthF(max(2.0, s * 0.018))
    p.setPen(pen)
    p.drawLine(QPointF(s * 0.16, s * 0.20), QPointF(s * 0.42, s * 0.20))
    p.end()
    return pm


def make_icon() -> QIcon:
    icon = QIcon()
    for sz in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(make_pixmap(sz))
    return icon


def save_icon_png(path: str, size: int = 256) -> bool:
    try:
        return bool(make_pixmap(size).save(path, "PNG"))
    except Exception:
        return False
