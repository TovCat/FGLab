"""Arrange, save and export reusable figure layouts."""
from base64 import b64decode,b64encode
import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView,QCheckBox,QComboBox,QDialog,QFileDialog,QFormLayout,QHBoxLayout,
    QInputDialog,QLabel,QLineEdit,QListWidget,QListWidgetItem,QPushButton,QSpinBox,QVBoxLayout)

from fglab_core.plot_codec import freeze
from fglab_core.plot_layout import FORMAT,MAX_PANELS,MAX_IMAGE,SavedLayout,LayoutModel,load_image,validate_layout,worksheet_panel
from fglab_core.plot_recipes import read_json,write_json
from .plot_publication import PublicationDialog


class LayoutDialog(QDialog):
    def __init__(self,studio):
        super().__init__(studio)
        self.studio = studio
        self.session=studio.session
        self.saved_id=None
        self.setWindowTitle('Многопанельная фигура')
        self.resize(780,610)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.saved=QComboBox()
        self.saved.setAccessibleName('Макеты текущего проекта')
        self.saved.currentIndexChanged.connect(self.load_project_layout)
        self.refresh_saved()
        form.addRow('Макет проекта',self.saved)
        self.title = QLineEdit()
        self.title.setMaxLength(160)
        self.columns = QSpinBox()
        self.columns.setRange(1,4)
        self.columns.setValue(2)
        self.source = QComboBox()
        for kind,objects in (('graph',studio.session.graphs),('table',studio.session.workbook.worksheets)):
            for obj in objects:
                self.source.addItem(('График · ' if kind=='graph' else 'Лист · ')+obj.name,(kind,obj.id))
        form.addRow('Заголовок',self.title)
        form.addRow('Колонки',self.columns)
        self.share_x=QCheckBox('Согласовать пределы X по первой панели')
        self.share_y=QCheckBox('Согласовать пределы Y по первой панели')
        form.addRow(self.share_x)
        form.addRow(self.share_y)
        form.addRow('Источник',self.source)
        self.items = QListWidget()
        self.items.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.items.itemActivated.connect(self.edit_panel)
        self.buttons(layout,(('Добавить источник',self.add_source),('Текст…',self.add_text),
                             ('Изображение…',self.add_image),('Изменить…',self.edit_panel),('Подпись…',self.caption),('Удалить',self.remove)))
        layout.addWidget(QLabel('Перетащите панели, чтобы изменить порядок A–L.'))
        layout.addWidget(self.items,1)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.note)
        self.buttons(layout,(('Сохранить в проект',self.save_project_layout),('Удалить из проекта',self.delete_project_layout)))
        self.buttons(layout,(('В JSON…',self.save),('Из JSON…',self.load),
                             ('Предпросмотр и экспорт…',self.export),('Закрыть',self.reject)))
        for g in studio.session.graphs[:4]:
            self.append('graph',g.id)

    def refresh_saved(self):
        self.saved.blockSignals(True)
        self.saved.clear()
        self.saved.addItem('Новый макет',None)
        for item in self.session.workbook.layouts:
            self.saved.addItem(item.name,item.id)
        self.saved.setCurrentIndex(max(0,self.saved.findData(self.saved_id)))
        self.saved.blockSignals(False)

    def set_spec(self,spec):
        validate_layout(spec)
        self.items.clear()
        self.title.setText(spec['title'])
        self.columns.setValue(spec['columns'])
        self.share_x.setChecked(spec.get('share_x',False))
        self.share_y.setChecked(spec.get('share_y',False))
        for panel in spec['panels']:
            self.append(**panel)

    def load_project_layout(self):
        self.saved_id=self.saved.currentData()
        if self.saved_id is None:
            return
        item=next((item for item in self.session.workbook.layouts if item.id==self.saved_id),None)
        if item is not None:
            self.set_spec(item.spec())

    def save_project_layout(self):
        try:
            if self.studio.session is not self.session:
                raise ValueError('Проект изменился. Откройте окно макета заново.')
            spec=self.spec()
            name,ok=QInputDialog.getText(self,'Имя макета','Название',text=self.title.text() or 'Фигура')
            if not ok:
                return
            fields={'id':self.saved_id} if self.saved_id else {}
            item=SavedLayout(name.strip(),json.dumps(spec,ensure_ascii=False,sort_keys=True),**fields)
            self.session.put_layout(item)
            self.saved_id=item.id
            self.refresh_saved()
            self.note.setText('Макет сохранён в проекте. Ctrl+S сохраняет проект на диск.')
        except (ValueError,MemoryError) as error:
            self.note.setText(str(error))

    def delete_project_layout(self):
        if self.saved_id and self.studio.session is self.session:
            self.session.remove_layout(self.saved_id)
            self.saved_id=None
            self.refresh_saved()

    def edit_panel(self,*args):
        item=self.items.currentItem()
        if item is None:
            return
        panel=item.data(Qt.ItemDataRole.UserRole)
        kind=panel['kind']
        if kind=='text':
            value,ok=QInputDialog.getMultiLineText(self,'Текст панели','Текст',panel['source'])
        elif kind in ('graph','table'):
            choices=[self.source.itemText(i) for i in range(self.source.count())
                     if self.source.itemData(i)[0]==kind]
            value,ok=QInputDialog.getItem(self,'Источник панели','Источник',choices,0,False)
            if ok:
                value=self.source.itemData(self.source.findText(value))[1]
        else:
            self.note.setText('Для замены изображения удалите панель и добавьте изображение.')
            return
        if ok:
            revised={**panel,'source':value}
            try:
                test=self.spec()
                test['panels'][self.items.currentRow()]=revised
                validate_layout(test)
                item.setData(Qt.ItemDataRole.UserRole,revised)
                item.setText(self.caption_for(revised))
            except ValueError as error:
                self.note.setText(str(error))

    @staticmethod
    def buttons(layout,entries):
        row=QHBoxLayout()
        layout.addLayout(row)
        for title,method in entries:
            button=QPushButton(title)
            button.clicked.connect(method)
            row.addWidget(button)

    def caption_for(self,panel):
        kind,source,caption = (panel[k] for k in ('kind','source','caption'))
        index = self.source.findData((kind,source))
        label = (self.source.itemText(index) if index>=0 else 'Встроенное изображение' if kind=='image'
                 else 'Текст · '+source.replace('\n',' ')[:60] if kind=='text' else 'Источник отсутствует')
        return label+(' | '+caption if caption else '')

    def append(self,kind,source,caption=''):
        if self.items.count()==MAX_PANELS:
            self.note.setText('Допустимо до 12 панелей.')
            return
        panel = {'kind':kind,'source':source,'caption':caption}
        item = QListWidgetItem(self.caption_for(panel))
        item.setData(Qt.ItemDataRole.UserRole,panel)
        self.items.addItem(item)
        self.items.setCurrentItem(item)

    def add_source(self):
        if self.source.currentData() is not None:
            self.append(*self.source.currentData())

    def add_text(self):
        text,ok = QInputDialog.getMultiLineText(self,'Текст панели','Текст')
        if ok and text.strip():
            if len(text)>1200:
                self.note.setText('Допустимо до 1200 символов.')
            else:
                self.append('text',text)

    def add_image(self):
        filename,_ = QFileDialog.getOpenFileName(self,'Изображение панели','','Изображения (*.png *.jpg *.jpeg *.tiff *.webp)')
        if filename:
            try:
                with Path(filename).open('rb') as stream:
                    raw = stream.read(MAX_IMAGE+1)
                load_image(raw)
                self.append('image',b64encode(raw).decode('ascii'))
            except (OSError,ValueError) as error:
                self.note.setText(str(error))

    def caption(self):
        item = self.items.currentItem()
        if item:
            panel = item.data(Qt.ItemDataRole.UserRole)
            value,ok = QInputDialog.getText(self,'Подпись панели','Подпись',text=panel['caption'])
            if ok:
                panel['caption']=value[:160]
                item.setData(Qt.ItemDataRole.UserRole,panel)
                item.setText(self.caption_for(panel))

    def remove(self):
        if self.items.currentRow()>=0:
            self.items.takeItem(self.items.currentRow())

    def spec(self):
        spec = dict(format=FORMAT,version=2,columns=self.columns.value(),title=self.title.text(),
                    share_x=self.share_x.isChecked(),share_y=self.share_y.isChecked(),
                    panels=[self.items.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.items.count())])
        validate_layout(spec)
        return spec

    def save(self):
        try:
            spec = self.spec()
            path,_ = QFileDialog.getSaveFileName(self,'Сохранить макет','Фигура.fglablayout.json','JSON (*.json)')
            if path:
                write_json(path,spec)
                self.note.setText('Макет сохранён.')
        except (OSError,ValueError) as error:
            self.note.setText(str(error))

    def load(self):
        path,_ = QFileDialog.getOpenFileName(self,'Открыть макет','','JSON (*.json)')
        if path:
            try:
                spec=read_json(path,limit=32*1024**2)
                validate_layout(spec)
                self.saved_id=None
                self.refresh_saved()
                self.set_spec(spec)
            except (OSError,ValueError) as error:
                self.note.setText(str(error))

    def model(self):
        spec=self.spec()
        if self.studio.session is not self.session:
            raise ValueError('Проект изменился. Откройте макет заново.')
        session=self.session
        panels=[]
        for panel in spec['panels']:
            kind,ref = panel['kind'],panel['source']
            if kind=='graph':
                try:
                    content=freeze(session.graph(ref).adapter)
                except ValueError as error:
                    raise ValueError('График панели удалён. Выберите источник через «Изменить».') from error
            elif kind=='table':
                content=worksheet_panel(session.workbook.sheet(ref))
            elif kind=='image':
                content=b64decode(ref,validate=True)
            else:
                content=ref
            panels.append((kind,content,panel['caption']))
        return LayoutModel(spec['columns'],spec['title'],panels,share_x=spec.get('share_x',False),share_y=spec.get('share_y',False))

    def export(self):
        try:
            dialog = PublicationDialog(self.studio,self.model(),'Многопанельная фигура')
            dialog.exec()
            if self.studio.busy:
                self.accept()
        except (OSError,ValueError,KeyError,MemoryError) as error:
            self.note.setText(str(error))
