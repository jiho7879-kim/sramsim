"""Fast, dependency-free Qt painter for model comparison curves.

All display work is bounded by the number of X points; csv/DB IO is external.
"""
from __future__ import annotations

import math
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

_PALETTE = ('#2664c9', '#dc5b39', '#2a9869', '#8b53c7', '#b58224')


class ComparisonPlot(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(330)
        self.setAutoFillBackground(False)
        self.series = []
        self.xlabel = 'Temperature (°C)'
        self.ylabel = ''
        self.caption = 'Select a KPI curve'

    def set_curves(self, series, xlabel, ylabel, caption=''):
        self.series = series
        self.xlabel = xlabel
        self.ylabel = ylabel
        self.caption = caption
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor('#ffffff'))
        w, h = self.width(), self.height()
        p.setPen(QColor('#26435e'))
        p.setFont(QFont('Arial', 10))
        if not self.series:
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                       self.caption or 'No points for this selection')
            p.end()
            return
        points = [pair for s in self.series for pair in s.get('points', [])
                  if all(math.isfinite(float(v)) for v in pair)]
        if not points:
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, 'No finite plot points')
            p.end()
            return
        xvals, yvals = [t[0] for t in points], [t[1] for t in points]
        xmin, xmax = min(xvals), max(xvals)
        ymin, ymax = min(yvals), max(yvals)
        if xmin == xmax:
            xmin -= 1; xmax += 1
        if ymin == ymax:
            padding = max(abs(ymin)*0.08, 1e-6)
            ymin -= padding; ymax += padding
        else:
            padding = (ymax - ymin)*0.08
            ymin -= padding; ymax += padding
        # Reserve room for axis labels, labels on both sides, and legend.
        graph = QRectF(89, 53, max(80, w-118), max(90, h-150))
        def sx(x): return graph.left() + (x-xmin)/(xmax-xmin)*graph.width()
        def sy(y): return graph.bottom() - (y-ymin)/(ymax-ymin)*graph.height()
        p.setPen(QPen(QColor('#e2e9f2'), 1))
        for t in range(6):
            xx = graph.left() + t*graph.width()/5
            yy = graph.top() + t*graph.height()/5
            p.drawLine(QPointF(xx,graph.top()), QPointF(xx,graph.bottom()))
            p.drawLine(QPointF(graph.left(), yy), QPointF(graph.right(), yy))
        p.setPen(QPen(QColor('#51637a'), 1))
        for t in range(6):
            xx = xmin+(xmax-xmin)*t/5
            yy = ymax-(ymax-ymin)*t/5
            p.drawText(QRectF(sx(xx)-34,graph.bottom()+5,68,22),Qt.AlignmentFlag.AlignHCenter, f'{xx:g}')
            p.drawText(QRectF(4,sy(yy)-10,76,22),Qt.AlignmentFlag.AlignRight, f'{yy:.4g}')
        p.setPen(QPen(QColor('#263e59'), 1.3))
        p.drawLine(graph.bottomLeft(),graph.topLeft())
        p.drawLine(graph.bottomLeft(),graph.bottomRight())
        p.drawText(QRectF(graph.left(),h-98,graph.width(),22),Qt.AlignmentFlag.AlignHCenter,self.xlabel)
        p.drawText(QRectF(2,3,w-4,22),Qt.AlignmentFlag.AlignHCenter,self.caption[:140])
        p.drawText(QRectF(6,30,200,20),Qt.AlignmentFlag.AlignLeft,self.ylabel)
        for idx, s in enumerate(self.series):
            values = [(float(x),float(y)) for x,y in s.get('points', [])
                      if math.isfinite(float(x)) and math.isfinite(float(y))]
            values.sort()
            color = QColor(_PALETTE[idx%len(_PALETTE)])
            p.setPen(QPen(color,2.2))
            for a,b in zip(values,values[1:]):
                p.drawLine(QPointF(sx(a[0]),sy(a[1])),QPointF(sx(b[0]),sy(b[1])))
            p.setBrush(color)
            for x,y in values:
                p.drawEllipse(QPointF(sx(x),sy(y)),3,3)
            p.setBrush(Qt.BrushStyle.NoBrush)
            lx = graph.left() + (idx % 4) * max(145, graph.width()/4)
            p.setPen(QPen(color,3))
            ly = h-68 + (idx // 4)*27
            p.drawLine(QPointF(lx, ly), QPointF(lx+20,ly))
            p.setPen(QColor('#30445e'))
            p.drawText(QRectF(lx+25,ly-11,130,22),Qt.AlignmentFlag.AlignLeft,s.get('name','')[:18])
        p.end()
