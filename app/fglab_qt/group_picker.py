"""Searchable chemical group catalogue with one native SVG preview."""
from collections import OrderedDict
from PySide6.QtCore import Qt,QTimer,QByteArray
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtGui import QPainter,QColor
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLineEdit, QTreeWidget, QTreeWidgetItem, QLabel, QDialogButtonBox, QWidget
from fglab_qt.message_boxes import MessageBox as QMessageBox
from structure_editor import groups

class FragmentPreview(QWidget):
    def __init__(self):
        super().__init__();self._svg=QSvgRenderer(self)
    def renderer(self):return self._svg
    def load(self,data):
        self._svg.load(data);self.update()
    def paintEvent(self,event):
        painter=QPainter(self);painter.fillRect(self.rect(),QColor('white'))
        size=self._svg.defaultSize()
        if not self._svg.isValid() or size.isEmpty():return
        size.scale(self.size(),Qt.AspectRatioMode.KeepAspectRatio)
        box=QRectF(0,0,size.width(),size.height());box.moveCenter(QRectF(self.rect()).center())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing);self._svg.render(painter,box)

class CatalogueTree(QTreeWidget):
    def mousePressEvent(self,event):
        item=self.itemAt(event.position().toPoint());self._repeat=item is not None and item.isSelected();self._press=event.position()
        if item is None:self.clearSelection();self.setCurrentItem(None);return
        super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        from PySide6.QtWidgets import QApplication
        if getattr(self,'_repeat',False) and not event.modifiers() and (event.position()-self._press).manhattanLength()<QApplication.startDragDistance():
            self.clearSelection();self.setCurrentItem(None);return
        super().mouseReleaseEvent(event)

class GroupPicker(QDialog):
    def __init__(self,parent=None,current='',*,groups_only=False):
        super().__init__(parent);self.setWindowTitle('Группы');self.resize(930,560);self.setMinimumSize(760,420)
        self.groups_only=groups_only;self.result_value=None;self.cache=OrderedDict();self._requested=None
        root=QVBoxLayout(self);self.query=QLineEdit(current);self.query.setPlaceholderText('Элемент, обозначение или название группы');self.query.setToolTip('Найдите элемент или группу по обозначению, названию либо синониму.');root.addWidget(self.query)
        row=QHBoxLayout();self.tree=CatalogueTree();self.tree.setHeaderLabels(['Обозначение','Группа / точка присоединения']);self.tree.setColumnWidth(0,110);self.tree.setRootIsDecorated(False);self.tree.setToolTip('Выберите группу для предпросмотра её точки присоединения.');row.addWidget(self.tree,1)
        panel=QWidget();panel.setFixedWidth(340);preview=QVBoxLayout(panel);self.title=QLabel('Выберите группу');self.title.setWordWrap(True);preview.addWidget(self.title)
        self.svg=FragmentPreview();self.svg.setMinimumSize(240,240);self.svg.setToolTip('Пунктир показывает место присоединения.');preview.addWidget(self.svg,1)
        self.hint=QLabel('');self.hint.setWordWrap(True);preview.addWidget(self.hint);row.addWidget(panel);root.addLayout(row,1)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Выбрать');buttons.accepted.connect(self.choose);buttons.rejected.connect(self.reject);root.addWidget(buttons)
        from .workers import LatestWorker
        self.worker=LatestWorker(self);self.worker.ready.connect(self.ready);self.worker.failed.connect(lambda e:self.hint.setText(str(e)))
        self.finished.connect(lambda *_:self.worker.cancel())
        self.svg.setStyleSheet('background:white;')
        self.query.textChanged.connect(self.populate);self.tree.itemSelectionChanged.connect(self.selection_changed);self.query.returnPressed.connect(self.choose)
        self.populate();self.query.setFocus()
    def populate(self):
        self.worker.cancel();self._requested=None;self.tree.clear();query=groups.normalize(self.query.text()).casefold();names=set()
        for name,(_,label,aliases) in sorted(groups.GROUPS.items(),key=lambda item:item[0].casefold()):
            if query in ' '.join((name,label,*aliases)).casefold():
                QTreeWidgetItem(self.tree,[name,label+(' · '+', '.join(aliases) if aliases else '')]);names.add(name)
        try:
            kind,value=groups.resolve(self.query.text())
            if kind=='group' and value not in names:QTreeWidgetItem(self.tree,[value,groups.definition(value)[1]])
        except ValueError:pass
    def selection_changed(self):
        self.worker.cancel();items=self.tree.selectedItems()
        if items:self.preview(items[0].text(0))
        else:
            self.svg.load(QByteArray(b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'));self.title.setText('Выберите группу');self.hint.clear()
    def preview(self,name):
        self._requested=name
        if name in self.cache:self.ready((name,self.cache[name]));return
        self.svg.load(QByteArray(b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'))
        self.title.setText(name+' · '+groups.definition(name)[1]);self.hint.clear()
        from pathlib import Path
        import hashlib
        asset=Path(__file__).with_name('assets')/'groups'/ (hashlib.sha256(name.encode()).hexdigest()+'.svg')
        # Catalogue drawings are generated from the same RDKit templates at build time.
        if asset.is_file():self.ready((name,asset.read_bytes()))
        else:self.worker.submit(lambda cancel:(name,groups.preview_svg(name).encode()))
    def ready(self,result):
        name,data=result
        if name!=self._requested:return
        self.cache[name]=data;self.cache.move_to_end(name)
        if len(self.cache)>32:self.cache.popitem(last=False)
        self.svg.load(QByteArray(data))
        self.svg.renderer().setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        self.title.setText(name+' · '+groups.definition(name)[1]);self.hint.setText('Пунктир — будущая связь')
    def choose(self):
        items=self.tree.selectedItems();text=items[0].text(0) if items else self.query.text()
        try:self.result_value=groups.resolve(text)
        except ValueError as error:QMessageBox.warning(self,'Элемент или группа',str(error));return
        if self.groups_only and self.result_value[0]!='group':QMessageBox.warning(self,'Группы','Выберите фрагмент из списка.');return
        self.accept()
