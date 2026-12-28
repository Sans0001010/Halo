"""Brief native transitions. Follow Windows animation preferences, stop when hidden."""
import ctypes
from functools import lru_cache
from PySide6.QtCore import Qt, QTimer, QElapsedTimer, QPropertyAnimation, QEasingCurve, QRectF
from PySide6.QtGui import QPainter, QLinearGradient, QColor, QPen, QBrush
from PySide6.QtWidgets import QApplication, QLabel, QGraphicsOpacityEffect


@lru_cache(maxsize=1)
def enabled():
    if QApplication.platformName()=="offscreen":
        return False
    flag=ctypes.c_int()
    try:
        return bool(ctypes.windll.user32.SystemParametersInfoW(0x1042,0,ctypes.byref(flag),0) and flag.value)
    except (OSError,AttributeError):
        return False


def appear(widget):
    if not enabled() or widget.graphicsEffect():
        return
    effect=QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    anim=QPropertyAnimation(effect,b"opacity",effect)
    anim.setDuration(160)
    anim.setStartValue(.32)
    anim.setEndValue(1.)
    anim.setEasingCurve(QEasingCurve.OutCubic)
    anim.finished.connect(lambda:QTimer.singleShot(0,widget,lambda:widget.setGraphicsEffect(None)))
    anim.start()


class PendingLabel(QLabel):
    def __init__(self, text):
        super().__init__(text)
        self.setObjectName("quiet")
        self.setWordWrap(True)
        self.setTextFormat(Qt.PlainText)
        self.pending=True
        self.clock=QElapsedTimer()
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.update)

    def showEvent(self,event):
        super().showEvent(event)
        if enabled() and self.pending:
            self.clock.start()
            self.timer.start(34)

    def hideEvent(self,event):
        self.timer.stop()
        super().hideEvent(event)

    def setText(self,text):
        self.timer.stop()
        self.pending=False
        self.setObjectName("botMessage")
        self.style().polish(self)
        super().setText(text)

    def paintEvent(self,event):
        if not self.pending or not self.timer.isActive():
            return super().paintEvent(event)
        p=QPainter(self)
        p.setRenderHint(QPainter.TextAntialiasing)
        w=self.fontMetrics().horizontalAdvance(self.text())+2
        x=(self.clock.elapsed()%1600)/1600*(w+95)-65
        band=QLinearGradient(x,0,x+64,0)
        for i,c in ((0,"#76777d"),(.5,"#22232a"),(1,"#76777d")):
            band.setColorAt(i,QColor(c))
        p.setPen(QPen(QBrush(band),1))
        p.drawText(QRectF(0,0,w,self.height()),Qt.AlignLeft|Qt.AlignVCenter,self.text())
        p.end()
