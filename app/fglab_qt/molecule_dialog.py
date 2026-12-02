"""The original four-stage molecular workflow, hosted by native Qt widgets."""
from copy import deepcopy
from PySide6.QtCore import QEvent,Qt,QSignalBlocker,QSize,QTimer,Signal
from PySide6.QtGui import QFontDatabase,QKeySequence,QShortcut
from PySide6.QtWidgets import (
    QApplication,QDialog,QWidget,QComboBox,QHBoxLayout,QStackedWidget,
    QTabWidget,QListWidget,QListWidgetItem,QPlainTextEdit,QCheckBox,QSpinBox,
    QDoubleSpinBox,QSplitter,QFileDialog,QSizePolicy,QLayout,QFrame,QScrollArea,
)
from .workers import LatestWorker
from .wizard_model import WizardModel,kind,inherited_theory
from .wizard_widgets import ChoiceCard,SegmentedChoice,StepButton,VerticalChoice
from .wizard_forms import TheoryEditor,PropertyForm,scroll_page
from . import wizard_studio as studio
from fglab_core.molecule_workflow import PROPERTIES,THEORY_KEYS,WorkflowInputError


class WizardStack(QStackedWidget):
    def sizeHint(self):return self.currentWidget().sizeHint()
    def minimumSizeHint(self):
        from PySide6.QtCore import QSize
        return QSize(0,0)


