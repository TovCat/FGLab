"""NCI Studio presentation; scientific owners, pages and result formats persist."""
import csv,json,copy,hashlib,types
from .control_states import paper_disabled
from pathlib import Path
from functools import lru_cache
from .event_router import subscribe,unsubscribe
from PySide6.QtCore import Qt,QTimer,QEvent,QObject,QRect,QSize,QPropertyAnimation,QEasingCurve
from PySide6.QtGui import QIcon,QPixmap,QPainter,QColor,QPen,QFont,QKeySequence,QShortcut
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QHeaderView,QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton, QComboBox, QCheckBox, QRadioButton, QScrollArea, QStackedWidget, QFrame, QLineEdit, QFileDialog, QApplication, QSizePolicy
from fglab_qt.message_boxes import MessageBox as QMessageBox
from shiboken6 import isValid
from .qt_state import field
from .interaction import reduced_motion
from .nci_dialogs import NFParameters,StatesDialog,HSParameters,HSDrawing,DimerStates,DimerMethod,finite,indicators
from .studio_components import glyph,studio_layout
def caption(text):w=QLabel(text);w.setObjectName('nciCaption');w.setWordWrap(True);return w
def select_label(text):w=QLabel(text);w.setObjectName('nciSelectLabel');return w
def button(text,call,key=None,primary=False):
    w=QPushButton(text);w.setMinimumHeight(33);w.setMinimumWidth(0);w.setCursor(Qt.CursorShape.PointingHandCursor);w.clicked.connect(lambda checked=False:call())
    if key:w.setIcon(glyph(key));w.setIconSize(QSize(15,15))
    if primary:w.setProperty('transferRole','primary')
    return w
def card(parent,title):
    w=QWidget(parent);w.setObjectName('nciCard');col=QVBoxLayout(w);col.setContentsMargins(11,11,11,11);col.setSpacing(9)
    if title:col.addWidget(caption(title))
    return w,col
def inspector(width,title):
    side=QWidget();side.setObjectName('nciInspector');side.setFixedWidth(width);root=QVBoxLayout(side);root.setContentsMargins(0,0,0,0);root.setSpacing(0);label=caption(title);label.setObjectName('nciInspectorTitle');label.setFixedHeight(42);root.addWidget(label);scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame);scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);body=QWidget();body.setObjectName('nciInspectorBody');col=QVBoxLayout(body);col.setContentsMargins(12,12,12,12);col.setSpacing(11);scroll.setWidget(body);root.addWidget(scroll,1);return side,col
class Stage(QWidget):
    def __init__(self,preview):
        super().__init__();self.setObjectName('nciStage');self.preview=preview;self.overlay=None;QVBoxLayout(self).setContentsMargins(0,0,0,0);self.layout().addWidget(preview)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.overlay:self.overlay.adjustSize();self.overlay.move(16,14);self.overlay.raise_()
class RailButton(QPushButton):
    def __init__(self,rail,text,key):super().__init__(text);self.rail=rail;self.key=key;self.setCursor(Qt.CursorShape.PointingHandCursor)
    def paintEvent(self,event):
        from fglab_core.gui_themes import palette
        c=palette(self.rail.window().preferences);p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.underMouse() or self.hasFocus():p.setPen(QPen(QColor(c['accent'] if self.hasFocus() else c['outline']),1));p.setBrush(QColor(c['selected']));p.drawRoundedRect(self.rect().adjusted(0,0,-1,-1),7,7)
        p.setOpacity(1 if self.isEnabled() else .4);glyph(self.key,c['studioInk'],19,self.devicePixelRatioF()).paint(p,QRect(12,8,19,19))
        if self.rail.width()>62:
            p.setOpacity((1 if self.isEnabled() else .4)*max(0,min(1,(self.rail.width()-62)/162)))
            f=QFont(self.font());f.setPixelSize(12);p.setFont(f);p.setPen(QColor(c['ink']));p.drawText(QRect(43,0,self.width()-47,36),Qt.AlignmentFlag.AlignVCenter,p.fontMetrics().elidedText(self.text(),Qt.TextElideMode.ElideRight,self.width()-47))
