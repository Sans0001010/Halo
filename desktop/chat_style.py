"""Small vector controls for the native conversation view."""
from PySide6.QtCore import Qt, QSize, QRectF, QPointF, QTimer, QElapsedTimer
from .motion import enabled
import math
from PySide6.QtGui import QIcon, QPainter, QPen, QPixmap, QColor, QConicalGradient
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

LINES = {
    "panel": "M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2z M9 4v16",
    "search": "M17 10.5a6.5 6.5 0 1 0-13 0 6.5 6.5 0 1 0 13 0 M15 15l6 6",
    "wave": "M3 10v4M7.5 6v12M12 3v18M16.5 7v10M21 10v4",
    "menu": "M3.5 7.5h17 M3.5 15.5h11",
    "new": "M12 4H6a3 3 0 0 0-3 3v11a3 3 0 0 0 3 3h11a3 3 0 0 0 3-3v-6 M17 4l3 3 M10 11l8.2-8.2a2.12 2.12 0 0 1 3 3L13 14l-4 1z",
    "back": "M20 12H4M11 5l-7 7 7 7",
    "plus": "M5 12h14 M12 5v14",
    "up": "M12 19V5 M5.5 11.5 12 5l6.5 6.5",
    "mic": "M8.5 6a3.5 3.5 0 1 1 7 0v5a3.5 3.5 0 1 1-7 0z M5 10.5v.5a7 7 0 0 0 14 0v-.5 M12 18v3",
    "copy": "M8 10q0-2 2-2h9q2 0 2 2v9q0 2-2 2h-9q-2 0-2-2z M16 5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9q0 2 2 2",
    "retry": "M4 11a8 8 0 1 1 2.5 7 M4 5v6h6",
    "check": "M4 12l5 5L20 6",
    "sound": "M3 9h4l5-4v14l-5-4H3z M16 8q4 4 0 8 M19 5q7 7 0 14",
    "more": "M4 12h.01 M12 12h.01 M20 12h.01",
    "clock": "M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18 M12 7v5l3 2",
    "private": "M5 12q0-2 2-2h10q2 0 2 2v7q0 2-2 2H7q-2 0-2-2z M8 10V7a4 4 0 1 1 8 0v3",
    "stop": "M8 7h8q1 0 1 1v8q0 1-1 1H8q-1 0-1-1V8q0-1 1-1z",
    "tasks": "M3.5 6.5 6 9l4-5M13 7h8M3.5 16.5 6 19l4-5M13 17h8",
    "chat": "M21 11.5a9 8.5 0 1 0-16.2 5L3 21l5.5-1.6A9 8.5 0 0 0 21 11.5z",
    "settings": "M4 7h5M13 7h7M4 17h9M17 17h3 M9 7a2 2 0 1 0 4 0 2 2 0 1 0-4 0 M13 17a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
    "down": "M7 10l5 5 5-5",
}


def icon(name, color="#242427"):
    path = LINES.get(name, name)
    weight = 3.2 if name == "more" else 2.25 if name == "up" else 1.75
    fill = color if name == "stop" else "none"
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path d="{path}" stroke="{color}" fill="{fill}" stroke-width="{weight}"'
           ' stroke-linecap="round" stroke-linejoin="round"/></svg>')
    pm = QPixmap(72,72)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return QIcon(pm)


def tool(name, caption, callback, *, size=38, glyph=21, kind="tool", ink="#242427"):
    from .theme import button
    b = button("", callback, kind)
    b.setIcon(icon(name, ink))
    b.setIconSize(QSize(glyph,glyph))
    b.ensurePolished()
    b.setFixedSize(size,size)
    b.setToolTip(caption)
    b.setAccessibleName(caption)
    return b


