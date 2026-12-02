"""Geometry-owned Qt field generation and PES controller."""
from pathlib import Path
import csv,json,shutil,numpy as np
from PySide6.QtCore import Qt,QTimer,QSignalBlocker
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QComboBox,QCheckBox,QGroupBox,QPushButton,QMenu,QProgressBar,QHeaderView
from shiboken6 import isValid
from .qt_state import field
from .record_table import RecordTable
from .analysis_widgets import ResultToolDialog,entry,choice,check,button,label,save_file,open_file
from .selection_controls import options,set_options
from .wizard_widgets import SegmentedChoice
from .message_boxes import MessageBox
from . import molecule_result_studio as studio
from fglab_core.models import HARTREE_V
from fglab_core.memory_budget import load_npz_array
class MolecularFields:
    def setup_fields(self):
        self.field_records=[];self.field_key=None;self.extra_cube=None;self.fields_folder=None;self._field_request=None;self._field_serial=0;self._esp_fields=None;self._field_inventory_pending=False
        self.spin=field('alpha',self);self.orbital=field('',self);self.iso=field('0.03',self);self.rho_iso=field('0.002',self);self.esp_limit=field('0.05',self);self.esp_show=field(False,self);self.field_mode=field('orbital',self);self.field_spacing=field('0.18',self);self.spacing=self.field_spacing;self.field_levels={'orbital':self.iso,'density':self.rho_iso,**{key:field('0.002' if key!='esp' else '0.05',self) for key in ('spin_density','alpha_density','beta_density','esp')}}
        win=ResultToolDialog(self,'Изоповерхности');win.resize(665,555);win.setMinimumSize(570,440);self.field_window=win;win.controller=self.field_controller(win);self._auxiliary.append(win);root=win.root;studio.root_layout(win,root)
        self.field_switch=SegmentedChoice([('orbital','Орбитали'),('property','Прочие свойства')],equal=True)
        for segment in self.field_switch.findChildren(QPushButton):segment.setProperty('resultSegment',True)
        root.addWidget(self.field_switch);self.field_switch.changed.connect(lambda value:(self.field_mode.set(value),self.refresh_fields()))
        self.field_mode.changed.connect(self.field_switch.set_value);row=QHBoxLayout();self.field_choice=QComboBox();self.field_choice.activated.connect(lambda *a:self.select_field());row.addWidget(self.field_choice,1);self.field_shortcuts={}
        for title in ('HOMO','LUMO','SOMO'):b=button(title,lambda k=title:self.select_shortcut(k));b.setMinimumWidth(72);row.addWidget(b);self.field_shortcuts[title]=b
        root.addWidget(studio.wrap(row))
        row=QHBoxLayout();root.addLayout(row)
        self.beta_orbitals=QCheckBox('β-орбитали');self.beta_orbitals.setToolTip('Переключить список орбиталей между α- и β-каналами.')
        self.beta_orbitals.toggled.connect(lambda *_:self.refresh_fields());row.addWidget(self.beta_orbitals);row.addSpacing(7)
        row.addWidget(check('Наносить свойство поверх?',self.esp_show,self.overlay_changed));row.addStretch();self.levels_button=button('Просмотр орбиталей',self.orbitals_window);row.addWidget(self.levels_button)
        self.esp_scale_row=QGroupBox('Свойство поверхности');row=QHBoxLayout(self.esp_scale_row);self.overlay_choice=QComboBox();self.overlay_choice.addItem('ESP');row.addWidget(self.overlay_choice,1);row.addWidget(QLabel('±, Eh/e'));self.overlay_limit=entry(self.esp_limit);self.overlay_limit.setMaximumWidth(100);row.addWidget(self.overlay_limit);root.addWidget(self.esp_scale_row)
        row=QHBoxLayout();root.addLayout(row);self.level_label=QLabel('|ψ|, a₀⁻³ᐟ²');self.level_label.setMinimumWidth(148);row.addWidget(self.level_label);self.level_entry=QLineEdit(self.iso.get());self.level_entry.textEdited.connect(self.edit_level);row.addWidget(self.level_entry,1);row.addWidget(QLabel('Шаг, Å'));self.field_step_entry=entry(self.field_spacing);row.addWidget(self.field_step_entry,1)
        for var in self.field_levels.values():var.changed.connect(lambda *a:self.sync_level())
        row=QHBoxLayout();root.addLayout(row);self.field_status=field('',self);row.addWidget(label(self.field_status),1);more=QPushButton('▾');more.setFixedWidth(34);more.setProperty('resultIcon',True);more.setAccessibleName('Дополнительное построение');more.setToolTip('Открыть команду резервного построения через ORCA.');menu=QMenu(more);menu.addAction('Резервное построение через ORCA',lambda:self._build_field(native=True));more.clicked.connect(lambda:menu.popup(more.mapToGlobal(more.rect().bottomLeft())));row.addWidget(more);self.field_build=button('Построить',self._build_field);studio.primary(self.field_build);row.addWidget(self.field_build)
        self.surface_list=RecordTable(win,[('level','Изозначение'),('spacing','Шаг, Å'),('display','Состояние')],tree=True);self.surface_list.setRootIsDecorated(False);self.surface_list.setIndentation(0);self.surface_list.setMinimumHeight(150);self.surface_list.setAlternatingRowColors(True);self.surface_list.setStyleSheet('QTreeView::item {min-height:29px;padding:0 5px;}');header=self.surface_list.header();header.setStretchLastSection(False);header.setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch);header.setSectionResizeMode(1,QHeaderView.ResizeMode.ResizeToContents);header.setSectionResizeMode(2,QHeaderView.ResizeMode.ResizeToContents);header.setSectionResizeMode(3,QHeaderView.ResizeMode.ResizeToContents);self.surface_list.headerItem().setText(0,'Сохранённые изоповерхности');self.surface_list.itemSelectionChanged.connect(self.surface_actions);self.surface_list.recordActivated.connect(lambda *a:self.draw_saved_surface());root.addWidget(self.surface_list,1);row=QHBoxLayout();root.addLayout(row);row.addStretch();self.surface_delete=button('Удалить',self.delete_saved_surface);row.addWidget(self.surface_delete);self.surface_draw=button('Нарисовать',self.draw_saved_surface);row.addWidget(self.surface_draw);self.local_field_progress=QProgressBar();self.local_field_progress.setRange(0,0);root.addWidget(self.local_field_progress);self.local_field_progress.hide();self.orb_preview=self.preview;self.orb_preview.seamless_surfaces=True;self.density_preview=self.preview;self.refresh_fields();self.overlay_changed();self.refresh_saved_surfaces();studio.apply(win,self.preferences)
    @staticmethod
    def format_number(value):
        try:return f'{float(value):.8g}'
        except (ValueError,TypeError):return '—'

    def edit_level(self,text):
        row=self.field_record()
        if row:self.field_levels[row['mode']].set(text)
    def sync_level(self):
        row=self.field_record()
        if row and self.level_entry.text()!=str(self.field_levels[row['mode']].get()):self.level_entry.setText(str(self.field_levels[row['mode']].get()))
    def select_field(self):
        row=self.field_record()
        if row is None:return
        if self.field_key!=row['key']:self._field_request=None;self.epoch+=1;self.app.client_compute.cancel('molecule-fields')
        self.field_key=row['key'];mode=row['mode'];self.sync_level();self.level_label.setText('|ψ|, a₀⁻³ᐟ²' if mode=='orbital' else '|V|, Eh/e' if mode=='esp' else '|ρ|, e/a₀³')
        if mode=='orbital':self.spin.set(row['spin']);self.orbital.set(str(row['index']))
    def overlay_changed(self):self.esp_scale_row.setVisible(bool(self.esp_show.get()))
    def close_fields(self):
        self._field_request=None;self.cancel_analysis();self.app.client_compute.cancel('molecule-fields');self.local_field_progress.hide();self.preview.clear_surface();self.preview.saved_surface_id=None;self.refresh_saved_surfaces();self.field_window.hide()
    def refresh_saved_surfaces(self,selected=None):
        if not hasattr(self,'surface_list'):return
        from fglab_core.isosurface_store import listing
        old=selected or next(iter(self.surface_list.selected_keys()),None);self.surface_rows={r['id']:r for r in listing(self.app.store.root,self.surface_owner())};block=QSignalBlocker(self.surface_list);self.surface_list.clear()
        for key,row in self.surface_rows.items():
            active=key==getattr(self.preview,'saved_surface_id',None)
            self.surface_list.add_record(key,label=row['label']+(' · ESP' if row['request']['overlay'] else ''),values=(self.format_number(row['request'].get('level')),self.format_number(row['request'].get('spacing')),'● На холсте' if active else ''))
            if active:
                item=self.surface_list.records[key];font=item.font(0);font.setBold(True)
                item.setFont(0,font);item.setFont(3,font)
        if old in self.surface_rows:self.surface_list.select_keys(old)
        del block;self.surface_actions()
    def show_surface_packet(self,packet,request,row):
        from fglab_core.docking import Molecule
        elements,xyz,positive,negative,normals,colors,values=packet;preview=self.orb_preview;preview.show(Molecule(elements,xyz,request['label'],row['directory']),preserve_view=True,retain_drawing=True);preview.front_surface_only=True;preview.surface_scalar=None
        if values is None:
            preview.set_isosurfaces(positive,negative,float(preview.surface_alpha),normals)
            if preview.surface_display!='transparent':
                from .scientific_drawing import apply_surface
                apply_surface(preview)
        else:
            from fglab_core.scalar_colors import rgba
            from fglab_core.isosurface_store import update_style
            from fglab_core.surface_diffusion import smooth
            triangles=np.r_[positive,negative];style=dict(row['style'])
            layer={'triangles':triangles,'values':values,'normals':normals,'style':style,'units':'Eh/e',
                   'probe_key':row['id'],'save_style':lambda style:update_style(row,style)}
            opacity=preview.surface_alpha if preview.surface_display=='transparent' else 1.
            preview.set_colored_surface(triangles,rgba(smooth(triangles,values,style.get('smoothing_a',0)),style,opacity),normals,
                style='wireframe' if preview.surface_display=='wireframe' else 'solid',scalar=layer)
        preview.saved_surface_id=row['id'];self._active_surface_owner=row['owner'];self.refresh_saved_surfaces(row['id']);old=getattr(preview,'drawing_window',None)
        if old is not None and isValid(old):old.refreshed_surface()

    def refresh_fields(self, geometries=None, preferred=None):
        summary = self.summary or {}
        o = summary.get('orbitals', {})
        folder = Path(self.folder) if self.folder else None
        snapshot = folder is not None and (folder / 'wavefunction.json').is_file()
        rows = []
        from fglab_core.frontier import somo_orbitals
        frontier=somo_orbitals(o)
        opened=bool(o.get('open_shell',not o.get('restricted',True)) or frontier)
        orbital_mode=self.field_mode.get()=='orbital'
        beta_available=opened and bool(o.get('beta',{}).get('energies_hartree'))
        self.beta_orbitals.setVisible(orbital_mode and beta_available)
        if not beta_available and self.beta_orbitals.isChecked():
            with QSignalBlocker(self.beta_orbitals):self.beta_orbitals.setChecked(False)
        spin='beta' if beta_available and self.beta_orbitals.isChecked() else 'alpha'
        shortcut=self.field_shortcuts['SOMO'];special='SUMO' if spin=='beta' else 'SOMO'
        shortcut.setText(special)
        shortcut.setToolTip('Свободная β-орбиталь с тем же номером, что и однократно занятая α-орбиталь.' if spin=='beta' else 'Однократно занятая α-орбиталь.')
        self._frontier_keys={}
        if orbital_mode:
            channel=o.get(spin,{})
            energies=channel.get('energies_hartree',[])
            indices=channel.get('indices_0based') or list(range(len(energies)))
            occ=channel.get('occupancies')
            occupied=channel.get('occupied',0)
            flags=[float(q)>1e-8 for q in occ] if occ is not None and len(occ)==len(energies) else [i<occupied for i in indices]
            independent={r['index'] for r in frontier if r['spin']=='alpha'}
            for title,want in (('HOMO',True),('LUMO',False)):
                candidates=[int(i)+1 for i,flag in zip(indices,flags) if flag==want]
                if candidates:self._frontier_keys[title]=(max if want else min)(candidates)
            for i,e,filled in zip(indices,energies,flags):
                i=int(i)+1
                prefix=('α · ' if spin=='alpha' else 'β · ') if opened else ''
                tags=[title for title,target in self._frontier_keys.items() if title!=special and i==target]
                if i in independent and filled==(spin=='alpha'):
                    tags.append(special);self._frontier_keys[special]=i
                label=prefix+str(i)+(' · '+' / '.join(tags) if tags else '')+f' · {e * HARTREE_V:.4f} эВ'
                rows.append({'key':f'orb:{spin}:{i}','mode':'orbital','spin':spin,'index':i,'label':label,'default':'HOMO' in tags})
        elif snapshot:
            rows = [{'key': 'density', 'mode': 'density', 'label': 'Электронная плотность'}]
            if opened:
                rows.extend(({'key': k, 'mode': k, 'label': label} for k, label in [('spin_density', 'Спиновая плотность'), ('alpha_density', 'Плотность α'), ('beta_density', 'Плотность β')]))
            rows.append({'key': 'esp', 'mode': 'esp', 'label': 'Электростатический потенциал · ESP'})
        old = preferred or self.field_key
        self.field_records = rows
        set_options(self.field_choice, [r['label'] for r in rows])
        self.field_build.setEnabled(('normal' if snapshot and rows and (not self._field_inventory_pending) else 'disabled') != 'disabled')
        for title, b in self.field_shortcuts.items():
            b.setEnabled(bool(orbital_mode and (special if title=='SOMO' else title) in self._frontier_keys))
        self.levels_button.setEnabled(('normal' if o else 'disabled') != 'disabled')
        if rows:
            self.field_choice.setCurrentIndex(next((i for i, r in enumerate(rows) if r['key'] == old), next((i for i, r in enumerate(rows) if r.get('default')), 0)))
            self.select_field()
        else:
            self.field_choice.setCurrentIndex(-1)
            self.field_key = None

    def field_record(self):
        i = self.field_choice.currentIndex()
        return self.field_records[i] if 0 <= i < len(self.field_records) else None

    def select_shortcut(self,title):
        target=self._frontier_keys.get(self.field_shortcuts['SOMO'].text() if title=='SOMO' else title)
        index=next((i for i,row in enumerate(self.field_records) if row.get('index')==target and target is not None),None)
        if index is not None:
            self.field_choice.setCurrentIndex(index);self.select_field()

    def build_field(self):
        return self._build_field()

    def _build_field(self, native=False):
        row = self.field_record()
        if row is None or not self.folder:
            return
        try:
            spacing = float(self.field_spacing.get())
            level = float(self.field_levels[row['mode']].get())
            limit = float(self.esp_limit.get())
            import math
            if not all((math.isfinite(v) for v in (spacing, level, limit))) or not 0.08 <= spacing <= 0.5 or level <= 0 or (limit <= 0):
                raise ValueError('Нужны положительные изозначение/шкала ESP и шаг 0.08…0.5 Å.')
            self._field_serial += 1
            request = {**row, 'serial': self._field_serial, 'folder': str(self.folder), 'spacing': spacing, 'level': level, 'overlay': self.esp_show.get(), 'limit': limit, 'native': native}
            self._field_request = request
            self._esp_fields = None
            self.field_status.set('Построение…')
            self.reuse_field(request)
        except (ValueError, OSError) as e:
            MessageBox.warning(self, 'Изоповерхности', str(e))

    def reuse_field(self,request):
        from fglab_core.molecular_grid_reuse import cached_cubes
        self.app.client_compute.cancel('molecule-fields');self.local_field_progress.hide()
        owner=self.surface_owner()
        def checked(result):
            if self._field_request is not request or owner!=self.surface_owner():return
            if result is None:self.dispatch_field(request)
            else:
                self.field_status.set('Построение по сохранённой сетке…')
                self.render_field(result[0],request,esp_override=result[1])
        self.background('Проверка сетки',lambda:cached_cubes(request),checked)

    def dispatch_field(self, request):
        if self._field_request is not request:
            return
        mode = request['mode']
        esp = self._esp_fields
        matching=esp and esp[:2]==(request['folder'],request['spacing']) and esp[3]==request['native'] and Path(esp[2]).is_file()
        if request['native']:
            if (request['overlay'] or mode == 'esp') and not matching:
                self.launch_native_field(request, esp=True)
                return
            if mode == 'esp':
                self.render_field(Path(esp[2]), request)
                return
            if mode in ('orbital', 'density', 'spin_density'):
                self.launch_native_field(request)
                return
        from fglab_core.client_fields import ready
        from fglab_qt.client_field_jobs import start
        if not ready(self.folder):
            self.field_status.set('Подготовка JSON…')
            self.prepare_field_data()
            return
        if (request['overlay'] or mode == 'esp') and not matching:
            start(self, 'esp', request['spacing'], apply=lambda target: self.local_esp_done(target, request))
            return
        if mode == 'esp':
            self.render_field(Path(esp[2]), request)
            return
        local_mode = 'orbital' if mode == 'orbital' else mode if mode in ('alpha_density', 'beta_density') else 'density'
        start(self, local_mode, request['spacing'], request.get('spin'), request.get('index'), apply=lambda target: self.local_field_done(target, request))

    def local_esp_done(self, target, request):
        if self._field_request is not request:
            return
        self._esp_fields = (request['folder'], request['spacing'], str(target), False)
        self.dispatch_field(request)

    def local_field_done(self, target, request):
        if self._field_request is not request:
            return
        mode = request['mode']
        file = Path(target) / ('Ds.cube' if mode == 'spin_density' else 'Dt.cube') if mode in ('density', 'spin_density') else Path(target)
        self.render_field(file, request)

    def launch_native_field(self, request, esp=False):
        directory = self.app.store.job()
        data = {'folder': request['folder'], 'spacing_a': request['spacing'], 'cores': int(self.app.vars['cores'].get()), 'memory_per_core_mb': float(self.app.vars['memory_per_core_mb'].get()), 'memory_gb': float(self.app.vars['memory_gb'].get())}
        kind = 'field-cube'
        if request['mode'] == 'orbital' and (not esp):
            data.update(spin=request['spin'], index=request['index'])
            kind = 'orbital-cube'
        else:
            data['include_esp'] = esp or request['mode'] == 'esp'
        file = directory / 'input.json'
        file.write_text(json.dumps(data), encoding='utf8')
        self.app.launch(['--' + kind, str(file)], file)

    def native_fields(self):
        return self._build_field(native=True)

    def native_density_done(self, folder):
        folder = Path(folder)
        request = self._field_request
        if not request or str(self.folder) != request['folder'] or (not folder.is_relative_to(self.folder)) or (not self.native_field_matches(folder, request)):
            return
        if (folder / 'ESP.cube').is_file():
            self._esp_fields = (request['folder'], request['spacing'], str(folder / 'ESP.cube'), True)
        if request['mode'] in ('orbital', 'alpha_density', 'beta_density'):
            self.dispatch_field(request)
        else:
            self.render_field(folder / {'spin_density': 'Ds.cube', 'esp': 'ESP.cube'}.get(request['mode'], 'Dt.cube'), request)

    def native_orbital_done(self, file):
        if self._field_request and self.folder and Path(file).is_relative_to(self.folder) and self.native_field_matches(file, self._field_request):
            self.render_field(file, self._field_request)

    def render_field(self, file, request, *, esp_override=None):
        from fglab_core.analysis_fields import surface_packet
        from fglab_core.docking import Molecule
        esp = (esp_override or (Path(self._esp_fields[2]) if self._esp_fields else None)) if request['overlay'] and request['mode']!='esp' else None
        owner = self.surface_owner()
        root = self.app.store.root
        alpha = float(self.orb_preview.surface_alpha)
        from fglab_core.surface_colors import COLORS
        style = {**COLORS, 'minimum': -request['limit'], 'maximum': request['limit']}

        def work():
            from fglab_core.isosurface_store import save
            packet = surface_packet(file, request['level'], request['mode'] in ('orbital', 'spin_density', 'esp'), esp, request['limit'], alpha, include_values=True)
            return (packet, save(root, owner, request, packet, style))

        def apply(result):
            if self._field_request is not request or owner != self.surface_owner():
                return
            packet, row = result
            self.show_surface_packet(packet, request, row)
            self.cube = Path(file)
            self.field_status.set('Готово')
            self.fields_folder = Path(file).parent
            self.info.hide()
            self.refresh_saved_surfaces(row['id'])
            self.app.autosave_project()
        self.background('Изоповерхность', work, apply)

    def surface_actions(self):
        state = 'normal' if self.surface_list.selected_keys() else 'disabled'
        self.surface_draw.setEnabled(state != 'disabled')
        self.surface_delete.setEnabled(state != 'disabled')

    def draw_saved_surface(self):
        selected = self.surface_list.selected_keys()
        if not selected:
            return
        from fglab_core.isosurface_store import load
        row = self.surface_rows[selected[0]]
        owner = self.surface_owner()
        self._field_request = None

        def apply(packet):
            if self.surface_owner() == owner and row['id'] in self.surface_rows:
                self.show_surface_packet(packet, row['request'], row)
        self.background('Сохранённая изоповерхность', lambda: load(row), apply)

    def delete_saved_surface(self):
        selected = self.surface_list.selected_keys()
        if not selected:
            return
        from fglab_core.isosurface_store import delete
        key = selected[0]
        delete(self.app.store.root, self.surface_owner(), key)
        if getattr(self.preview, 'saved_surface_id', None) == key:
            self.preview.clear_surface()
            self.preview.saved_surface_id = None
        self.refresh_saved_surfaces()
        self.app.autosave_project()

    def native_field_matches(self, path, request):
        from fglab_core.field_cache import marker
        try:
            stamp = json.loads(marker(path).read_text(encoding='utf8'))['request']
            if stamp['spacing_a_hex'] != float(request['spacing']).hex():
                return False
            if Path(path).suffix == '.cube' and (stamp.get('spin') != request.get('spin') or stamp.get('index') != request.get('index')):
                return False
            return True
        except (OSError, ValueError, KeyError):
            return False

    def prepared_fields_done(self, folder):
        if self.folder != Path(folder):
            return
        request = self._field_request
        from fglab_core.result_discovery import discover
        data = discover(folder)
        if data.get('orbitals'):
            self.summary['orbitals'] = data['orbitals']
        self._field_inventory_pending = False
        self.refresh_fields(preferred=request['key'] if request else None)
        if request is not None and self._field_request is request:
            self.dispatch_field(request)
        else:
            self.field_status.set('Данные готовы')

    def orbital_choices(self):
        self.refresh_fields()

    def molecule(self, xyz=None):
        import numpy as np
        from fglab_core.docking import Molecule
        return Molecule(self.summary['elements'], np.asarray(self.summary['geometry_a'] if xyz is None else xyz), self.summary.get('molecule', 'Результат'), str(self.folder))

    def load_pes_async(self):
        import numpy as np
        from fglab_core.memory_budget import load_npz_array
        folder = self.folder

        def read():
            with np.load(folder / 'pes.npz', allow_pickle=False) as data:
                names = data.files
            result = {key: load_npz_array(folder / 'pes.npz', key) for key in names}
            for key in ('geometry_a', 'energies_hartree', 'coordinate_values'):
                for block in np.nditer(result[key], flags=['external_loop', 'buffered', 'zerosize_ok'], op_flags=['readonly'], buffersize=65536):
                    if not np.isfinite(block).all():
                        raise ValueError('Неконечные данные PES: ' + key)
            return result

        def apply(data):
            n = len(data['coordinate_values'])
            if data['geometry_a'].shape != (n, len(self.summary['elements']), 3) or data['energies_hartree'].shape != (n,):
                raise ValueError('Повреждённый PES.')
            self.pes = data
            set_options(self.point_choice, [str(i) for i in range(n)])
            self.point.set(str(self.summary['pes']['minimum_point']))
            self.draw_pes()
            self.show_pes_point()
        self.background('Загрузка PES', read, apply)

    def draw_pes(self):
        import numpy as np
        from matplotlib.figure import Figure
        from fglab_core.models import HARTREE_KJMOL
        p = self.pes
        e = p['energies_hartree']
        relative = (e - e.min()) * HARTREE_KJMOL
        best = int(np.argmin(e))
        if not hasattr(self, 'pes_figure'):
            self.pes_figure = Figure(figsize=(6, 4))
            self.pes_axes = self.pes_figure.add_subplot(111)
            self.pes_line, = self.pes_axes.plot([], [], 'o-', color='#176e79')
            self.pes_active = self.pes_axes.scatter([], [], s=85, facecolors='none', edgecolors='#df4e4e', linewidths=2, zorder=8)
            self.pes_canvas = self.plot_canvas(self.pes_plot, self.pes_figure)

            def pick(event):
                if self.pes is not None and event.inaxes is self.pes_axes and (event.xdata is not None):
                    self.point.set(str(int(np.argmin(abs(self.pes['coordinate_values'] - event.xdata)))))
                    self.show_pes_point()
            self.pes_canvas.mpl_connect('button_press_event', pick)
        ax = self.pes_axes
        self.pes_line.set_data(p['coordinate_values'], relative)
        self.pes_active.set_offsets(np.empty((0, 2)))
        ax.set(xlabel=self.summary['pes']['coordinate_label'] + ' / ' + self.summary['pes']['coordinate_unit'], ylabel='ΔE от минимума / кДж·моль⁻¹')
        ax.relim()
        ax.autoscale_view()
        self.pes_canvas.draw_idle()
        unit = self.summary['pes']['coordinate_unit']
        self.pes_info.setText(f"Минимум: точка {best}, координата={p['coordinate_values'][best]:.3f} {unit}. Диапазон сеточных энергий: {relative.max():.4f} кДж/моль.")

    def show_pes_point(self):
        if self.pes is None:return
        i=int(self.point.get())
        energies=self.pes['energies_hartree']
        if not 0<=i<len(energies):return
        from fglab_core.models import HARTREE_KJMOL
        x=float(self.pes['coordinate_values'][i])
        self.pes_active.set_offsets([[x,(energies[i]-energies.min())*HARTREE_KJMOL]])
        self.pes_canvas.draw_idle()
        self.pes_caption.setText(f"Точка {i} · {x:.3f} {self.summary['pes']['coordinate_unit']}")
        self.pes_preview.show(self.molecule(self.pes['geometry_a'][i]),preserve_view=True)
        self.pes_preview.set_selection([atom-1 for atom in self.summary['pes']['atoms_1based']])

    def export_geometry(self,pes=False):
        if (self.pes is None if pes else self.preview.molecule is None):return
        file=save_file(parent=self.pes_window if pes else self,defaultextension='.xyz',initialfile='geometry.xyz',filetypes=[('XYZ','*.xyz')])
        if file:
            from fglab_core.docking import write_xyz
            mol=self.molecule(self.pes['geometry_a'][int(self.point.get())]) if pes else self.molecule() if self.summary is not None else self.preview.molecule
            write_xyz(file,mol.elements,mol.xyz,'FGLab postprocessing')

    def export_plot(self, kind):
        figure = getattr(self, kind + '_figure', None)
        if figure:
            file = save_file(defaultextension='.png', initialfile=kind + '.png')
            if file:
                figure.savefig(file, dpi=200)

    def export_pes(self):
        if self.pes is None:
            return
        file = save_file(defaultextension='.csv', initialfile='pes.csv')
        if file:
            shutil.copyfile(self.folder / 'pes.csv', file)

    def prepare_field_data(self):
        directory = self.app.store.job()
        file = directory / 'input.json'
        file.write_text(json.dumps({'folder': str(self.folder), 'cores': 1, 'memory_per_core_mb': float(self.app.vars['memory_per_core_mb'].get()), 'memory_gb': float(self.app.vars['memory_gb'].get())}), encoding='utf8')
        self.app.launch(['--prepare-fields', str(file)], file)
        self.app.status.set('Сервер подготовит JSON из GBW без SCF; построение продолжится автоматически.')

    def load_fields_safe(self, folder):
        return self.native_density_done(folder)