class Rail(QScrollArea):
    def __init__(self,work,stage,title,actions):
        super().__init__(work);self.stage=stage;self.pinned=False;self.opened=False;self.setObjectName('nciRail');self.setWidgetResizable(False);self.setFrameShape(QFrame.Shape.NoFrame);self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded);inner=QWidget();inner.setObjectName('nciRailInner');inner.setFixedWidth(224);col=QVBoxLayout(inner);col.setContentsMargins(0,0,0,10);col.setSpacing(0);head=QPushButton(title);head.setObjectName('nciRailHead');head.setFixedHeight(44);head.clicked.connect(self.pin);col.addWidget(head);tools=QWidget();rows=QVBoxLayout(tools);rows.setContentsMargins(8,7,8,7);rows.setSpacing(4);self.buttons={}
        for key,text,icon,call in actions:
            if key is None:
                line=QFrame();line.setFrameShape(QFrame.Shape.HLine);line.setFixedHeight(1);rows.addSpacing(9);rows.addWidget(line);rows.addSpacing(9);continue
            b=RailButton(self,text,icon);b.setFixedSize(208,36);b.setToolTip(text);b.setAccessibleName(text);b.clicked.connect(lambda checked=False,fn=call:fn());rows.addWidget(b);self.buttons[key]=b
        col.addWidget(tools);col.addStretch();inner.setMinimumHeight(inner.sizeHint().height());self.setWidget(inner);self.animation=QPropertyAnimation(self,b'geometry',self);self.animation.setDuration(200);self.animation.setEasingCurve(QEasingCurve.Type.OutCubic);self.leave=QTimer(self);self.leave.setSingleShot(True);self.leave.setInterval(130);self.leave.timeout.connect(self.maybe_close);subscribe(self,QEvent.Type.FocusIn,QEvent.Type.FocusOut,QEvent.Type.KeyPress,QEvent.Type.MouseButtonPress)
    def pin(self):self.pinned=not self.pinned;self.expand(self.pinned)
    def expand(self,on):
        self.leave.stop();self.opened=bool(on);self.animation.stop();rect=QRect(1,1,224 if on else 62,max(1,self.parentWidget().height()-2));self.raise_()
        if self.geometry()==rect:return
        if reduced_motion(self):self.setGeometry(rect)
        else:self.animation.setStartValue(self.geometry());self.animation.setEndValue(rect);self.animation.start()
    def maybe_close(self):
        focus=QApplication.focusWidget()
        from .interaction import rail_should_close
        if rail_should_close(self,self.leave,pinned=self.pinned,keyboard_focus=bool(focus and self.isAncestorOf(focus))):self.expand(False)
    def enterEvent(self,e):self.expand(True);super().enterEvent(e)
    def leaveEvent(self,e):self.leave.start();super().leaveEvent(e)
    def eventFilter(self,w,e):
        if e.type() not in (QEvent.Type.FocusIn,QEvent.Type.FocusOut,QEvent.Type.KeyPress,QEvent.Type.MouseButtonPress) or not isValid(self) or not self.isVisible():return False
        inside=isinstance(w,QWidget) and (w is self or self.isAncestorOf(w))
        if inside:
            if e.type()==QEvent.Type.FocusIn:self.expand(True)
            elif e.type()==QEvent.Type.FocusOut:self.leave.start()
            elif e.type()==QEvent.Type.KeyPress and e.key()==Qt.Key.Key_Escape:self.pinned=False;self.stage.preview.view.setFocus();self.expand(False);return True
        if e.type()==QEvent.Type.MouseButtonPress and self.pinned and hasattr(e,'globalPosition') and not self.rect().contains(self.mapFromGlobal(e.globalPosition().toPoint())):
            self.pinned=False;focus=QApplication.focusWidget()
            if focus and self.isAncestorOf(focus):focus.clearFocus()
            self.expand(False)
        return False