class HaloMark(QWidget):
    """A single woven ring. Drawn at screen resolution even on scaled displays."""
    def __init__(self, size=76):
        super().__init__()
        self.setFixedSize(size,size)
        self.setAccessibleName("Halo")
        self.clock=QElapsedTimer()
        self.live=False
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.update)

    def showEvent(self,event):
        super().showEvent(event)
        if self.width()>40 and enabled():
            self.clock.start()
            self.timer.start(42)

    def hideEvent(self,event):
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.width()/2,self.height()/2)
        p.scale(self.width()/80,self.height()/80)
        if self.timer.isActive():
            sec=self.clock.elapsed()/1000
            if self.width()<100:
                progress=min(1,sec/.7)
                p.rotate(-16*(1-progress)**3)
                scale=1-.12*(1-progress)**3
                if progress>=1:self.timer.stop()
            else:
                p.rotate(sec*10)
                scale=.93+(.065 if self.live else .025)*math.sin(sec*(5.8 if self.live else 2))
            p.scale(scale,scale)
        gradient=QConicalGradient(QPointF(0,0),30)
        for pos,tone in ((0,"#17171b"),(.33,"#656679"),(.66,"#121216"),(.84,"#444553"),(1,"#17171b")):
            gradient.setColorAt(pos,QColor(tone))
        p.setPen(QPen(gradient, 1.4 if self.width()>40 else 2.5))
        for i in range(14 if self.width()>40 else 7):
            p.drawEllipse(QRectF(-33,-23,66,46))
            p.rotate(180/(14 if self.width()>40 else 7))
        p.end()


CHAT_QSS = """
QWidget#desk,QMainWindow{background:#ffffff}
QWidget#side{background:#f7f7f8;border-right:1px solid #eeeeef}
QLabel#brand{font:600 18px 'Segoe UI';color:#18181a}
QLabel#bar{font-size:17px;font-weight:600;color:#1b1b1e}
QLabel#question{font-size:26px;font-weight:600;color:#1b1b1d}
QLabel#userMessage{background:#f3f3f5;color:#19191c;font-size:16px;padding:9px 15px;border-radius:19px}
QLabel#botMessage{background:transparent;color:#202024;font-size:16px;padding:1px 0}
QLabel#quiet{color:#71717a;font-size:13px}
QFrame#composer{background:white;border:1px solid #dadade;border-radius:20px}
QFrame#composer[focus="true"]{border:1px solid #c7c7ce}
QPlainTextEdit#entry,QPlainTextEdit#entry:focus{background:transparent;border:none;padding:0;font-size:16px;
    color:#202024;selection-background-color:#d8e5fe;selection-color:#17171a}
QPushButton#tool,QPushButton#mini,QPushButton#ghost,QPushButton#send{
    border:none;min-height:0px;padding:0;background:transparent;border-radius:12px}
QPushButton#tool{min-height:34px}
QPushButton#mini{border-radius:8px;min-height:30px}
QPushButton#ghost{border-radius:18px;background:#f3f3f5}
QPushButton#tool:hover,QPushButton#ghost:hover,QPushButton#mini:hover{background:#ececf0}
QPushButton#tool:pressed,QPushButton#ghost:pressed,QPushButton#mini:pressed{background:#e1e1e5}
QPushButton#tool:focus,QPushButton#mini:focus,QPushButton#ghost:focus{border:1px solid #aaaaaf}
QPushButton#call{color:white;background:#1c1c1e;border-radius:18px;font-size:13px;padding:0;min-height:34px;}
QPushButton#call:hover{background:#39393d}
QPushButton#call:disabled{background:#e4e4e8;color:#66666d}
QPushButton#send{min-height:36px;border-radius:18px;background:#1c1c1e}
QPushButton#send:hover{background:#39393d}
QPushButton#send:disabled{background:#e4e4e8}
QPushButton#nav{font-size:14px;background:transparent;color:#28282a;border-radius:9px;text-align:left;
 padding:7px 10px;min-height:24px;font-weight:400}
QPushButton#nav:hover{background:#efeff2}
QPushButton#nav:checked{background:#eaeaec;color:#171719;font-weight:550}
QPushButton#nav:focus{border:1px solid #b9bac1}
QPushButton#inline{background:#f4f4f6;border-radius:13px;font-size:13px;font-weight:400;color:#44444e;padding:3px 10px}
QPushButton#inline:hover{background:#eaeaec}
QMenu{background:#fff;border:1px solid #dcdce1;border-radius:10px;padding:6px;font-size:14px}
QMenu::item{padding:9px 24px 9px 35px;border-radius:6px}
QMenu::item:selected{background:#f0f0f3;color:#111113}
QMenu::separator{height:1px;background:#ededf0;margin:5px}
QMenu::icon{padding-left:8px}
"""
