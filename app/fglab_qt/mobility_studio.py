"""Shared native Mobility presentation. Scientific owners remain authoritative."""
from .control_states import paper_disabled
from pathlib import Path
from PySide6.QtCore import Qt,QObject,QTimer
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QLineEdit,QScrollArea,QFrame,QFileDialog,QSizePolicy
from shiboken6 import isValid
from .studio_components import command,label,studio_layout
from .nci_dialogs import finite,indicators
from .mobility_forms import MobilityParameters

def source_widget(choice,width):
    choice.setFixedSize(width,33);choice.setStyleSheet('QComboBox {padding:0 8px;min-height:0;}');return choice

def card(title):
    box=QWidget();box.setObjectName('mobilityCard');box.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Maximum);col=QVBoxLayout(box);col.setContentsMargins(11,11,11,11);col.setSpacing(9)
    if title:col.addWidget(label(title,'mobilityCaption'))
    return box,col

def side(width,title):
    widget=QWidget();widget.setObjectName('mobilitySide');widget.setFixedWidth(width);col=QVBoxLayout(widget);col.setContentsMargins(0,0,0,0);col.setSpacing(0);cap=label(title,'mobilitySideTitle');cap.setFixedHeight(48);col.addWidget(cap);scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame);scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);body=QWidget();body.setObjectName('mobilitySideBody');layout=QVBoxLayout(body);layout.setContentsMargins(12,11,12,11);layout.setSpacing(10);scroll.setWidget(body);col.addWidget(scroll,1);return widget,layout