class IntermolStudio(QObject):
    def __init__(self,panel):
        super().__init__(panel);self.p=panel;self.h=panel.workspace;self.n=panel.nfhsa;self.dialogs=[];self.rails=[];self.pose_history=[];self.pose_redo=[];self.pose_last=None;self.pose_source=None;self.dragging=False;self.replaying=False;self.pose_mode='translate';self.hs_stamp=None;self.sync_timer=QTimer(self);self.sync_timer.setSingleShot(True);self.sync_timer.timeout.connect(self.refresh);panel.studio=self;panel.layout().setContentsMargins(0,0,0,0);panel.book.setStyleSheet('QTabWidget::pane {border:0;background:transparent;}');self.install_bindings();self.build_dimer();self.build_hs();self.build_nf();self.theme();self.refresh()
    def dialog(self,key,factory):
        old=getattr(self,'dialog_'+key,None)
        if old and isValid(old) and not old.closed:old.show();old.raise_();return old
        d=factory();setattr(self,'dialog_'+key,d);self.dialogs.append(d);d.finished.connect(lambda *a,dialog=d:self.dialogs.remove(dialog) if dialog in self.dialogs else None);d.show();return d
    def changed(self,*unused):self.sync_timer.start(0)
    def combo(self,w,width=None):
        w.setMinimumWidth(0)
        w.setStyleSheet('QComboBox {padding:0 7px;border-radius:6px;}');w.ensurePolished();w.setFixedHeight(33)
        if width:w.setFixedWidth(width)
        return w
    def work(self,root):
        w=QWidget();w.setObjectName('nciWork');row=QHBoxLayout(w);row.setContentsMargins(1,1,1,1);row.setSpacing(0);root.addWidget(w,1);return w,row
    def build_dimer(self):
        p=self.p;root=studio_layout(p.dimer);top=QHBoxLayout();top.setContentsMargins(0,0,0,0);top.setSpacing(8);top.addWidget(select_label('Источник'));group=QWidget();group.setObjectName('nciSegments');group.setFixedSize(211,34);rows=QHBoxLayout(group);rows.setContentsMargins(3,3,3,3);rows.setSpacing(3);self.source_modes=[]
        for text,key in [('Кристалл','crystal'),('Независимый','independent')]:
            b=button(text,lambda k=key:p.set_dimer_mode(k));b.setCheckable(True);b.setMinimumHeight(27);rows.addWidget(b);self.source_modes.append(b)
        top.addWidget(group);top.addStretch();top.addWidget(button('Метод',p.method_window,'i-sliders'));top.addWidget(button('Рассчитать димер',lambda:p.start('dimer'),'i-play',True));bar=QWidget();bar.setFixedHeight(44);bar.setLayout(top);root.addWidget(bar);work,row=self.work(root);self.dimer_work=work;left=QWidget();left.setObjectName('nciDimerSources');left.setFixedWidth(246);col=QVBoxLayout(left);col.setContentsMargins(10,10,10,10);col.setSpacing(9);self.dimer_sources=QStackedWidget();col.addWidget(self.dimer_sources,1)
        crystal=QWidget();cr=QVBoxLayout(crystal);cr.setContentsMargins(0,0,0,0);cr.setSpacing(9);cr.addWidget(caption('CIF КРИСТАЛЛА'));cr.addWidget(self.combo(p.dimer_geometry_choice));cr.addWidget(caption('СПИСОК ПАР'));cr.addWidget(p.dimer_list);p.dimer_list.setMinimumHeight(100);p.dimer_list.header().setStretchLastSection(False);p.dimer_list.header().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch);p.dimer_list.setColumnWidth(1,76);self.dimer_sources.addWidget(crystal)
        independent=QWidget();ic=QVBoxLayout(independent);ic.setContentsMargins(0,0,0,0);ic.setSpacing(8)
        for slot in ('A','B'):
            box,fields=card(independent,'Молекула '+slot);box.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Maximum);fields.addWidget(caption('ИСТОЧНИК ГЕОМЕТРИИ'));fields.addWidget(self.combo(p.source_selectors[slot]));fields.addWidget(self.combo(p.source_choices[slot]));ic.addWidget(box)
        ic.addWidget(button('Сохранить димер',p.save_independent_dimer));ic.addWidget(p.independent_list);ic.setStretchFactor(p.independent_list,1);p.independent_list.setMinimumHeight(90);p.independent_list.setColumnWidth(0,136);p.independent_list.setColumnWidth(1,90);self.dimer_sources.addWidget(independent);col.addWidget(button('Экспортировать',self.export_dimer,'i-export'));row.addWidget(left);self.dimer_stage=Stage(p.preview);row.addWidget(self.dimer_stage,1);side,body=inspector(266,'ПОЛОЖЕНИЕ И РАСЧЁТ');self.dimer_inspector=side;row.addWidget(side);group=QWidget();group.setObjectName('nciSegments');buttons=QHBoxLayout(group);buttons.setContentsMargins(3,3,3,3);buttons.setSpacing(3);self.molecule_buttons={}
        for slot in ('A','B'):
            b=button('Молекула '+slot,lambda s=slot:p.select_molecule(s));b.setCheckable(True);b.setMinimumHeight(26);buttons.addWidget(b);self.molecule_buttons[slot]=b
        body.addWidget(group);box,form=card(side,'ПОЛОЖЕНИЕ ВЫБРАННОЙ МОЛЕКУЛЫ');tools=QHBoxLayout();self.pose_mode_buttons=[]
        for text,key in [('Перемещение','translate'),('Вращение','rotate')]:
            b=button(text,lambda k=key:self.set_pose_mode(k));b.setCheckable(True);b.setMinimumHeight(27);tools.addWidget(b);self.pose_mode_buttons.append(b)
        form.addLayout(tools);grid=QGridLayout();grid.setSpacing(6);self.pose_fields={};self.pose_labels={}
        for i,key in enumerate(('x','y','z')):
            lab=caption(key.upper()+', Å');field=QLineEdit();field.setMinimumWidth(0);field.setFixedHeight(33);field.returnPressed.connect(self.apply_pose);grid.addWidget(lab,0,i);grid.addWidget(field,1,i);self.pose_fields[key]=field;self.pose_labels[key]=lab
        form.addLayout(grid);line=QHBoxLayout();line.addWidget(button('Применить',self.apply_pose));line.addWidget(button('Сбросить',self.reset_pose));form.addLayout(line);body.addWidget(box);box,col=card(side,'ЭЛЕКТРОННЫЕ СОСТОЯНИЯ');self.dimer_states=QLabel();self.dimer_states.setTextFormat(Qt.TextFormat.RichText);col.addWidget(self.dimer_states);col.addWidget(button('Изменить…',p.states_window));body.addWidget(box);box,col=card(side,'РАСЧЁТНАЯ ЭНЕРГИЯ');self.energy=QLabel();self.energy.setWordWrap(True);self.energy.setTextFormat(Qt.TextFormat.RichText);col.addWidget(self.energy);body.addWidget(box);body.addStretch();self.energy_box=box
        for tree in (p.dimer_list,p.independent_list):tree.setHeaderLabels(['Димер','E, кДж/моль']);tree.viewport().setMouseTracking(True);tree.viewport().installEventFilter(self);tree.itemSelectionChanged.connect(self.dimer_selection)
        p.preview.view.installEventFilter(self)
        if p.preview.view.gl:p.preview.view.gl.installEventFilter(self)
        p.preview.view.sceneClicked.connect(self.scene_pick);self.undo=QShortcut(QKeySequence.Undo,p.dimer);self.undo.activated.connect(lambda:self.history(False));self.redo=QShortcut(QKeySequence.Redo,p.dimer);self.redo.activated.connect(lambda:self.history(True))
    def set_pose_mode(self,mode):self.pose_mode=mode;self.sync_dimer();self.p.app.autosave_project()
    def pose_snapshot(self):return tuple(v.get() for values in (self.p.pose_a,self.p.pose) for v in values.values())
    def pose_changed(self):
        source=id(self.p.a),id(self.p.b);value=self.pose_snapshot()
        if source!=self.pose_source:self.pose_history=[];self.pose_redo=[];self.pose_source=source
        elif value!=self.pose_last and not self.dragging and not self.replaying and self.pose_last is not None:self.pose_history.append(self.pose_last);self.pose_redo=[]
        self.pose_last=value;self.sync_dimer()
    def restore_pose(self,values):
        self.replaying=True
        try:
            for var,value in zip([v for group in (self.p.pose_a,self.p.pose) for v in group.values()],values):var.set(value)
            self.p.preview_pose()
        finally:self.replaying=False
    def history(self,redo):
        src,dst=(self.pose_redo,self.pose_history) if redo else (self.pose_history,self.pose_redo)
        if src:dst.append(self.pose_snapshot());self.restore_pose(src.pop());self.p.app.autosave_project()
    def apply_pose(self):
        try:
            values=[finite(w.text(),axis.upper()) for axis,w in self.pose_fields.items()];pose=self.p.active_pose();prefix='r' if self.pose_mode=='rotate' else ''
            for (axis,field),value in zip(self.pose_fields.items(),values):
                key=prefix+axis
                # A formatted display value must not round unedited model axes.
                if field.isModified() or field.text()!=field.property('poseDisplay'):
                    pose[key].set(str(value));field.setModified(False)
            self.p.preview_pose();self.p.app.autosave_project()
        except Exception as e:QMessageBox.warning(self.p,'Положение молекулы',str(e))
    def reset_pose(self):
        for key,var in self.p.active_pose().items():var.set('4' if key=='z' and self.p.active_molecule.get()=='B' else '0')
        self.p.preview_pose();self.p.app.autosave_project()
    def valid_energy(self):
        p=self.p
        if p.a is None or p.b is None or not p.dimer_summary:return None
        from fglab_core.dimer_geometry import same_geometry
        a,b=p.transformed();state={slot:{'elements':getattr(p,slot).elements,'xyz_a':xyz,'charge':p.charges['charge_'+slot].get(),'multiplicity':p.charges['mult_'+slot].get()} for slot,xyz in [('a',a),('b',b)]};return p.dimer_summary if same_geometry(state,p.dimer_summary) else None
    @staticmethod
    def energy_text(summary,rich=False):
        if not summary:return 'Энергия не рассчитана для текущего положения.'
        from fglab_core.energy_exports import COMPONENTS
        rows=[(label,'—' if summary['result'].get(key) is None else f'{summary["result"][key]:+.2f}') for label,key in COMPONENTS.items()]
        if rich:return '<b style="font-size:16px">'+rows[0][1]+' кДж/моль</b><br><br><table width="100%">'+''.join('<tr><td>'+k+'</td><td align="right">'+v+'</td></tr>' for k,v in rows[1:]+rows[:1])+'</table>'
        return '\n'.join(k+': '+v+' кДж/моль' for k,v in rows)
    def sync_dimer(self):
        if not hasattr(self,'energy'):return
        p=self.p;context=id(p.a),id(p.b),p.active_molecule.get(),self.pose_mode;changed=context!=getattr(self,'pose_field_context',None);self.pose_field_context=context;index=0 if p._dimer_kind=='crystal' else 1;self.dimer_sources.setCurrentIndex(index)
        for i,b in enumerate(self.source_modes):b.setChecked(i==index)
        for slot,b in self.molecule_buttons.items():b.setChecked(slot==p.active_molecule.get());p.source_choices[slot].setVisible(len(p.source_options[slot])>1)
        for i,b in enumerate(self.pose_mode_buttons):b.setChecked(i==(self.pose_mode=='rotate'))
        prefix='r' if self.pose_mode=='rotate' else ''
        for axis,field in self.pose_fields.items():
            self.pose_labels[axis].setText(axis.upper()+(', °' if prefix else ', Å'))
            if changed or not field.hasFocus() and not field.isModified():
                value=p.active_pose()[prefix+axis].get()
                try:text=f'{float(value):.7g}'
                except ValueError:text=value
                if field.text()!=text:field.setText(text)
                if changed:field.setModified(False)
                field.setProperty('poseDisplay',text);field.setToolTip(value)
        self.dimer_states.setText('<table width="100%">'+''.join(f'<tr><td>{slot.upper()} · Q / 2S+1</td><td align="right">{p.charges["charge_"+slot].get()} / {p.charges["mult_"+slot].get()}</td></tr>' for slot in ('a','b'))+f'<tr><td>Димер · 2S+1</td><td align="right">{p.values["dimer_multiplicity"].get()}</td></tr></table>');selected=p.dimer_list.selected_keys() if p._dimer_kind=='crystal' else p.independent_list.selected_keys();self.energy.setText(self.energy_text(self.valid_energy() if selected else None,True))
    def export_dimer(self):
        if self.p.a is None or self.p.b is None:QMessageBox.information(self.p,'Экспорт','Выберите димер.');return
        file,kind=QFileDialog.getSaveFileName(self.p,'Экспортировать димер','dimer.json','Результат JSON (*.json);;Таблица CSV (*.csv);;Геометрия XYZ (*.xyz);;PNG (*.png)')
        if not file:return
        try:
            if not Path(file).suffix:file+=next((e for e in ('.json','.csv','.xyz','.png') if e in kind),'.json')
            if file.lower().endswith('.png'):self.p.preview.export_png(file)
            elif file.lower().endswith('.xyz'):
                import numpy as np
                from fglab_core.docking import write_xyz
                a,b=self.p.transformed();write_xyz(file,self.p.a.elements+self.p.b.elements,np.vstack([a,b]),'FGLab dimer')
            elif file.lower().endswith('.csv'):
                summary=self.valid_energy()
                if not summary:raise ValueError('Нет актуальной энергии для экспорта.')
                from fglab_core.energy_exports import COMPONENTS
                with open(file,'w',newline='',encoding='utf-8-sig') as f:w=csv.writer(f);w.writerow(['Компонента','Энергия, кДж/моль']);w.writerows((label,summary['result'].get(key)) for label,key in COMPONENTS.items())
            else:
                from fglab_core.project_store import atomic_json
                atomic_json(file,self.valid_energy() or {'format':'FGLab-dimer-geometry','geometry':self.p.current_dimer_snapshot(),'result':None})
        except Exception as e:QMessageBox.warning(self.p,'Экспорт',str(e))
    def build_hs(self):
        h=self.h;root=studio_layout(h);top=QHBoxLayout();top.setContentsMargins(0,0,0,0);top.setSpacing(8);top.addWidget(select_label('CIF'));top.addWidget(self.combo(h.geometry_choice,182));top.addStretch();top.addWidget(button('Рассчитать поверхность',lambda:h.parameters('hirshfeld'),'i-play',True));self.fp_button=button('Fingerprint',self.selected_fingerprint,'i-fingerprint');top.addWidget(self.fp_button);bar=QWidget();bar.setFixedHeight(44);bar.setLayout(top);root.addWidget(bar);work,row=self.work(root);self.hs_work=work;stub=QWidget();stub.setFixedWidth(62);row.addWidget(stub);self.hs_stage=Stage(h.preview);row.addWidget(self.hs_stage,1);side,body=inspector(327,'НЕЗАВИСИМЫЕ МОЛЕКУЛЫ');row.addWidget(side);self.hs_side=side;self.hs_cards_body=body;self.hs_cards={}
        actions=[('surface','Рассчитать поверхность','i-surface',lambda:h.parameters('hirshfeld')),('fingerprint','Fingerprint','i-fingerprint',self.selected_fingerprint),('esp','Электростатический потенциал','i-layers',h.calculate_esp),('network','Сетка взаимодействий','i-atom',lambda:h.parameters('framework')),('drawing','Визуализация','i-sliders',h.drawing_options),(None,None,None,None),('info','Информация о поверхности','i-list',h.surface_information),('show_energy','Показать сеть энергий','i-target',h.show_energy),('hide_energy','Скрыть сеть энергий','i-close',h.hide_energy),('energy','Таблица энергий','i-grid',lambda:h.network_information() if h.network_summary else h.parameters('framework'))];self.hs_rail=Rail(work,self.hs_stage,'HS',actions);self.rails.append(self.hs_rail);work.installEventFilter(self)
    def refresh_hs(self):
        h=self.h;c=self.p.crystal;available=h.layers.available();stamp=id(c),tuple((i,tuple(p for p,s in rows)) for i,rows in available.items())
        if stamp!=self.hs_stamp:
            self.hs_stamp=stamp
            while self.hs_cards_body.count():
                item=self.hs_cards_body.takeAt(0)
                if item.widget():item.widget().deleteLater()
            self.hs_cards={}
            for si,sp in enumerate(c.species if c else []):
                box,col=card(self.hs_side,'');title=QRadioButton(f'{si+1} · {sp.formula}');title.setAutoExclusive(False);title.clicked.connect(lambda on=False,i=si:h.select_species(i));head=QHBoxLayout();head.addWidget(title,1);from .theme import StatusDot
                head.addWidget(StatusDot('#5fc7a3' if available.get(si) else '#a76a70'));col.addLayout(head);mol=QCheckBox('Показывать молекулу');mol.toggled.connect(lambda on,i=si:h.layers.toggle_molecule(i,on));col.addWidget(mol);col.addWidget(caption('СОХРАНЁННАЯ ПОВЕРХНОСТЬ'));choice=QComboBox();choice.setMinimumHeight(33);choice.addItem('Не рассчитана',None)
                for number,(path,summary) in enumerate(available.get(si,[]),1):choice.addItem(f'HS · расчёт {number:02d} · '+str(summary.get('hirshfeld',{}).get('step_a','—'))+' Å',path);choice.setItemData(choice.count()-1,Path(path).name,Qt.ItemDataRole.ToolTipRole)
                choice.activated.connect(lambda index,i=si:self.hs_version(i,index));col.addWidget(choice);shown=QCheckBox('Показать поверхность');shown.toggled.connect(lambda on,i=si:self.hs_visible(i,on));clones=QCheckBox('На симметрийные копии');clones.toggled.connect(lambda on,i=si:self.hs_clones(i,on));col.addWidget(shown);col.addWidget(clones);buttons=QHBoxLayout();buttons.addWidget(button('Рассчитать',lambda i=si:self.hs_calculate(i)));fp=button('Fingerprint',lambda i=si:self.hs_fingerprint(i));buttons.addWidget(fp);col.addLayout(buttons);self.hs_cards_body.addWidget(box);self.hs_cards[si]={'box':box,'title':title,'mol':mol,'choice':choice,'shown':shown,'clones':clones,'fp':fp}
            self.hs_cards_body.addStretch()
        if c:h.layers.visible_molecules()
        for si,row in self.hs_cards.items():
            record=h.layers.records.get(si,{});path=record.get('folder');index=row['choice'].findData(path) if path else 0
            for key,on in [('title',si==h.calculation_species.get()),('mol',h.layers.molecule_visibility.get(si,False)),('shown',bool(record.get('visible',False))),('clones',bool(record.get('clones',False)))]:row[key].blockSignals(True);row[key].setChecked(on);row[key].blockSignals(False)
            row['choice'].setCurrentIndex(max(0,index))
            for key in ('shown','clones','fp'):row[key].setEnabled(bool(available.get(si)))
            row['mol'].setEnabled(h.preview.crystal_scope['scope']=='molecule');active=si==h.calculation_species.get()
            if row['box'].property('active')!=active:row['box'].setProperty('active',active);row['box'].style().unpolish(row['box']);row['box'].style().polish(row['box'])
        ready=h.selected_surface_record() is not None;self.fp_button.setEnabled(ready);self.hs_rail.buttons['fingerprint'].setEnabled(ready);self.hs_rail.buttons['esp'].setEnabled(ready);self.hs_rail.buttons['hide_energy'].setEnabled(bool(h.network_visible and h.network_summary))
    def hs_version(self,si,index):
        row=self.hs_cards[si];path=row['choice'].itemData(index)
        if path:self.h.layers.choose(si,path,field(value=True),field(value=row['clones'].isChecked()));self.changed();self.p.app.autosave_project()
    def hs_visible(self,si,on):
        row=self.hs_cards[si];path=row['choice'].currentData() or (row['choice'].itemData(1) if row['choice'].count()>1 else None)
        if not path:return
        record=self.h.layers.records.get(si)
        if not record or record['folder']!=path:self.h.layers.choose(si,path,field(value=on),field(value=row['clones'].isChecked()))
        self.h.layers.records[si]['visible']=bool(on);self.h._surface_geometry_key=None;self.h.render_scene();self.changed();self.p.app.autosave_project()
    def hs_clones(self,si,on):
        record=self.h.layers.records.get(si)
        if record:record['clones']=bool(on);self.h.render_scene();self.changed();self.p.app.autosave_project()
    def hs_calculate(self,si):self.h.select_species(si);self.h.parameters('hirshfeld')
    def hs_fingerprint(self,si):
        row=self.hs_cards[si];path=row['choice'].currentData() or (row['choice'].itemData(1) if row['choice'].count()>1 else None)
        if path:
            if self.h.fingerprint is None:self.p.load_result(path)
            return self.h.show_fingerprint(path)
    def selected_fingerprint(self):
        record=self.h.selected_surface_record()
        if record:
            if self.h.fingerprint is None:self.p.load_result(record['folder'])
            return self.h.show_fingerprint(record['folder'])
    def build_nf(self):
        n=self.n;root=studio_layout(n);top=QHBoxLayout();top.setContentsMargins(0,0,0,0);top.setSpacing(8);top.addWidget(select_label('CIF'));top.addWidget(self.combo(n.geometry,182));top.addWidget(select_label('Независимая молекула'));top.addWidget(self.combo(n.central_box,182));top.addStretch();top.addWidget(button('HS и сфера',lambda:n.start('screen'),'i-grid'));top.addWidget(button('Рассчитать NF-HSA',lambda:n.start('full'),'i-play',True));top.addWidget(button('Параметры',n.parameters,'i-sliders'));bar=QWidget();bar.setFixedHeight(44);bar.setLayout(top);root.addWidget(bar);work,row=self.work(root);self.nf_work=work;stub=QWidget();stub.setFixedWidth(62);row.addWidget(stub);self.nf_stage=Stage(n.preview);row.addWidget(self.nf_stage,1);side,body=inspector(294,'ДИМЕРЫ И ФИЛЬТРАЦИЯ');row.addWidget(side);self.nf_side=side
        overlay=QWidget(self.nf_stage);overlay.setObjectName('nciOverlay');tools=QHBoxLayout(overlay);tools.setContentsMargins(0,0,0,0);tools.setSpacing(8);tools.addWidget(self.combo(n.stage_box,180));self.normals=QPushButton('Нормали NVI');self.normals.setCheckable(True);self.normals.setChecked(n.normals.get());self.normals.setFixedHeight(33);self.normals.toggled.connect(lambda on:(n.normals.set(on),n.render()));tools.addWidget(self.normals);self.nf_stage.overlay=overlay
        box,col=card(side,'СФЕРА ЭКРАНИРОВАНИЯ COM');self.sphere=QLabel();self.sphere.setWordWrap(True);col.addWidget(self.sphere);body.addWidget(box);body.addWidget(caption('СОСЕДНИЕ ДИМЕРЫ'));body.addWidget(n.pairs,1);n.pairs.setMinimumHeight(150);n.pairs.setColumnWidth(0,140);n.pairs.setColumnWidth(1,110);body.addWidget(caption('КОМПОНЕНТ RDG'));body.addWidget(self.combo(n.component_box));box,col=card(side,'ТЕКУЩИЙ ВЫБОР');self.nf_selection=QLabel();self.nf_selection.setWordWrap(True);col.addWidget(self.nf_selection);body.addWidget(box);line=QHBoxLayout();self.nf_contacts=button('Сравнение контактов',n.contacts);self.nf_convergence=button('Сходимость',n.convergence);line.addWidget(self.nf_contacts);line.addWidget(self.nf_convergence);body.addLayout(line)
        actions=[('sphere','Сфера контактов','i-target',n.show_sphere),('hs','HS и сфера','i-surface',lambda:n.start('screen')),('run','Полный анализ NF-HSA','i-play',lambda:n.start('full')),('reproject','Повторить NVI','i-rotate',n.reproject),('scatter','График RDG','i-fingerprint',n.scatter),(None,None,None,None),('contacts','Сравнение контактов','i-chart',n.contacts),('convergence','Чувствительность / сходимость','i-grid',n.convergence),('parameters','Параметры','i-gear',n.parameters),('states','Электронные состояния','i-atom',n.state_window),('manifest','CUBE-манифест','i-fingerprint',self.open_nf_sources),('cubes','Файлы CUBE','i-grid',n.cubes),('result','Открыть результат','i-folder',n.open_result),('folder','Папка результата','i-folder',n.open_folder)];self.nf_rail=Rail(work,self.nf_stage,'NF',actions);self.rails.append(self.nf_rail);work.installEventFilter(self)
    def open_nf_sources(self):d=self.n.parameters();d.tabs.setCurrentIndex(4)
    def refresh_nf(self):
        n=self.n;s=n.summary or {};counts=s.get('screening',{});self.sphere.setText(f'Радиус: {float(n.values["nf_radius_a"].get()):g} Å\nПары: {counts.get("initial","—")}\nОставлено: {counts.get("retained","—")}\nИсключено: {counts.get("excluded","—")}');pair=n.selected_pair();row=next((r for r in s.get('sphere',[]) if r['id']==pair),{});record=next((r for r in s.get('pairs',[]) if r['id']==pair),None);self.nf_selection.setText('Димер: '+str(pair or '—')+'\nЭтап: '+n.stage.get()+'\nСтатус: '+('экранирован' if row and not row.get('retained',False) else 'готов' if record else 'нет данных'));path=Path(n.folder) if n.folder else None;pairpath=path/record.get('folder','') if path and record else None;has_hs=bool(path and (path/'central_hs.npz').is_file());ready=[bool(n.crystal),bool(has_hs and s.get('surface_records')),has_hs,bool(pairpath and ((pairpath/'fields.npz').is_file() or (pairpath/'rdg_nci.cube').is_file())),bool(pairpath and (pairpath/'rdg_filtered.cube').is_file()),bool(row and s.get('surface_records',{}).get(str(row.get('instance')),{}).get('inner_file')),bool(record and record.get('projections')),bool(s.get('comparison')),bool(s.get('comparison') and s.get('settings',{}).get('nf_weight_function')=='local_projection')]
        for i,on in enumerate(ready):
            item=n.stage_box.model().item(i)
            if item:item.setEnabled(on);item.setToolTip('' if on else 'Нет рассчитанных данных для этого этапа.')
        for key in ('reproject','scatter','contacts','convergence','cubes','folder'):self.nf_rail.buttons[key].setEnabled(bool(s and (s.get('pairs') if key in ('reproject','scatter') else path)))
        self.nf_contacts.setEnabled(bool(s.get('comparison') or s.get('classical')));self.nf_convergence.setEnabled(bool(s.get('convergence')));self.nf_rail.buttons['states'].setEnabled(n.crystal is not None);self.normals.blockSignals(True);self.normals.setChecked(n.normals.get());self.normals.blockSignals(False)
    def install_bindings(self):
        p,h,n=self.p,self.h,self.n
        h.preview.view.drawing_requested=h.drawing_options
        p.presentationChanged.connect(self.changed)
        p.poseChanged.connect(self.pose_changed)
        n.presentationChanged.connect(self.changed)
        for value in [*p.charges.values(),p.active_molecule,p.values['dimer_multiplicity'],
                      n.stage,n.component,n.sphere_info,n.normals]:
            value.changed.connect(self.changed)
        p.book.currentChanged.connect(self.changed)
        n.pairs.itemSelectionChanged.connect(self.changed)

    def document(self):
        return {'pose_mode':self.pose_mode,'hs_rail_pinned':self.hs_rail.pinned,
                'nf_rail_pinned':self.nf_rail.pinned,'nf_component':self.n.component.get(),
                'nf_normals':self.n.normals.get()}

    def apply_document(self,state):
        self.pose_mode='rotate' if state.get('pose_mode')=='rotate' else 'translate'
        for key,rail in [('hs_rail_pinned',self.hs_rail),('nf_rail_pinned',self.nf_rail)]:
            rail.pinned=bool(state.get(key,False))
            rail.expand(rail.pinned)
        self.n.component.set(state.get('nf_component','Все'))
        self.n.normals.set(bool(state.get('nf_normals',False)))
        self.changed()

    def dimer_selection(self):
        selection=self.p.dimer_list.selected_keys() if self.p._dimer_kind=='crystal' else self.p.independent_list.selected_keys()
        if not selection:self.p._selected_dimer=None;self.p.preview.set_selection([])
        self.changed()
    def scene_pick(self,point):
        if self.p.preview.atom_at(*point) is None:self.p.dimer_list.clearSelection();self.p.independent_list.clearSelection();self.p.preview.set_selection([]);self.changed()
    def eventFilter(self,w,e):
        p=self.p
        if not isValid(p) or not isValid(p.dimer_list) or not isValid(p.independent_list):return False
        if w in (getattr(self,'hs_work',None),getattr(self,'nf_work',None)) and e.type()==QEvent.Type.Resize:
            rail=self.hs_rail if w is self.hs_work else self.nf_rail;rail.animation.stop();rail.setGeometry(1,1,224 if rail.opened else 62,max(1,w.height()-2))
        if w in (p.dimer_list.viewport(),p.independent_list.viewport()) and e.type()==QEvent.Type.MouseMove:
            tree=p.dimer_list if w is p.dimer_list.viewport() else p.independent_list;item=tree.itemAt(e.position().toPoint());key=item.data(0,Qt.ItemDataRole.UserRole) if item else None;row=p.dimer_rows.get(key,{}) if tree is p.dimer_list else next((r.get('state',{}) for r in p.independent_dimers if r['id']==key),{});summary=row.get('summary')
            if key==getattr(p,'_selected_dimer',None) or key==p.independent_entry_id:summary=self.valid_energy()
            text=self.energy_text(summary) if item and summary else ''
            if w.toolTip()!=text:
                w.setToolTip(text);tips=getattr(QApplication.instance(),'_stable_tooltips',None)
                if tips and tips.owner is w:tips.hide()
        if w in (p.preview.view,p.preview.view.gl):
            if e.type()==QEvent.Type.KeyPress:
                from .shortcut_actions import control_action
                action=control_action(e)
                if action in ('undo','redo'):self.history(action=='redo');return True
            if e.type()==QEvent.Type.MouseButtonPress:self.drag_start=self.pose_snapshot();self.dragging=True
            elif e.type()==QEvent.Type.MouseButtonRelease and self.dragging:
                self.dragging=False
                if self.drag_start!=self.pose_snapshot():self.pose_history.append(self.drag_start);self.pose_redo=[];p.app.autosave_project()
        return False
    def refresh(self):
        if not isValid(self.p):return
        self.sync_dimer();self.refresh_hs();self.refresh_nf()
    def suspend(self):
        self.n.stop_render();self.sync_timer.stop()
        for d in list(self.dialogs):
            if isValid(d) and not d.closed:d.reject()
        for rail in self.rails:rail.leave.stop();rail.animation.stop();rail.pinned=False;rail.expand(False)
    def shutdown(self):
        self.suspend();self.n.dispose()
        for rail in self.rails:unsubscribe(rail)
    def theme(self,colors=None):
        from fglab_core.gui_themes import palette
        p=palette(self.p.app.preferences)
        for d in self.dialogs:
            if isValid(d) and not d.closed:d.set_theme()
        if getattr(self,'_colors',None)==p:return
        from fglab_core.gui_themes import workbench_tone
        self._colors=dict(p);self.p.setStyleSheet(f'''QPushButton {{font-size:12px;padding:0 9px;}} QWidget#nciInspector QPushButton {{font-size:11px;padding:0 6px;}} QComboBox,QLineEdit {{font-size:12px;}} QLabel#nciSelectLabel {{font-size:11px;color:{p['muted']};}} QWidget#nciWork {{background:{p['panel']};border:1px solid {p['outline']};border-radius:10px;}} QWidget#nciStage {{background:white;border:0;}} QWidget#nciDimerSources,QWidget#nciInspector,QWidget#nciInspectorBody,QWidget#nciRailInner,QScrollArea#nciRail {{background:{p['toolbar']};border:0;}} QWidget#nciDimerSources {{border-right:1px solid {p['outline']};}} QWidget#nciInspector {{border-left:1px solid {p['outline']};}} QLabel#nciInspectorTitle {{padding:0 14px;border-bottom:1px solid {p['outline']};font-size:10px;font-weight:700;letter-spacing:.8px;color:{p['muted']};}} QLabel#nciCaption {{font-size:10px;font-weight:650;color:{p['muted']};letter-spacing:.5px;}} QWidget#nciCard {{background:{p['raised']};border:1px solid {p['outline']};border-radius:9px;}} QWidget#nciCard[active="true"] {{background:{p['selected']};border-color:{p['accent']};}} QWidget#nciCard QLabel,QWidget#nciCard QRadioButton,QWidget#nciCard QCheckBox {{border:0;background:transparent;font-size:11px;}} QWidget#nciCard QRadioButton,QWidget#nciCard QCheckBox {{min-height:18px;}} QWidget#nciSegments {{background:{p['panel']};border:1px solid {p['outline']};border-radius:9px;}} QWidget#nciSegments QPushButton {{border:0;background:transparent;border-radius:6px;font-size:11px;padding:0 12px;}} QWidget#nciSegments QPushButton:checked {{background:{p['selected']};}} QPushButton#nciRailHead {{font-size:10px;background:{p['toolbar']};border:0;border-bottom:1px solid {p['outline']};border-radius:0;text-align:left;padding-left:14px;}} QTreeWidget {{border:0;background:{p['toolbar']};font-size:12px;}} QTreeWidget::item {{height:35px;border-bottom:1px solid {p['outline']};}} QHeaderView::section {{background:{p['toolbar']};font-size:10px;border:0;color:{p['muted']};}} QWidget#nciOverlay {{background:{workbench_tone(p,'#f8fbfa','workPaper')};}} QWidget#nciOverlay QPushButton,QWidget#nciOverlay QComboBox {{background:{workbench_tone(p,'#f8fbfa','workPaper')};color:{workbench_tone(p,'#3e626c','workInk')};border:1px solid {workbench_tone(p,'#d0e0e2','workRule')};border-radius:7px;font-size:11px;}}'''+indicators(p)+paper_disabled(p['workCard'],'QWidget#nciOverlay QPushButton','QWidget#nciOverlay QToolButton'))
def install(panel):return IntermolStudio(panel)
