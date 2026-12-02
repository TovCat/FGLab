"""Paginated preview even for arbitrarily many PES scan points."""
from PySide6.QtCore import QStringListModel
from PySide6.QtWidgets import QHBoxLayout,QListView,QVBoxLayout,QWidget
from . import wizard_studio as studio

class ScanPoints(QWidget):
    batch=50
    def __init__(self):
        super().__init__();self.page=0;self.total=0;self.spec=None
        root=QVBoxLayout(self);root.setContentsMargins(0,0,0,0);root.setSpacing(3)
        self.rows=QStringListModel(self);view=QListView();view.setModel(self.rows);view.setUniformItemSizes(True);root.addWidget(view)
        row=QHBoxLayout();self.back=studio.button('‹','soft',lambda:self.show_page(self.page-1));self.next=studio.button('›','soft',lambda:self.show_page(self.page+1))
        self.back.setToolTip('Предыдущие точки сканирования.');self.next.setToolTip('Следующие точки сканирования.')
        self.range=studio.text();row.addWidget(self.range,1);row.addWidget(self.back);row.addWidget(self.next);root.addLayout(row)
        self.setMaximumHeight(140)
    def configure(self,start,step,total,unit):
        self.spec=start,step,unit;self.total=total;self.show_page(0)
    def show_page(self,page):
        self.page=max(0,min(page,(self.total-1)//self.batch))
        first=self.page*self.batch;last=min(self.total,first+self.batch)
        start,step,unit=self.spec
        self.rows.setStringList([f'{i+1}.   {start+i*step:.8g} {unit}' for i in range(first,last)])
        self.range.setText(f'{first+1}–{last} из {self.total}')
        self.back.setEnabled(first>0);self.next.setEnabled(last<self.total)
        self.back.setVisible(self.total>self.batch);self.next.setVisible(self.total>self.batch)
        self.range.setVisible(self.total>self.batch)
