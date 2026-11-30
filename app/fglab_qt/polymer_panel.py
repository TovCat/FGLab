"""Native Qt polymer build/edit/series controller with unchanged science."""
from pathlib import Path
import copy,json,uuid,numpy as np
from .event_router import subscribe,unsubscribe
from PySide6.QtCore import Qt,QEvent,QSignalBlocker
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QPushButton,QInputDialog,QComboBox,QPlainTextEdit,QApplication,QTabWidget,QToolButton,QMenu,QDoubleSpinBox,QFormLayout
from .panel_base import ScientificPanel
from .qt_state import field
from .molecule_preview import MoleculePreview
from .message_boxes import MessageBox
from fglab_core.polymer_geometry import identity,as_calculation
from fglab_core.project_store import atomic_json
STATUS={'converged':'Сходимость подтверждена','preliminary':'Предварительно','not-converged':'Не сошлось','insufficient':'Недостаточно данных','incomparable':'Несопоставимо','interrupted':'Прервано','error':'Ошибка','maximum-length':'Достигнуто nmax','completed':'Готово','failed':'Ошибка','running':'Считается'}
class PolymerPanel(ScientificPanel):
    def __init__(self,parent,services):
        super().__init__(parent,services);self.repeat=None;self.rule={'head':1,'tail':2,'length_a':1.47,'torsion_deg':180.,'branch':'controlled'};self.cache={};self.archives=[];self.current=None;self.meta=None;self.saved={};self._build_epoch=0;self.histories={};self.history_meta={};self.n=field('1',self);self.unit_pick=field('1',self);self.unit_end=field('1',self);self.pick_role=None;self.dialogs=[];root=QVBoxLayout(self);root.setContentsMargins(8,8,8,5);root.setSpacing(5)
        from .polymer_studio import StudioColumns,caption,card,column
        from .wrap_layout import WrapLayout
        self.context=QWidget();self.context.setObjectName('polyContext')
        context_row=QHBoxLayout(self.context);context_row.setContentsMargins(9,5,9,5)
        context_text=QVBoxLayout();context_text.setSpacing(1);context_row.addLayout(context_text,1)
        self.context_kind=caption();self.context_kind.setObjectName('polyContextKind');context_text.addWidget(self.context_kind)
        self.context_title=caption('',bold=True);context_text.addWidget(self.context_title);root.addWidget(self.context)
        self.tabs=QTabWidget();self.tabs.setObjectName('polyTabs');root.addWidget(self.tabs,1)
        geometry=QWidget();geometry.setObjectName('polyBody');self.tabs.addTab(geometry,'Геометрия')
        columns=StudioColumns();column(geometry,8).addWidget(columns)
        self.series_page=QWidget();self.series_page.setObjectName('polyBody');self.tabs.addTab(self.series_page,'Серия')
        self.result_page=QWidget();self.result_page.setObjectName('polyBody');self.tabs.addTab(self.result_page,'Результаты')
        self.result_layout=QVBoxLayout(self.result_page);self.result_layout.setContentsMargins(8,8,8,8)
        self.result_empty=StudioColumns()
        empty_card,empty=card('Результаты');self.result_empty.center.addWidget(empty_card,1)
        empty.addStretch();notice=caption('Пока нет рассчитанных рядов',bold=True)
        notice.setAlignment(Qt.AlignmentFlag.AlignCenter);empty.addWidget(notice)
        go=QPushButton('Подготовить ряд');go.setProperty('polyPrimary',True);go.clicked.connect(self.series_window);empty.addWidget(go,0,Qt.AlignmentFlag.AlignHCenter)
        empty.addStretch();self.result_layout.addWidget(self.result_empty,1)
        history,history_area=card('История');self.result_empty.side.addWidget(history)
        show_history=QPushButton('Ряды проекта');show_history.clicked.connect(lambda:self.safe(self.choose_history));history_area.addWidget(show_history)
        self.result_empty.side.addStretch(1)
        self.result_widget=None;self._series_dirty=False
        def button(line,title,action,*,tip=None):
            b=QPushButton(title);b.clicked.connect(lambda checked=False:self.safe(action));line.addWidget(b)
            if tip:b.setToolTip(tip)
            return b
        def edit(line,value,width):
            w=QLineEdit(str(value.get()));w.setFixedWidth(width);w.textEdited.connect(value.set);value.changed.connect(w.setText);line.addWidget(w);return w

        scene,work=card(None);columns.center.addWidget(scene,1)
        header=QHBoxLayout();self.scene_title=caption('Геометрия',bold=True);header.addWidget(self.scene_title,1)
        actions=QPushButton('Действия');self.geometry_actions=QMenu(actions);actions.setMenu(self.geometry_actions)
        for title,action in [('Передать в 3D-редактор',self.to_editor),('Принять правки из редактора',self.accept_editor),('Сохранить в проект',self.save_current),('Правила сборки…',self.rules_window),('Межзвенные торсионы…',self.torsion_window),('Параметры подготовки…',self.mm_window)]:
            self.geometry_actions.addAction(title,lambda fn=action:self.safe(fn))
        header.addWidget(actions);work.addLayout(header)
        self.preview=MoleculePreview(self,services);self.preview.set_picking(True);self.preview.on_pick=self.atom_pick;work.addWidget(self.preview,1)
        self.empty_geometry=QWidget();empty=column(self.empty_geometry);empty.setSpacing(9);self.empty_geometry.setMinimumHeight(112)
        empty.addStretch();prompt=caption('Выберите повторяющееся звено',bold=True);prompt.setAlignment(Qt.AlignmentFlag.AlignCenter);empty.addWidget(prompt)
        self.empty_geometry.setToolTip('Из 3D-редактора, «Молекулы» или проекта.')
        self.choose_repeat=QPushButton('Выбрать звено');self.choose_repeat.setProperty('polyPrimary',True);menu=QMenu(self.choose_repeat);self.choose_repeat.setMenu(menu)
        replace=self.geometry_actions.addMenu('Заменить звено')
        for title,action in [('Из 3D-редактора',self.from_editor),('Из Молекулы',self.from_molecule),('Из проекта',self.from_project)]:
            for target in (menu,replace):target.addAction(title,lambda fn=action:self.safe(fn))
        empty.addWidget(self.choose_repeat,0,Qt.AlignmentFlag.AlignHCenter);empty.addStretch();work.addWidget(self.empty_geometry,1)
        self.length_bar=QWidget();tools=WrapLayout(self.length_bar,gap=5);work.addWidget(self.length_bar)
        self.length_buttons={}
        for count in (1,2,3,4,6,8,12,14):
            b=button(tools,str(count),lambda n=count:self.quick_length(n),tip=f'Построить или открыть геометрию для n = {count}')
            b.setCheckable(True);self.length_buttons[count]=b
        tools.addWidget(QLabel('n ='));edit(tools,self.n,54).returnPressed.connect(lambda:self.safe(self.generate));button(tools,'Построить',self.generate)
        self.note=caption();work.addWidget(self.note);self.status.changed.connect(self.note.setText)

        connection,body=card('Соединение звеньев');columns.side.addWidget(connection)
        ends=QHBoxLayout();body.addLayout(ends);self.end_buttons={}
        for label,role in [('A','head'),('B','tail')]:
            self.end_buttons[role]=button(ends,label,lambda role=role:self.begin_pick(role),tip=f'Выбрать атом {label} на 3D-холсте')
        self.reverse_button=button(ends,'↔',self.reverse_rule,tip='Обратить направление сборки')
        from .polymer_controls import RecipeControls,LinkControls,PREPARATIONS
        self.rule_toggle=QPushButton('Связь и концевые группы');self.rule_toggle.setCheckable(True);body.addWidget(self.rule_toggle)
        self.rule_controls=RecipeControls(self);body.addWidget(self.rule_controls);self.rule_controls.hide();self.rule_toggle.toggled.connect(self.rule_controls.setVisible)
        conform,body=card('Конформация');columns.side.addWidget(conform)
        self.conformation=caption();body.addWidget(self.conformation)
        form=QFormLayout();form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows);body.addLayout(form)
        self.branch=QComboBox();self.branch.addItem('Фикс. торсионы','controlled');self.branch.addItem('Свободная','free')
        self.branch.setAccessibleName('Конформационная ветвь')
        self.branch.activated.connect(lambda _:self.safe(lambda:self.edit_rule(branch=self.branch.currentData())))
        form.addRow('Ветвь',self.branch)
        self.link_controls=LinkControls(self);body.addWidget(self.link_controls)
        self.mm_choice=QComboBox()
        for key,title in PREPARATIONS.items():self.mm_choice.addItem(title,key)
        self.mm_choice.activated.connect(lambda *_:self.refresh_geometry_ui());self.mm_choice.setCurrentIndex(self.mm_choice.findData('MMFF94s'));self.mm_choice.setToolTip('Метод геометрической подготовки текущего олигомера.')
        form.addRow('Подготовка',self.mm_choice)
        self.mm_button=button(body,'Подготовить геометрию',self.prepare_inline)
        units=QWidget();self.units_bar=units;tools=WrapLayout(units,gap=4);body.addWidget(units)
        tools.addWidget(QLabel('Звенья'));edit(tools,self.unit_pick,38);edit(tools,self.unit_end,38);button(tools,'Выбрать',self.select_units)
        follow,body=card('Дальше');columns.side.addWidget(follow)
        edit_tools=QWidget();edit_row=WrapLayout(edit_tools,gap=4);body.addWidget(edit_tools)
        self.send_to_editor=button(edit_row,'В 3D-редактор',self.to_editor);self.accept_3d_edits=button(edit_row,'Принять правки',self.accept_editor)
        self.series_button=button(body,'Настроить ряд →',self.series_window);self.series_button.setProperty('polyPrimary',True)
        columns.side.addStretch(1)
        self.ready=True;subscribe(self,QEvent.Type.KeyPress)
        self.series_layout=column(self.series_page,8);self._series_form=None
        self.tabs.currentChanged.connect(self.tab_changed)
        self.tabs.setDocumentMode(True)
        self.mode_tabs={'geometry':0,'series':1,'results':2}
        self.refresh_geometry_ui()

    @property
    def series_form(self):
        if self._series_form is None:
            from .polymer_dialogs import PolymerSeries
            self._series_form=PolymerSeries(self,embedded=True);self.series_layout.addWidget(self._series_form)
        return self._series_form

    def refresh_geometry_ui(self):
        has_repeat=bool(self.repeat)
        n=self.meta.get('n',1) if self.meta else 1
        source=(self.repeat or {}).get('name') or ('Повторяющееся звено' if has_repeat else 'Звено не выбрано')
        self.context_kind.setText('Сохранённый ряд' if self.tabs.currentIndex()==2 else 'Подготовка ряда')
        self.context_title.setText((self.folder.name if self.folder else 'Нет рассчитанных серий') if self.tabs.currentIndex()==2 else source)
        self.scene_title.setText(f'Олигомер · n = {n}' if n>1 else 'Повторяющееся звено' if has_repeat else 'Геометрия')
        self.empty_geometry.setVisible(not has_repeat)
        self.preview.setVisible(has_repeat);self.length_bar.setVisible(has_repeat);self.note.setVisible(has_repeat)
        self.geometry_actions.parentWidget().setVisible(has_repeat);self.reverse_button.setEnabled(has_repeat)
        for act,enabled in zip(self.geometry_actions.actions(),(has_repeat,bool(self.meta),has_repeat,has_repeat,bool((self.meta or {}).get('links')),bool(self.meta))):act.setEnabled(enabled)
        self.units_bar.setVisible(bool(self.meta))
        self.length_bar.setEnabled(has_repeat);self.series_button.setEnabled(has_repeat);self.send_to_editor.setEnabled(self.current is not None);self.accept_3d_edits.setEnabled(bool(self.meta))
        for role,b in self.end_buttons.items():
            b.setCheckable(True);b.setChecked(self.pick_role==role)
            label='A' if role=='head' else 'B'
            b.setText(label+' · '+str(self.rule.get(role,'—') if has_repeat else '—'))
            b.setEnabled(has_repeat)
        for value,b in self.length_buttons.items():b.setChecked(has_repeat and value==n)
        angles=(self.meta or {}).get('torsions_deg') or [self.rule.get('torsion_deg',180)]
        prefix='Первая межзвенная связь' if self.meta and self.meta.get('links') else 'Торсион сборки'
        self.conformation.setText(f'{prefix}: {float(angles[0]):g}°' if has_repeat and self.meta and self.meta.get('links') else '')
        self.conformation.setVisible(bool(self.meta and self.meta.get('links')))
        self.branch.setEnabled(has_repeat);self.mm_choice.setEnabled(has_repeat);self.rule_toggle.setEnabled(has_repeat)
        with QSignalBlocker(self.branch):self.branch.setCurrentIndex(self.branch.findData(self.rule.get('branch','controlled')))
        self.rule_controls.refresh();self.link_controls.refresh()
        self.mm_button.setEnabled(bool(self.meta) and self.mm_choice.currentData()!='none')
        if self._series_form is not None:self._series_form.plan_changed()

    def prepare_inline(self):
        if self.current is None or self.meta is None:return
        method=self.mm_choice.currentData()
        if method=='none':return
        if method.startswith(('gfn-','native-')):self.prepare_orca(method)
        else:self.local({'operation':'minimize','geometry':self.current.data(),'metadata':self.meta,'method':method,'steps':1000},int(self.n.get()))

    def edit_rule(self,**changes):
        try:
            return self.apply_rule({**self.rule,**changes})
        finally:self.refresh_geometry_ui()

    def reverse_rule(self):
        if not self.repeat:return
        draft=copy.deepcopy(self.rule)
        for a,b in [('head','tail'),('head_cap','tail_cap'),('head_leaving','tail_leaving')]:
            left,right=draft.pop(a,None),draft.pop(b,None)
            if right is not None:draft[a]=right
            if left is not None:draft[b]=left
        self.apply_rule(draft)

    def apply_rule(self,draft):
        if not self.repeat or identity(self.rule)==identity(draft):return
        from fglab_core.polymer_geometry import prepare
        prepare(self.repeat,draft)
        self._build_epoch+=1
        if self.cache:self.archives.append(copy.deepcopy(self.cache))
        self.cache={};self.histories={};self.meta=None;self.rule=draft;self.n.set('1');self.pick_role=None
        from geometry_editor.model import Molecule
        self.show_geometry(Molecule.from_data(self.repeat));self.highlight_ends()
        self.status.set('Правила сборки изменены.');self.app.autosave_project()

    def show_view(self,key):
        if key in self.mode_tabs:self.tabs.setCurrentIndex(self.mode_tabs[key])
    def quick_length(self,n):
        self.n.set(str(n));self.generate()
    def tab_changed(self,index):
        if index==1 and self._series_form is None:self.series_form.show()
        self.refresh_geometry_ui()
        if index==2:
            self.safe(self.results_window)
            if self.result_widget is not None and self._series_dirty:self.result_widget.refresh_sources();self._series_dirty=False
    def open_result_series(self,folder,*,retry=False):
        from fglab_core.polymer_results import read_points
        record=read_points(folder)
        lengths=[]
        if retry:
            key=record.get('series',{}).get('property','ks_gap_ev')
            lengths=[p['n'] for p in record['points'] if p.get('status')!='completed' or key not in p.get('values',{})]
            if not lengths:raise ValueError('Нет точек для повторного расчёта.')
        from .polymer_dialogs import PolymerSeries
        self.end_continuation()
        self.series_form.hide()
        self.continuation_form=PolymerSeries(self,embedded=True,source=(Path(folder),record),retry=lengths)
        self.series_page.layout().addWidget(self.continuation_form)
        self.tabs.setCurrentWidget(self.series_page)
        return self.continuation_form
    def end_continuation(self):
        form=getattr(self,'continuation_form',None)
        if form is not None:
            self.continuation_form=None;self.series_page.layout().removeWidget(form);form.hide();form.deleteLater()
            self.series_form.show()
    def eventFilter(self,obj,event):
        if event.type()==QEvent.Type.KeyPress and self.isVisible() and isinstance(obj,QWidget) and (obj is self or self.isAncestorOf(obj)) and not isinstance(obj,(QLineEdit,QComboBox,QPlainTextEdit)):
            from .shortcut_actions import control_action
            action=control_action(event)
            if self.tabs.currentIndex()==0 and action in ('undo','redo'):self.safe(lambda:self.history_action(action));return True
        return False
    def safe(self,operation):return self.guarded('Полимер',operation)
    def ensure_ui(self):return None
    def to_editor(self):
        if self.current is None:raise ValueError('Нет геометрии.')
        self.app.editor.apply_document(self.current.data());self.app.select_route('geometry')
    def open_dialog(self,dialog):
        self.dialogs.append(dialog);dialog.finished.connect(lambda *unused:self.dialogs.remove(dialog) if dialog in self.dialogs else None);dialog.show();return dialog
    def from_project(self):
        from .polymer_dialogs import ProjectRepeat
        return self.open_dialog(ProjectRepeat(self))
    def rules_window(self):
        if self.repeat is None:raise ValueError('Сначала импортируйте звено.')
        from .polymer_dialogs import PolymerRules
        return self.open_dialog(PolymerRules(self))
    def torsion_window(self):
        if not self.meta or not self.meta['links']:raise ValueError('Нужна цепь из двух или более звеньев.')
        from .polymer_dialogs import PolymerTorsions
        return self.open_dialog(PolymerTorsions(self))
    def mm_window(self):
        if not self.meta:raise ValueError('Сначала постройте цепь.')
        from .polymer_dialogs import PolymerMM
        return self.open_dialog(PolymerMM(self))
    def choose_history(self):
        from .polymer_results import project_series,series_label
        from fglab_core.polymer_results import read_points
        from .history_picker import select_history
        folders=project_series(self.app.store.root)
        if not folders:return self.results_window()
        identity=self.app.store.identity
        rows=[(series_label(folder,read_points(folder)),) for folder in folders]
        picked=select_history(self,'Ряды проекта',[('result','Цель · диапазон · статус · дата · ряд')],rows)
        if picked is not None and identity==self.app.store.identity:self.open_series(folders[picked])

    def series_window(self):
        self.end_continuation();self.tabs.setCurrentWidget(self.series_page)
    def clear_results(self):
        if self.result_widget is not None:
            view=self.result_widget;self.result_widget=None
            workers=tuple(view.local_workers()) if hasattr(view,'local_workers') else (view.fit_task,)
            for worker in workers:worker.cancel()
            view.preview.worker.cancel();view.preview.crystal_reader.cancel()
            self.result_layout.removeWidget(view);view.hide()
            def dispose():
                if all(w.idle() for w in (*workers,view.preview.worker,view.preview.crystal_reader)):view.deleteLater()
                else:__import__('PySide6.QtCore',fromlist=['QTimer']).QTimer.singleShot(30,self,dispose)
            dispose()
        self.result_empty.show();self._series_dirty=True
    def results_window(self):
        from .polymer_results import results_window
        if self.result_widget is None:
            self.result_widget=results_window(self)
            if self.result_widget is not None:
                self.result_layout.addWidget(self.result_widget);self.result_empty.hide()
        self.tabs.setCurrentWidget(self.result_page);self.refresh_geometry_ui()
        return self.result_widget
    def save_current(self):
        if self.current is None:raise ValueError('Нет геометрии.')
        name,ok=QInputDialog.getText(self,'Геометрия в проект','Название',text=self.current.name or ('Полимер n='+self.n.get()))
        if not ok:return
        name=name.strip()
        if not name:raise ValueError('Введите название геометрии.')
        from geometry_editor.io import save_project
        from fglab_core.projects import project_name
        folder=self.app.store.root/'inputs'/('polymer-'+uuid.uuid4().hex[:10]);folder.mkdir(parents=True);m=self.current.copy();m.name=name;save_project(m,folder/(project_name('',name)+'.fgeom'));self.app.refresh_project_catalogs();self.app.autosave_project();self.status.set('Геометрия сохранена: '+name)
    def load(self,folder):return self.open_series(Path(folder))
    def cancel_local(self):super().cancel_local();self._build_epoch+=1
    def shutdown(self):
        unsubscribe(self)
        for dialog in tuple(self.dialogs):dialog.reject()
        super().shutdown()

    def from_editor(self):
        self.import_repeat(self.app.editor.m.copy())

    def from_molecule(self):
        post = self.app.molecule_post
        mol = post.preview.molecule
        if mol is None:
            raise ValueError('Выберите геометрию в режиме Молекула.')
        m = self.editor_geometry(mol, post.geometry_source.get())
        row = next((r for r in post.derivative_rows if r['id'] == post.derivative_key.get()), None)
        if row and row.get('record'):
            context = row['record'].get('geometry_context', {})
            m.charge = int(context.get('charge', m.charge))
            m.multiplicity = int(context.get('multiplicity', m.multiplicity))
        self.import_repeat(m)

    def editor_geometry(self, mol, source=''):
        from geometry_editor.io import load_file
        if Path(source or mol.source).suffix.lower() == '.fgeom':
            m = load_file(source or mol.source)[0][0]
            if m.elements != mol.elements:
                raise ValueError('Порядок атомов не совпадает с исходным графом.')
            for a, p in zip(m.atoms, mol.xyz):
                a.xyz = p.tolist()
            return m
        if not mol.graph:
            raise ValueError('Нет однозначной таблицы связей. Подготовьте структуру в существующем 3D-редакторе; XYZ/CIF не определяют порядок связей.')
        from fglab_core.molecule_graph import to_rdkit
        from geometry_editor.chemistry import from_rdkit
        return from_rdkit(to_rdkit(mol.graph, mol.elements, mol.xyz), mol.name)

    def import_repeat(self, m):
        from geometry_editor.chemistry import to_rdkit
        to_rdkit(m)
        heavy=[a.id for a in m.atoms if a.element!='H']
        if len(heavy)<2:raise ValueError('Для сборки нужны два разных тяжёлых атома.')
        if self.cache:
            self.archives.append(copy.deepcopy(self.cache))
        self._build_epoch += 1
        self.repeat = m.data()
        self.cache = {}
        self.histories = {}
        self.rule.update(head=heavy[0],tail=heavy[-1])
        self.rule.pop('head_leaving', None)
        self.rule.pop('tail_leaving', None)
        self.n.set('1')
        self.current = m
        self.meta = None
        self.show_geometry(m);self.highlight_ends()
        self.status.set('Выберите Head и Tail, затем проверьте правила сборки.')
        self.app.autosave_project()

    def begin_pick(self, role):
        if self.repeat is None:
            return
        from geometry_editor.model import Molecule
        self._build_epoch+=1
        if self.pick_role==role:
            self.pick_role=None;self.highlight_ends();self.refresh_geometry_ui();self.status.set('');return
        self.pick_role = role
        self.n.set('1')
        self.meta = None
        self.show_geometry(Molecule.from_data(self.repeat))
        self.preview.fit_view()
        self.highlight_ends()
        self.refresh_geometry_ui();self.status.set('Выберите атом '+('A' if role=='head' else 'B')+' на звене.')

    def atom_pick(self, index):
        if index is None:
            return
        if self.pick_role:
            from geometry_editor.model import Molecule
            m = Molecule.from_data(self.repeat)
            a = m.atoms[index]
            if a.element == 'H' or a.id==self.rule.get('tail' if self.pick_role=='head' else 'head'):
                self.status.set('Выберите другой тяжёлый атом.')
                return
            if self.rule.get(self.pick_role) != a.id:
                self.rule.pop(self.pick_role+'_leaving',None)
                self._build_epoch += 1
                self.archives.append(copy.deepcopy(self.cache))
                self.cache = {}
                self.histories = {}
                self.meta = None
            self.rule[self.pick_role] = a.id
            self.pick_role = None
            self.highlight_ends()
            self.refresh_geometry_ui();self.status.set('A · '+str(self.rule['head'])+'   B · '+str(self.rule['tail']));self.app.autosave_project()
            return
        if self.meta and self.current:
            atom_id = self.current.atoms[index].id
            row = next((r for r in self.meta['atom_map'] if r['id'] == atom_id), None)
            if row:
                self.unit_pick.set(str(row['unit']))
                self.unit_end.set(str(row['unit']))
                self.select_units()

    def highlight_ends(self):
        if self.preview.molecule is None:
            return
        from geometry_editor.model import Molecule
        m = Molecule.from_data(self.repeat)
        from matplotlib.colors import to_rgba
        colors = [to_rgba('#c7c7c7')] * len(m.atoms)
        for key, color in [('head', '#e25852'), ('tail', '#376dcc')]:
            if self.rule[key] in m.ids:
                colors[m.ids.index(self.rule[key])] = to_rgba(color)
        self.preview.atom_colors = colors
        labels=[]
        for label,role in [('A','head'),('B','tail')]:
            if self.rule.get(role) in m.ids:
                index=m.ids.index(self.rule[role]);labels.append((self.preview.xyz[index]+[0,0,.65],label,'#ad372d' if role=='head' else '#2558a1'))
        self.preview.world_labels=labels
        self.preview.refresh_appearance()

    def show_geometry(self, m, preserve=True):
        self.preview.world_labels=[]
        graph = (tuple(m.ids), tuple(m.elements), tuple(((b.a, b.b, b.order) for b in m.bonds)))
        if preserve and self.preview.molecule is not None and (getattr(self, '_shown_graph', None) == graph):
            self.current = m
            self.preview.update_positions(m.xyz)
            self.refresh_geometry_ui()
            return
        self._shown_graph = graph
        if self.preview.molecule is not None and self.preview.molecule.elements != m.elements:
            self.preview.selected = []
        self.current = m
        index = {a.id: i for i, a in enumerate(m.atoms)}
        bonds = np.array([[index[b.a], index[b.b]] for b in m.bonds], int).reshape(-1, 2)
        self.preview.atom_colors = None
        self.preview.show(as_calculation(m), preserve_view=preserve, bonds=bonds)
        self.refresh_geometry_ui()

    def navigate(self, step):
        self.safe(lambda: self._navigate(step))

    def _navigate(self, step):
        self.n.set(str(max(1, int(self.n.get()) + step)))
        self.generate()

    def generate(self):
        n = int(self.n.get())
        if n < 1 or self.repeat is None:
            raise ValueError('Импортируйте звено и задайте n ≥ 1.')
        self.pick_role = None
        if str(n) in self.cache:
            self._build_epoch+=1
            return self.load_cached(str(n))
        return self.local({'operation': 'build', 'repeat': self.repeat, 'rule': self.rule, 'n': n}, n)

    def local(self, data, n, on_done=None, *, show=True):
        from fglab_core.client_compute import executor
        self._build_epoch += 1
        epoch = self._build_epoch
        recipe = identity({'repeat': data.get('repeat',self.repeat), 'rule': data.get('rule',self.rule)})[:16]
        store = self.app.store
        data['settings'] = {}
        self.status.set('Геометрическая подготовка n=' + str(n) + '…')

        def publish(folder, request, task):
            dest = store.root / '.work' / 'polymers' / recipe if show else store.job()/'polymer-wizard'
            dest.mkdir(parents=True, exist_ok=True)
            file = dest / ('n-' + str(n) + '.fgeom')
            file.write_bytes((folder / 'geometry.fgeom').read_bytes())
            atomic_json(file.with_suffix('.polymer.json'), json.loads((folder / 'polymer.json').read_text()))
            return file

        def done(file):
            if epoch != self._build_epoch or self.app.store is not store:
                return
            if show:
                self.cache[str(n)] = {'path': str(file), 'metadata_file': str(file.with_suffix('.polymer.json'))}
                self.load_cached(str(n))
                self.app.refresh_project_catalogs()
            if on_done:
                on_done(file)
        executor(self.app).submit('polymer-geometry', 'polymer-geometry', data, done, publish_artifact=publish, on_cancelled=lambda: self.status.set('Геометрическая подготовка отменена.'))
        self.app.local_computations.update()

    def load_cached(self, key):
        from geometry_editor.io import load_file
        old_n = self.meta.get('n') if self.meta else None
        row = self.cache[key]
        self.current = load_file(row['path'])[0][0]
        self.meta = json.loads(Path(row['metadata_file']).read_text(encoding='utf8'))
        self.n.set(key)
        self.show_geometry(self.current)
        if self.meta.get('atom_map'):
            index={a.id:i for i,a in enumerate(self.current.atoms)}
            self.preview.world_labels=[(self.preview.xyz[index[row['id']]]+[0,0,.65],label,color) for unit,role,label,color in ((1,'head','A','#ad372d'),(self.meta['n'],'tail','B','#2558a1')) for row in self.meta['atom_map'] if row['unit']==unit and row['source_id']==self.rule.get(role) and row['id'] in index]
            self.preview.refresh_appearance()
        if old_n != self.meta['n']:
            self.preview.fit_view()
        self.status.set('n=' + key + ' · ' + {'generated':'Построено','manual':'Ручная правка'}.get(self.meta['state'],self.meta['state']) + ' · ' + str(len(self.current.atoms)) + ' атомов' + (' · ' + self.meta['warnings'][0] if self.meta.get('warnings') else ''))

    def persist_edit(self, m, meta):
        from geometry_editor.io import save_project
        from geometry_editor.model import History
        key = str(meta['n'])
        history = self.histories.setdefault(key, History(self.current.copy()))
        self.history_meta[identity(self.current.data())] = copy.deepcopy(self.meta)
        before = history.molecule.data()
        history.molecule = m
        history.record(before, 'Правка полимера')
        self.history_meta[identity(m.data())] = copy.deepcopy(meta)
        dest = self.app.store.root / '.work' / 'polymers' / identity({'repeat': self.repeat, 'rule': self.rule})[:16]
        dest.mkdir(parents=True, exist_ok=True)
        file = dest / ('n-' + key + '.fgeom')
        save_project(m, file)
        atomic_json(file.with_suffix('.polymer.json'), meta)
        self.cache[key] = {'path': str(file), 'metadata_file': str(file.with_suffix('.polymer.json'))}
        self.load_cached(key)
        self.app.autosave_project()

    def history_action(self, action):
        key = self.n.get()
        history = self.histories.get(key)
        if history is None:
            return
        getattr(history, action)()
        m = history.molecule.copy()
        meta = self.history_meta.get(identity(m.data()), self.meta)
        saved = self.histories.pop(key)
        self.persist_edit(m, meta)
        self.histories[key] = saved

    def select_units(self):
        if not self.meta:
            return
        low, high = sorted((int(self.unit_pick.get()), int(self.unit_end.get())))
        ids = {r['id'] for r in self.meta['atom_map'] if low <= r['unit'] <= high}
        self.preview.set_selection([i for i, a in enumerate(self.current.atoms) if a.id in ids])

    def prepare_orca(self, method):
        settings = {k: self.app.vars[k].get() for k in ('cores', 'memory_per_core_mb', 'memory_gb')}
        settings.update(output=str(self.app.store.root / 'results'), project_root=str(self.app.store.root), project_name=self.app.vars['project_name'].get())
        data = {'operation': 'prepare', 'geometry': self.current.data(), 'metadata': self.meta, 'method': method, 'settings': settings}
        file = self.app.store.job() / 'input.json'
        atomic_json(file, data)
        self.app.launch(['--polymer', str(file)], file)

    def offer_preparation(self,file):
        self.status.set('MM-подготовка завершена. Геометрия доступна в содержимом проекта.')
    def accept_preparation(self, file):
        self.ensure_ui()
        meta = json.loads(file.with_suffix('.polymer.json').read_text())
        key = str(meta['n'])
        self.cache[key] = {'path': str(file), 'metadata_file': str(file.with_suffix('.polymer.json'))}
        self.load_cached(key)

    def accept_editor(self):
        if not self.meta:
            raise ValueError('Нет построенной цепи.')
        m = self.app.editor.m.copy()
        if m.ids != self.current.ids or m.elements != self.current.elements or [(b.a, b.b, b.order) for b in m.bonds] != [(b.a, b.b, b.order) for b in self.current.bonds]:
            raise ValueError('Граф/ID изменились. Импортируйте изменённую структуру как новое повторяющееся звено.')
        meta = copy.deepcopy(self.meta)
        meta['state'] = 'manual'
        meta['branch'] = 'free'
        self.persist_edit(m, meta)

    def configure_series(self, options, source=None, *, settings_only=False):
        from fglab_core.polymer_protocol import series_schedule, required_block
        from geometry_editor.io import load_file
        if not source and self.repeat is None:raise ValueError('Импортируйте звено.')
        folder,record=source or (None,{})
        context={'repeat':copy.deepcopy(record.get('repeat',self.repeat)),'rule':copy.deepcopy(record.get('rule',self.rule)),'cache':copy.deepcopy(self.cache if not source else {}),'folder':folder,'identity':self.app.store.identity}
        options=copy.deepcopy(options);schedule=series_schedule(options);key=str(schedule[0])
        def open_wizard(file):
            if self.app.store.identity!=context['identity']:return
            file=Path(file);frozen_m=load_file(file)[0][0];frozen_meta=json.loads(file.with_suffix('.polymer.json').read_text(encoding='utf8'))
            wizard=self.app.single
            wizard.source.set(str(file));wizard.load();wizard.allow_energy_only=True;wizard.allow_initial_theory=True
            previous=record.get('template',{}) if source else getattr(self,'series_template',{})
            if previous:
                from .wizard_model import kind as property_kind
                if previous.get('settings'):
                    rows=previous.get('properties',[]);properties={}
                    for i,row in enumerate(rows,1):
                        key=row.get('instance_id',f"{row['id']}__{i}")
                        if property_kind(key)!=row['id']:key=f"{row['id']}__{i}"
                        properties[key]=row
                    optimize=bool(previous.get('optimize'))
                    wizard.dialog.model.restore({'geometry_mode':'optimize' if optimize else 'initial',
                        'custom_geometry':True,'geometry_settings':previous['settings'],'requested':list(properties),
                        'properties':{key:row['settings'] for key,row in properties.items()},
                        'custom_properties':{key:True for key in properties},
                        'property_geometry':{key:row.get('geometry_target','optimized' if optimize else 'initial') for key,row in properties.items()}})
            def constraints(document):
                from fglab_core.geometry_constraints import polymer
                from fglab_core.polymer_protocol import validate_target
                validate_target(document,options)
                value=json.dumps(polymer(frozen_m,frozen_meta));document['settings']['geometry_constraints']=value
                for row in document['properties']:row['settings']['geometry_constraints']=value
                return document
            wizard.request_transform=constraints
            wizard.request_summary_prefix='ПОЛИМЕРНЫЙ РЯД\n'+f"Длины: {', '.join(map(str,schedule[:32]))}{'…' if len(schedule)>32 else ''} · всего {len(schedule)}.\nБлок: {required_block(options['property'])}. Бюджет: {options['max_atoms']} атомов, {options['max_tasks']} запусков ORCA, {options['max_hours']} ч.\n\n"
            def save_template(template):
                if self.app.store.identity!=context['identity']:raise ValueError('Проект изменён.')
                if source:
                    record['template']=copy.deepcopy(template)
                    if getattr(self,'continuation_form',None):self.continuation_form.plan_changed()
                else:
                    self.series_template=copy.deepcopy(template);self.series_form.plan_changed();self.app.autosave_project()
                wizard.close()
                self.status.set('Уровень теории и свойства ряда сохранены.')
            wizard.dialog.final_action_text='Сохранить протокол' if settings_only else 'Запустить ряд'
            wizard.submission_handler=save_template if settings_only else lambda template:self.submit_series(template,options,context)
            wizard.geometry_caption.set('Полимерный ряд · единый протокол для всех длин')
            wizard.render();wizard.show()
        saved=context['cache'].get(key)
        if saved:open_wizard(saved['path'])
        else:self.local({'operation':'build','repeat':context['repeat'],'rule':context['rule'],'n':int(key),'max_atoms':options['max_atoms']},int(key),on_done=open_wizard,show=False)

    def submit_series(self, template, options, context=None):
        from fglab_core.polymer_protocol import validate_target
        validate_target(template,options)
        context=context or {'repeat':self.repeat,'rule':self.rule,'cache':self.cache,'folder':None,'identity':self.app.store.identity}
        if self.app.store.identity!=context['identity']:raise ValueError('Проект изменён. Откройте мастер заново.')
        data = {'repeat': context['repeat'], 'rule': context['rule'], 'template': template, 'series': options, 'settings': template['settings'].copy(), 'source_folder': str(context['folder']) if context['folder'] else None, 'geometries': {}, 'cache_geometries': {}}
        for key, row in context['cache'].items():
            meta = json.loads(Path(row['metadata_file']).read_text())
            if meta['state'] != 'generated':
                data['geometries'][key] = {'file': row['path'], 'metadata': meta}
        if context['folder']:
            from fglab_core.polymer_results import read_points
            for p in read_points(context['folder'])['points']:
                if p.get('geometry_file') and Path(p['geometry_file']).is_file():
                    data['cache_geometries'][str(p['n'])] = p['geometry_file']
                # A manual input is part of the continuation's provenance, not
                # a new edit of the active geometry draft.
                if p.get('input_geometry_file') and p.get('input_metadata',{}).get('state') not in (None,'generated'):
                    path=Path(p['input_geometry_file'])
                    if path.is_file():data['geometries'][str(p['n'])]={'file':str(path),'metadata':p['input_metadata']}
        job = self.app.store.job() / 'input.json'
        atomic_json(job, data)

        def done(reply):
            self.app.single.close()
            self.status.set('Серия ' + reply['id'][:8] + ' передана серверу. Можно закрыть клиент.')
        self.app.launch(['--polymer', str(job)], job, on_submitted=done)

    def refresh_catalog(self):
        if self.folder and not Path(self.folder).is_dir():self.folder=None;self.clear_results()
        self._series_dirty=True
        if self.tabs.currentIndex()==2 and self.result_widget is None:self.safe(self.results_window)
        elif self.tabs.currentIndex()==2:self.result_widget.refresh_sources();self._series_dirty=False

    def show_latest(self):
        from .polymer_results import project_series
        folders=project_series(self.app.store.root)
        if folders:self.open_series(folders[0])

    def open_series(self, folder, results=True):
        from fglab_core.polymer_results import read_points
        self.ensure_ui()
        read_points(folder)
        target=Path(folder)
        if self.folder!=target:self.clear_results()
        self.folder=target
        if results:return self.results_window()

    def document(self):
        if not self.ready:
            return self.saved
        return {'repeat': self.repeat, 'rule': self.rule, 'cache': self.cache, 'archives': self.archives, 'n': self.n.get() if self.ready else self.saved.get('n', '1'), 'folder': str(self.folder) if self.folder else None, 'series_settings': getattr(self, 'series_settings', {}),'series_template':copy.deepcopy(getattr(self,'series_template',{})),'result_selection':self.result_widget.selection_document() if self.result_widget is not None else getattr(self,'_restored_result_selection',{})}

    def restore(self, data):
        self.saved = data or {}
        if not self.ready:
            return
        self.end_continuation();self.clear_results();self.tabs.setCurrentIndex(0);self.pick_role=None
        self.repeat = data.get('repeat')
        self.rule = data.get('rule', {'head':1,'tail':2,'length_a':1.47,'torsion_deg':180.,'branch':'controlled'})
        self.cache = data.get('cache', {})
        self.archives = data.get('archives', [])
        self.folder = Path(data['folder']) if data.get('folder') and (Path(data['folder'])/'polymer-series.json').is_file() else None
        self.series_template=copy.deepcopy(data.get('series_template',{}))
        self.series_settings = data.get('series_settings', {})
        if self._series_form is not None:self._series_form.load_settings(self.series_settings)
        self._restored_result_selection=data.get('result_selection',{})
        self.n.set(str(data.get('n', '1')))
        if not self.app.defer_startup_data('saved-geometry',self.restore_geometry):
            self.restore_geometry()

    def restore_geometry(self):
        if self.n.get() in self.cache:
            self.safe(lambda: self.load_cached(self.n.get()))
        elif self.repeat:
            from geometry_editor.model import Molecule
            self.meta = None
            self.show_geometry(Molecule.from_data(self.repeat));self.highlight_ends()
        else:
            self.current = None
            self.meta = None
            if self.preview.molecule is not None or self.preview.view.document is not None:self.preview.clear()
        self.refresh_geometry_ui()

    def clear(self):
        self._build_epoch += 1
        self.histories = {}
        self.history_meta = {}
        self.restore({})
