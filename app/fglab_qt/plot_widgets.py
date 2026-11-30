"""Qt vector line-width control, matching the native Plot Studio choices."""
from PySide6.QtCore import Qt,QSize
from PySide6.QtGui import QPainter,QPen
from PySide6.QtWidgets import QComboBox,QStyledItemDelegate,QStyle,QStyleOptionComboBox,QStylePainter,QProxyStyle

LINE_WIDTHS=(.5,.8,1.,*(i/2 for i in range(3,41)))

class ListPopupStyle(QProxyStyle):
    def styleHint(self,hint,option=None,widget=None,returnData=None):
        if hint==QStyle.StyleHint.SH_ComboBox_Popup:return 0
        return super().styleHint(hint,option,widget,returnData)

class WidthDelegate(QStyledItemDelegate):
    def paint(self,painter,option,index):
        super().paint(painter,option,index)
        value=index.data(Qt.ItemDataRole.UserRole)
        if value is None:return
        painter.save();painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color=option.palette.highlightedText().color() if option.state&QStyle.StateFlag.State_Selected else option.palette.text().color()
        painter.setPen(QPen(color,min(float(value)*painter.device().logicalDpiY()/72,option.rect.height()-6),Qt.PenStyle.SolidLine,Qt.PenCapStyle.FlatCap))
        painter.drawLine(option.rect.left()+55,option.rect.center().y(),option.rect.right()-9,option.rect.center().y());painter.restore()
    def sizeHint(self,option,index):return QSize(132,max(32,option.fontMetrics.height()+10))

class LineWidthChoice(QComboBox):
    def __init__(self,parent=None):
        super().__init__(parent);self.popup_style=ListPopupStyle('Fusion');self.popup_style.setParent(self);self.setStyle(self.popup_style);self.setEditable(False);self.setMaxVisibleItems(7);self.setMinimumContentsLength(10);self.setItemDelegate(WidthDelegate(self))
        for value in LINE_WIDTHS:self.addItem(f'{value:g}',value)
    def setCurrentText(self,text):
        # Preserve an imported 0, 2.75 etc. without rounding it to the preset list.
        index=self.findText(text)
        if text and index<0:
            try:value=float(text)
            except ValueError:value=None
            self.addItem(text,value);index=self.count()-1
        self.setCurrentIndex(index)
    def paintEvent(self,event):
        painter=QStylePainter(self);option=QStyleOptionComboBox();self.initStyleOption(option);option.currentText='';painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox,option)
        rect=self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox,option,QStyle.SubControl.SC_ComboBoxEditField,self)
        painter.setPen(self.palette().text().color());painter.drawText(rect.adjusted(4,0,-45,0),Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,self.currentText())
        value=self.currentData()
        if value and value>0:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing);painter.setPen(QPen(self.palette().text().color(),min(value*self.logicalDpiY()/72,rect.height()-6)))
            painter.drawLine(rect.right()-39,rect.center().y(),rect.right()-4,rect.center().y())


class StrokeChoice(QComboBox):
    """Show actual Matplotlib line and marker glyphs in the list."""
    def __init__(self,values,kind,parent=None):
        super().__init__(parent)
        self.kind=kind
        self.setIconSize(QSize(43,18))
        for value in values:self.add_value(value)

    def add_value(self,value):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QColor,QIcon,QPixmap,QPainterPath
        from matplotlib.markers import MarkerStyle
        from matplotlib.path import Path
        from fglab_core.plot_fields import DASHES, STROKE_NAMES
        pixmap=QPixmap(43,18)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter=QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen=QPen(QColor('#82aff0'),1.7)
        if self.kind=='marker' and value not in ('None','Исходный',''):
            try:
                marker=MarkerStyle(value)
                path=marker.get_path().transformed(marker.get_transform())
                qpath=QPainterPath()
                for coords,code in path.iter_segments(simplify=False):
                    pts=[QPointF(21.5+x*13,9-y*13) for x,y in zip(coords[::2],coords[1::2])]
                    if code==Path.MOVETO:qpath.moveTo(pts[0])
                    elif code==Path.LINETO:qpath.lineTo(pts[0])
                    elif code==Path.CURVE3:qpath.quadTo(*pts)
                    elif code==Path.CURVE4:qpath.cubicTo(*pts)
                    elif code==Path.CLOSEPOLY:qpath.closeSubpath()
                painter.setPen(pen)
                painter.drawPath(qpath)
            except ValueError:
                pass
        elif self.kind=='linestyle' and value!='None':
            dash={'--':(5,3),'-.':(5,2,1,2),':':(1,2),**DASHES}.get(value)
            if dash:pen.setDashPattern(dash)
            painter.setPen(pen)
            painter.drawLine(3,9,40,9)
        painter.end()
        self.addItem(QIcon(pixmap),STROKE_NAMES.get(value,value),value)
        return self.count()-1

    def setCurrentText(self,value):
        if not value:
            self.setCurrentIndex(-1)
            return
        index=self.findData(value)
        self.setCurrentIndex(index if index>=0 else self.add_value(value))


def workspace_icon(kind,ink='#b9d1f1'):
    from PySide6.QtCore import QByteArray,QRectF
    from PySide6.QtGui import QIcon,QPixmap
    from PySide6.QtSvg import QSvgRenderer
    paths={
        'text':'M4 6h16M12 6v14M8 20h8',
        'line':'M4 19 20 5',
        'arrow':'M4 19 20 5M11 5h9v9',
        'rect':'M4 6h16v12H4Z',
        'ellipse':'M20 12a8 6 0 1 1-16 0 8 6 0 1 1 16 0',
        'picture':'M3 5h18v14H3ZM4 16l5-5 4 4 3-3 5 4M15 9h2',
        'point':'M4 18l4-6 4 2 6-8m0 5v-5h-5M4 21h16',
        'read':'M12 3v5m0 8v5M3 12h5m8 0h5M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
        'graph':'M4 4v16h16M6 16l5-5 4 2 5-7',
        'table':'M3 5h18v14H3ZM3 10h18M3 14h18M9 5v14M15 5v14',
    }
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{paths[kind]}" fill="none" stroke="{ink}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    image=QPixmap(36,36)
    image.fill(Qt.GlobalColor.transparent)
    image.setDevicePixelRatio(2)
    painter=QPainter(image)
    QSvgRenderer(QByteArray(svg.encode())).render(painter,QRectF(0,0,18,18))
    painter.end()
    return QIcon(image)