class MoleculeDialog(QDialog):
    runRequested=Signal(object)
    def __init__(self,parent=None):
        super().__init__(None,Qt.WindowType.Window)
        self.host=parent
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose,False)
        if parent is not None:
            self.setWindowIcon(parent.window().windowIcon())
            parent.destroyed.connect(self.deleteLater)
        self.setObjectName('moleculeWizard');self.setWindowTitle('ORCA · Молекула')
        self.model=WizardModel();self.snapshot=None;self.plan=None;self.profile=None
        self.step=0;self.property_index=0;self._pending=False;self._sync=False;self._restored_draft=False;self._placed=False;self._placement_pending=False;self._pickers=[];self._form_tabs={}
        self.worker=LatestWorker(self);self.worker.ready.connect(self.prepared);self.worker.failed.connect(self.failure)
        self.advisor_worker=LatestWorker(self);self.advisor_worker.ready.connect(self.profile_ready);self.advisor_worker.failed.connect(self.failure)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.prepare)
        root=studio.column(self,spacing=0)
        root.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)

        bar=QFrame();bar.setObjectName('wizSteps');bar.setFixedHeight(52);root.addWidget(bar)
        top=QHBoxLayout(bar);top.setContentsMargins(14,7,14,7);top.setSpacing(8);self.step_buttons=[]
        for i,title in enumerate(('Геометрия','Свойства','Настройки','Подтверждение')):
            button=StepButton(i,title,bar)
            button.clicked.connect(lambda checked=False,n=i:self.navigate(n));top.addWidget(button,1);self.step_buttons.append(button)
        self.stack=WizardStack();self.stack.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored);root.addWidget(self.stack,1)
        self.build_geometry();self.build_properties();self.build_property_shell();self.build_confirmation()

        footer=QFrame();footer.setObjectName('wizFooter');footer.setProperty('wizTone','chrome');footer.setFixedHeight(52);root.addWidget(footer)
        row=QHBoxLayout(footer);row.setContentsMargins(22,0,22,0);row.setSpacing(8)
        row.addWidget(studio.button('Закрыть',action=self.reject))
        self.status=studio.text(wrap=True);self.status.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);row.addWidget(self.status,1)
        self.back_button=studio.button('‹ Назад',action=self.back);row.addWidget(self.back_button)
        self.run=studio.button('Далее ›','primary',self.next);self.run.setObjectName('wizardAdvance');row.addWidget(self.run)
        self.apply_studio_theme();self.setMinimumSize(670,430);self.render()

    def apply_studio_theme(self):
        owner=self.host
        if owner is not None and hasattr(owner.window(),'preferences'):owner=owner.window()
        while owner is not None and not hasattr(owner,'preferences'):owner=owner.parent()
        preferences=getattr(owner,'preferences',{})
        signature=(preferences.get('gui_theme'),preferences.get('gui_light_panels'),dict(preferences.get('gui_colors',{})))
        if signature!=getattr(self,'_wizard_theme',None):
            self._wizard_theme=signature
            self._wizard_colors=studio.apply_studio(self,preferences)
            from .combo_style import bind
            from fglab_core.gui_themes import palette
            colors=palette(preferences);app=QApplication.instance()
            for combo in self.findChildren(QComboBox):bind(combo,app,colors)

    def showEvent(self,event):
        self.apply_studio_theme()
        super().showEvent(event)
        self.schedule_placement()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.isVisible():self.schedule_placement()

    def schedule_placement(self):
        if self._placement_pending:return
        self._placement_pending=True
        QTimer.singleShot(0,self,self.fit_on_screen)

    def fit_on_screen(self):
        self._placement_pending=False
        if not self.isVisible() or self.isMaximized() or self.isMinimized():return
        first=not self._placed;self._placed=True
        screen=(self.host.screen() if first and self.host is not None else self.screen())
        work=screen.availableGeometry()
        frame=self.frameGeometry();extra_w=max(0,frame.width()-self.width());extra_h=max(0,frame.height()-self.height())
        limit_w=max(1,work.width()-extra_w-12);limit_h=max(1,work.height()-extra_h-12)
        self.setMinimumSize(min(670,limit_w),min(430,limit_h))
        self.resize(min(896 if first else self.width(),limit_w),min(610 if first else self.height(),limit_h))
        frame=self.frameGeometry()
        x=work.center().x()-frame.width()//2 if first else frame.left()
        y=work.center().y()-frame.height()//2 if first else frame.top()
        x=max(work.left(),min(x,work.right()+1-frame.width()))
        y=max(work.top(),min(y,work.bottom()+1-frame.height()))
        if (x,y)!=(frame.left(),frame.top()):self.move(x,y)

    def build_geometry(self):
        page=QWidget();layout=QHBoxLayout(page);layout.setContentsMargins(0,0,12,0);layout.setSpacing(12)
        left,controls=studio.panel(role='rail',margins=(11,14,11,10));left.setMinimumWidth(223)
        left_scroll=QScrollArea();left_scroll.setProperty('wizScroll',True);left_scroll.setWidgetResizable(True)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_scroll.setFixedWidth(238);left_scroll.setObjectName('wizardGeometryRail')
        left_scroll.setWidget(left);layout.addWidget(left_scroll);controls.addStretch(0)
        studio.heading(controls,'Геометрия')
        self.geometry_cards={}
        for value,title,hint in [
            ('initial','Использовать исходную геометрию','Без предварительной оптимизации'),
            ('optimize','Оптимизировать геометрию','Расчёт минимума перед свойствами'),
        ]:
            card=ChoiceCard(title,subtitle=hint);card.setToolTip(title)
            card.clicked.connect(lambda checked=False,v=value:self.geometry_mode_changed(v));controls.addWidget(card);self.geometry_cards[value]=card
        controls.addSpacing(5);studio.divider(controls);controls.addSpacing(5)
        studio.heading(controls,'Настройки расчёта')
        self.geometry_switch=VerticalChoice([(False,'По умолчанию'),(True,'Свои настройки')],left)
        self.geometry_switch.changed.connect(self.geometry_custom_changed);controls.addWidget(self.geometry_switch)
        self.geometry_advice=studio.button('Посоветовать\nуровень теории',action=lambda:self.recommend())
        self.geometry_advice.setMinimumHeight(44)
        controls.addWidget(self.geometry_advice)
        controls.addStretch(1)
        self.geometry_box,box=studio.panel()
        studio.heading(box,'Уровень теории')
        self.geometry_editor=TheoryEditor(self.model.geometry,shared=self.model.geometry,studio_layout=True)
        box.addWidget(self.geometry_editor,1);layout.addWidget(self.geometry_box,170)
        self.geometry_editor.changed.connect(self.geometry_edited)
        self.stack.addWidget(page)

    def build_properties(self):
        page=QWidget();layout=QHBoxLayout(page);layout.setContentsMargins(16,14,16,18);layout.setSpacing(12)
        a,ac=studio.panel();b,bc=studio.panel()
        studio.heading(ac,'Доступные расчёты')
        studio.heading(bc,'Выбранные расчёты')
        self.available=studio.CatalogList();self.chosen=studio.CatalogList()
        ac.addWidget(self.available,1);bc.addWidget(self.chosen,1)
        a.setMinimumWidth(0);b.setMinimumWidth(0);layout.addWidget(a,1);layout.addWidget(b,1)
        for key,title in PROPERTIES.items():
            item=QListWidgetItem(title);item.setData(Qt.ItemDataRole.UserRole,key);self.available.addItem(item)
            self.available.row_widget(item,title,action=lambda checked=False,k=key:self.add_properties((k,)))
        self.available.itemDoubleClicked.connect(lambda item:self.add_selected())
        self.chosen.itemDoubleClicked.connect(lambda item:self.remove_selected())
        for view,key,action in ((self.available,'+',self.add_selected),(self.chosen,'Delete',self.remove_selected)):
            shortcut=QShortcut(QKeySequence(key),view);shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut);shortcut.activated.connect(action)
            shortcut=QShortcut(QKeySequence('Return'),view);shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut);shortcut.activated.connect(action)
        self.stack.addWidget(page)

    def build_property_shell(self):
        self.property_page=QWidget()
        layout=QHBoxLayout(self.property_page);layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        rail,left=studio.panel(role='rail',margins=(7,14,7,12));rail.setFixedWidth(174)
        self.nav_count=studio.text('0');studio.heading(left,'РАСЧЁТЫ',self.nav_count,role='muted')
        self.property_list=QListWidget();self.property_list.setObjectName('wizNav');self.property_list.setWordWrap(True)
        self.property_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.property_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.property_list.setSpacing(2);self.property_list.currentRowChanged.connect(self.property_selected);left.addWidget(self.property_list)
        self.property_list.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Fixed)
        self.nav_add=studio.button('Добавить расчёт','rail',lambda:self.navigate(1),glyph='work:plus')
        left.addWidget(self.nav_add);left.addStretch(1)
        layout.addWidget(rail)
        shell=QWidget();outer=studio.column(shell,(11,10,11,10),0);layout.addWidget(shell,1)
        card,controls=studio.panel(margins=(12,10,12,8));outer.addWidget(card,1);controls.setSpacing(6)
        property_title=studio.CompactRow(360);controls.addWidget(property_title)
        self.property_heading=studio.text('','title',wrap=True);property_title.row.addWidget(self.property_heading,1)
        property_title.row.addWidget(studio.button('Посоветовать уровень теории',action=lambda:self.recommend(self.current_instance())))
        controls_row=QWidget();bands=QHBoxLayout(controls_row);bands.setContentsMargins(0,0,0,0);bands.setSpacing(8);controls.addWidget(controls_row)
        target,target_layout=studio.panel(role='control',margins=(8,5,8,4));target_layout.setSpacing(0)
        target_layout.addWidget(studio.text('Геометрия для расчёта','field'))
        self.target_switch=SegmentedChoice([('initial','Исходная'),('optimized','Оптимизированная')],target,equal=True,compact=True)
        self.target_switch.changed.connect(self.target_changed);target_layout.addWidget(self.target_switch)
        self.target_cards=dict(zip(('initial','optimized'),self.target_switch.buttons));bands.addWidget(target,1)
        theory,theory_layout=studio.panel(role='control',margins=(8,5,8,4));theory_layout.setSpacing(0)
        theory_layout.addWidget(studio.text('Уровень теории','field'))
        self.theory_switch=SegmentedChoice([(False,'Как у оптимизации'),(True,'Свой')],theory,equal=True,compact=True)
        self.theory_switch.changed.connect(self.property_theory_changed);theory_layout.addWidget(self.theory_switch);bands.addWidget(theory,1)
        studio.divider(controls)
        self.property_book=QTabWidget();studio.style_tabs(self.property_book)
        controls.addWidget(self.property_book,1)
        self.property_book.currentChanged.connect(self.remember_property_tab)
        self.property_page.installEventFilter(self)
        self.form=None;self.property_editor=None;self._form_instance=None;self.stack.addWidget(self.property_page)

    def set_summary(self,description):
        import re
        host=QWidget();host.setObjectName('taskListBody');layout=studio.column(host,(1,1,4,1))
        card=None
        for line in description.splitlines():
            if re.match(r'^\d+\. ',line):
                frame,card=studio.panel(role='section',margins=(10,7,10,8));layout.addWidget(frame)
                head,sep,details=line.partition(': ')
                card.addWidget(studio.text(head,'section',wrap=True))
                if details:card.addWidget(studio.text(details,'muted',wrap=True))
            elif line.startswith('   ') and card is not None:card.addWidget(studio.text(line.strip(),'muted',wrap=True))
            elif line.strip():layout.addWidget(studio.text(line,'muted',wrap=True))
        layout.addStretch();self.task_list.setWidget(host)

    def build_confirmation(self):
        page=QWidget();layout=QHBoxLayout(page);layout.setContentsMargins(22,20,22,20);layout.setSpacing(16)
        left,summary=studio.panel()
        studio.heading(summary,'Состав задачи')
        self.plan_error=studio.text('','section',wrap=True);self.plan_error.hide();summary.addWidget(self.plan_error)
        self.repair=studio.button('К настройкам расчёта',action=self.focus_invalid_setting);self.repair.hide()
        summary.addWidget(self.repair,0,Qt.AlignmentFlag.AlignLeft)
        self.validation_error=None
        self.task_list=QScrollArea();self.task_list.setWidgetResizable(True);self.task_list.setFrameShape(QFrame.Shape.NoFrame)
        summary.addWidget(self.task_list,1);layout.addWidget(left,135)
        box,area=studio.panel();box.setMinimumWidth(220)
        studio.heading(area,'Запрашиваемые ресурсы')
        self.resources_default=QCheckBox('Настройки по умолчанию');self.resources_default.setObjectName('defaultResources');self.resources_default.setChecked(True);area.addWidget(self.resources_default)
        from .numeric_controls import plain_number
        self.cores=plain_number(QSpinBox());self.cores.setRange(1,1048576)
        self.memory=plain_number(QDoubleSpinBox());self.memory.setRange(1,1048576);self.memory.setDecimals(1)
        resources=studio.FieldGrid(box,count=1,layout=area)
        resources.add_field('Ядра CPU',self.cores)
        resources.add_field('Память на ядро (%MaxCore), МБ',self.memory,caption='Память на ядро, МБ')
        self.resources_default.toggled.connect(self.resource_mode_changed);self.cores.valueChanged.connect(self.resources_edited);self.memory.valueChanged.connect(self.resources_edited)
        studio.divider(area)
        self.preview_button=studio.button('Входные файлы ORCA…',action=self.preview_inputs);self.preview_button.setEnabled(False)
        area.addWidget(self.preview_button,0,Qt.AlignmentFlag.AlignLeft);layout.addWidget(box,78,Qt.AlignmentFlag.AlignTop)
        self.stack.addWidget(page)

    def current_instance(self):return self.model.requested[self.property_index] if self.model.requested else None
    @property
    def molecule(self):return self.model.molecule()
    def refresh_property_optimizer(self,key):
        if not self.property_editor or not self.current_instance():return
        v=self.model.properties[self.current_instance()];needed=key in ('reorganization','excited_opt') or key=='vibronic' and (v['esd_gs_optimize'] or v['esd_method']=='AH') or key=='ir' and v['ir_thermochemistry'] or key=='ip_ea' and v['adiabatic'] or key=='pes' and v['pes_relaxed']
        self.property_editor.set_optimization_enabled(needed)
    def bind(self,snapshot,project_root,resources=None,reference=None,preserve_state=False):
        different=self.snapshot!=snapshot or str(project_root)!=getattr(self,'project_root',None)
        self.worker.switch_project();self.advisor_worker.switch_project();self.timer.stop();self.plan=None;self._pending=False;self.profile=None
        if different and not self._restored_draft:self.restore({})
        self._restored_draft=False
        self.snapshot=deepcopy(snapshot);self.project_root=str(project_root);self.model.bind(snapshot,project_root,resources,reference)
        if preserve_state:
            self.model.geometry.update(charge=snapshot['charge'],multiplicity=snapshot['multiplicity']);self.model.update_spin()
        self.step=0;self.property_index=0;self._form_tabs.clear()
        from fglab_core.theory_features import basic
        self.profile=basic([a['element'] for a in snapshot['atoms']],int(self.model.geometry['charge']),int(self.model.geometry['multiplicity']));self.profile['graph_status']='pending'
        self.render();self.geometry_cards['optimize' if self.model.optimize else 'initial'].setFocus(Qt.FocusReason.OtherFocusReason)
        self.request_profile()
    def request_profile(self):
        model=deepcopy(self.model)
        def analyze(cancel):
            from fglab_core.theory_profile import compute,packet
            molecule=model.molecule()
            return compute(packet(molecule,model.geometry['charge'],model.geometry['multiplicity']),cancel=cancel),molecule
        self.advisor_worker.submit(analyze)
    def profile_ready(self,value):
        self.profile,molecule=value;self.model._molecule_cache=molecule
        if self.snapshot:
            if not self.model.custom_geometry:self.model.apply_advice(profile=self.profile)
            self.model.refresh_recommendations(self.profile);self.sync_geometry()
            if self.step==2:self.render_property()
            self.invalidate()
    def geometry_mode_changed(self,value):
        self.model.optimize=value=='optimize'
        if not self.model.optimize:
            for key in self.model.requested:self.model.targets[key]='initial'
        self.sync_geometry();self.invalidate()
    def geometry_custom_changed(self,value):
        if self._sync:return
        if self.model.custom_geometry and not value:self.model.geometry_draft={key:self.model.geometry[key] for key in (*THEORY_KEYS,'orca_defaults')}
        elif value and self.model.geometry_draft:self.model.geometry.update(self.model.geometry_draft)
        self.model.custom_geometry=bool(value)
        if not value and self.snapshot:self.model.apply_advice(profile=self.profile)
        self.sync_geometry();self.invalidate()
    def geometry_edited(self,key):
        if self._sync:return
        if key in ('charge','multiplicity'):
            if key=='charge':
                try:self.model.update_spin()
                except (ValueError,TypeError):pass
            from fglab_core.theory_features import basic
            try:
                self.profile=basic([a['element'] for a in self.snapshot['atoms']],int(self.model.geometry['charge']),int(self.model.geometry['multiplicity']));self.profile['graph_status']='pending';self.request_profile()
            except (ValueError,TypeError):pass
        self.sync_geometry();self.sync_lists();self.invalidate()
    def sync_geometry(self):
        self._sync=True
        try:
            for value,card in self.geometry_cards.items():card.setChecked((value=='optimize')==self.model.optimize)
            self.geometry_switch.set_value(self.model.custom_geometry);self.geometry_switch.setEnabled(self.model.optimize or self.model.allow_initial_theory)
            editor=self.geometry_editor;editor.data=self.model.geometry;editor.shared=self.model.geometry
            editing=(self.model.optimize or self.model.allow_initial_theory) and self.model.custom_geometry
            if not editing and editor.book.currentIndex()>0:editor.book.setCurrentIndex(0)
            for page in editor.advanced_tabs:editor.book.setTabEnabled(editor.book.indexOf(page),editing)
            editor.set_editing(editing)
        finally:self._sync=False
    def add_selected(self):
        self.add_properties([item.data(Qt.ItemDataRole.UserRole) for item in self.available.selectedItems()])
    def add_properties(self,keys):
        for key in keys:
            if key=='epr' and not self.model.epr_available():continue
            instance=self.model.add(key)
            if self.snapshot:self.model.apply_advice(instance,self.profile)
        self.property_index=0;self.sync_lists();self.invalidate()
    def remove_selected(self):
        self.remove_properties({item.data(Qt.ItemDataRole.UserRole) for item in self.chosen.selectedItems()})
    def remove_properties(self,removed):
        self._clear_parked()
        self.model.requested=[k for k in self.model.requested if k not in removed]
        for key in removed:self._form_tabs.pop(key,None)
        self.property_index=0;self.sync_lists();self.invalidate()
    def sync_lists(self):
        for i in range(self.available.count()):
            item=self.available.item(i)
            if item.data(Qt.ItemDataRole.UserRole)=='epr':item.setHidden(not self.model.epr_available());break
        if tuple(self.model.requested)!=getattr(self,'_shown_requests',None):
            self._shown_requests=tuple(self.model.requested)
            self.chosen.clear()
            with QSignalBlocker(self.property_list):
                self.property_list.clear()
                for i,key in enumerate(self.model.requested,1):
                    title=self.model.title(key)
                    row=QListWidgetItem(title);row.setData(Qt.ItemDataRole.UserRole,key);self.chosen.addItem(row)
                    self.chosen.row_widget(row,title,number=i,action=lambda checked=False,k=key:self.remove_properties({k}))
                    nav=QListWidgetItem(f'{i:02}   {title}');nav.setSizeHint(QSize(0,43));nav.setToolTip(title)
                    nav.setData(Qt.ItemDataRole.UserRole,key);self.property_list.addItem(nav)
        count=len(self.model.requested)
        self.nav_count.setText(str(count))
        self.fit_navigation(self.property_page.height())
        with QSignalBlocker(self.property_list):
            self.property_list.setCurrentRow(self.property_index if count else -1)
    def eventFilter(self, watched, event):
        if watched is self.property_page and event.type()==QEvent.Type.Resize:self.fit_navigation(event.size().height())
        return super().eventFilter(watched,event)
    def fit_navigation(self,height):
        self.property_list.setFixedHeight(min(self.property_list.count()*47+3,max(36,height-104)))
    def property_selected(self,index):
        if self._sync or index<0:return
        self.property_index=index;self.render_property()
    def remember_property_tab(self,index):
        if self._form_instance and index>=0:self._form_tabs[self._form_instance]=self.property_book.tabText(index)
    def render_property(self,force=False):
        key=self.current_instance()
        if not key:return
        data=self.model.properties[key]
        if not self.model.optimize:self.model.custom[key]=True;self.model.targets[key]='initial'
        if not self.model.custom[key]:
            geometry=self.model.geometry_settings(self.profile);inherited_theory(data,geometry)
        for name in ('charge','multiplicity'):data[name]=self.model.geometry[name]
        self.property_heading.setText(self.model.title(key))
        self.target_switch.set_value(self.model.targets[key],animate=False)
        self.target_switch.set_option_enabled('optimized',self.model.optimize)
        self.theory_switch.set_option_enabled(False,self.model.optimize)
        if not force and self.form and self._form_instance==key and self.property_editor.data is data and self._form_snapshot is self.snapshot:
            self.sync_property_theory();self.form.refresh()
            return

        old_key=self._form_instance;old_form=self.form
        self._form_instance=key
        tab=self._form_tabs.get(key)
        with QSignalBlocker(self.property_book):
            book=self.property_book;theory=self.property_editor
            shared=(theory.basic_scroll,theory.advanced_scroll) if theory else ()
            pages=[]
            while book.count():
                widget=book.widget(0);title=book.tabText(0);enabled=book.isTabEnabled(0)
                book.removeTab(0);widget.hide()
                if widget not in shared:pages.append((widget,title,enabled))
            parked=getattr(self,'_parked_form',None);self._parked_form=None
            reuse=(not force and parked and parked[0]==key and parked[1] is self.snapshot
                   and parked[2].data is data and parked[4]==data)
            if parked and not reuse:self._discard_form(parked[2],parked[3])
            if (old_form and old_key!=key and self._form_snapshot is self.snapshot
                    and old_key in self.model.requested):
                self._parked_form=(old_key,self.snapshot,old_form,pages,deepcopy(old_form.data))
            else:self._discard_form(old_form,pages)
            self._form_snapshot=self.snapshot
            if reuse:
                self.form=parked[2]
                for widget,title,enabled in parked[3]:
                    book.setTabEnabled(book.addTab(widget,title),enabled)
                self.form.refresh()
            else:
                basic_scroll,basic=scroll_page(compact=True);advanced_scroll,advanced=scroll_page(compact=True)
                if kind(key) not in ('vibronic','epr'):book.addTab(basic_scroll,'Основное')
                self.form=PropertyForm(self,key,data,basic,advanced,book=book)
                if kind(key) in ('vibronic','epr'):basic_scroll.deleteLater()
                if self.form.grids[advanced].controls:book.insertTab(1,advanced_scroll,'Дополнительно')
                else:advanced_scroll.deleteLater()
                self.form.changed.connect(self.invalidate)
                from .combo_style import bind
                from fglab_core.gui_themes import palette
                from .molecule_result_studio import preferences
                colors=palette(preferences(self.host or self));app=QApplication.instance()
                for combo in [*self.form.fields.values(),getattr(self.form,'cif',None),getattr(self.form,'central',None)]:
                    if isinstance(combo,QComboBox):bind(combo,app,colors)
                form=self.form
                self.form.rebuildRequested.connect(lambda:QTimer.singleShot(0,self,lambda:self.rebuild_property() if self.form is form else None))
            if theory is None:
                self.property_editor=TheoryEditor(data,parent=self.property_page,book=book,studio_layout=True)
                self.property_editor.hide()
                advanced=self.property_editor.advanced_scroll
                advanced.setProperty('wizardTabTitle',book.tabText(book.indexOf(advanced)))
                self.property_editor.changed.connect(self.property_edited)
            else:
                book.addTab(theory.basic_scroll,'Теория')
                book.addTab(theory.advanced_scroll,theory.advanced_scroll.property('wizardTabTitle'))
                theory.data=data;theory.refresh(force_values=True)
            self.sync_property_theory()
            tabs=self.property_book
            index=next((i for i in range(tabs.count()) if tabs.tabText(i)==tab and tabs.isTabEnabled(i)),0)
            tabs.setCurrentIndex(index)

    @staticmethod
    def _discard_form(form,pages):
        for widget,_,_ in pages:widget.deleteLater()
        if form:form.deleteLater()
    def _clear_parked(self):
        item=getattr(self,'_parked_form',None)
        if item:self._discard_form(item[2],item[3]);self._parked_form=None

    def property_edited(self,field):
        if self.form:self.form.refresh()
        self.invalidate()
    def rebuild_property(self):self.render_property(force=True);self.invalidate()
    def target_changed(self,value):
        key=self.current_instance()
        if key and (value!='optimized' or self.model.optimize):
            self.model.targets[key]=value
            self.target_switch.set_value(value)
            if self.form:self.form.refresh()
            self.invalidate()
    def property_theory_changed(self,own):
        key=self.current_instance()
        if not key:return
        data=self.model.properties[key];previous=self.model.custom[key]
        if previous and not own:self.model.theory_drafts[key]={k:data[k] for k in (*THEORY_KEYS,'orca_defaults')}
        if not previous and own:data.update(self.model.theory_drafts.get(key,{}))
        self.model.custom[key]=bool(own) or not self.model.optimize
        if not self.model.custom[key]:
            geometry=self.model.geometry_settings(self.profile);inherited_theory(data,geometry)
        self.sync_property_theory();self.invalidate()
    def sync_property_theory(self):
        key=self.current_instance()
        if not key or not self.property_editor:return
        own=self.model.custom[key];self.property_editor.set_editing(own);self.theory_switch.set_value(own)
        indices=[self.property_book.indexOf(self.property_editor.basic_scroll),self.property_book.indexOf(self.property_editor.advanced_scroll)]
        for index in indices:self.property_book.setTabEnabled(index,own)
        if not own and self.property_book.currentIndex() in indices:self.property_book.setCurrentIndex(0)
        self.refresh_property_optimizer(kind(key))
    def resource_mode_changed(self,default):
        if self._sync:return
        self.model.resources_default=default;self.sync_resources();self.invalidate()
    def resources_edited(self,*args):
        if self._sync or self.model.resources_default:return
        self.model.resources={'cores':self.cores.value(),'memory_per_core_mb':self.memory.value()};self.invalidate()
    def sync_resources(self):
        self._sync=True
        try:
            self.resources_default.setChecked(self.model.resources_default);data=self.model.default_resources if self.model.resources_default else self.model.resources
            self.cores.setValue(int(data['cores']));self.memory.setValue(float(data['memory_per_core_mb']))
            self.resources_default.setEnabled(not self._pending)
            editable=not self._pending and not self.model.resources_default
            self.cores.setEnabled(editable);self.memory.setEnabled(editable)
        finally:self._sync=False
    def navigate(self,target):
        if self._pending:self.sync_stepper();return
        try:
            if target>0:self.model.geometry_settings(self.profile)
            if target>1 and not self.model.requested and not self.model.optimize and not self.model.allow_energy_only:raise ValueError('Добавьте хотя бы одно свойство.')
            if target==2 and not self.model.requested:target=3
            if self.step==3 and target!=3:
                self.timer.stop();self.worker.cancel();self.plan=None
            self.step=target;self.status.clear();self.render()
        except (ValueError,TypeError,KeyError) as error:
            self.sync_stepper();self.failure(error)
    def next(self):
        if self.step==3:self.execute();return
        if self.step==2:
            try:self.model.request(self.profile)
            except (ValueError,TypeError,KeyError) as error:self.failure(error);return
            if self.property_index<len(self.model.requested)-1:self.property_index+=1;self.render();return
        self.navigate(self.step+1)
    def back(self):
        if self.step==2 and self.property_index>0:self.property_index-=1;self.render()
        else:self.navigate(1 if self.step==3 and not self.model.requested else max(0,self.step-1))
    def sync_stepper(self):
        for i,button in enumerate(self.step_buttons):
            button.done=i<self.step;button.setChecked(i==self.step);button.update()
            button.setEnabled(not self._pending and (i!=2 or bool(self.model.requested)))
    def render(self):
        self.stack.setCurrentIndex(self.step);self.sync_stepper()
        self.back_button.setEnabled(self.step>0 and not self._pending);self.run.setText(getattr(self,'final_action_text','Запустить группу') if self.step==3 else 'Далее ›')
        self.run.setEnabled(not self._pending and (self.step!=3 or self.plan is not None))
        if self.step==0:self.sync_geometry()
        elif self.step==1:self.sync_lists()
        elif self.step==2:self.sync_lists();self.render_property()
        else:self.sync_resources();self.reset_preview();self.prepare()
    def reset_preview(self):
        self.validation_error=None;self.plan_error.clear();self.plan_error.hide();self.repair.hide()
        self.set_summary('');self.preview_button.setEnabled(False)
    def invalidate(self,*args):
        self.worker.cancel();self.plan=None;self.status.clear()
        if self.step==3:self.reset_preview();self.run.setEnabled(False);self.timer.start(80)
    def prepare(self):
        if not self.snapshot or self._pending:return
        if self.profile and self.profile.get('graph_status')=='pending':self.status.setText('Анализ структуры…');self.run.setEnabled(False);return
        model=deepcopy(self.model);profile=deepcopy(self.profile);self.run.setEnabled(False)
        self.worker.submit(lambda cancel:model.prepare(profile))
    def prepared(self,plan):
        if self.step!=3:return
        self.reset_preview();self.status.clear();self.plan=plan;self.set_summary(plan['description']);self.preview_button.setEnabled(bool(plan['previews']));self.run.setEnabled(not self._pending)
    def failure(self,error):
        self.plan=None;self.reset_preview()
        if self.step==3:
            self.status.clear();self.validation_error=error
            prefix=self.model.title(error.instance)+' · ' if isinstance(error,WorkflowInputError) and error.instance in self.model.requested else ''
            self.plan_error.setText(prefix+str(error));self.plan_error.show()
            if isinstance(error,WorkflowInputError) and error.instance in self.model.requested:
                self.repair.setText('К полю «Атомы»' if error.field=='pes_atoms' else 'К настройкам расчёта')
                self.repair.show()
        else:self.status.setText(str(error))
        self.run.setEnabled(self.step!=3 and not self._pending)

    def focus_invalid_setting(self):
        error=self.validation_error
        if not isinstance(error,WorkflowInputError) or error.instance not in self.model.requested:return
        self.property_index=self.model.requested.index(error.instance)
        self.navigate(error.step)
        if self.step!=error.step or self._form_instance!=error.instance:return
        control=self.form.fields.get(error.field)
        if control is None:
            self.property_list.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        for i in range(self.property_book.count()):
            scroll=self.property_book.widget(i)
            if scroll.isAncestorOf(control):
                self.property_book.setCurrentIndex(i)
                if isinstance(scroll,QScrollArea):scroll.ensureWidgetVisible(control)
                control.setFocus(Qt.FocusReason.OtherFocusReason)
                if hasattr(control,'selectAll'):control.selectAll()
                break
    def execute(self):
        if self.plan is None or self._pending:return
        self._pending=True;self.sync_resources();self.sync_stepper();self.back_button.setEnabled(False);self.run.setEnabled(False);self.status.setText('Передача группы на сервер…');self.runRequested.emit(deepcopy(self.plan))
    def submission_finished(self,error=None):
        self._pending=False;self.sync_resources()
        if error:self.sync_stepper();self.back_button.setEnabled(True);self.status.setText(str(error));self.run.setEnabled(self.plan is not None)
        else:self.accept()
    def preview_inputs(self):
        if not self.plan or not self.plan['previews']:return
        window=self.input_window(tuple(self.plan['previews']))
        window.exec();window.deleteLater()

    def input_window(self,entries):
        dialog=QDialog(self);dialog.setObjectName('moleculeWizard');dialog.setWindowTitle('Входные файлы ORCA')
        area=(self.screen() or QApplication.primaryScreen()).availableGeometry()
        dialog.resize(min(910,area.width()-32),min(600,area.height()-48))
        layout=studio.column(dialog,(12,12,12,10),8)
        studio.heading(layout,'Входные файлы ORCA')
        pane=QSplitter();rail,left=studio.panel(role='rail',margins=(10,10,10,10))
        studio.heading(left,'Этапы расчёта',role='muted')
        choice=QListWidget();choice.setObjectName('orcaStageList');choice.setWordWrap(True);choice.setSpacing(3)
        choice.setMinimumWidth(140);left.addWidget(choice,1)
        code=QPlainTextEdit();code.setObjectName('orcaInputText');code.setReadOnly(True);code.setProperty('wizCode',True)
        code.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        code.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        pane.addWidget(rail);pane.addWidget(code);pane.setStretchFactor(1,1);pane.setSizes([225,650]);layout.addWidget(pane,1)
        for title,native in entries:
            item=QListWidgetItem(title);item.setSizeHint(QSize(0,42));item.setToolTip(title);choice.addItem(item)
        choice.currentRowChanged.connect(lambda i:code.setPlainText(entries[i][1]) if i>=0 else code.clear())
        choice.setCurrentRow(0)
        row=QHBoxLayout();row.addStretch();row.addWidget(studio.button('Готово','primary',dialog.accept));layout.addLayout(row)
        from .molecule_result_studio import preferences
        dialog._wizard_colors=studio.apply_studio(dialog,preferences(self.host or self))
        return dialog

    def recommend(self,instance=None):
        from .wizard_advisor import RecommendationDialog
        dialog=RecommendationDialog(self,instance);dialog.exec()
    def begin_picking(self):self.pick_atoms('pes_atoms',pes=True)
    def pick_atoms(self,key,pes=False):
        from .wizard_pickers import AtomPicker
        picker=AtomPicker(self,self.current_instance(),key,pes=pes);self._pickers.append(picker);picker.show()
    def hydrogen_groups(self):
        from .wizard_pickers import HydrogenGroups
        picker=HydrogenGroups(self,self.current_instance());self._pickers.append(picker);picker.show()
    def document(self):
        data=self.model.document();parent=self.host;source=getattr(parent,'_sources',{}).get(getattr(parent,'source_id',''),{})
        data.update(source=source.get('path',''),selected=int(source.get('molecule_index',0)),result=getattr(parent,'result',{}).get('folder') if getattr(parent,'result',None) else None,geometry_reference=deepcopy(self.model.geometry_reference))
        if self.model.geometry_reference and self.model.snapshot:
            data['geometry_override']=self.model.molecule().to_dict()
        return data
    def restore(self,data):
        self._clear_parked()
        self.timer.stop();self.worker.switch_project();self.advisor_worker.switch_project()
        self.snapshot=None;self.profile=None;self.model.snapshot=None;self.model._molecule_cache=None
        self.model.restore(data);self._restored_draft=bool(data.get('wizard_schema')==1);self.step=0;self.property_index=0;self.plan=None;self._form_tabs.clear()
        if hasattr(self,'geometry_editor'):self.render()
    def reject(self):
        self._clear_parked()
        if self._pending:self.hide();return
        self.timer.stop();self.worker.cancel();self.advisor_worker.cancel()
        for picker in self._pickers:picker.close()
        self._pickers=[];super().reject()
