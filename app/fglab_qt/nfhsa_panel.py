"""Qt NF-HSA controller, with cancellable scene requests tied to the project."""
from pathlib import Path
import copy,hashlib,json,numpy as np
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout,QComboBox,QFileDialog
from .panel_base import ScientificPanel
from .qt_state import field,fields
from .geometry_selector import GeometrySelector
from .selection_controls import bind_options,set_options,options
from .record_table import RecordTable
from .molecule_preview import MoleculePreview
from .message_boxes import MessageBox
from fglab_core.nfhsa_settings import DEFAULTS,validate
from fglab_core.nfhsa_view import STAGES
class NFHSAWorkspace(ScientificPanel):
    presentationChanged=Signal()
    def __init__(self,parent,panel):
        super().__init__(parent,panel.app);self.panel=panel;self.crystal=None;self.disposed=False;self.pending=None;self.token=0;self.future=None;self.cif=field('',self);self.central=field('1',self);self.states={};self.representatives=[];self.sphere_info=field('',self);self.values=fields({k:v if isinstance(v,bool) else str(v) for k,v in DEFAULTS.items()},self);self.density_manifest={}
        for key in ('orca_acceleration','orca_grid','solvation_model'):self.values[key].set(self.app.preferences.get(key,DEFAULTS[key]))
        self.stage=field(STAGES[0],self);self.component=field('Все',self);self.normals=field(False,self);self.geometry=GeometrySelector(self,self.app,self.cif,{'.cif'},self.set_source);self.central_box=bind_options(QComboBox(),self.central,[],self.show_source);self.stage_box=bind_options(QComboBox(),self.stage,STAGES,self.render);self.preview=MoleculePreview(self,self.app);self.preview.seamless_surfaces=True;self.pairs=RecordTable(self,[('status','Статус')],tree=True);self.pairs.setHeaderLabels(['Молекула / образ','Статус']);self.pairs.recordSelected.connect(self.select_pair);self.component_box=bind_options(QComboBox(),self.component,['Все'],self.render);self.ready=True
    def stop_render(self):self.token+=1;self.cancel_local()
    def cancel_view(self):self.stop_render()
    def error(self,error):self.status.set(str(error));MessageBox.warning(self,'NF-HSA',str(error))
    def parameters(self):
        from .nci_dialogs import NFParameters
        return self.panel.studio.dialog('nf_parameters',lambda:NFParameters(self))
    def state_window(self):
        if self.crystal is None:self.error('Выберите CIF.');return
        from .nci_dialogs import StatesDialog
        return self.panel.studio.dialog('nf_states',lambda:StatesDialog(self))
    def load_manifest(self):return self.parameters().tabs.setCurrentIndex(4)
    def open_result(self):
        folder=QFileDialog.getExistingDirectory(self,'Результат NF-HSA')
        if folder:self.panel.load_result(self.app.associate_result(folder))
    def render(self):
        self.presentationChanged.emit()
        if self.summary and not self.selected_pair() and self.stage.get() in ('RDG до фильтрации','RDG после фильтрации','Внутренние HS','Проекция димера'):
            from fglab_core.docking import Molecule
            self.stop_render()
            self.preview.clear_surface()
            self.preview.extra_world_lines=None
            self.preview.show(Molecule(self.summary['central_elements'],self.summary['central_xyz_a'],'NF-HSA',''),preserve_view=True)
            self.status.set('Выберите димер.')
            return
        if self.folder is None or self.summary is None or self.disposed:return
        from fglab_core.nfhsa_view import scene
        folder=self.folder;summary=self.summary;stage=self.stage.get();pair=self.selected_pair();component=None if self.component.get()=='Все' else int(self.component.get());normals=self.normals.get();origin=np.mean(summary['central_xyz_a'],axis=0)
        def apply(packet):
            from fglab_core.docking import Molecule
            from fglab_core.view_layers import sync_layers
            self.preview.show(Molecule(packet['elements'],packet['xyz_a'],'NF-HSA',''),preserve_view=self.preview.molecule is not None,origin=origin)
            if len(packet['triangles']):self.preview.set_colored_surface(packet['triangles'],packet['colors'],normals=packet['normals'],probe=packet['probe'])
            else:self.preview.clear_surface()
            self.preview.extra_world_lines=(packet['lines'],packet['line_colors'],np.full(len(packet['lines']),1.5));sync_layers(self.preview);self.status.set(packet['message'])
        self.background('Подготовка сцены NF-HSA',lambda:scene(folder,summary,stage,pair,component,normals),apply)
    def result_window(self,title,columns,rows,note=''):
        from .energy_windows import window
        return window(self,title,[title for key,title in columns],[[('—' if row.get(key) is None else f'{row[key]:.5g}' if isinstance(row[key],float) else str(row[key])) for key,title in columns] for row in rows],caption=note,compact_table=True)
    def scatter(self):
        from .nci_scatter import show
        return show(self)
    def dispose(self):self.disposed=True;self.shutdown()

    def owned_source(self, file):
        import hashlib
        path = self.app.own_input(file)
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        return next((row['path'] for row in self.app.store.geometries() if row['sha256'] == digest), path)

    def set_source(self, file):
        self.presentationChanged.emit()
        try:
            from fglab_core.crystal import read_crystal
            previous=self.cif.get()
            if previous and Path(previous).is_file() and Path(file).is_file():
                if hashlib.sha256(Path(previous).read_bytes()).digest()!=hashlib.sha256(Path(file).read_bytes()).digest():
                    self.stop_render()
                    self.folder=self.summary=None
                    self.pairs.clear()
                    self.states={}
                    self.density_manifest={}
                    self.stage.set('Сфера контактов')
                    self.component.set('Все')
            self.cif.set(self.owned_source(file))
            self.crystal = read_crystal(self.cif.get())
            self.central_choices()
            self.choose_instance(0)
            self.show_source()
        except Exception as e:
            self.error(e)

    def central_choices(self):
        from fglab_core.crystal import independent_instances
        self.representatives = independent_instances(self.crystal)
        set_options(self.central_box, [f'{s + 1} · {self.crystal.species[s].formula}' for s in range(len(self.representatives))])

    def choose_instance(self, index):
        index = int(index)
        if not 0 <= index < len(self.crystal.instances):
            raise ValueError('Номер молекулы вне ячейки.')
        species = self.crystal.instances[index].species
        self.central.set(options(self.central_box)[species])

    def index(self):
        return self.representatives[int(self.central.get().split('·')[0].strip()) - 1]

    def show_source(self):
        if self.crystal is None:
            return
        self.stop_render()
        from fglab_core.docking import Molecule
        self.preview.clear_surface()
        self.preview.extra_world_lines = None
        m = self.crystal.instances[self.index()]
        self.preview.show(Molecule(self.crystal.species[m.species].elements, m.xyz.copy(), 'NF-HSA', ''))
        self.preview.fit_view()
        self.sphere_info.set(f'Независимых: {len(self.representatives)} · в ячейке: {len(self.crystal.instances)}')

    def show_sphere(self):
        if self.crystal is None:
            self.error('Выберите CIF.')
            return
        try:
            self.stop_render()
            from fglab_core.crystal_geometry import geometry
            radius = float(self.values['nf_radius_a'].get())
            molecule, bonds, groups, members = geometry(self.crystal, self.index(), 'radius', radius=radius, radius_mode='com', return_instances=True)
            self.stage.set('Сфера контактов')
            self.preview.clear_surface()
            self.preview.extra_world_lines = None
            self.preview.show(molecule, bonds=bonds, groups=groups)
            self.preview.visible_instances = members
            self.preview.fit_view()
            self.sphere_info.set(f'В сфере COM: {len(members) - 1} соседей\nДо проверки экранирования')
            self.status.set(f'Сфера COM исходного CIF · R = {radius:g} Å · {len(members) - 1} соседей + центральная молекула; без HS и SCF.')
        except Exception as e:
            self.error(e)

    def settings(self):
        values={key:value.get() for key,value in self.values.items()}
        return validate({**values,'output':self.app.vars['output'].get(),
                         'project_name':self.app.vars['project_name'].get(),
                         'nf_states':copy.deepcopy(self.states),
                         'solvation_model':self.app.preferences.get('solvation_model','cpcm')})

    def start(self, stage='full'):
        if self.values['nf_density_mode'].get()=='cube' and not self.density_manifest:
            self.error('Загрузите манифест CUBE.')
            return
        if self.values['nf_density_mode'].get()=='reuse' and (not self.folder or not self.summary or not self.summary.get('pairs')):
            self.error('Откройте результат с рассчитанными полями.')
            return
        try:
            s = self.settings()
            s['nf_stage'] = stage
            if not self.cif.get() or not Path(self.cif.get()).is_file():
                raise ValueError('Выберите CIF.')
            if s['nf_density_mode'] == 'cube':
                s['density_cubes'] = self.density_manifest
            if s['nf_density_mode'] == 'reuse':
                if self.folder is None:
                    raise ValueError('Сначала откройте готовый NF-HSA результат.')
                s['source_folder'] = str(self.folder)
            central = self.index()
            if s['nf_density_mode'] == 'reuse':
                central = int(self.summary['central'])
                if self.crystal.instances[central].species != self.crystal.instances[self.index()].species:
                    raise ValueError('Выберите независимую молекулу сохранённого результата.')
            data = {'mode': 'nfhsa', 'cif': self.cif.get(), 'central': central, 'settings': s}
            job = self.app.store.job()
            file = job / 'input.json'
            file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')
            self.app.launch(['--intermol', str(file)], file)
            self.status.set('NF-HSA передан серверу. Состояние и лог — в окне сервера.')
            return data
        except Exception as e:
            self.error(e)

    def reproject(self):
        if self.folder is None or not self.summary or (not self.summary.get('pairs')):
            self.error('Сначала откройте NF-HSA с рассчитанными полями.')
            return
        self.values['nf_density_mode'].set('reuse')
        self.start('full')

    def load_result(self, folder, summary, *, restoring=False):
        self.presentationChanged.emit()
        if self.folder != Path(folder):
            self.preview.clear()
        self.folder = Path(folder)
        self.summary = summary
        self.pairs.clear()
        completed = {r['id'] for r in summary.get('pairs', [])}
        for row in summary.get('sphere', []):
            path = self.folder / 'pairs' / row['id']
            if row['id'] not in completed and (path / 'density.json').is_file() and (path / 'fields.npz').is_file():
                summary.setdefault('pairs', []).append({**row, 'folder': 'pairs/' + row['id'], 'density': json.loads((path / 'density.json').read_text())})
        for row in summary.get('sphere', []):
            self.pairs.add_record(key=row['id'], label=row['id'] + f" · {row['distance_a']:.2f} Å", values=('готов' if row['id'] in completed else 'ожидает' if row['retained'] else 'экранирован',))
        for key, value in summary['settings'].items():
            if key in self.values:
                self.values[key].set(value)
        self.states = summary['settings'].get('nf_states', {})
        source = summary.get('source_cif', '')
        snapshot = self.folder / 'source.cif'
        path=str(snapshot) if snapshot.is_file() else source
        if restoring:path=self.cif.get() or path
        self.cif.set(path if restoring else self.owned_source(path))
        try:
            from fglab_core.crystal import read_crystal
            self.crystal = read_crystal(self.cif.get())
            self.central_choices()
            self.choose_instance(summary['central'])
        except (OSError, ValueError):
            self.crystal = None
        self.sphere_counts()
        self.stage.set('Проекция OR' if summary.get('stage') == 'complete' else 'Сфера контактов')
        first = next(iter(completed), None) or next(iter(self.pairs.keys()), None)
        if first:
            self.pairs.select_keys(first)
        self.status.set(' · '.join(summary.get('warnings', [])))
        self.render()

    def sphere_counts(self):
        counts = self.summary.get('screening', {}) if self.summary else {}
        self.sphere_info.set(f"До экранирования: {counts.get('initial', 0)}\nОставлено: {counts.get('retained', 0)} · исключено: {counts.get('excluded', 0)}")

    def selected_pair(self):
        return next(iter(self.pairs.selected_keys()), None)

    def select_pair(self, event=None):
        self.component.set('Все')
        choices = ['Все']
        try:
            data = json.loads((self.folder / 'pairs' / self.selected_pair() / 'components.json').read_text())
            choices += [str(r['id']) for r in data['components']]
        except (OSError, TypeError, ValueError):
            pass
        set_options(self.component_box, choices)
        self.render()

    def contacts(self, per_pair=False):
        if not self.summary:
            return
        r = self.summary.get('comparison', self.summary.get('classical'))
        if r is None:
            return
        if per_pair:
            pair = next((r for r in self.summary.get('pairs', []) if r['id'] == self.selected_pair()), None)
            if not pair or 'projections' not in pair:
                self.status.set('Проекция выбранного димера ещё не рассчитана.')
                return
            r = pair['projections']['main']
        columns = [('contact', 'Контакт'), ('classical_percent', 'Классика, % HS'), ('nci_percent_active', 'NF, % активной'), ('difference_pp', 'Разность, п.п.'), ('nci_percent_total', 'NF, % HS'), ('nci_area_a2', 'По площади, Å²'), ('weighted_integral', 'Взвешенная'), ('weighted_percent', 'Взвеш., %')]
        note = f"Покрытие {r['coverage_percent']:.3f}% · NCI {r['active_area_a2']:.5g} Å² / HS {r['total_area_a2']:.5g} Å². Площадь: OR димеров без удвоения. "
        if r.get('weighted_units'):
            note += 'Взвешенный интеграл: ∫Σq дA, Å²·e/bohr³; знак сохранён. Проценты неопределены при компенсации; не энергия.'
        self.result_window('NF-HSA · ' + (self.selected_pair() if per_pair else 'все димеры') + ' · сравнение контактов', columns, r['contacts'], note)

    def convergence(self):
        if not self.summary:
            return
        rows = [{'variant': name, **row} for name, row in self.summary.get('convergence', {}).items()]
        self.result_window('NF-HSA · чувствительность и сходимость', [('variant', 'Вариант'), ('delta_a', 'δ, Å'), ('subdivisions', 'n'), ('requested_normal_step_a', 'Шаг нормали'), ('coverage_percent', 'Покрытие, %'), ('coverage_difference_pp', 'Δ покрытия, п.п.'), ('weighted_integral', 'Взвешенная')], rows, 'Изменение δ меняет пространственный критерий. Увеличение n и уменьшение шага нормали проверяют интегрирование при фиксированных полях. Сходимость сеток плотности и HS проверяется отдельными расчётами.')

    def cubes(self):
        if self.folder and self.selected_pair():
            self.app.open_path(self.folder / 'pairs' / self.selected_pair())

    def open_folder(self):
        if self.folder:
            self.app.open_path(self.folder)

    def document(self):
        return {'cif': self.cif.get(), 'central': self.central.get(), 'central_instance': self.index() if self.crystal is not None else None, 'settings': {k: v.get() for k, v in self.values.items()}, 'states': self.states, 'density_cubes': self.density_manifest, 'folder': str(self.folder) if self.folder else None, 'stage': self.stage.get(), 'pair': self.selected_pair()}

    def clear(self):
        self.stop_render()
        self.presentationChanged.emit()
        self.folder = self.summary = self.crystal = None
        self.cif.set('')
        self.central.set('1')
        self.states = {}
        self.density_manifest = {}
        self.pairs.clear()
        self.preview.clear()
        self.representatives = []
        set_options(self.central_box, [])
        self.sphere_info.set('')
        for k, v in DEFAULTS.items():
            self.values[k].set(v)
        self.values['cores'].set(self.app.vars['cores'].get())
        self.values['memory_gb'].set(self.app.vars['memory_gb'].get())

    def restore(self, data):
        self.clear()
        if not data:
            return
        self.cif.set(data.get('cif', ''))
        self.central.set(data.get('central', '1'))
        self.states = data.get('states', {})
        self.density_manifest = data.get('density_cubes', {})
        for k, v in data.get('settings', {}).items():
            if k in self.values:
                self.values[k].set(v)
        folder = data.get('folder')
        if folder and (Path(folder) / 'summary.json').is_file():
            try:
                self.load_result(folder, json.loads((Path(folder) / 'summary.json').read_text()),restoring=True)
                self.stage.set(data.get('stage', self.stage.get()))
                self.render()
            except (OSError, ValueError, KeyError):
                pass
        saved_source = data.get('cif', '')
        if saved_source and Path(saved_source).is_file():
            try:
                from fglab_core.crystal import read_crystal
                if self.crystal is None or self.cif.get()!=saved_source:
                    self.cif.set(saved_source)
                    self.crystal=read_crystal(saved_source)
                    self.central_choices()
                index = data.get('central_instance')
                if index is None:
                    index = int(data.get('central', '1').split('·')[0].strip()) - 1
                self.choose_instance(index)
                if self.folder is None:
                    self.show_source()
                else:
                    self.render()
            except (OSError, ValueError, KeyError):
                pass
        for k, v in data.get('settings', {}).items():
            if k in self.values:
                self.values[k].set(v)
        self.states = data.get('states', self.states)
        self.density_manifest = data.get('density_cubes', self.density_manifest)
        if self.summary:
            self.sphere_counts()
        pair = data.get('pair')
        if pair in self.pairs.keys():
            self.pairs.select_keys(pair)
