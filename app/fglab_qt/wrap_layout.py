"""Native Qt height-for-width layout for the original responsive map header."""
from PySide6.QtCore import Qt,QRect,QSize
from PySide6.QtWidgets import QLayout
class WrapLayout(QLayout):
    def __init__(self,parent=None,gap=8):super().__init__(parent);self.items=[];self.gap=gap;self.setContentsMargins(0,0,0,0)
    def addItem(self,item):self.items.append(item)
    def count(self):return len(self.items)
    def itemAt(self,index):return self.items[index] if 0<=index<len(self.items) else None
    def takeAt(self,index):return self.items.pop(index) if 0<=index<len(self.items) else None
    def expandingDirections(self):return Qt.Orientation.Horizontal
    def hasHeightForWidth(self):return True
    def heightForWidth(self,width):return self.arrange(QRect(0,0,width,0),False)
    def sizeHint(self):return self.minimumSize()
    def minimumSize(self):
        size=QSize()
        for item in self.items:size=size.expandedTo(item.minimumSize())
        l,t,r,b=self.getContentsMargins();return size+QSize(l+r,t+b)
    def setGeometry(self,rect):super().setGeometry(rect);self.arrange(rect,True)
    def arrange(self,rect,place):
        l,t,r,b=self.getContentsMargins();area=rect.adjusted(l,t,-r,-b);x=area.x();y=area.y();height=0
        for item in self.items:
            if item.isEmpty():continue
            size=item.sizeHint();width=min(size.width(),max(0,area.width()))
            if x>area.x() and x+width>area.right()+1:x=area.x();y+=height+4;height=0
            if place:item.setGeometry(QRect(x,y,width,size.height()))
            x+=width+self.gap;height=max(height,size.height())
        return y-area.y()+height+t+b
