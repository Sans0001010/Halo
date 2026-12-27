from pathlib import Path
from PySide6.QtCore import Qt,QRectF
from PySide6.QtGui import QPainter, QPixmap, QPainterPath
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QLabel,QFrame,QPushButton,QVBoxLayout,QHBoxLayout,QWidget,
                               QScrollArea,QSizePolicy)

ASSET=Path(__file__).resolve().parents[1]/"web"
QSS="""
QWidget{font-family:"Microsoft YaHei UI"; font-size:14px;color:#232327}
QMainWindow,QWidget#desk,QDialog{background:#ffffff}
QWidget#side{background:#fcfdfb;border-right:1px solid #dce6df}
QWidget#side QLabel{background:transparent}
QLabel#title{font-size:19px;font-weight:650;color:#18181b}
QLabel#subtitle{font-weight:600;font-size:15px}
QLabel#muted{color:#676772;font-size:13px}
QLabel#bar{font-size:24px;font-weight:660;color:#153730}
QLabel#brand{font:700 29px "Segoe UI";color:#12322e}
QLabel#context{color:#52525c;font-weight:600;background:#f4f4f6;border-radius:11px;padding:6px 13px}
QLabel#notice{color:#ffffff;background:#242427;border-radius:12px;padding:10px 17px;font-weight:550}
QFrame#card{border:1px solid #e7e7eb;background:white;border-radius:19px}
QScrollArea,QStackedWidget{border:none;background:transparent}
QScrollBar:vertical{border:0;background:transparent;width:9px;margin:3px 0}
QScrollBar::handle:vertical{border-radius:4px;background:#d1d1d6;min-height:32px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0}
QPushButton{border:1px solid transparent;background:#f3f3f5;color:#27272a;
            border-radius:10px;padding:7px 12px;min-height:21px;font-weight:550}
QPushButton:hover{background:#e8e8ec}
QPushButton:pressed,QPushButton:checked{background:#e2e2e6;color:#18181b}
QPushButton#nav{text-align:left;min-height:28px;background:transparent;color:#36534d;
                border-radius:12px;padding:7px 15px;font-size:15px}
QPushButton#nav:hover{background:#eef5f1}
QPushButton#nav:checked{background:#dcefe6;color:#0e5d50;font-weight:650}
QPushButton#primary{background:#202023;color:white}
QPushButton#primary:hover{background:#404046}
QPushButton#danger{background:#ffede8;color:#a33724}
QPushButton#danger:hover{background:#ffded6}
QPushButton:disabled,QPushButton#primary:disabled,QPushButton#danger:disabled{background:#f6f6f7;color:#888891}
QLineEdit,QPlainTextEdit,QTextEdit,QTextBrowser,QComboBox,QAbstractSpinBox,QListWidget{
 background:#ffffff;border:1px solid #dedee3;border-radius:10px;padding:7px;min-height:22px;
 selection-background-color:#36363e;selection-color:white}
QLineEdit:focus,QPlainTextEdit:focus,QTextEdit:focus,QPushButton:focus,QComboBox:focus{border:1px solid #777781}
QAbstractItemView{selection-background-color:#e4e4e8;selection-color:#212127;background:white}
QCheckBox,QRadioButton{spacing:8px;padding:3px;color:#42424a}
QCheckBox::indicator{width:17px;height:17px}
QSlider::groove:horizontal{height:7px;background:#ececf0;border-radius:3px}
QSlider::sub-page:horizontal{background:#303035;border-radius:3px}
QSlider::handle:horizontal{background:white;border:3px solid #202024;width:17px;margin:-8px 0;border-radius:11px}
QToolTip{background:white;color:#242429;border:1px solid #dddde3}
"""

from .chat_style import CHAT_QSS
QSS += CHAT_QSS

def label(text="",kind="",*,wrap=False):
    w=QLabel()
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setText(text)
    w.setWordWrap(wrap)
    if kind: w.setObjectName(kind)
    return w

def button(text,fun,kind=""):
    b=QPushButton(text)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(lambda checked=False:fun())
    if kind:b.setObjectName(kind)
    return b

def layout(parent=None,*,h=False,pad=0,gap=12):
    l=(QHBoxLayout if h else QVBoxLayout)(parent)
    l.setContentsMargins(pad,pad,pad,pad)
    l.setSpacing(gap)
    return l

def line(*widgets,gap=8):
    l=layout(h=True,gap=gap)
    for w in widgets:
        if w is None:l.addStretch()
        elif isinstance(w,tuple): l.addWidget(*w)
        else:l.addWidget(w)
    return l

def card(parent,title=None,stretch=0):
    f=QFrame()
    f.setObjectName("card")
    l=layout(f,pad=21,gap=13)
    if title: l.addWidget(label(title,"title"))
    parent.addWidget(f,stretch)
    return l

def scroll(widget):
    box=QScrollArea()
    box.setWidgetResizable(True)
    box.setWidget(widget)
    widget.setAutoFillBackground(False)
    box.viewport().setAutoFillBackground(False)
    box.setFrameShape(QFrame.Shape.NoFrame)
    return box

def erase(l):
    while l.count():
        item=l.takeAt(0)
        if w:=item.widget():
            w.hide()
            w.deleteLater()
        elif item.layout():
            erase(item.layout())

class Valley(QWidget):
    def __init__(self):
        super().__init__()
        # Render the local illustration once. No browser or script interpreter.
        self.image=QPixmap(1950,465)
        self.image.fill(Qt.GlobalColor.transparent)
        svg=(ASSET/"valley.svg").read_bytes().replace(b"<use href=",b"<use xlink:href=")
        svg=svg.replace(b"<svg ",b'<svg xmlns:xlink="http://www.w3.org/1999/xlink" ',1)
        art=QSvgRenderer(svg)
        painter=QPainter(self.image)
        art.render(painter)
        painter.end()
        self.setMinimumHeight(182)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing|QPainter.RenderHint.SmoothPixmapTransform)
        clip=QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()),22,22)
        p.setClipPath(clip)
        p.fillRect(self.rect(),"#143f3f")
        h=self.height()*self.image.width()/max(self.width(),1)
        p.drawPixmap(QRectF(self.rect()),self.image,QRectF(0,(self.image.height()-h)/2,self.image.width(),h))
        p.end()
