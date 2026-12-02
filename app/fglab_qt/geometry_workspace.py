"""Qt geometry workspace sharing scientific models across CPU and OpenGL."""
from .file_dialogs import get_open_file_name,get_save_file_name
import numpy as np
from .auxiliary_dialog import present
from PySide6.QtCore import Qt,Signal,QTimer,QPointF
from PySide6.QtGui import QImage,QPainter,QShortcut,QKeySequence
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QPushButton, QLineEdit, QCheckBox, QComboBox, QSplitter, QGridLayout, QFileDialog, QInputDialog, QMenu, QScrollArea, QFrame
from fglab_qt.message_boxes import MessageBox as QMessageBox
from geometry_editor.model import Molecule,History,element,vector
from geometry_editor import io,chemistry
from fglab_core.camera import Camera,pick_atom
from .workers import LatestWorker

from .cpu_viewport import CPUViewport

class ElementField(QComboBox):
    editingFinished=Signal()
    def __init__(self,parent=None):
        super().__init__(parent);self.setEditable(False)
        import gemmi
        from geometry_editor.element_names import ELEMENT_NAMES
        for z in range(1,119):
            symbol=gemmi.Element(z).name;self.addItem(symbol+' — '+ELEMENT_NAMES[symbol],symbol)
        self.activated.connect(lambda *args:self.editingFinished.emit());self.setMinimumWidth(0)
    def text(self):return self.currentData() or ''
    def setText(self,text):
        index=self.findData(text)
        if index>=0:self.setCurrentIndex(index)
        else:self.setCurrentIndex(-1)

