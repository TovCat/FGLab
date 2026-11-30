"""Neutral presentation primitives shared by the Studio layouts."""
from functools import lru_cache
from PySide6.QtCore import Qt, QRect, QSize
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap, QPalette
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel, QPushButton, QBoxLayout, QHBoxLayout, QSizePolicy, QStyle, QStyleOptionButton, QStylePainter, QVBoxLayout, QWidget

@lru_cache(maxsize=128)
def glyph(key, color='#b7c7d4', size=18, dpr=1.):
    from .nci_icons import SYMBOLS
    path=SYMBOLS.get(key, SYMBOLS.get('i-gear', ''))
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{path}</svg>'
    pix=QPixmap(round(size*dpr),round(size*dpr))
    pix.setDevicePixelRatio(dpr)
    pix.fill(Qt.GlobalColor.transparent)
    painter=QPainter(pix)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return QIcon(pix)

def studio_layout(widget):
    layout=QVBoxLayout(widget)
    layout.setContentsMargins(16,13,16,9)
    layout.setSpacing(9)
    return layout

def label(text,kind='studioCaption'):
    w=QLabel(text);w.setObjectName(kind);return w


class ViewButton(QPushButton):
    available=False
    def paintEvent(self,event):
        super().paintEvent(event);p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor('#6cc5a4' if self.available else '#daa866'));p.drawEllipse(self.width()-16,self.height()//2-3,7,7)


def command(text,call,key=None,primary=False,view=False):
    w=ViewButton(text) if view else QPushButton(text);w.setFixedHeight(33);w.setCursor(Qt.CursorShape.PointingHandCursor)
    w.clicked.connect(lambda checked=False:call())
    if key:w.setIcon(glyph(key));w.setIconSize(QSize(17,17))
    if primary:w.setProperty('transferRole','primary')
    return w



class RailCommand(QPushButton):
    """Keep the icon and status at fixed anchors; only the title can elide."""
    available=False
    def __init__(self,title,call,status=False):
        super().__init__(title);self.show_status=status;self.setCheckable(status)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.setFixedHeight(37);self.setIconSize(QSize(17,17));self.setToolTip(title)
        self.setCursor(Qt.CursorShape.PointingHandCursor);self.clicked.connect(lambda *_:call())

    def paintEvent(self,event):
        painter=QStylePainter(self);option=QStyleOptionButton();self.initStyleOption(option)
        icon,caption=self.icon(),option.text;option.icon=QIcon();option.text=''
        painter.drawControl(QStyle.ControlElement.CE_PushButton,option)
        size=self.iconSize();x=10;cy=self.height()//2
        icon.paint(painter,QRect(x,cy-size.height()//2,size.width(),size.height()),
                   mode=QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled)
        left=x+size.width()+6;right=24 if self.show_status else 6
        bounds=QRect(left,0,max(0,self.width()-left-right),self.height())
        if painter.fontMetrics().horizontalAdvance(caption)>bounds.width():
            font=painter.font();font.setPixelSize(11);painter.setFont(font)
        painter.drawItemText(bounds,Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft,
                             option.palette,self.isEnabled(),painter.fontMetrics().elidedText(caption,Qt.TextElideMode.ElideRight,bounds.width()),QPalette.ColorRole.ButtonText)
        if self.show_status:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing);painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#6cc5a4' if self.available else '#daa866'));painter.drawEllipse(self.width()-16,cy-3,7,7)


class ElidedLabel(QLabel):
    """Native vector text with a zero horizontal minimum, as in Studio's UI."""
    def minimumSizeHint(self):return QSize(0,self.fontMetrics().height())
    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.setFont(self.font());painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        painter.drawText(self.rect(),Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,self.fontMetrics().elidedText(self.text(),Qt.TextElideMode.ElideRight,max(0,self.width())))

class MoleculeHeader(QWidget):
    def __init__(self,owner):
        super().__init__();self._wide=True;self.captions=[]
        self.row=QBoxLayout(QBoxLayout.Direction.LeftToRight,self)
        self.row.setContentsMargins(2,2,2,2);self.row.setSpacing(12)
        self.actions=QWidget();actions=QHBoxLayout(self.actions);actions.setContentsMargins(0,0,0,0);actions.setSpacing(8)
        for button,width in ((owner.new,109),(owner.import_button,154),(owner.properties_button,121)):
            button.setFixedSize(width,34);actions.addWidget(button)
        actions.addStretch()
        self.row.addWidget(self.actions,0,Qt.AlignmentFlag.AlignBottom)
        self.selectors=QWidget();selectors=QHBoxLayout(self.selectors);selectors.setContentsMargins(0,0,0,0);selectors.setSpacing(8)
        for title,combo,stretch in [('СТАРТОВАЯ ГЕОМЕТРИЯ',owner.source,45),('ПРОИЗВОДНАЯ ГЕОМЕТРИЯ',owner.derived,55)]:
            host=QWidget();block=QVBoxLayout(host);block.setContentsMargins(0,0,0,0);block.setSpacing(4)
            caption=QLabel(title);caption.setFixedHeight(11);caption.setStyleSheet('font-size:10px;letter-spacing:.8px;')
            combo.setFixedHeight(34);combo.setMinimumWidth(0)
            combo.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
            self.captions.append(caption);block.addWidget(caption);block.addWidget(combo);selectors.addWidget(host,stretch)
        self.row.addWidget(self.selectors,1,Qt.AlignmentFlag.AlignBottom)
        self.setMinimumWidth(0);self.setFixedHeight(53)
    def resizeEvent(self,event):
        wide=self.width()>=944
        if wide!=self._wide:
            self._wide=wide
            self.row.setDirection(QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom)
            self.row.setSpacing(12 if wide else 8);self.setFixedHeight(53 if wide else 95)
        super().resizeEvent(event)

class Wordmark(QWidget):
    """Native hinted type at final DPR; no scaled SVG text bitmap."""
    def __init__(self,parent=None,*,suffix=''):
        super().__init__(parent);self.suffix=suffix;self.ink='#F2F7FF';self.accent='#83A9F7';self.setFixedSize(106,40)
        if suffix:
            from PySide6.QtGui import QFontMetricsF
            self.setFixedWidth(round(QFontMetricsF(self.brand_font()).horizontalAdvance('FGLab'+suffix))+6)
    def set_colors(self,ink,accent):self.ink=ink;self.accent=accent;self.update()
    @staticmethod
    def brand_font():
        from PySide6.QtGui import QFont
        font=QFont();font.setFamilies(['Segoe UI Variable Text','Segoe UI','Arial','DejaVu Sans']);font.setPixelSize(29);font.setWeight(QFont.Weight.Bold);font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing,-1.7);font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        return font
    def paintEvent(self,event):
        from PySide6.QtGui import QFontMetricsF,QColor
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.TextAntialiasing);font=self.brand_font();p.setFont(font)
        p.setPen(QColor(self.ink));p.drawText(0,30,'FG');x=QFontMetricsF(font).horizontalAdvance('FG');p.setPen(QColor(self.accent));p.drawText(round(x),30,'Lab')
        if self.suffix:
            p.setPen(QColor(self.ink));p.drawText(round(x+QFontMetricsF(font).horizontalAdvance('Lab')),30,self.suffix)
