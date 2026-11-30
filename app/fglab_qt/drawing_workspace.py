"""Qt 2D workspace. Chemistry stays in structure_editor services."""
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt,Signal,QSize,QTimer,QEvent
from PySide6.QtGui import QKeySequence,QShortcut
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QFrame, QScrollArea, QToolButton, QPushButton, QFileDialog, QInputDialog, QMenu, QApplication, QLineEdit
from fglab_qt.message_boxes import MessageBox as QMessageBox
from structure_editor.model import Structure
from structure_editor import chemistry,groups
from structure_editor.icons import TIPS
from structure_editor.tool_layout import rail_groups
from .structure import StructureCanvas
from .structure_commands import clipboard_text,paste
from .icons import icon,toggle_icon
from .workers import LatestWorker
from .studio_components import ElidedLabel
from .rail_layout import minimum_height,tool_groups

GROUPS=(('Файлы',('new','open','save')),('Геометрия',('expand','clean','fit')),
    ('Выбор и правка',('select','lasso','join','erase')),
    ('Связи и цепи',('single','double','triple','wedge','hash','chain')),
    ('Заряды',('plus','minus','radical')),('Элементы и метки',('element','label')),
    ('Циклы и кольца',('benzene','cyclopentadiene','ring3','ring4','ring5','ring6','ring7','ring8')))