class GeometryWorkspace(QWidget):
    changed=Signal()
    statusChanged=Signal(str)
    projectRequested=Signal(object)
    calculationRequested=Signal(object)
    def __init__(self,parent=None,preferences=None):
        super().__init__(parent);self.history=History(Molecule());self.revision=0;self.path=None;self.saved_signature=self.m.signature();self._sync=False;self._kind=None;self.replace_smiles=False
        self.worker=LatestWorker(self);self.worker.ready.connect(self.accept_work);self.worker.failed.connect(self.failure)
        from .geometry_job import GeometryJob
        self.job=GeometryJob(self);self.job.ready.connect(self.job_ready);self.job.failed.connect(self.failure);self.job.settled.connect(self.job_settled)
        root=QVBoxLayout(self);root.setContentsMargins(16,13,16,9);root.setSpacing(9)
        from .studio_bar import StudioBar,separator
        command_bar=StudioBar(42);commands=command_bar.row;self.command_buttons={};self.bars=[command_bar]
        for title,action in [('Новая',self.new),('Открыть',self.open),('Сохранить',self.save),('SMILES',self.smiles),('Оптимизировать',self.optimize),('Водороды',self.hydrogens),('Проверить',self.check_structure),('Атомы',self.open_list),('В проект',lambda:self.projectRequested.emit(self.m.data())),('К расчёту',self.to_calculation)]:
            if title=='В проект':commands.addStretch()
            if title in ('SMILES','Водороды'):
                separator(commands)
            b=QPushButton(title);b.clicked.connect(lambda checked=False,run=action:run());b.setToolTip(title);commands.addWidget(b);self.command_buttons[title]=b
            if title=='Атомы':
                self.saturate_h=QCheckBox('Насыщение H');self.saturate_h.setToolTip('Достраивать недостающие водороды у рисуемых атомов по валентности.');commands.addWidget(self.saturate_h,0,Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(command_bar)
        self.mode_buttons={};self.order_buttons={};self.element_buttons={};self.internal_buttons={};self._internal_count=0;self._internal_ids=[]
        def bar(height):
            host=StudioBar(height);root.addWidget(host);self.bars.append(host);return host.row
        modes=bar(42);modes.addWidget(QLabel('Режим'))
        for mode,title in [('select','Выбор'),('lasso','Лассо'),('move','Двигать'),('erase','Ластик'),('orbit','Вращать')]:
            b=QPushButton(title);b.setCheckable(True);b.setToolTip(title);b.clicked.connect(lambda checked=False,v=mode:self.set_mode(v));self.mode_buttons[mode]=b;modes.addWidget(b)
        separator(modes);modes.addWidget(QLabel('Связь'))
        for order in (1,2,3):
            b=QPushButton(str(order));b.setCheckable(True);b.setToolTip('Кратность связи '+str(order));b.clicked.connect(lambda checked=False,v=order:self.set_order(v));self.order_buttons[order]=b;modes.addWidget(b)
        separator(modes);modes.addWidget(QLabel('Геометрия'))
        for n,title in [(2,'Длина'),(3,'Угол'),(4,'Торсион')]:
            b=QPushButton(title);b.setCheckable(True);b.setToolTip(title+' по выбранным атомам');b.clicked.connect(lambda checked=False,v=n:self.begin_internal(v));modes.addWidget(b);self.internal_buttons[n]=b
        modes.addStretch();row=bar(40);row.addWidget(QLabel('Элемент'))
        from fglab_core.preferences import DEFAULT_QUICK_ELEMENTS,MAX_QUICK_ELEMENTS
        self.quick_elements=tuple((preferences or {}).get('quick_elements',DEFAULT_QUICK_ELEMENTS))[:MAX_QUICK_ELEMENTS]
        self.element_bar=QWidget();self.element_row=QHBoxLayout(self.element_bar)
        self.element_row.setContentsMargins(0,0,0,0);self.element_row.setSpacing(3)
        row.addWidget(self.element_bar)
        self.periodic=QPushButton();self.periodic.setFixedSize(31,28);self.periodic.setToolTip('Таблица элементов');self.periodic.setProperty('studioRole','command');self.periodic.clicked.connect(self.periodic_table);row.addWidget(self.periodic);separator(row)
        self.state_fields={}
        for name,title in [('charge','Заряд'),('multiplicity','Мультиплетность')]:
            label=QLabel(title);row.addWidget(label);entry=QLineEdit();entry.setFixedSize(33 if name=='charge' else 29,max(19,label.fontMetrics().height()+4));entry.setAlignment(Qt.AlignmentFlag.AlignCenter);entry.setToolTip(title);entry.editingFinished.connect(lambda n=name:self.apply_state(n));self.state_fields[name]=entry;row.addWidget(entry)
        row.addStretch()
        self.splitter=QSplitter();self.splitter.setOpaqueResize(True);self.splitter.setHandleWidth(0);from .molecular_viewport import MolecularViewport
        self.viewport=MolecularViewport(preferences=preferences);self.viewport.selectionChanged.connect(self.refresh_inspector);self.viewport.failed.connect(self.failure);self.splitter.addWidget(self.viewport)
        self._render_memory_status='';self.viewport.memoryStatusChanged.connect(self.render_memory_status)
        self.viewport.fit_callback=self.fit
        from .studio_bar import ViewportEdge
        self.viewport_edge=ViewportEdge(self.viewport)
        self.viewport.modelEdited.connect(self.commit_gesture);self.viewport.atomPicked.connect(self.pick_internal)
        self.viewport.pickingCancelled.connect(self.cancel_internal)
        self.viewport.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu);self.viewport.setProperty('ownSceneMenu',True);self.viewport.contextRequested.connect(self.context_menu)
        self.inspector=QWidget();self.inspector.setObjectName('geometryInspector');form=QFormLayout(self.inspector);form.setContentsMargins(13,13,13,12);form.setVerticalSpacing(10);form.setHorizontalSpacing(6)
        caption=QHBoxLayout();heading=QLabel('СВОЙСТВА ГЕОМЕТРИИ');heading.setProperty('inspectorHeading',True);caption.addWidget(heading);fold=QPushButton('‹');fold.setFixedSize(31,30);self.fold_button=fold;fold.setToolTip('Скрыть инспектор');fold.clicked.connect(lambda:self.fold(True));caption.addWidget(fold);form.addRow(caption);heading_rule=QFrame();heading_rule.setFrameShape(QFrame.Shape.HLine);form.addRow(heading_rule);self.formula=QLabel('—');form.addRow(self.formula)
        divider=QFrame();divider.setFrameShape(QFrame.Shape.HLine);form.addRow(divider);atom_heading=QLabel('ВЫБРАННЫЙ АТОМ');atom_heading.setProperty('inspectorHeading',True);form.addRow(atom_heading)
        self.atom_label=QLabel('Нет выделения');form.addRow(self.atom_label)
        self.element=ElementField();self.element.setProperty('moleculeResultControl',True);self.element.setFixedHeight(27);self.element.setToolTip('Элемент выбранного атома');self.element.editingFinished.connect(self.apply_element);form.addRow('Элемент',self.element);form.labelForField(self.element).setFixedWidth(47)
        self.coords=[];coordinate_host=QWidget();coordinates=QGridLayout(coordinate_host);coordinates.setContentsMargins(0,0,0,0);coordinates.setHorizontalSpacing(5);coordinates.setVerticalSpacing(3)
        for index,name in enumerate(('X · Å','Y · Å','Z · Å')):
            label=QLabel(name);label.setProperty('coordinateCaption',True);coordinates.addWidget(label,0,index)
            entry=QLineEdit();entry.setMinimumWidth(0);entry.setFixedHeight(28);coordinates.setColumnStretch(index,1);entry.setToolTip(name);entry.editingFinished.connect(self.apply_coordinates);self.coords.append(entry);coordinates.addWidget(entry,1,index)
        form.addRow(coordinate_host);self.coordinate_host=coordinate_host;self.atom_heading=atom_heading
        self.measure_label=QLabel();self.measure_label.setWordWrap(True);self.measure_label.setProperty('measureValue',True);form.addRow(self.measure_label)
        self.bond_controls=QWidget();line=QHBoxLayout(self.bond_controls);line.setContentsMargins(0,0,0,0)
        self.bond_check=QCheckBox('Связь');self.bond_check.setToolTip('Добавить или удалить связь между выбранными атомами.')
        self.bond_order=QComboBox();self.bond_order.addItems(['Одинарная','Двойная','Тройная']);self.bond_order.setToolTip('Изменить кратность выбранной связи.')
        line.addWidget(self.bond_check);line.addWidget(self.bond_order,1);form.addRow(self.bond_controls)
        self.bond_check.clicked.connect(lambda on:self.edit_inspector_bond(1 if on else 0))
        self.bond_order.activated.connect(lambda i:self.edit_inspector_bond(i+1))
        self.inspector.setFixedWidth(248);self.splitter.addWidget(self.inspector);self.splitter.handle(1).setEnabled(False);self.splitter.setStretchFactor(0,1);self.splitter.setSizes([800,240]);root.addWidget(self.splitter,1)
        # Notices use the common application footer; the viewport keeps its
        # full height and the inspector can be restored from the canvas.
        self.status=QLabel(self);self.status.hide()
        self.restore=QPushButton(self.viewport);self.restore.setFixedSize(30,29)
        self.restore.setAccessibleName('Свойства геометрии')
        self.viewport.allocationChanged.connect(self.place_restore);self.place_restore()
        self.load_quick_elements(self.quick_elements)

        self.restore.setToolTip('Показать инспектор');self.restore.clicked.connect(lambda:self.fold(False));self.restore.hide()

        from .keyboard import CanvasShortcuts
        self.shortcuts=CanvasShortcuts(self.viewport,{'Z':self.undo,'Y':self.redo,'S':self.save,'C':self.copy_geometry,'O':self.open,'N':self.new,'A':self.select_all},{'F':self.fit,Qt.Key.Key_Delete:self.delete_selected,Qt.Key.Key_Backspace:self.delete_selected},scope=self)
        from .atom_table import AtomTable
        self.atom_dialog=AtomTable(self)
        self.set_order(1);self.set_drawing_element('C');self.refresh_inspector();self.set_mode('select')
    @property
    def m(self):return self.history.molecule
    def set_theme(self,p):
        from .theme_binding import style,style_roles
        from .icons import icon,toggle_icon
        from .nci_dialogs import indicators
        style(self.saturate_h,indicators(p)+f"QCheckBox {{color:{p['studioInk']};spacing:6px;padding:0 4px;font-size:12px;}} QCheckBox:disabled {{color:{p['disabled']};}}")
        from PySide6.QtCore import QSize
        names={'Новая':'plus','Открыть':'open','Сохранить':'save','Проверить':'check','Атомы':'list','SMILES':'smiles','Оптимизировать':'optimize','К расчёту':'calc','Водороды':'hydrogen','В проект':'project'}
        widths={'Новая':76,'Открыть':91,'Сохранить':103,'Проверить':31,'Атомы':31,'SMILES':80,'Оптимизировать':137,'Водороды':31,'В проект':94,'К расчёту':100}
        for title,b in self.command_buttons.items():
            b.setFixedSize(widths[title],30)
            primary=title in ('К расчёту','В проект')
            b.setProperty('studioRole',None if primary else 'command')
            if primary:b.setProperty('transferRole','primary')
            if widths[title]==31:b.setText('')
        for title,b in self.command_buttons.items():b.setIcon(icon('studio_'+names[title],p['actionInk' if title in ('В проект','К расчёту') else 'studioInk'],17,self.devicePixelRatioF()));b.setIconSize(QSize(17,17))
        for symbol,b in self.element_buttons.items():b.setFixedSize(29,28);b.setProperty('studioRole','element')
        for label in self.findChildren(QLabel):
            if label.text() in ('Режим','Связь','Геометрия','Элемент','РЕЖИМ','СВЯЗЬ','ГЕОМЕТРИЯ','ЭЛЕМЕНТ') and label.parent() is not self.inspector:
                style(label,f"color:{p['studioGroupInk']};font-size:9px;font-weight:700;letter-spacing:.81px;");label.setText(label.text().upper());label.setFixedWidth({'РЕЖИМ':50,'СВЯЗЬ':43,'ГЕОМЕТРИЯ':75,'ЭЛЕМЕНТ':62}[label.text()])
        style(self.measure_label,f"color:{p['studioInk']};background:{p['studioField']};border:1px solid {p['studioFieldBorder']};border-radius:6px;padding:8px;font-size:14px;")
        style(self.formula,f"font-size:21px;font-weight:700;color:{p['studioFormula']};")
        style(self.atom_label,f"font-size:10px;padding:5px 6px;background:{p['studioChip']};color:{p['studioChipInk']};border:1px solid {p['studioChipBorder']};border-radius:6px;")
        for label in self.inspector.findChildren(QLabel):
            if label.property('coordinateCaption'):style(label,f"font-size:9px;color:{p['studioCoordinateLabel']};")
        for entry in self.coords:style(entry,f"background:{p['studioCoordinateField']};color:{p['studioCoordinateInk']};font-size:13px;padding:0px 5px;")
        style(self.inspector,f"QWidget#geometryInspector {{background:{p['studioPanel']};border:1px solid {p['studioPanelBorder']};border-radius:9px;border-top-left-radius:0;border-bottom-left-radius:0;}}")
        glyphs={'select':'pointer','draw':'bond1','rectangle':'box','lasso':'lasso','move':'move','erase':'eraser','orbit':'orbit'}
        for mode,b in self.mode_buttons.items():
            b.setFixedSize({'select':78,'draw':92,'rectangle':76,'lasso':74,'move':87,'erase':81,'orbit':93}[mode],29);b.setProperty('studioRole','mode')
            b.setIcon(toggle_icon('studio_'+glyphs[mode],p['studioInk'],p['studioSelectedInk'],16,self.devicePixelRatioF()));b.setIconSize(QSize(16,16))
        for n,b in self.internal_buttons.items():
            b.setFixedSize({2:77,3:67,4:88}[n],29);b.setProperty('studioRole','mode');b.setIcon(toggle_icon('studio_'+{2:'ruler',3:'angle',4:'dihedral'}[n],p['studioInk'],p['studioSelectedInk'],16,self.devicePixelRatioF()));b.setIconSize(QSize(16,16))
        for label in self.inspector.findChildren(QLabel):
            if label.property('inspectorHeading'):style(label,f"font-size:10px;letter-spacing:1px;color:{p['studioHeading']};")
        for order,b in self.order_buttons.items():b.setFixedSize(31,29);b.setProperty('studioRole','mode');b.setIcon(toggle_icon('studio_bond'+str(order),p['studioInk'],p['studioSelectedInk'],16,self.devicePixelRatioF()));b.setText('')
        self.viewport_edge.fill=p['shell'];self.viewport_edge.update()
        for index,bar in enumerate(self.bars):bar.set_theme(p,index==2)
        for line in self.findChildren(QFrame,'studioSeparator'):style(line,'background:'+p['studioSeparator']+';border:0;')
        self.periodic.setIcon(icon('studio_periodic',p['studioInk'],17,self.devicePixelRatioF()));self.fold_button.setIcon(icon('studio_expand',p['studioInk'],17,self.devicePixelRatioF()));self.fold_button.setText('')
        for entry in self.state_fields.values():style(entry,f"background:{p['studioField']};color:{p['studioFieldInk']};font-size:11px;padding:0px 3px;")
        style(self.restore,"QPushButton {background:#fff;border:1px solid #dce5e3;border-radius:7px;padding:0;} QPushButton:hover,QPushButton:focus {background:#eef4f2;} QPushButton:pressed {background:#dce9e4;}")
        self.restore.setIcon(icon('studio_expand','#446069',17,self.devicePixelRatioF()))
        self.viewport_edge.square_right=not self.inspector.isHidden()
        self.viewport_edge.update()
        style(self.element,f"QComboBox, QComboBox QLineEdit {{background:{p['studioField']};color:{p['studioFieldInk']};font-size:13px;padding:0px 7px;border:1px solid {p['studioFieldBorder']};}} QComboBox:focus:!on {{border-color:{p['studioFieldBorder']};}} QComboBox QAbstractItemView {{background:{p['panel']};color:{p['ink']};selection-background-color:{p['selected']};selection-color:{p['ink']};}}")
        from .combo_style import bind
        from PySide6.QtWidgets import QApplication
        bind(self.element,QApplication.instance(),p,result_colors=dict(
            paper=p['studioField'],border=p['studioFieldBorder'],ink=p['studioFieldInk'],
            dim=p['disabled'],accent=p['accent'],hover=p['hover'],selected=p['selected'],panel=p['panel']))
        style(self.inspector.layout().labelForField(self.element),f"color:{p['studioLabel']};font-size:10px;")
        style_roles(self,p)

    @property
    def dirty(self):return self.m.signature()!=self.saved_signature
    def to_calculation(self):
        if not self.m.atoms:self.failure(ValueError('Сначала создайте или откройте молекулу.'));return
        self.calculationRequested.emit(self.m.data())
    def set_status(self,text):
        self.status.setText(text);self.statusChanged.emit(text)
    def render_memory_status(self,text):
        previous=self._render_memory_status;self._render_memory_status=text
        if text or self.status.text()==previous:self.set_status(text)
    def failure(self,error):self.set_status(str(error));QMessageBox.warning(self,'3D-геометрия',str(error))
    def refresh_inspector(self,*args,sync_table=True):
        self._sync=True
        try:
            selected=[i for i in self.viewport.selected if i in self.m.ids]
            self.formula.setText(self.m.formula.translate(str.maketrans('0123456789','₀₁₂₃₄₅₆₇₈₉')));one=len(selected)==1
            self.atom_label.setText(f'Атом {self.m.atom(selected[0]).element}{selected[0]} · выбран' if one else 'Нет выделения' if not selected else f'Выбрано: {len(selected)}')
            n=len(selected);measurement=n in (2,3,4);form=self.inspector.layout()
            form.setRowVisible(self.element,not measurement);form.setRowVisible(self.coordinate_host,not measurement)
            self.atom_heading.setText('ВЫБРАННЫЕ АТОМЫ' if n>1 else 'ВЫБРАННЫЙ АТОМ')
            self.atom_label.setWordWrap(True)
            if measurement:self.atom_label.setText(' — '.join(f'{self.m.atom(i).element}{i}' for i in selected))
            self.measure_label.setVisible(measurement)
            if measurement:
                title,unit={2:('Расстояние',' Å'),3:('Угол','°'),4:('Торсион','°')}[n]
                try:value=f'{self.m.measure(selected):.{4 if n==2 else 2}f}'+unit
                except ValueError:value='не определён'
                self.measure_label.setText(title+': '+value)
            self.bond_controls.setVisible(n==2)
            bond=self.m.bond(*selected) if n==2 else None
            self.bond_check.setChecked(bond is not None)
            self.bond_order.setEnabled(bond is not None and not getattr(self.viewport,'editing_locked',False))
            self.bond_check.setEnabled(not getattr(self.viewport,'editing_locked',False))
            self.bond_order.setCurrentIndex(int(bond.order)-1 if bond else -1)
            for field in [self.element,*self.coords]:field.setEnabled(one)
            self.element.setText(self.m.atom(selected[0]).element if one else '')
            self._xyz_values=tuple(self.m.pos(selected[0])) if one else ();self._xyz_display=tuple(f'{v:.4f}' for v in self._xyz_values)
            for i,field in enumerate(self.coords):
                field.setText(self._xyz_display[i] if one else '');field.setCursorPosition(0)
                field.setToolTip(('XYZ'[i]+' · Å: '+repr(float(self._xyz_values[i]))) if one else 'XYZ'[i]+' · Å')
            for key,field in self.state_fields.items():field.setText(str(getattr(self.m,key)))
            if sync_table and hasattr(self,'atom_dialog'):self.atom_dialog.bind()
        finally:self._sync=False
    def publish(self,fit=False):
        self.revision+=1;self.worker.cancel()
        if fit:
            from geometry_editor.view_geometry import mass_center
            self.viewport.camera.fit(self.m.xyz,max(.1,self.viewport.width()/max(1,self.viewport.height())));self.viewport.camera.set_pivot(mass_center(self.m))
        self.viewport.bind(self.m,False);self.refresh_inspector();self.set_status(f'{self.m.formula} · {len(self.m.atoms)} атомов · {len(self.m.bonds)} связей · заряд {self.m.charge} · мультиплетность {self.m.multiplicity}');self.changed.emit()
    def edit(self,label,operation,fit=False):
        try:
            with self.history.edit(label):operation()
            self.publish(fit);return True
        except (ValueError,TypeError) as error:self.refresh_inspector();self.failure(error);return False
    def replace(self,m,fit=True):
        m.validate()
        self.edit('Заменить геометрию',lambda:setattr(self.history,'molecule',m.copy()),fit=fit)
    def edit_inspector_bond(self, order):
        ids=self.viewport.selected[:]
        if self._sync or len(ids)!=2 or getattr(self.viewport,'editing_locked',False):return
        def apply():
            bond=self.m.bond(*ids)
            if order:self.m.set_bond(*ids,order)
            elif bond:self.m.bonds.remove(bond)
            if self.saturate_h.isChecked():chemistry.saturate_drawn_atoms(self.m,ids)
        self.edit('Изменить связь' if order else 'Удалить связь',apply)

    def commit_gesture(self,molecule,label):
        def apply():
            if label=='Рисование' and self.saturate_h.isChecked():
                old_atoms={a.id:a.element for a in self.m.atoms}
                old_bonds={(min(b.a,b.b),max(b.a,b.b),b.order) for b in self.m.bonds}
                new_bonds={(min(b.a,b.b),max(b.a,b.b),b.order) for b in molecule.bonds}
                changed={a.id for a in molecule.atoms if old_atoms.get(a.id)!=a.element}
                for a,b,_ in old_bonds^new_bonds:changed.update((a,b))
                chemistry.saturate_drawn_atoms(molecule,changed)
            self.history.molecule=molecule.copy()
        self.edit(label,apply)
    def sync_tool_buttons(self):
        mode=self.viewport.mode
        for value,b in self.mode_buttons.items():b.setChecked(not self._internal_count and value==mode)
        for value,b in self.order_buttons.items():b.setChecked(mode=='draw' and value==self.viewport.order and not self._internal_count)
        for value,b in self.element_buttons.items():b.setChecked(mode=='draw' and not self._internal_count and value==self.viewport.symbol)
        for value,b in self.internal_buttons.items():b.setChecked(value==self._internal_count)
    def set_mode(self,mode):
        self.cancel_internal()
        self.viewport.cancel_gesture();self.viewport.mode='select' if mode=='rectangle' else mode
        self.sync_tool_buttons();self.viewport.setFocus()
    def set_order(self,order):
        self.viewport.order=order
        self.set_mode('draw')
    def set_drawing_element(self,symbol):
        self.viewport.symbol=element(symbol)
        table=getattr(self,'periodic_dialog',None)
        if table is not None and table.isVisible():table.sync()
        self.set_mode('draw')
    def apply_state(self,name):
        if self._sync:return
        try:
            value=int(self.state_fields[name].text())
            if value!=getattr(self.m,name):self.edit('Электронное состояние',lambda:setattr(self.m,name,value))
        except ValueError as error:self.refresh_inspector();self.failure(error)
    def open_list(self):self.atom_dialog.bind();self.atom_dialog.show();self.atom_dialog.raise_()
    def check_structure(self):
        snapshot=self.m.copy()
        self.request('check',snapshot.diagnostics)
    def show_diagnostics(self,issues):
        from PySide6.QtWidgets import QDialog,QDialogButtonBox,QListWidget
        old=getattr(self,'diagnostics_dialog',None)
        if old is not None:old.close()
        dialog=QDialog(self);self.diagnostics_dialog=dialog;dialog.setWindowTitle('Проверка структуры');dialog.resize(570,300 if issues else 150)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout=QVBoxLayout(dialog)
        heading=QLabel('Обнаружены замечания: '+str(len(issues)) if issues else 'Замечаний не обнаружено')
        layout.addWidget(heading);caption=QLabel(f'{self.m.formula} · {len(self.m.atoms)} атомов · {len(self.m.bonds)} связей')
        layout.addWidget(caption)
        if issues:
            rows=QListWidget();rows.setWordWrap(True);rows.addItems(list(issues));layout.addWidget(rows,1)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText('Закрыть');buttons.rejected.connect(dialog.close);layout.addWidget(buttons)
        dialog.finished.connect(lambda _:setattr(self,'diagnostics_dialog',None) if self.diagnostics_dialog is dialog else None)
        present(dialog,(510,265 if issues else 135));dialog.show();return dialog
    def connect_selected(self):
        ids=self.viewport.selected[:]
        if len(ids)!=2:self.set_status('Выберите два атома.');return
        self.edit('Соединить атомы',lambda:self.m.set_bond(*ids,self.viewport.order))
    def disconnect_selected(self):
        ids=set(self.viewport.selected)
        if len(ids)!=2:self.set_status('Выберите два связанных атома.');return
        self.edit('Удалить связь',lambda:setattr(self.m,'bonds',[b for b in self.m.bonds if {b.a,b.b}!=ids]))
    def freeze_selected(self,frozen):
        ids=self.viewport.selected[:]
        if ids:self.edit('Фиксация атомов',lambda:[setattr(self.m.atom(i),'frozen',frozen) for i in ids])
    def atom_charge(self):
        ids=self.viewport.selected[:]
        if len(ids)!=1:return
        value,ok=QInputDialog.getInt(self,'Заряд атома','Формальный заряд',self.m.atom(ids[0]).charge,-20,20)
        if ok:self.edit('Формальный заряд',lambda:setattr(self.m.atom(ids[0]),'charge',value))
    def begin_internal(self,count):
        ids=self.viewport.selected[:]
        if self._internal_count:
            previous=self._internal_count;self.cancel_internal();ids=[]
            if previous==count:return
        self.viewport.cancel_gesture();self.viewport.mode='select'
        self._internal_count=count;self._internal_ids=[];self.viewport.internal_pick=True
        self.sync_tool_buttons()
        if len(ids)==count:self.edit_internal(ids);return
        self.viewport.selected=[];self.refresh_inspector();self.viewport.prepare();self.viewport.setFocus()
        self.set_status(f'Выберите по порядку {count} атома.')
    def pick_internal(self,ident):
        if not self._internal_count:return
        if ident in self._internal_ids:self._internal_ids.remove(ident)
        else:self._internal_ids.append(ident)
        self.viewport.selected=self._internal_ids[:];self.refresh_inspector()
        if len(self._internal_ids)==self._internal_count:self.edit_internal(self._internal_ids[:])
    def cancel_internal(self):
        active=bool(self._internal_count or self.viewport.internal_pick)
        self._internal_count=0;self._internal_ids=[];self.viewport.internal_pick=False
        dialog=getattr(self,'_internal_dialog',None)
        if dialog is not None:
            self._internal_dialog=None;dialog.reject()
        if active:
            self.viewport.selected=[];self.refresh_inspector();self.viewport.prepare();self.set_status('')
        self.sync_tool_buttons()
    def edit_internal(self,ids):
        from .internal_dialog import CoordinateDialog
        self.viewport.internal_pick=False
        try:
            dialog=CoordinateDialog(self,ids);self._internal_dialog=dialog
            def finished(*_):
                if self._internal_dialog is dialog:
                    self._internal_dialog=None;self.cancel_internal()
                dialog.deleteLater()
            dialog.finished.connect(finished);dialog.show()
        except (ValueError,TypeError) as error:self.cancel_internal();self.failure(error)

    def context_menu(self,point):
        from .geometry_context import build
        old=getattr(self,'_scene_menu',None)
        if old is not None:old.close()
        menu=build(self,point);self._scene_menu=menu
        def closed():
            if self._scene_menu is menu:self._scene_menu=None
            menu.deleteLater()
        menu.aboutToHide.connect(closed)
        menu.popup(self.viewport.mapToGlobal(point))

    def copy_geometry(self):
        from PySide6.QtWidgets import QApplication
        import json
        ids=set(self.viewport.selected)
        if not ids:return
        data=self.m.data();data['atoms']=[a for a in data['atoms'] if a['id'] in ids]
        data['bonds']=[b for b in data['bonds'] if b['a'] in ids and b['b'] in ids]
        if len(ids)!=len(self.m.atoms):
            import gemmi
            data['charge']=max(-100,min(100,sum(a['charge'] for a in data['atoms'])))
            electrons=sum(gemmi.Element(a['element']).atomic_number for a in data['atoms'])-data['charge']
            radicals=sum(a.get('radicals',0) for a in data['atoms'])
            data['multiplicity']=1+(radicals if 0<=radicals<=min(98,electrons) and (electrons-radicals)%2==0 else max(0,electrons)%2)
        data['auto_hydrogens']=[]
        QApplication.clipboard().setText('FGLab-3D-Clipboard\n'+json.dumps(data,ensure_ascii=False))

    def paste_geometry(self,text,kind,center):
        import json
        def read():
            if kind=='3d':return Molecule.from_data(json.loads(text.strip().partition('\n')[2])),center
            if kind=='mol':
                from .structure_commands import molblock
                molecule=molblock(text)
                if molecule is None:raise ValueError('Не удалось прочитать структуру из буфера обмена.')
                if molecule.GetNumConformers() and molecule.GetConformer().Is3D():
                    return chemistry.from_rdkit(molecule,'Из буфера обмена'),center
                from structure_editor.chemistry import from_rdkit,build_3d
                return build_3d(from_rdkit(molecule,'Из буфера обмена').data())[0],center
            from structure_editor.chemistry import build_3d
            return build_3d(json.loads(text.strip().partition('\n')[2]))[0],center
        self.request('paste',read)

    def delete_selected(self):
        if getattr(self.viewport,'editing_locked',False):return
        ids=[ident for ident in self.viewport.selected if ident in self.m.ids]
        if not ids:return
        self.cancel_internal();self.viewport.cancel_gesture()
        self.edit('Удалить атомы',lambda:self.m.delete(ids))

    def select_all(self):self.viewport.selected=self.m.ids[:];self.refresh_inspector();self.viewport.prepare()
    def apply_element(self):
        ids=self.viewport.selected
        if self._sync or len(ids)!=1:return
        try:value=element(self.element.text())
        except ValueError as error:self.refresh_inspector();self.failure(error);return
        if value!=self.m.atom(ids[0]).element:self.edit('Элемент',lambda:setattr(self.m.atom(ids[0]),'element',value))
    def apply_coordinates(self):
        ids=self.viewport.selected
        if self._sync or len(ids)!=1:return
        try:
            raw=[v.text() for v in self.coords];parsed=vector([float(v.replace(',','.')) for v in raw]).tolist()
            xyz=[float(old) if text==shown else value for old,text,shown,value in zip(self._xyz_values,raw,self._xyz_display,parsed)]
        except (ValueError,TypeError) as error:self.refresh_inspector();self.failure(error);return
        if xyz!=self.m.atom(ids[0]).xyz:self.edit('Координаты',lambda:setattr(self.m.atom(ids[0]),'xyz',xyz))

    def periodic_table(self):
        from .periodic_table import PeriodicTable
        existing=getattr(self,'periodic_dialog',None)
        if existing is not None and existing.isVisible():existing.raise_();return
        if existing is None:self.periodic_dialog=PeriodicTable(self)
        else:existing.sync()
        self.periodic_dialog.show()
    def place_restore(self):
        self.restore.move(max(0,self.viewport.width()-12-self.restore.width()),self.viewport.gesture_help.y()+self.viewport.gesture_help.height()+6)
    def fold(self,hide=True):
        self.inspector.setVisible(not hide);self.restore.setVisible(hide)
        self.viewport_edge.square_right=not hide;self.viewport_edge.update()
        if hide:self.place_restore();self.restore.raise_()

    def load_quick_elements(self,symbols):
        from .theme_binding import style_roles
        from fglab_core.gui_themes import palette
        self.quick_elements=tuple(symbols)
        for button in self.element_buttons.values():
            self.element_row.removeWidget(button);button.hide();button.deleteLater()
        self.element_buttons={}
        for symbol in self.quick_elements:
            button=QPushButton(symbol);button.setFixedSize(29,28);button.setCheckable(True)
            button.setProperty('studioRole','element');button.setToolTip('Рисовать '+symbol)
            button.clicked.connect(lambda checked=False,v=symbol:self.set_drawing_element(v))
            self.element_buttons[symbol]=button;self.element_row.addWidget(button)
        style_roles(self.element_bar,palette(self.viewport.preferences));self.sync_tool_buttons()

    def toggle_quick_element(self,symbol):
        from fglab_core.preferences import MAX_QUICK_ELEMENTS
        items=list(self.quick_elements)
        if symbol in items:items.remove(symbol)
        elif len(items)>=MAX_QUICK_ELEMENTS:
            return False
        else:items.append(symbol)
        return self.save_quick_elements(items)

    def reset_quick_elements(self):
        from fglab_core.preferences import DEFAULT_QUICK_ELEMENTS
        return self.save_quick_elements(list(DEFAULT_QUICK_ELEMENTS))

    def save_quick_elements(self,items):
        from fglab_core.preferences import load,save
        try:
            prefs,_=load();prefs['quick_elements']=items;save(prefs,apply_graphics=False)
        except (ValueError,OSError) as exc:self.failure(exc);return False
        self.load_quick_elements(items)
        window=self.window()
        if hasattr(window,'preferences'):window.preferences['quick_elements']=items
        if getattr(self,'periodic_dialog',None):self.periodic_dialog.sync()
        return True

    def fit(self):
        from geometry_editor.view_geometry import mass_center
        self.viewport.camera.fit(self.m.xyz,max(.1,self.viewport.width()/max(1,self.viewport.height())));self.viewport.camera.set_pivot(mass_center(self.m));self.viewport.prepare()
    def toggle_labels(self,on):self.viewport.numbering=on;self.viewport.prepare()
    def undo(self):self.viewport.cancel_gesture();self.cancel_internal();self.history.undo();self.publish()
    def redo(self):self.viewport.cancel_gesture();self.cancel_internal();self.history.redo();self.publish()
    def confirm_discard(self):
        if not self.dirty:return True
        answer=QMessageBox.question(self,'Несохранённая геометрия','Сохранить изменения текущей молекулы?',QMessageBox.StandardButton.Save|QMessageBox.StandardButton.Discard|QMessageBox.StandardButton.Cancel)
        if answer==QMessageBox.StandardButton.Save:return bool(self.save())
        return answer in (QMessageBox.StandardButton.Discard,QMessageBox.StandardButton.Yes)
    def new(self):
        if not self.confirm_discard():return
        self.job.cancel();self.viewport.cancel_gesture();self.cancel_internal();self.history=History(Molecule());self.path=None;self.saved_signature=self.m.signature();self.viewport.selected=[];self.publish(fit=True)
    def request(self,kind,operation):
        self._revision=self.revision;self._kind=kind;self.worker.submit(lambda cancel:(kind,operation()))
    def accept_work(self,result):
        if self._revision!=self.revision:return
        kind,value=result
        if kind=='paste':
            fragment,center=value
            self.insert_detached(fragment,center)
            return
        if kind=='check':
            self.show_diagnostics(value);return
        if kind=='open':
            molecules,notes=value
            if len(molecules)>1:
                names=[f'{i+1}: {m.name}' for i,m in enumerate(molecules)]
                name,ok=QInputDialog.getItem(self,'Выбор геометрии','Геометрия',names,0,False)
                if not ok:return
                value=molecules[names.index(name)]
            else:value=molecules[0]
            self.set_status(' · '.join(notes))
        elif kind=='optimize':value,info=value;self.set_status(info.get('warning') or str(info))
        if kind=='open':
            self.job.cancel();self.viewport.cancel_gesture();self.cancel_internal();self.history=History(value.copy());self.viewport.selected=[];self.publish(fit=True)
        else:self.replace(value)
        if kind=='open':
            native=str(self._open_path).lower().endswith('.fgeom')
            self.path=self._open_path if native else None;self.saved_signature=self.m.signature() if native else ''
    def open(self,path=None):
        if not self.confirm_discard():return
        path=path or get_open_file_name(self,'Открыть геометрию','','Геометрии (*.fgeom *.xyz *.cif *.mol *.sdf *.mol2)')[0]
        if path:
            self._open_path=path
            self.request('open',lambda:io.load_file(path))
    def insert_detached(self,fragment,center):
        def append():
            was_empty=not self.m.atoms
            offset=np.asarray(center)-fragment.xyz.mean(axis=0)
            ids={}
            for atom in fragment.atoms:
                new=self.m.add_atom(atom.element,np.asarray(atom.xyz)+offset)
                added=self.m.atom(new);added.label=atom.label;added.charge=atom.charge;added.radicals=atom.radicals;added.frozen=atom.frozen
                ids[atom.id]=new
            for bond in fragment.bonds:self.m.set_bond(ids[bond.a],ids[bond.b],bond.order)
            if was_empty:self.m.charge=fragment.charge;self.m.multiplicity=fragment.multiplicity
            self.viewport.selected=list(ids.values())
        self.edit('Вставить структуру',append)

    def save(self,path=None):
        path=path or get_save_file_name(self,'Сохранить геометрию',str(self.path or 'molecule.fgeom'),'FGLab geometry (*.fgeom);;XYZ (*.xyz);;MOL (*.mol);;SDF (*.sdf)')[0]
        if not path:return
        from pathlib import Path
        suffix=Path(path).suffix.lower()
        if not suffix:path=str(path)+'.fgeom'
        elif suffix not in ('.fgeom','.xyz','.mol','.sdf'):
            self.failure(ValueError('Сохраняйте в .fgeom, XYZ, MOL или SDF.'));return False
        try:
            suffix=str(path).lower()
            if suffix.endswith('.xyz'):io.export_xyz(self.m.copy(),path)
            elif suffix.endswith(('.mol','.sdf')):io.export_mol(self.m.copy(),path)
            else:io.save_project(self.m.copy(),path)
            self.path=path;self.saved_signature=self.m.signature();return True
        except (ValueError,OSError) as error:self.failure(error)
    def smiles(self,text=None,replace=None,*,center=None):
        if not self.job.idle():return
        self._clipboard_center=None if center is None else tuple(center)
        if text is None:
            from .smiles_dialog import SmilesDialog
            dialog=SmilesDialog(self)
            try:
                if dialog.exec()!=dialog.DialogCode.Accepted:return
                text=dialog.value.text();replace=dialog.replace.isChecked();self.replace_smiles=replace
            finally:dialog.deleteLater()
        replace=self.replace_smiles if replace is None else replace
        if center is None and not replace and len(self.viewport.selected)>1:self.set_status('Для присоединения выберите один атом или снимите выделение.');return
        self.start_geometry_job('smiles',{'smiles':text,'name':'SMILES'},intent='clipboard' if center is not None else 'replace' if replace else 'fragment')
    def optimize(self):
        if not self.job.idle():self.job.cancel();self.set_status('Подготовка остановлена.');return
        self.start_geometry_job('optimize',{'method':'MMFF94s','steps':1000,'strict':False})
    def hydrogens(self):self.start_geometry_job('hydrogens',{})
    def orders(self):self.start_geometry_job('orders',{})
    def start_geometry_job(self,operation,options,intent='update'):
        self.viewport.cancel_gesture();self.cancel_internal();self.worker.cancel();self._job_revision=self.revision
        self._job_intent=intent;self._job_anchor=self.viewport.selected[0] if len(self.viewport.selected)==1 else None
        if self.job.start(operation,self.m.data(),options):
            self.set_status('Подготовка геометрии…');self.set_optimization_busy(True)
        else:self.set_status('Дождитесь завершения подготовки.')
    def job_ready(self,value):
        if self._job_revision!=self.revision:self.set_status('Геометрия изменилась; устаревший результат не применён.');return
        molecule=Molecule.from_data(value['data'])
        if self._job_intent=='clipboard':self.insert_detached(molecule,self._clipboard_center)
        elif self._job_intent=='fragment':
            def append():self.viewport.selected=chemistry.append_fragment(self.m,molecule,self._job_anchor)
            self.edit('Построение / подготовка геометрии',append,fit=True)
        else:self.replace(molecule,fit=self._job_intent=='replace')
        info=value.get('info',{});self.set_status(info.get('warning') or 'Подготовка геометрии завершена.')
    def set_optimization_busy(self,busy):
        from .icons import icon,toggle_icon
        from fglab_core.gui_themes import palette
        button=self.command_buttons['Оптимизировать'];button.setText('Остановить' if busy else 'Оптимизировать')
        button.setIcon(icon('stop' if busy else 'studio_optimize',palette(self.viewport.preferences)['studioInk'],17,self.devicePixelRatioF()))
        self.viewport.editing_locked=busy
        self.refresh_inspector()
    def job_settled(self):self.set_optimization_busy(False)
    def select_component(self):
        if self.viewport.selected:self.viewport.selected=sorted(self.m.component(self.viewport.selected[0]));self.refresh_inspector();self.viewport.prepare()
    def select_side(self):
        ids=self.viewport.selected[:]
        if len(ids)!=2:self.set_status('Выберите два атома связи в нужном порядке.');return
        try:self.viewport.selected=sorted(self.m.side(*ids));self.refresh_inspector();self.viewport.prepare()
        except ValueError as error:self.failure(error)
    def translate_selected(self,delta=None):
        ids=self.viewport.selected[:]
        if not ids:self.set_status('Выберите фрагмент.');return
        if delta is None:
            text,ok=QInputDialog.getText(self,'Сдвиг фрагмента','ΔX ΔY ΔZ · Å',text='0 0 0')
            if not ok:return
            try:delta=vector([float(v) for v in text.replace(',','.').split()])
            except (ValueError,TypeError) as error:self.failure(error);return
        self.edit('Сдвиг выбранного фрагмента',lambda:self.m.translate(ids,vector(delta)))
    def rotate_selected(self,axis=None,angle=None):
        ids=self.viewport.selected[:]
        if not ids:self.set_status('Выберите фрагмент.');return
        if axis is None:
            axis,ok=QInputDialog.getItem(self,'Поворот фрагмента','Ось',('X','Y','Z'),0,False)
            if not ok:return
            angle,ok=QInputDialog.getDouble(self,'Поворот фрагмента','Угол · °',0,-360,360,6)
            if not ok:return
        center=np.mean([self.m.pos(i) for i in ids],axis=0)
        self.edit('Поворот выбранного фрагмента',lambda:self.m.rotate(ids,center,np.eye(3)['XYZ'.index(axis)],float(angle)))
    def insert_template(self):
        names=list(chemistry.TEMPLATES);name,ok=QInputDialog.getItem(self,'Шаблон','Фрагмент',names,0,False)
        if ok:self.append_smiles(chemistry.TEMPLATES[name])
    def append_smiles(self,text=None):
        if text is None:
            text,ok=QInputDialog.getText(self,'Добавить фрагмент','SMILES:')
            if not ok:return
        snapshot=self.m.copy();ids=self.viewport.selected[:]
        if len(ids)>1:self.set_status('Выберите один атом присоединения либо снимите выделение.');return
        def work():
            fragment=chemistry.build_smiles(text)
            chemistry.append_fragment(snapshot,fragment,ids[0] if ids else None)
            return snapshot
        self.request('fragment',work)

    def idle(self):return self.worker.idle() and self.viewport.idle() and self.job.idle()