class Studio(QObject):
    is_mobility=True
    def __init__(self,p,kind):
        super().__init__(p);self.p=p;self.kind=kind;p.studio=self;self.dialogs=[];self.colors={};self._sync=False;self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.refresh)
    def changed(self,*args):self.timer.start(0)
    def dialog(self,key,factory):
        old=getattr(self,'dialog_'+key,None)
        if old and isValid(old):old.show();old.raise_();return old
        d=factory();setattr(self,'dialog_'+key,d);self.dialogs.append(d);d.finished.connect(lambda *a,dialog=d:self.dialogs.remove(dialog) if dialog in self.dialogs else None);d.show();return d
    def parameters(self,stage=None):return self.dialog('parameters_'+str(stage),lambda:MobilityParameters(self,stage))
    def shell(self):
        self.root=studio_layout(self.p);self.top=QHBoxLayout();self.top.setContentsMargins(0,0,0,0);self.top.setSpacing(9);self.bar=QWidget();self.bar.setFixedHeight(48);self.bar.setLayout(self.top);self.root.addWidget(self.bar);self.work=QWidget();self.work.setObjectName('mobilityWork');self.row=QHBoxLayout(self.work);self.row.setContentsMargins(1,1,1,1);self.row.setSpacing(0);self.root.addWidget(self.work,1)
    def result_box(self,width):
        self.top.addWidget(label('РЕЗУЛЬТАТ','mobilityCaption'));self.result=QComboBox();self.result.setFixedSize(width,33);self.top.addWidget(self.result);self.result.activated.connect(self.result_pick)
    def result_pick(self,index):
        item=self.result.itemData(index)
        if item=='open':
            folder=QFileDialog.getExistingDirectory(self.p,'Открыть результат')
            if folder:self.p.load(self.p.app.associate_result(folder))
            self.result.setCurrentIndex(max(0,self.result.findData(str(self.p.folder))))
        elif item:self.p.load(item)
    def result_catalog(self):
        folders=tuple(map(str,self.p.folders));folder=str(self.p.folder) if self.p.folder else None
        if folders!=getattr(self,'_folders',None) or folder!=getattr(self,'_folder',None):
            self._folders,self._folder=folders,folder;self.result.blockSignals(True);self.result.clear();self.result.addItem('Нет результата',None)
            for f in dict.fromkeys((*folders,*([folder] if folder else []))):self.result.addItem(Path(f).name,f)
            self.result.insertSeparator(self.result.count());self.result.addItem('Открыть результат…','open');self.result.setCurrentIndex(max(0,self.result.findData(folder)));self.result.blockSignals(False)
    def theme(self,colors=None):
        from fglab_core.gui_themes import palette
        p=palette(self.p.app.preferences);self.colors=dict(p)
        self.p.setStyleSheet(f'''QWidget#mobilityWork {{background:{p['workCard']};border:1px solid {p['outline']};border-radius:10px;}} QWidget#mobilitySide,QWidget#mobilitySideBody {{background:{p['toolbar']};}} QLabel#mobilitySideTitle {{font-size:12px;font-weight:650;padding:0 13px;border-bottom:1px solid {p['outline']};}} QLabel#mobilityCaption {{font-size:10px;font-weight:650;letter-spacing:.55px;color:{p['muted']};}} QWidget#mobilityLayers {{background:{p['workPaper']};border-bottom:1px solid {p['workRule']};}} QWidget#mobilityLayers QLabel {{color:{p['workInk']};}} QWidget#mobilityLayers QPushButton {{background:{p['workCard']};color:{p['workInk']};border:1px solid {p['workRule']};border-radius:7px;padding:0 7px;font-size:11px;}} QWidget#mobilityLayers QPushButton:checked {{background:{p['workSelected']};border-color:#8dbfbd;color:{p['workAccent']};}} QWidget#mobilityLayers QPushButton:disabled {{color:{p['disabled']};}} QWidget#mobilityMetricBox {{background:#1e343c;border:1px solid #38656c;border-radius:7px;}} QLabel#mobilityStageTitle {{font-size:12px;font-weight:650;color:{p['ink']};}} QLabel#mobilityStep {{border:1px solid #557588;border-radius:5px;font-size:11px;font-weight:650;}} QLabel#mobilityMetric {{font-size:18px;color:{p['accent']};font-weight:650;}} QWidget#mobilityCard {{background:{p['raised']};border:1px solid {p['outline']};border-radius:9px;}} QWidget#mobilityCard QLabel {{border:0;background:transparent;}} QWidget#mobilityCard QComboBox,QWidget#mobilityCard QLineEdit {{font-size:11px;min-height:29px;padding:0 6px;}} QPushButton {{font-size:12px;padding:0 9px;}} QWidget#mobilityCard QPushButton {{font-size:11px;}} QComboBox,QLineEdit {{font-size:12px;min-width:0;}} QListView {{border:0;background:{p['toolbar']};}} QLabel#mobilityEmpty {{color:{p['muted']};font-size:12px;}}'''+indicators(p)+paper_disabled(p['workPaper'],'QWidget#mobilityLayers QPushButton'))
        for d in self.dialogs:
            if isValid(d):d.set_theme()
        self.refresh()
    def simple(self,var,options=None,title=None,on_edit=None):
        w=QComboBox() if options else QLineEdit();w.setFixedHeight(31);w.setMinimumWidth(0)
        if options:
            for text,value in (options.items() if isinstance(options,dict) else ((x,x) for x in options)):w.addItem(text,value)
            def edit_index(i):
                var.set(str(w.itemData(i)))
                if on_edit:on_edit()
            w.activated.connect(edit_index)
        else:
            def edit():
                try:
                    value=finite(w.text(),title or 'Значение');var.set(str(value));w.setStyleSheet('')
                    if on_edit:on_edit()
                except Exception:w.setStyleSheet('border:1px solid #d77a7e;')
            w.editingFinished.connect(edit)
        def sync(*a):
            block=w.blockSignals(True)
            if options:w.setCurrentIndex(w.findData(var.get()))
            elif not w.hasFocus():w.setText(str(var.get()))
            w.blockSignals(block)
        var.changed.connect(sync);sync();return w
    def suspend(self):
        self.timer.stop()
        for d in list(self.dialogs):
            if isValid(d):d.reject()
    def shutdown(self):self.suspend()
    def show_view(self,key):self.refresh()

def install(panel,kind):
    if kind=='transport':
        from .transport_studio import TransportStudio
        return TransportStudio(panel)
    from .exciton_studio import ExcitonStudio
    return ExcitonStudio(panel)
