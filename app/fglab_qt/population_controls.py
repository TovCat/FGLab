from pathlib import Path
import json,numpy as np
from PySide6.QtWidgets import QSizePolicy, QWidget,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QLineEdit,QCheckBox,QPushButton,QGroupBox
from .qt_state import field,fields
from .selection_controls import bind_options,set_options
from .record_table import RecordTable
from .message_boxes import MessageBox
from fglab_core.population_matrix import LABELS,CHARGES,BONDS,AROMATIC
FUKUI_NAMES={'fukui_plus':'f⁺','fukui_minus':'f⁻','fukui_zero':'f⁰','fukui_dual':'Δf'}
class PopulationControls:
    def build_population_controls(self):
        self.analysis_vars=fields({'fukui-condensed':'Löwdin','charges':CHARGES['mulliken'],'bond-orders':BONDS['mayer'],'aromaticity':AROMATIC['homa'],'partition':'Becke · modified CSD','radial':'64','polar':'14','tolerance':'.005','rings':'','mcbo_basis':'original AO','threshold':'.05'},self);self.population_refine=field(True,self);self.population_numbers=field(True,self);self.population_colors=field(True,self);self.population_page=0;self.population_parameters={}
        for domain,choices in [('charges',CHARGES),('bond-orders',BONDS),('aromaticity',AROMATIC),('fukui-condensed',{'lowdin':'Löwdin','mulliken':'Mulliken','hirshfeld':'Hirshfeld · Thakkar','becke':'Becke · modified CSD'})]:
            page=self.domain_pages[domain]
            choice=bind_options(QComboBox(),self.analysis_vars[domain],list(choices.values()),self.population_control_state)
            choice.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
            page.layout().addWidget(choice)
            if domain=='aromaticity':
                from .post_studio import button,caption
                self.ring_mode=field('Авто',self)
                page.layout().addWidget(bind_options(QComboBox(),self.ring_mode,['Авто','Вручную'],self.population_control_state))
                self.ring_entry=QWidget();box=QVBoxLayout(self.ring_entry);box.setContentsMargins(0,0,0,0)
                box.addWidget(caption('Атомы цикла по порядку'));edit=QLineEdit();edit.setPlaceholderText('1 2 3 4 5 6; …')
                edit.textEdited.connect(self.analysis_vars['rings'].set);self.analysis_vars['rings'].changed.connect(edit.setText)
                box.addWidget(edit);page.layout().addWidget(self.ring_entry)
                self.ring_pick=button('Из выбранных атомов',self.population_ring_selection);page.layout().addWidget(self.ring_pick)
                self.ring_auto=button('Найти и показать циклы',self.population_find_rings);page.layout().addWidget(self.ring_auto)
                self.reference_button=button('Эталонные параметры',self.population_reference_window);page.layout().addWidget(self.reference_button)
                self.mcbo_choice=bind_options(QComboBox(),self.analysis_vars['mcbo_basis'],['original AO','Löwdin']);page.layout().addWidget(self.mcbo_choice)
            page.layout().addStretch()
        from .post_studio import section, column, row, button, caption
        from PySide6.QtWidgets import QStackedWidget
        self.atomic_grid,grid=section('Атомное разбиение / квадратура');self.left_col.insertWidget(self.left_col.count()-1,self.atomic_grid)
        grid.addWidget(bind_options(QComboBox(),self.analysis_vars['partition'],['Becke · modified CSD','Hirshfeld · Thakkar']))
        for title,key in [('Радиальные узлы','radial'),('Угловой порядок','polar'),('Допуск суммы, e','tolerance')]:
            line=row();line.addWidget(caption(title),1);edit=QLineEdit(self.analysis_vars[key].get());edit.setFixedWidth(68)
            edit.textEdited.connect(self.analysis_vars[key].set);self.analysis_vars[key].changed.connect(edit.setText);line.addWidget(edit);grid.addLayout(line)
        self.check(grid,'Проверять и уточнять сетку',self.population_refine)
        self.population_result_page=QWidget();body=column(self.population_result_page)
        self.table_stack=QStackedWidget();body.addWidget(self.table_stack,1)
        self.views.addTab(self.population_result_page,'Таблица');self.views.setTabEnabled(self.views.indexOf(self.population_result_page),False)
        atomic=QWidget();self.atomic_table_page=atomic;self.table_stack.addWidget(atomic);col=column(atomic,(7,3,7,5))
        top=row();col.addLayout(top);self.population_scheme=QComboBox();self.population_scheme.setMinimumWidth(0)
        self.population_scheme.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        top.addWidget(self.population_scheme,1);self.population_scheme.activated.connect(lambda *a:self.populate_atomic_table())
        for title,value in [('Числа',self.population_numbers),('Цвета / связи',self.population_colors)]:
            self.check(top,title,value);value.changed.connect(lambda *a:self.draw_atomic_analysis())
        foot=row()
        foot.addWidget(caption('|BO| ≥'));edit=QLineEdit(self.analysis_vars['threshold'].get());edit.setFixedWidth(65)
        edit.textEdited.connect(self.analysis_vars['threshold'].set);edit.returnPressed.connect(self.populate_atomic_table);foot.addWidget(edit)
        self.population_table=RecordTable(atomic);col.addWidget(self.population_table,1)
        self.population_table.recordSelected.connect(lambda *a:self.population_pick())
        self.population_notes=field('',self);note=caption('','subtle');note.setMaximumHeight(47)
        self.population_notes.changed.connect(note.setText);self.population_notes.changed.connect(note.setToolTip);col.addWidget(note)
        col.addLayout(foot);foot.addStretch(1);self.population_page_label=caption()
        for title,fn in [('‹',lambda:self.population_turn(-1)),('›',lambda:self.population_turn(1))]:
            foot.addWidget(button(title,fn))
            if title=='‹':foot.addWidget(self.population_page_label)
        foot.addWidget(button('3D',lambda:self.views.setCurrentWidget(self.geometry_page)))
        self.topology_table_page=QWidget();cp=column(self.topology_table_page,(7,3,7,5));self.table_stack.addWidget(self.topology_table_page)
        self.topology_table=RecordTable(self.topology_table_page,[('id','№'),('kind','Тип'),('rho','ρ, e/bohr³'),('lap','∇²ρ, e/bohr⁵'),('gradient','|∇ρ|, a.u.')])
        cp.addWidget(self.topology_table,1);self.topology_table.recordSelected.connect(lambda keys:self.select_cp(keys))
        note=caption('','subtle');self.topology_note.changed.connect(note.setText);cp.addWidget(note)
        cp.addWidget(button('Список CP и видимость',self.show_cp_list))

    def population_control_state(self):
        if not hasattr(self,'atomic_grid') or self._binding:return
        domain=self.domain();method=self.analysis_method() if domain in LABELS else None
        self.atomic_grid.setVisible(method in ('becke','hirshfeld','fuzzy','pdi','flu'))
        self.mcbo_choice.setVisible(method in ('mcbo','av1245'))
        self.reference_button.setVisible(method in ('homa','flu'))
        self.ring_entry.setVisible(domain=='aromaticity' and self.ring_mode.get()=='Вручную')
        self.ring_pick.setVisible(domain=='aromaticity' and self.ring_mode.get()=='Вручную')
        self.fit_recipe_page();self.update_gate()

    def population_reference_window(self):
        from .post_dialogs import AromaticReferences
        return self.open_dialog(AromaticReferences(self))

    def population_key(self):
        value = self.population_scheme.currentText()
        return next((k for k, v in FUKUI_NAMES.items() if v == value), value)

    def analysis_method(self):
        domain = self.domain()
        options = {'charges': CHARGES, 'bond-orders': BONDS, 'aromaticity': AROMATIC, 'fukui-condensed': {'lowdin': 'Löwdin', 'mulliken': 'Mulliken', 'hirshfeld': 'Hirshfeld · Thakkar', 'becke': 'Becke · modified CSD'}}[domain]
        return next((k for k, v in options.items() if v == self.analysis_vars[domain].get()))

    def population_ring_selection(self):
        if self.source_molecule is None:return
        if self.summary and not self._sampling_preview and not self.result_matches(self.summary):
            self.status.set('Сначала выберите атомы исходной геометрии.');return
        self.ring_mode.set('Вручную')
        self.analysis_vars['rings'].set(' '.join(str(i+1) for i in self.preview.selected))
        self.population_control_state()

    def population_find_rings(self):
        if self.source_molecule is None:return
        self.ring_mode.set('Вручную');self.analysis_vars['rings'].set(self.auto_rings());self.population_control_state()
        if not self.analysis_vars['rings'].get():MessageBox.information(self,'Циклы','В геометрии нет замкнутых циклов.')

    def auto_rings(self):
        from rdkit import Chem
        mol = Chem.RWMol()
        for e in self.source_molecule.elements:
            mol.AddAtom(Chem.Atom(e))
        for a, b in self.source_bonds:
            mol.AddBond(int(a), int(b), Chem.BondType.SINGLE)
        rings = list(Chem.GetSymmSSSR(mol))
        return '; '.join(' '.join(str(i+1) for i in ring) for ring in rings)

    def population_request(self):
        from fglab_core.aromaticity import ring_indices,homa
        domain=self.domain();method=self.analysis_method();geo=domain=='aromaticity' and method=='homa'
        settings={**self.population_parameters,'analysis_method':method}
        partition='hirshfeld' if self.analysis_vars['partition'].get().startswith('Hirshfeld') else 'becke'
        settings['atomic_partition']=partition
        if method in ('becke','hirshfeld','fuzzy','pdi','flu'):
            radial=int(self.analysis_vars['radial'].get());polar=int(self.analysis_vars['polar'].get())
            tol=float(self.analysis_vars['tolerance'].get().replace(',','.'))
            if radial<8 or polar<4 or not np.isfinite(tol) or tol<=0:raise ValueError("Квадратура: радиальных узлов ≥8, угловой порядок ≥4, допуск >0.")
            settings.update(population_radial=radial,population_polar=polar,population_tolerance=tol,
                            population_refine=self.population_refine.get())
        if domain=='aromaticity':
            text=self.analysis_vars['rings'].get() if self.ring_mode.get()=='Вручную' else self.cached_rings()
            rings=ring_indices(text,len(self.source_molecule.elements),self.source_bonds)
            settings.update(rings=text,ring_mode=self.ring_mode.get(),mcbo_basis='lowdin' if self.analysis_vars['mcbo_basis'].get()=='Löwdin' else 'ao')
            if method=='pdi' and any(len(r)!=6 for r in rings):raise ValueError('PDI определён для шестичленного цикла.')
            if method=='av1245' and any(len(r)<5 for r in rings):raise ValueError('AV1245 требует ≥5 центров.')
            if method=='flu' and partition!='becke':raise ValueError('Встроенные эталоны FLU требуют Becke modified CSD.')
            if method in ('pdi','flu') and (self.wave_profile or {}).get('closed') is False:
                raise ValueError('PDI / FLU доступны для замкнутой оболочки.')
            if geo:
                for ring in rings:homa(self.source_molecule.elements,self.source_molecule.xyz,ring,settings.get('homa_parameters'))
        if domain in ('charges','fukui-condensed') and method!='native' and (self.wave_profile or {}).get('all_electron') is False:
            raise ValueError('Для атомных зарядов с ECP нужны эффективные заряды ядер.')
        return {'domain':domain,'field':domain,'folder':None if geo else str(self.wave_folder),'settings':settings}

    def cached_rings(self):
        if getattr(self,'_ring_key',None)!=self.source_key:
            self._ring_data=self.auto_rings();self._ring_key=self.source_key
        return self._ring_data

    def show_atomic_analysis(self):
        options = list(self.packet.get('fukui', self.packet.get('charges', self.packet.get('bond_orders', {})))) or [self.packet['method']]
        if 'mayer_valences' in self.packet:
            options.append('Валентности Mayer')
        if any(('localization_e' in q for q in self.packet.get('bond_orders', {}).values())):
            options.append('Локализация LI')
        if 'fukui' in self.packet:
            options = [FUKUI_NAMES.get(k, k) for k in options]
        set_options(self.population_scheme, options)
        self.population_scheme.setCurrentIndex(0)
        self.table_stack.setCurrentWidget(self.atomic_table_page)
        self.population_page = 0
        self.populate_atomic_table()
        self.views.setTabEnabled(self.views.indexOf(self.population_result_page),True)
        self.views.setCurrentWidget(self.population_result_page)

    def population_turn(self, delta):
        self.population_page = max(0, self.population_page + delta)
        self.populate_atomic_table(reset=False)

    def populate_atomic_table(self, reset=True):
        if self._sampling_preview or not self.summary or self.summary['mode'] not in LABELS:
            return
        if reset:
            self.population_page = 0
        packet = self.packet
        key = self.population_key()
        rows = []
        ids = []
        if 'fukui' in packet:
            cols = ('Атом', 'Элемент', 'f⁺', 'f⁻', 'f⁰', 'Δf')
            keys = ('fukui_plus', 'fukui_minus', 'fukui_zero', 'fukui_dual')
            for i, e in enumerate(packet['elements']):
                rows.append((i + 1, e, *[f"{packet['fukui'][k][i]:+.6f}" for k in keys]))
                ids.append([i])
            note = 'Fukui · ' + packet['method'] + ' · ' + '; '.join(('Σ ' + FUKUI_NAMES[k] + ' = ' + f"{packet['sums'][k]:.7g}" for k in FUKUI_NAMES))
        elif key in ('Валентности Mayer', 'Локализация LI'):
            if key == 'Валентности Mayer':
                q = packet['mayer_valences']
                cols = ('Атом', 'Элемент', 'Полная валентность', 'Свободная валентность')
                values = zip(q['total'], q['free'])
            else:
                q = next((q for q in packet['bond_orders'].values() if 'localization_e' in q))
                cols = ('Атом', 'Элемент', 'LI, e', 'Популяция, e')
                values = zip(q['localization_e'], q['populations_e'])
            for i, (v, w) in enumerate(values):
                rows.append((i + 1, packet['elements'][i], f'{v:.6f}', f'{w:.6f}'))
                ids.append([i])
            note = 'Свойства атомов из той же матрицы / квадратуры.'
        elif 'charges' in packet:
            cols = ('Атом', 'Элемент', 'Заряд, e', 'Популяция, e')
            q = packet['charges'][key]
            for i, (element, value) in enumerate(zip(packet['elements'], q['charges_e'])):
                rows.append((i + 1, element, f'{value:+.6f}', f"{q['populations_e'][i]:.6f}" if 'populations_e' in q else '—'))
                ids.append([i])
            note = f"Σq = {sum(q['charges_e']):+.8f} e"
        elif 'bond_orders' in packet:
            cols = ('Атом 1', 'Атом 2', 'Расстояние, Å', 'BO / DI', 'α', 'β')
            q = packet['bond_orders'][key]
            a = np.asarray(q['matrix'])
            xyz = np.asarray(packet['geometry_a'])
            try:
                threshold = max(0, float(self.analysis_vars['threshold'].get()))
            except ValueError:
                threshold = 0.05
            for i in range(len(a)):
                for j in range(i + 1, len(a)):
                    if abs(a[i, j]) < threshold:
                        continue
                    rows.append((i + 1, j + 1, f'{np.linalg.norm(xyz[i] - xyz[j]):.5f}', f'{a[i, j]:.6f}', f"{q['alpha'][i][j]:.6f}" if 'alpha' in q else '—', f"{q['beta'][i][j]:.6f}" if 'beta' in q else '—'))
                    ids.append([i, j])
            note = 'Порог влияет только на таблицу / показ; CSV сохраняет полную матрицу.'
        else:
            cols = ('Цикл', 'Индекс', 'Значение', 'Дополнительно')
            note = ''
            for item in packet['rings']:
                rows.append(('–'.join(map(str, item['atoms'])), item['method'], f"{item['value']:.8g}", 'normalized ' + f"{item['normalized']:.6g}" if 'normalized' in item else 'AVmin ' + f"{item['AVmin']:.6g}" if 'AVmin' in item else 'RMS плоскости ' + f"{item.get('planarity_rms_a', 0):.5g} Å"))
                ids.append([i - 1 for i in item['atoms']])
        self.atomic_rows = rows
        self.atomic_ids = ids
        self.population_page = min(self.population_page, max(0, (len(rows) - 1) // 100))
        self.population_table.set_columns(cols)
        self.population_table.clear()
        start = self.population_page * 100
        for i, row in enumerate(rows[start:start + 100], start):
            self.population_table.add_record(key=str(i), values=row)
        self.population_page_label.setText(f'{(start + 1 if rows else 0)}–{min(start + 100, len(rows))} / {len(rows)}')
        self.population_notes.set(note + '\n' + ' '.join(packet.get('warnings', [])) + '\n' + ('doi:10.1021/ja00326a036 · doi:10.1021/jp046577a' if 'fukui' in packet else str(packet.get('references', {}).get(packet['method'], 'Multiwfn §§3.9 / 3.11 / 3.18 / 3.28'))))
        self.draw_atomic_analysis()

    def population_pick(self):
        if self._sampling_preview:return
        selected = self.population_table.selected_keys()
        self.preview.set_selection(self.atomic_ids[int(selected[0])] if selected else [])

    def draw_atomic_analysis(self):
        if self._sampling_preview or not self.summary or self.summary['mode'] not in LABELS:
            return
        from fglab_core.scalar_colors import rgba
        from fglab_core.view_layers import sync_layers
        self.preview.atom_colors = None
        self.preview.extra_world_labels = []
        self.preview.vector_mesh = None
        key = self.population_key()
        p = self.packet
        xyz = np.asarray(p['geometry_a'])
        if 'fukui' in p and key in p['fukui']:
            q = np.asarray(p['fukui'][key])
            limit = max(float(np.max(abs(q))), 1e-06)
            if self.population_colors.get():
                self.preview.atom_colors = rgba(q, {'negative': '#124acb', 'neutral': '#ffffff', 'positive': '#dc2929', 'minimum': -limit, 'maximum': limit}, 1.0)
            if self.population_numbers.get():
                self.preview.extra_world_labels = [(point, f'{value:+.3f}', '#176e79') for point, value in zip(xyz, q)]
        elif 'charges' in p and key in p['charges']:
            q = np.asarray(p['charges'][key]['charges_e'])
            limit = max(float(np.max(abs(q))), 1e-06)
            if self.population_colors.get():
                self.preview.atom_colors = rgba(q, {'negative': '#124acb', 'neutral': '#ffffff', 'positive': '#dc2929', 'minimum': -limit, 'maximum': limit}, 1.0)
            if self.population_numbers.get():
                self.preview.extra_world_labels = [(point, f'{value:+.3f}', '#176e79') for point, value in zip(xyz, q)]
        elif 'bond_orders' in p and key in p['bond_orders'] and self.population_colors.get():
            from fglab_core.render_mesh import cylinder_mesh
            pairs = [ids for ids in getattr(self, 'atomic_ids', [])]
            values = [p['bond_orders'][key]['matrix'][i][j] for i, j in pairs]
            if pairs:
                colors = np.array([[0.15, 0.45, 0.8, 1.0] if v >= 0 else [0.85, 0.25, 0.2, 1.0] for v in values])
                self.preview.vector_mesh = cylinder_mesh(xyz[pairs] - self.preview.origin, np.full(len(pairs), 0.08), colors)
        self.preview.refresh_appearance()
        sync_layers(self.preview)