class DrawingWorkspace(QWidget):
    geometryBuilt=Signal(object,object)
    geometryBuildStarted=Signal()
    changed=Signal()
    def __init__(self,parent=None):
        super().__init__(parent)
        self.path=None;self.saved_signature=None;self.paste_count=0;self.revision=0;self._work_revision=None
        self.buttons={};self.headings=[];self.palette_roles=None
        self.worker=LatestWorker(self);self.worker.ready.connect(self.accept_work);self.worker.failed.connect(self.failure)
        root=QVBoxLayout(self);root.setContentsMargins(16,13,16,9);root.setSpacing(6)
        self.card=QWidget();body=QHBoxLayout(self.card);body.setContentsMargins(1,1,1,1);body.setSpacing(0)
        self.rail_scroll=QScrollArea();self.rail_scroll.setFixedWidth(154);self.rail_scroll.setWidgetResizable(False)
        self.rail_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.rail_scroll.setMinimumHeight(minimum_height(len(GROUPS)))
        self.rail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.rail_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.rail_scroll.viewport().installEventFilter(self)
        self.rail_timer=QTimer(self);self.rail_timer.setSingleShot(True);self.rail_timer.timeout.connect(self.layout_tools);self._rail_height=None
        self.rail=QWidget();self.rail.setFixedWidth(153)
        geometries=rail_groups([len(keys) for title,keys in GROUPS])
        self.rail.setFixedHeight(geometries[-1][0]+geometries[-1][1]+10)
        for (title,keys),(top,height,positions) in zip(GROUPS,geometries):
            heading=QLabel(title.upper(),self.rail);heading.setGeometry(11,top+2,131,12);self.headings.append(heading)
            for key,(x,y) in zip(keys,positions):
                button=QToolButton(self.rail);button.setGeometry(8+x,top+y,43,36)
                button.setIconSize(QSize(20,20));button.setToolTip(TIPS[key]);button.setAccessibleName(TIPS[key])
                button.setCheckable(key not in ('new','open','save','expand','clean','fit','element'))
                button.clicked.connect(lambda checked=False,k=key:self.action(k));self.buttons[key]=button
        self.rail_rules=[]
        for top,height,positions in geometries:
            rule=QWidget(self.rail);rule.setGeometry(8,top+height+6,137,1);rule.setObjectName('railDivider');self.rail_rules.append(rule)
        self.rail_scroll.setWidget(self.rail);body.addWidget(self.rail_scroll)
        self.canvas=StructureCanvas();self.canvas.tool='single';body.addWidget(self.canvas,1);root.addWidget(self.card,1)
        self.canvas.changed.connect(self.model_changed)
        self.canvas.error.connect(self.failure);self.canvas.labelRequested.connect(self.canvas.edit_inline_label)
        self.canvas.instructionChanged.connect(lambda text:self.status.setText(text))
        self.canvas.toolChanged.connect(self.sync_tool)
        self.transfer_bar=QWidget();self.transfer_bar.setFixedHeight(38);transfer=QHBoxLayout(self.transfer_bar);transfer.setContentsMargins(2,0,2,0);transfer.setSpacing(7);self.transfer_buttons={}
        for title,key,action in [('Импорт SMILES','smiles',self.import_smiles),('Экспорт рисунка','export',self.export_picture)]:
            button=QPushButton(title);button.setProperty('transferRole','normal');button.setToolTip(title);button.clicked.connect(lambda checked=False,fn=action:fn());transfer.addWidget(button);self.transfer_buttons[key]=button
        center=QWidget();center_layout=QHBoxLayout(center);center_layout.setContentsMargins(6,0,6,0);center_layout.setSpacing(8)
        self.status=ElidedLabel('');self.status.setMinimumWidth(0);center_layout.addWidget(self.status,2);center.setMinimumWidth(40);transfer.addWidget(center,1)
        self.import3d=QPushButton('Импорт из 3D');self.import3d.setProperty('transferRole','primary');self.import3d.setToolTip('Получить 2D из текущей 3D-геометрии');transfer.addWidget(self.import3d);self.transfer_buttons['from3d']=self.import3d
        button=QPushButton('Экспорт в 3D');button.setProperty('transferRole','primary');button.setToolTip('Построить 3D по текущему рисунку');button.clicked.connect(self.build_3d);transfer.addWidget(button);self.transfer_buttons['to3d']=button
        root.addWidget(self.transfer_bar);from .studio_bar import ViewportEdge
        self.card_edge=ViewportEdge(self.card);self.status.setStyleSheet('font-size:10px;')
        self.set_tool('single')
        self.canvas.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu);self.canvas.contextRequested.connect(self.context_menu)
        from .keyboard import CanvasShortcuts
        self.shortcuts=CanvasShortcuts(self.canvas,{'Z':self.canvas.undo,'Y':self.canvas.redo,'C':self.copy,'X':self.cut,'V':self.paste,'A':self.select_all,'N':self.new,'O':self.open,'S':self.save},plain={'T':lambda:self.set_tool('label'),Qt.Key.Key_Plus:lambda:self.atom_shortcut('plus'),Qt.Key.Key_Minus:lambda:self.atom_shortcut('minus'),Qt.Key.Key_Period:lambda:self.atom_shortcut('radical')},scope=self)

    def eventFilter(self,watched,event):
        if watched is self.rail_scroll.viewport() and event.type() in (QEvent.Type.Resize,QEvent.Type.Show):
            if not self.rail_timer.isActive():self.rail_timer.start(0)
        return super().eventFilter(watched,event)

    def showEvent(self,event):
        super().showEvent(event)
        if not self.rail_timer.isActive():self.rail_timer.start(0)

    def layout_tools(self):
        if not self.isVisible():return
        height=self.rail_scroll.viewport().height()
        if height==self._rail_height:return
        self._rail_height=height
        layouts,width,self.rail_columns=tool_groups([len(keys) for _,keys in GROUPS],height)
        self.rail.setFixedSize(width,height);self.rail_scroll.setFixedWidth(width+1)
        for (title,keys),heading,rule,layout in zip(GROUPS,self.headings,self.rail_rules,layouts):
            heading.setGeometry(*layout['heading'])
            for key,box in zip(keys,layout['buttons']):self.buttons[key].setGeometry(*box)
            rule.setVisible(layout['divider'] is not None)
            if layout['divider'] is not None:rule.setGeometry(*layout['divider'])

    @property
    def dirty(self):return self.saved_signature!=self.canvas.structure.signature() and bool(self.canvas.structure.atoms or self.path)

    def set_theme(self,p):
        from .theme_binding import style,style_roles
        self.palette_roles=p
        self.card_edge.fill=p['shell'];self.card_edge.edge=p['editorBorder'];self.card_edge.update()
        self.card.setObjectName('structureCard');style(self.card,f"QWidget#structureCard {{background:white;border:1px solid {p['editorBorder']};border-radius:9px;}}")
        self.transfer_bar.setObjectName('structureTransfer');style(self.transfer_bar,f"QWidget#structureTransfer {{border-top:1px solid {p['transferRule']};}}")
        for key,button in self.transfer_buttons.items():button.setIcon(icon(key,p['actionInk'] if key in ('from3d','to3d') else p['transferInk'],17,self.devicePixelRatioF()));button.setIconSize(QSize(17,17));button.setFixedHeight(34)
        style(self.status,f"font-size:10px;color:{p['instruction']};border:0;")
        self.rail.setObjectName('drawingRail');style(self.rail,f"QWidget#drawingRail {{background:{p['toolbar']};}}")
        for rule in self.rail.findChildren(QWidget,'railDivider'):style(rule,f"background:{p['groupBorder']};")
        style(self.rail_scroll,f"QScrollArea {{border:0; background:{p['toolbar']};}}")
        for heading in self.headings:style(heading,f"color:{p['groupInk']};font-size:10px;font-weight:700;letter-spacing:.65px;")
        for key,button in self.buttons.items():
            button.setIcon(toggle_icon(key,p['toolInk'],p['toolActiveInk'],20,self.devicePixelRatioF()))
            style(button,f"QToolButton {{background:{p['tool']};border:1px solid {p['toolBorder']};border-radius:7px;}} QToolButton:hover {{background:{p['toolHover']};}} QToolButton:checked {{background:{p['toolActive']};border-color:{p['toolActiveBorder']};}} QToolButton:focus {{border-color:{p['accent']};}} QToolButton:pressed {{background:{p['selected']};}} QToolButton:disabled {{color:{p['disabled']};}}")
        style_roles(self,p)

    def atom_shortcut(self,tool):
        canvas=self.canvas;g=canvas.gestures
        if g.gesture:return
        hit=g.hit_atom(*g.pointer) if g.pointer is not None else None
        targets=[hit] if hit is not None else [i for i in canvas.selection if i in canvas.structure.visible_ids]
        if not targets:self.set_tool(tool);return
        def apply():
            for i in targets:
                atom=canvas.structure.atom(i)
                if tool=='radical':atom.radicals=0 if atom.radicals else 1
                else:atom.charge+=1 if tool=='plus' else -1
        self.edit(apply)

    def set_tool(self,key):
        self.canvas.gestures.cancel()
        self.canvas.join_source=None
        self.canvas.tool=key
        self.canvas.setCursor(Qt.CursorShape.ArrowCursor if key in ('select','lasso') else Qt.CursorShape.CrossCursor)
        if key=='join':
            ids=[i for i in self.canvas.selection if i in self.canvas.structure.visible_ids]
            if len(ids)==2 and self.canvas.structure.bond(*ids):self.canvas.gestures.join_source=('bond',tuple(sorted(ids)))
            elif len(ids)==1:self.canvas.gestures.join_source=('atom',ids[0])
            self.canvas.select([])
        for name,button in self.buttons.items():button.setChecked(name==key)
        self.sync_tool(key);self.canvas.setFocus()

    def sync_tool(self,key):
        from types import SimpleNamespace
        from .original_editor_contract import instruction
        text=instruction(SimpleNamespace(element=self.canvas.element,group=self.canvas.group,view=self.canvas.gestures),key);self.status.setText(text)
        for name,button in self.buttons.items():button.setChecked(name==key)

    def action(self,key):
        actions={'new':self.new,'open':self.open,'save':self.save,'fit':self.canvas.fit,'clean':self.clean,'expand':self.expand,'element':self.choose_element}
        if key in actions:actions[key]()
        else:self.set_tool(key)

    def failure(self,error):
        self.status.setText(str(error));QMessageBox.warning(self,'2D-структура',str(error))

    def model_changed(self):
        self.revision+=1
        if getattr(self,'_work_kind',None)!='3d':self.worker.cancel()
        self.changed.emit()

    def edit(self,operation):
        try:
            with self.canvas.history.edit():operation()
            self.canvas.select(self.canvas.selection);self.canvas._edited()
            return True
        except (ValueError,TypeError,OSError) as error:self.failure(error);return False

    def replace(self,s,path=None,details=None):
        s.validate()
        self.edit(lambda:setattr(self.canvas.history,'structure',s))
        self.path=Path(path) if path else None
        self.saved_signature=s.signature() if path else None
        if details is None and s.atoms:
            try:details=chemistry.details(s)
            except ValueError:pass
        self.canvas.details=details
        self.canvas._pictures.clear()
        self.canvas.select([]);self.canvas.fit()

    def new(self):
        if self.confirm_discard():self.replace(Structure())

    def confirm_discard(self):
        return not self.dirty or QMessageBox.question(self,'2D-структура','Отменить несохранённые изменения?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes

    def request(self,kind,operation):
        self._work_revision=self.revision
        self._work_kind=kind
        def run(cancel):
            value=operation()
            if isinstance(value,Structure):
                try:details=chemistry.details(value) if value.atoms else None
                except ValueError:details=None
                value=(value,details)
            return kind,value
        self.worker.submit(run)
        self.status.setText('Подготовка…')

    def accept_work(self,result):
        kind,value=result
        if kind!='3d' and self._work_revision!=self.revision:return
        if kind=='3d':
            molecule,info=value;self.geometryBuilt.emit(molecule,info)
            self.status.setText(' · '.join(info.get('messages',[])) or info['method'])
        elif kind=='details':self.status.setText(value['formula']+' · '+value['smiles'])
        else:
            structure,details=value
            self.replace(structure,self._opening_path if kind=='open' else None,details=details)
            if kind=='clean':
                self.canvas.select(self._clean_selection)
                if self._clean_partial:
                    self.canvas.scale,self.canvas.offset=self._clean_view;self.canvas._pictures.clear();self.canvas.update()

    def open(self,path=None):
        if path is None:
            existing=getattr(self,'_open_dialog',None)
            if existing is not None:
                if existing.isVisible():existing.raise_();return
                existing.deleteLater()
            from .file_dialogs import open_dialog
            dialog=open_dialog(self,'Открыть файл',filters='Все структуры (*.f2d *.mol *.sdf *.smi *.smiles);;FGLab 2D (*.f2d);;MDL (*.mol *.sdf);;SMILES (*.smi *.smiles)')
            self._open_dialog=dialog
            dialog.fileSelected.connect(self.open)
            def finished(*_):
                if self._open_dialog is dialog:self._open_dialog=None
                dialog.deleteLater()
            dialog.finished.connect(finished)
            dialog.open();return
        if path and self.confirm_discard():
            self._opening_path=path if Path(path).suffix.lower()=='.f2d' else None
            self.request('open',lambda:chemistry.load_file(path))

    def save(self,path=None):
        path=path or QFileDialog.getSaveFileName(self,'Сохранить файл',str(self.path or 'molecule.f2d'),'FGLab 2D (*.f2d);;MDL MOL (*.mol);;SDF (*.sdf);;SMILES (*.smi)')[0]
        if not path:return
        try:
            chemistry.save_file(self.canvas.structure.copy(),path)
            if Path(path).suffix.lower()=='.f2d':self.path=Path(path);self.saved_signature=self.canvas.structure.signature()
            self.status.setText('Сохранено: '+Path(path).name)
        except (ValueError,OSError) as error:self.failure(error)

    def smiles_input(self):
        from .auxiliary_dialog import present
        dialog=QInputDialog(self);dialog.setWindowTitle('Импорт SMILES')
        dialog.setInputMode(QInputDialog.InputMode.TextInput);dialog.setLabelText('SMILES одной молекулы:')
        dialog.setTextValue('');dialog.setOkButtonText('Импортировать');dialog.setCancelButtonText('Отмена');present(dialog,(390,140))
        return dialog

    def import_smiles(self,text=None):
        if text is None:
            dialog=self.smiles_input()
            try:
                if not dialog.exec():return
                text=dialog.textValue()
            finally:dialog.deleteLater()
        if text and self.confirm_discard():self.request('import',lambda:chemistry.from_smiles(text))

    def choose_element(self):
        from .group_picker import GroupPicker
        dialog=GroupPicker(self)
        if dialog.exec()!=dialog.DialogCode.Accepted:return
        kind,value=dialog.result_value
        if kind=='atom':self.canvas.element=value;self.set_tool('atom')
        else:self.canvas.group=value;self.set_tool('group')

    def label(self,ident):
        text,ok=QInputDialog.getText(self,'Метка','Элемент или группа:',text=self.canvas.structure.atom(ident).label or self.canvas.structure.atom(ident).element)
        if ok:self.edit(lambda:groups.set_label(self.canvas.structure,ident,text))

    def expand(self,root=None):
        chosen=self.canvas.selection if root is None else [root]
        roots=[i for i in chosen if self.canvas.structure.atom(i).label]
        if not roots:self.status.setText('Сначала выделите сокращённую группу.');return
        ids=self.canvas.structure.expand_ids(chosen)
        if self.edit(lambda:[groups.expand(self.canvas.structure,i) for i in roots]):self.canvas.select(ids)

    def clean(self):
        s=self.canvas.structure.copy();selection=tuple(self.canvas.selection)
        self._clean_selection=selection;self._clean_partial=bool(selection) and set(s.expand_ids(selection))!=set(s.ids);self._clean_view=(self.canvas.scale,self.canvas.offset.copy())
        self.request('clean',lambda:chemistry.clean(s,selection))

    def build_3d(self):
        if len(self.canvas.structure.components())>1 and QMessageBox.question(self,'Несвязные фрагменты','Построить все фрагменты? Их взаимное расположение будет условным.')!=QMessageBox.StandardButton.Yes:return
        data=self.canvas.structure.data();self.geometryBuildStarted.emit();self.request('3d',lambda:chemistry.build_3d(data))

    def select_all(self):
        self.set_tool('select');self.canvas.select(self.canvas.structure.visible_ids)

    def copy(self):
        self.canvas.gestures.cancel()
        try:QApplication.clipboard().setText(clipboard_text(self.canvas.structure,self.canvas.selection));self.paste_count=0
        except ValueError as error:self.status.setText(str(error))

    def cut(self):
        if self.canvas.selection:
            self.copy();self.edit(lambda:self.canvas.structure.delete(self.canvas.selection));self.canvas.select([])

    def paste(self,center=None,text=None):
        if text is None:text=QApplication.clipboard().text()
        if not text.strip():return
        if center is None:
            center=self.canvas.world(self.canvas.rect().center());self.paste_count+=1;count=self.paste_count
        else:count=0
        def operation():
            ids=paste(self.canvas.structure,text,center,count)
            self.canvas.select(ids)
        if self.edit(operation):self.set_tool('select')

    def export_picture(self):
        path=QFileDialog.getSaveFileName(self,'Экспорт рисунка','molecule.svg','SVG (*.svg);;PNG (*.png)')[0]
        if path:
            try:chemistry.export_picture(self.canvas.structure.copy(),path)
            except (ValueError,OSError) as error:self.failure(error)

    def insert_group(self,point,anchor=None):
        from .group_picker import GroupPicker
        dialog=GroupPicker(self,groups_only=True)
        try:
            if not dialog.exec():return
            _,name=dialog.result_value
            s=self.canvas.structure
            self.edit(lambda:groups.insert(s,name,point,anchor=anchor,expanded=anchor is None))
        finally:dialog.deleteLater()

    def paste_smiles(self,point):
        dialog=self.smiles_input()
        dialog.setWindowTitle('Вставить SMILES')
        dialog.setOkButtonText('Вставить')
        try:
            if not dialog.exec():return
            text=dialog.textValue().strip()
        finally:dialog.deleteLater()
        if text:self.paste(center=point,text=text)

    def context_menu(self,point):
        from .structure_menu import build
        previous=getattr(self,"_context_menu",None)
        if previous is not None:previous.close()
        menu=build(self,point)
        self.canvas.gestures.context_highlight(point)
        def finish():
            if self._context_menu is menu:
                self._context_menu=None
                self.canvas.gestures.context_hover=None
                self.canvas.gestures.set_hover([])
            menu.deleteLater()
        menu.aboutToHide.connect(finish)
        self._context_menu=menu
        menu.popup(self.canvas.mapToGlobal(point))

    def can_close(self):return self.confirm_discard()
