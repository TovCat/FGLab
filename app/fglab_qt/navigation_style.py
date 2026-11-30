"""Native tree semantics with the Studio palette and visible branch guides."""
from PySide6.QtCore import Qt,QRectF,QSize,QPoint,QPointF,QPersistentModelIndex
from PySide6.QtGui import QColor,QFont,QFontMetrics,QPen
from .icons import icon
from PySide6.QtWidgets import QStyledItemDelegate,QStyle,QTreeWidget


class NavigationTree(QTreeWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.colors={};self._pressed_group=None
        self.setRootIsDecorated(True)
        self.setIndentation(23)
        self.setExpandsOnDoubleClick(False)
        self.setMouseTracking(True)
        self.setUniformRowHeights(False)

    @staticmethod
    def has_visible_children(item):
        return any(not item.child(i).isHidden() for i in range(item.childCount()))

    def has_next(self,item):
        parent=item.parent()
        if parent is None:
            return False
        pos=parent.indexOfChild(item)
        return any(not parent.child(i).isHidden() for i in range(pos+1,parent.childCount()))

    def prepare_items(self):
        def visit(item):
            item.setToolTip(0,item.text(0))
            for i in range(item.childCount()):visit(item.child(i))
        for i in range(self.topLevelItemCount()):visit(self.topLevelItem(i))

    def group_at(self,point):
        if not self.viewport().rect().contains(point):return None
        # itemAt may reject the indentation or the area past the text.
        item=self.itemAt(point) or self.itemAt(QPoint(self.viewport().width()//2,point.y()))
        return item if item and not item.isDisabled() and self.has_visible_children(item) else None

    def mousePressEvent(self,event):
        item=self.group_at(event.position().toPoint())
        if event.button()==Qt.MouseButton.LeftButton and item is not None:
            self._pressed_group=QPersistentModelIndex(self.indexFromItem(item))
            self.setFocus(Qt.FocusReason.MouseFocusReason);event.accept();return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self._pressed_group is not None:
            pressed,self._pressed_group=self._pressed_group,None
            item=self.group_at(event.position().toPoint())
            if item is not None and pressed==self.indexFromItem(item):
                item.setExpanded(not item.isExpanded())
            event.accept();return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self.group_at(event.position().toPoint()):
            event.accept();return
        super().mouseDoubleClickEvent(event)

    def drawBranches(self,painter,rect,index):
        if not self.colors:return super().drawBranches(painter,rect,index)
        item=self.itemFromIndex(index)
        painter.fillRect(rect,QColor(self.colors['sidebar']))
        if item is None or item.parent() is None:return
        x,y=rect.right()-12,rect.center().y()
        painter.save();painter.setPen(QColor(self.colors['outline']))
        painter.drawLine(x,rect.top(),x,rect.bottom()+1 if self.has_next(item) else y)
        painter.drawLine(x,y,x+7,y)
        painter.restore()


class NavigationDelegate(QStyledItemDelegate):
    def __init__(self,tree):super().__init__(tree);self.tree=tree;self.colors={}
    def sizeHint(self,option,index):return QSize(super().sizeHint(option,index).width(),39 if index.parent().isValid() else 45)
    def paint(self,painter,option,index):
        p=self.colors
        if not p:return super().paint(painter,option,index)
        nested=index.parent().isValid();rect=QRectF(option.rect).adjusted(1 if nested else -15,3,-2,-3)
        selected=bool(option.state&QStyle.StateFlag.State_Selected)
        hover=bool(option.state&QStyle.StateFlag.State_MouseOver)
        enabled=bool(option.state&QStyle.StateFlag.State_Enabled)
        item=self.tree.itemFromIndex(index)
        group=self.tree.has_visible_children(item) if item is not None else False
        painter.save();painter.setRenderHint(painter.RenderHint.Antialiasing);painter.setPen(Qt.PenStyle.NoPen)
        if selected or hover:
            painter.setBrush(QColor(p['selected'] if selected else p['navHover']))
            painter.drawRoundedRect(rect,6,6)
        if selected:
            painter.setBrush(QColor(p['accent']))
            painter.drawRoundedRect(QRectF(rect.left()+4,rect.center().y()-10,3,20),1.5,1.5)
        font=QFont(option.font);font.setPixelSize(13 if not index.parent().isValid() else 12)
        font.setWeight(QFont.Weight.DemiBold if selected else QFont.Weight.Normal)
        if QFontMetrics(font).horizontalAdvance(str(index.data() or ''))>rect.width()-17 and index.parent().isValid():
            font.setPixelSize(11)
        painter.setFont(font)
        painter.setPen(QColor(p['disabled'] if not enabled else p['navActiveInk'] if selected else p['ink'] if group else p['navInk']))
        route=index.data(Qt.ItemDataRole.UserRole) or ''
        glyph={'structure':'layers','geometry':'cube','molecule':'guest','polymer':'link',
               'photophysics':'point','crystal':'cube','surface':'map','intermol':'point',
               'transport':'link','exciton':'guest','plot':'plot','postprocessing':'plot'}.get(str(route),'plot' if index.data()=='Постпроцессинг' else 'layers')
        mark=icon('work:'+glyph,p['accent'] if selected else p['navInk'],17,self.tree.devicePixelRatioF())
        mark.paint(painter,int(rect.left()+10),int(rect.center().y()-8),17,17)
        if group:
            x,y=rect.right()-12,rect.center().y();points=((-3,-1.5),(0,1.7),(3,-1.5)) if item.isExpanded() else ((-1.5,-3),(1.7,0),(-1.5,3))
            painter.setPen(QPen(QColor(p['navInk']),1.25))
            a,b,c=(QPointF(x+u,y+v) for u,v in points);painter.drawLine(a,b);painter.drawLine(b,c)
        painter.setPen(QColor(p['disabled'] if not enabled else p['navActiveInk'] if selected else p['navInk']))
        text_rect=rect.adjusted(36,0,-26 if group else -6,0)
        text=QFontMetrics(font).elidedText(str(index.data() or ''),Qt.TextElideMode.ElideRight,max(0,int(text_rect.width())))
        painter.drawText(text_rect,Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,text)
        painter.restore()
