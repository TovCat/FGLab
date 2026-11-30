"""Native Qt Intermol controller, preserving the NCI v3 workflows and data."""
from pathlib import Path
import json,copy,uuid
import numpy as np
from PySide6.QtCore import Signal,QSignalBlocker
from PySide6.QtWidgets import QWidget,QVBoxLayout,QStackedWidget,QComboBox,QFileDialog,QLabel
from shiboken6 import isValid
from .panel_base import ScientificPanel
from .qt_state import field,fields
from .molecule_preview import MoleculePreview
from .record_table import RecordTable
from .geometry_selector import GeometrySelector,MOLECULE_FORMATS,import_external_file
from .selection_controls import set_options,options
from .message_boxes import MessageBox
from .dimer_picker import DimerPicker
from .ui_metrics import measured
from .workers import LatestWorker
class IntermolecularPanel(DimerPicker,ScientificPanel):
    presentationChanged=Signal()
    poseChanged=Signal()
    def __init__(self,parent,services):
        super().__init__(parent,services);self.a=self.b=self.crystal=None;self.contact_pairs=[];self.dimer_folder=None;self.drag_origin=None;self.pose_pending=None;self.dimer_cif=field('',self);self.dimer_crystal=None;self.dimer_rows={};self.dimer_summary=None;self.dimer_dialogs={};self.cif=field('',self);self.defaults={'functional':'b3lyp','basis':'6-31g(d,p)','engine':'occ','model':'CE-B3LYP','cutoff_a':4.,'framework_workers':0,'hirshfeld_step_a':.2,'central':1,'dimer_multiplicity':1,'esp_functional':'hf','esp_basis':'def2-svp','esp_charge':0,'esp_multiplicity':1};self.values=fields({k:str(v) for k,v in self.defaults.items()},self);self.defaults={k:v.get() for k,v in self.values.items()};self.restoring=False
        self._dimer_cache=None
        self.dimer_reader=LatestWorker(self);self.dimer_reader.ready.connect(self.bind_dimer_catalog)
        self.hs_reader=LatestWorker(self);self.hs_reader.ready.connect(self.bind_hs_crystal)
        for reader in (self.dimer_reader,self.hs_reader):
            reader.failed.connect(lambda error:MessageBox.warning(self,'CIF кристалла',str(error)))
        self.values['model'].changed.connect(self.apply_model)
        for key in ('functional','basis'):self.values[key].changed.connect(self.edited_theory)
        self.atomic_basis=field('def2-svp',self);self.cp=field(False,self);self.pose=fields({key:'4' if key=='z' else '0' for key in ('x','y','z','rx','ry','rz')},self);self.pose_a=fields({key:'0' for key in self.pose},self);self.active_molecule=field('B',self);self.pose_entries={};self.molecule_sources={slot:field('',self) for slot in ('A','B')};self.book=QStackedWidget();QVBoxLayout(self).addWidget(self.book);self.dimer=QWidget();self.surface=QWidget();QVBoxLayout(self.surface);self.nfhsa_page=QWidget();QVBoxLayout(self.nfhsa_page)
        for page in (self.dimer,self.surface,self.nfhsa_page):self.book.addWidget(page)
        self.framework=self.results=self.surface;self.initialize_picker();self.charges=fields({key:str(value) for key,value in {'charge_a':0,'mult_a':1,'charge_b':0,'mult_b':1}.items()},self);self.preview=MoleculePreview(self.dimer,services,compact_toolbar=False);self.preview.selection_labels=False;self.preview.set_picking(True);self.preview.on_pick=self.pick_molecule;self.preview.on_rotate=self.rotate_selected;self.preview.on_view_key=self.dimer_key;self.preview.information_provider=self.dimer_information
        from .hirshfeld_panel import HirshfeldWorkspace
        from .nfhsa_panel import NFHSAWorkspace
        self.workspace=HirshfeldWorkspace(self.surface,self);self.surface.layout().addWidget(self.workspace);self.nfhsa=NFHSAWorkspace(self.nfhsa_page,self);self.nfhsa_page.layout().addWidget(self.nfhsa);self.result_folders=[];self.result_preview=self.workspace.preview;self.figure=None;self.book.currentChanged.connect(self.active_workspace)
        from .nci_studio import IntermolStudio
        self.studio=IntermolStudio(self);self.ready=True
    def active_workspace(self,*unused):
        if self.book.currentWidget() is self.dimer:self.folder=self.dimer_folder;self.result_preview=self.preview;self.figure=None
        elif self.book.currentWidget() is self.nfhsa_page:self.folder=self.nfhsa.folder;self.result_preview=self.nfhsa.preview;self.figure=None
        else:self.folder=self.workspace.folder;self.result_preview=self.workspace.preview
    def states_window(self):
        from .nci_dialogs import DimerStates
        return self.studio.dialog('dimer_states',lambda:DimerStates(self))
    def method_window(self):
        from .nci_dialogs import DimerMethod
        return self.studio.dialog('dimer_method',lambda:DimerMethod(self))
    def choose_molecule(self,slot):return import_external_file(self.app,MOLECULE_FORMATS,lambda path:self.load_molecule_path(slot,path))
    def choose_crystal(self,target='dimer'):return import_external_file(self.app,{'.cif'},lambda path:self.load_crystal_path(path,target))
    def open_result(self):
        folder=QFileDialog.getExistingDirectory(self,'Результат')
        if folder:self.load_result(self.app.associate_result(folder))
    def load(self,folder):return self.load_result(folder)
    def show_view(self,key):self.book.setCurrentWidget(self.dimer if key=='dimer' else self.nfhsa_page if key=='nfhsa' else self.surface);self.active_workspace()
    def refresh_graphics(self):
        for preview in (self.preview,self.workspace.preview,self.nfhsa.preview):preview.refresh_appearance()
    def cancel_local(self):
        super().cancel_local()
        self.dimer_reader.cancel();self.hs_reader.cancel()
        if hasattr(self,'nfhsa'):self.nfhsa.cancel_view()
    def idle(self):return super().idle() and self.dimer_reader.idle() and self.hs_reader.idle() and (not hasattr(self,'nfhsa') or self.nfhsa.idle())
    def shutdown(self):
        if hasattr(self,'nfhsa'):self.nfhsa.shutdown()
        super().shutdown()

    def apply_model(self, *args):
        if self.restoring:
            return
        preset = {'CE-B3LYP': ('b3lyp', '6-31g(d,p)'), 'CE-HF': ('hf', '3-21g')}.get(self.values['model'].get())
        if preset:
            self.restoring = True
            try:
                for key, value in zip(('functional', 'basis'), preset):
                    self.values[key].set(value)
            finally:
                self.restoring = False

    def edited_theory(self, *args):
        if self.restoring:
            return
        self.values['model'].set('Custom')

    def load_molecule_path(self, slot, file):
        self.load_independent_source(slot, file)

    def load_crystal_path(self, file, target='dimer'):
        if target=='dimer':
            self.set_dimer_mode('crystal')
            if self.dimer_cif.get()!=str(file) or not self._dimer_cache or self._dimer_cache[0][1]!=str(file):
                # Remove the old geometry immediately, so it cannot be submitted under the new source.
                self.dimer_list.clear();self.dimer_rows={};self._selected_dimer=None;self.dimer_crystal=None
                self.a=self.b=None;self.dimer_summary=self.dimer_folder=None
                self.preview.clear()
            self.dimer_cif.set(str(file));self.book.setCurrentWidget(self.dimer)
            self.refresh_contacts()
            return
        from .dimer_catalog import crystal_input
        store=self.app.store;source=str(file)
        self.cif.set(source);self.book.setCurrentWidget(self.surface)
        self.hs_reader.submit(lambda cancel:(store.identity,source,*crystal_input(store,source,cancel)))

    def bind_hs_crystal(self,value):
        identity,source,path,crystal=value
        if self.app.store.identity!=identity or source!=self.cif.get():return
        self.cif.set(path);self.crystal=crystal;self.workspace.set_crystal()

    def refresh_contacts(self,select_first=True,selection_key=None):
        source=self.dimer_cif.get()
        if not source:return
        from .dimer_catalog import crystal_dimers
        store=self.app.store;previous=self._dimer_cache
        try:radius=float(self.values['cutoff_a'].get())
        except ValueError as error:MessageBox.warning(self,'Димеры кристалла',str(error));return
        self.dimer_reader.submit(lambda cancel:(store.identity,source,select_first,selection_key,
                                               *crystal_dimers(store,source,radius,previous,cancel)))

    @measured('qt_data_operation','dimer.publish')
    def bind_dimer_catalog(self,value):
        identity,source,select_first,selection_key,cache,rows=value
        if self.app.store.identity!=identity or self.dimer_cif.get()!=source:return
        self._dimer_cache=cache
        self.dimer_cif.set(cache[0][1]);self.dimer_crystal=cache[2];self.contact_pairs=cache[4]
        self.dimer_rows={key:payload for key,label,value,payload in rows}
        self._selected_dimer=None;tree=self.dimer_list
        tree.setUpdatesEnabled(False)
        try:
            with QSignalBlocker(tree):
                tree.clear()
                for key,label,value,payload in rows:
                    tree.add_record(key=key,label=label,values=(value,))
                    tree.records[key].setToolTip(0,label)
                if self._dimer_kind=='crystal' and selection_key in tree.records:
                    self._selected_dimer=selection_key
                    tree.select_keys(selection_key)
                    tree.scrollToItem(tree.records[selection_key])
        finally:tree.setUpdatesEnabled(True)
        self.presentationChanged.emit()
        if select_first and self._dimer_kind=='crystal' and rows:
            tree.select_keys(rows[0][0])

    def select_contact(self, event=None):
        if self._dimer_kind != 'crystal':
            return
        selected = self.dimer_list.selected_keys()
        if not selected:
            return
        key = selected[0]
        if key == getattr(self, '_selected_dimer', None):
            return
        row = self.dimer_rows.get(key)
        if row is None:
            return
        self._selected_dimer = key
        if self.pose_pending is not None:
            self.scheduler.cancel(self.pose_pending)
            self.pose_pending = None
        if 'folder' in row:
            # The result reader repopulates the same QTreeWidget. Never
            # replace its native items inside a selection signal.
            identity=self.app.store.identity
            folder=row['folder']
            def open_selected():
                if (identity==self.app.store.identity and self._dimer_kind=='crystal'
                        and self.dimer_list.selected_keys()==(key,)
                        and self.dimer_rows.get(key) is row):
                    self.load_result(folder)
            self.scheduler.call_later(0,open_selected)
            return
        import numpy as np
        from fglab_core.docking import Molecule
        p = row['pair']
        c = self.dimer_crystal
        self.a = Molecule(c.species[p['species_i']].elements, np.array(p['xyz_a']), 'CIF A', self.dimer_cif.get())
        self.b = Molecule(c.species[p['species_j']].elements, np.array(p['xyz_b']), 'CIF B', self.dimer_cif.get())
        offset = self.b.xyz.mean(axis=0) - self.a.xyz.mean(axis=0)
        for key, value in zip(('x', 'y', 'z'), offset):
            self.pose[key].set(f'{value:.12g}')
        for var in self.pose_a.values():
            var.set('0')
        for key in ('rx', 'ry', 'rz'):
            self.pose[key].set('0')
        self.dimer_summary = None
        self.dimer_folder = None
        self.folder = None
        self.preview_pose()
        self.preview.fit_view()

    def active_pose(self):
        return self.pose_a if self.active_molecule.get() == 'A' else self.pose

    def select_molecule(self, slot=None):
        if slot is not None:
            self.active_molecule.set(slot)
        self.select_preview_molecule()

    def dimer_information(self):
        from fglab_qt.energy_windows import window
        from fglab_core.energy_exports import COMPONENTS
        import numpy as np
        if self.dimer_summary is None:
            MessageBox.information(self, 'Информация · Димер', 'Для текущего димера расчёт ещё не выполнен.')
            return
        a, b = self.transformed()
        summary = self.dimer_summary
        if not np.allclose(a, summary['a']['xyz_a'], atol=1e-07) or not np.allclose(b, summary['b']['xyz_a'], atol=1e-07):
            MessageBox.information(self, 'Информация · Димер', 'Положение изменено после расчёта. Для текущей геометрии нужно выполнить новый расчёт.')
            return
        if any((self.charges['charge_' + slot].get() != str(summary[slot].get('charge', 0)) or self.charges['mult_' + slot].get() != str(summary[slot].get('multiplicity', 1)) for slot in ('a', 'b'))):
            MessageBox.information(self, 'Информация · Димер', 'Электронное состояние изменено после расчёта.')
            return
        rows = [[name, summary['result'].get(key)] for name, key in [*list(COMPONENTS.items())[1:], list(COMPONENTS.items())[0]]]
        return window(self, 'Информация · Энергия димера', ['Компонента', 'Энергия, кДж/моль'], rows, caption='Сохранённый расчёт · ' + str(summary.get('settings', {}).get('model', '')) + ' · ' + str(summary.get('settings', {}).get('functional', '')) + '/' + str(summary.get('settings', {}).get('basis', '')) + ' · ' + str(self.dimer_folder))

    def select_preview_molecule(self):
        if self.a is None or self.b is None:
            return
        na = len(self.a.xyz)
        self.preview.set_selection(range(na) if self.active_molecule.get() == 'A' else range(na, na + len(self.b.xyz)))

    def pick_molecule(self, index):
        self.select_molecule('A' if index < len(self.a.xyz) else 'B')

    def dimer_key(self, key):
        if key in ('tab', 9):
            self.select_molecule('A' if self.active_molecule.get() == 'B' else 'B')
            return True
        return False

    def part_pose(self, slot):
        import numpy as np
        from scipy.spatial.transform import Rotation
        values = self.pose_a if slot == 'A' else self.pose
        result = np.eye(4)
        result[:3, :3] = Rotation.from_euler('xyz', [float(values[k].get()) for k in ('rx', 'ry', 'rz')], degrees=True).as_matrix()
        result[:3, 3] = [float(values[k].get()) for k in ('x', 'y', 'z')]
        if not np.isfinite(result).all():
            raise ValueError('Некорректное положение молекулы.')
        return result

    def transformed(self):
        import numpy as np
        from scipy.spatial.transform import Rotation
        if self.a is None or self.b is None:
            raise ValueError('Откройте обе молекулы A и B.')
        pa, pb = (self.part_pose('A'), self.part_pose('B'))
        a = (self.a.xyz - self.a.xyz.mean(axis=0)) @ pa[:3, :3].T + pa[:3, 3]
        b = (self.b.xyz - self.b.xyz.mean(axis=0)) @ pb[:3, :3].T + pb[:3, 3]
        if not np.isfinite(a).all() or not np.isfinite(b).all():
            raise ValueError('Некорректная геометрия.')
        return (a, b)

    def nudge(self, key, direction):
        try:
            self.active_pose()[key].set(str(float(self.active_pose()[key].get()) + direction * (10 if key.startswith('r') else 0.25)))
            self.preview_pose()
        except ValueError:
            pass

    def preview_pose(self):
        try:
            return self._update_pose_preview()
        finally:
            self.poseChanged.emit()

    def _update_pose_preview(self):
        for slot in ('A', 'B'):
            molecule = getattr(self, slot.lower())
            self.molecule_sources[slot].set(molecule.source if molecule else '')
        if self.a is None or self.b is None:
            return
        try:
            import numpy as np
            from fglab_core.docking import Molecule
            a, b = self.transformed()
            from fglab_core.docking import find_bonds
            from scipy.spatial.transform import Rotation
            cached = getattr(self, '_preview_bonds', None)
            if cached is None or cached[0] is not self.a or cached[1] is not self.b:
                self._preview_bonds = (self.a, self.b, find_bonds(self.a.elements, self.a.xyz), find_bonds(self.b.elements, self.b.xyz))
            ba, bb = self._preview_bonds[2:]
            bonds = np.vstack([ba, bb + len(a)])
            pa, pb = (self.part_pose('A'), self.part_pose('B'))
            parts = [(self.a.elements, self.a.xyz - self.a.xyz.mean(axis=0), ba, pa), (self.b.elements, self.b.xyz - self.b.xyz.mean(axis=0), bb, pb)]
            self.preview.show(Molecule(self.a.elements + self.b.elements, np.vstack([a, b]), 'Димер', ''), preserve_view=True, bonds=bonds, origin=np.zeros(3), parts=parts, groups={'A': range(len(a)), 'B': range(len(a), len(a) + len(b))})
            self.preview.on_drag = self.drag_gl
            self.select_preview_molecule()
        except Exception as error:
            MessageBox.warning(self, 'Положение', str(error))

    def drag_gl(self, dx, dy):
        self.move_b_pixels(dx, -dy, self.preview.camera, self.preview.viewport()[1])

    def move_b_pixels(self, dx, dy, camera, height):
        import numpy as np
        shift = camera.rotation().T @ np.array([dx, dy, 0.0]) * 2 * camera.half_height / max(height, 1)
        values = self.active_pose()
        for key, value in zip(('x', 'y', 'z'), shift):
            values[key].set(f'{float(values[key].get()) + value:.10g}')
        if self.pose_pending is None:
            self.pose_pending = self.scheduler.call_later(0, self.redraw_pose)

    def rotate_selected(self, dx, dy):
        import numpy as np
        from scipy.spatial.transform import Rotation
        values = self.active_pose()
        pose = self.part_pose(self.active_molecule.get())
        delta = Rotation.from_rotvec(self.preview.camera.rotation().T @ np.array([dy, dx, 0.0]) * 0.01).as_matrix()
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            angles = Rotation.from_matrix(delta @ pose[:3, :3]).as_euler('xyz', degrees=True)
        for key, value in zip(('rx', 'ry', 'rz'), angles):
            values[key].set(f'{value:.12g}')
        if self.pose_pending is None:
            self.pose_pending = self.scheduler.call_later(0, self.redraw_pose)

    def redraw_pose(self):
        self.pose_pending = None
        self.preview_pose()

    def settings(self):
        from fglab_core.catalog import method_name, basis_name
        return {**{k: v.get() for k, v in self.values.items()}, 'functional': method_name(self.values['functional'].get()), 'basis': basis_name(self.values['basis'].get()), 'cores': int(self.app.vars['cores'].get()), 'memory_gb': float(self.app.vars['memory_gb'].get()), 'output': self.app.vars['output'].get(), 'project_name': self.app.vars['project_name'].get(), 'counterpoise': self.cp.get()}

    def start(self, mode):
        if self.app.busy:
            return
        try:
            if mode == 'framework':
                self.workspace.ensure_framework_default()
            settings = self.settings()
            data = {'mode': mode, 'settings': settings, 'cif': (self.dimer_cif.get() if self._dimer_kind == 'crystal' else '') if mode == 'dimer' else self.cif.get(), 'central': int(self.values['central'].get()) - 1}
            if mode == 'hirshfeld':
                import math
                step = float(settings['hirshfeld_step_a'])
                if not math.isfinite(step) or step <= 0:
                    raise ValueError('Шаг поверхности должен быть положительным конечным числом.')
                from fglab_core.catalog import basis_name
                settings.update(functional='hf', basis=basis_name(self.atomic_basis.get()), hirshfeld_density=self.workspace.density_model.get(), hirshfeld_normalize_h=self.workspace.normalize_h.get(), hirshfeld_esp=self.workspace.compute_esp.get())
            if mode == 'dimer':
                from fglab_core.interaction import checked_state
                data['dimer_kind'] = self._dimer_kind
                data['dimer_entry_id'] = self.independent_entry_id if self._dimer_kind == 'independent' else None
                a, b = self.transformed()
                for slot, xyz in [('a', a), ('b', b)]:
                    molecule = getattr(self, slot)
                    q, m = checked_state(molecule.elements, self.charges['charge_' + slot].get(), self.charges['mult_' + slot].get(), slot.upper())
                    data[slot] = {'elements': molecule.elements, 'xyz_a': xyz.tolist(), 'charge': q, 'multiplicity': m, 'source': molecule.source, 'name': molecule.name, 'source_index': self.source_indices[slot.upper()] if self._dimer_kind == 'independent' else None}
            elif not Path(self.cif.get()).is_file():
                raise ValueError('Выберите CIF.')
            if mode == 'hirshfeld':
                from fglab_core.hirshfeld_cache import find_latest
                cached = find_latest(data, folders=[r['folder'] for r in self.app.store.calculations() if r['mode'] == 'hirshfeld'], crystal=self.crystal)
                if cached:
                    self.app.log('Повторно используется поверхность Хиршфельда: ' + str(cached))
                    if not settings.get('hirshfeld_esp'):
                        self.load_result(cached)
                        self.app.status.set('Открыта ранее рассчитанная поверхность Хиршфельда.')
                        return True
                    data = {'mode': 'hirshfeld_esp', 'source_surface': str(cached), 'settings': settings}
            if data.get('mode') == 'hirshfeld':
                from fglab_core.client_routes import start_hirshfeld
                start_hirshfeld(self, data)
                return True
            directory = self.app.store.job()
            file = directory / 'input.json'
            file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')
            self.app.launch(['--intermol', str(file)], file)
            return True
        except Exception as error:
            MessageBox.warning(self, 'Межмолекулярный расчёт', str(error))

    def document(self):
        data={'qt_nci_studio':self.studio.document(),**self.picker_document(), 'dimer_cif': self.dimer_cif.get(), 'cif': self.cif.get(), 'settings': {k: v.get() for k, v in self.values.items()}, 'atomic_basis': self.atomic_basis.get(), 'pose': {k: v.get() for k, v in self.pose.items()}, 'a': self.a.to_dict() if self.a else None, 'b': self.b.to_dict() if self.b else None, 'states': {k: v.get() for k, v in self.charges.items()}, 'counterpoise': self.cp.get(), 'view': self.preview.view_state(), 'pose_a': {k: v.get() for k, v in self.pose_a.items()}, 'active_molecule': self.active_molecule.get(), 'hirshfeld_workspace': self.workspace.document(), 'dimer_result': str(self.dimer_folder) if self.dimer_folder else None, 'nfhsa_workspace': self.nfhsa.document(), 'active_tab': 'dimer' if self.book.currentWidget() is self.dimer else 'nfhsa' if self.book.currentWidget() is self.nfhsa_page else 'hirshfeld'}

        for key,saved in getattr(self,'_startup_saved_results',{}).items():
            data[key]=saved
        return data

    def clear(self):
        self._startup_saved_results={}
        if hasattr(self.app, 'client_compute'):
            self.app.client_compute.cancel('hirshfeld')
        self._density_token = None
        self.dimer_reader.cancel();self.hs_reader.cancel();self._dimer_cache=None
        for window in self.dimer_dialogs.values():
            if isValid(window):
                window.close()
        self.dimer_dialogs = {}
        self.clear_picker()
        if self.pose_pending is not None:
            self.scheduler.cancel(self.pose_pending)
            self.pose_pending = None
        self.restoring = True
        try:
            for key, value in self.defaults.items():
                self.values[key].set(value)
        finally:
            self.restoring = False
        self.atomic_basis.set('def2-svp')
        self.cif.set('')
        self.a = None
        self.b = None
        self.crystal = None
        self.folder = None
        self.dimer_folder = None
        self.contact_pairs = []
        self.result_folders = []
        self.figure = None
        self.drag_origin = None
        for var in self.molecule_sources.values():
            var.set('')
        self.dimer_list.clear()
        self.dimer_rows = {}
        self._selected_dimer = None
        self.dimer_summary = None
        self.dimer_crystal = None
        self.dimer_cif.set('')
        for key, var in self.pose.items():
            var.set('4' if key == 'z' else '0')
        for var in self.pose_a.values():
            var.set('0')
        self.active_molecule.set('B')
        self.select_molecule()
        for key, var in self.charges.items():
            var.set('1' if key.startswith('mult') else '0')
        self.cp.set(False)
        self.preview.clear()
        self.workspace.clear()
        self.nfhsa.clear()
        self.result_preview = self.workspace.preview
        self.book.setCurrentWidget(self.dimer)

    def apply_document(self, data):
        from fglab_core.docking import Molecule
        self.clear()
        self.restoring = True
        self.cif.set(data.get('cif', ''))
        self.dimer_cif.set(data.get('dimer_cif', data.get('cif', '')))
        for key in ('a', 'b'):
            setattr(self, key, Molecule.from_dict(data[key]) if data.get(key) else None)
        for target, key in [(self.values, 'settings'), (self.pose, 'pose'), (self.pose_a, 'pose_a'), (self.charges, 'states')]:
            for k, v in data.get(key, {}).items():
                if k in target:
                    target[k].set(str(v))
        for slot in ('A', 'B'):
            molecule = getattr(self, slot.lower())
            self.molecule_sources[slot].set(molecule.source if molecule else '')
        self.restore_picker(data)
        self.restoring = False
        self.atomic_basis.set(data.get('atomic_basis', 'def2-svp'))
        self.cp.set(bool(data.get('counterpoise', False)))
        self.preview_pose()
        self.preview.restore_view(data.get('view'))
        self.select_molecule('A' if data.get('active_molecule') == 'A' else 'B')
        self.restore_part('hirshfeld_workspace',data,self.workspace.restore)
        if data.get('active_tab') in ('dimer', 'hirshfeld'):
            self.book.setCurrentWidget(self.dimer if data['active_tab'] == 'dimer' else self.surface)
        self.restore_part('nfhsa_workspace',data,self.nfhsa.restore)
        if data.get('active_tab') == 'nfhsa':
            self.book.setCurrentWidget(self.nfhsa_page)
        self.active_workspace()
        self.studio.apply_document(data.get('qt_nci_studio',{}))
        self.restore_part('dimer_result',data,lambda _:self.restore_dimer(data))

    def restore_part(self,key,data,apply):
        saved=data.get(key)
        def restore():
            apply(saved)
            self._startup_saved_results.pop(key,None)
        if (saved or (key=='dimer_result' and self.dimer_cif.get())) and self.app.defer_startup_data(key,restore):
            if saved:self._startup_saved_results[key]=saved
        else:restore()

    def restore_dimer(self,data):
        folder = data.get('dimer_result')
        if folder and (Path(folder) / 'summary.json').is_file():
            try:
                self.dimer_folder = Path(folder)
                self.show_dimer_energy(json.loads((self.dimer_folder / 'summary.json').read_text(encoding='utf8')))
            except (ValueError, KeyError, OSError):
                self.dimer_folder = None
        if self.dimer_cif.get() and Path(self.dimer_cif.get()).is_file():
            self.refresh_contacts(select_first=False,selection_key='saved:'+str(self.dimer_folder) if self.dimer_folder else None)

    def refresh_catalog(self):
        rows = [r for r in self.app.store.calculations() if r['format'] == 'FGLab-intermolecular']
        self.result_folders = [r['folder'] for r in rows]
        return rows

    def show_latest(self):
        rows = self.refresh_catalog()
        if rows:
            self.load_result(rows[0]['folder'])

    def load_result(self, folder):
        try:
            self.folder = Path(folder)
            file = self.folder / 'summary.json'
            incomplete = not file.is_file()
            if incomplete:
                file = self.folder / ('nfhsa.partial.json' if (self.folder / 'nfhsa.partial.json').is_file() else 'framework.partial.json')
            summary = json.loads(file.read_text(encoding='utf8'))
            if summary.get('format') != 'FGLab-intermolecular':
                raise ValueError('Нужен результат модуля Межмол.')
            if summary['mode'] == 'dimer':
                self.load_dimer_result(summary)
                self.book.setCurrentWidget(self.dimer)
            elif summary['mode'] == 'nfhsa':
                self.nfhsa.load_result(self.folder, summary)
                self.book.setCurrentWidget(self.nfhsa_page)
            else:
                self.workspace.load_result(self.folder, summary)
                self.book.setCurrentWidget(self.surface)
                if incomplete:
                    self.workspace.status.set('Незавершённый расчёт · ' + self.workspace.status.get())
            return True
        except Exception as error:
            MessageBox.warning(self, 'Результат', str(error))

    def load_dimer_result(self, summary):
        from fglab_core.dimer_geometry import result_kind
        folder = self.folder
        kind = result_kind(summary, folder)
        self.set_dimer_mode(kind)
        self.folder = folder
        if kind == 'independent':
            row = self.register_independent_result(folder, summary)
            self.load_dimer_snapshot({**row['state'], 'entry_id': row['id']})
            self.refresh_independent_dimers()
        else:
            from fglab_core.project_geometry import calculation_links
            sources = calculation_links(self.app.store, folder)
            source = next((r['path'] for r in sources if Path(r['path']).suffix.lower() == '.cif' and Path(r['path']).is_file()), summary.get('a', {}).get('source', ''))
            if source and Path(source).is_file():
                self.dimer_cif.set(source)
                self.refresh_contacts(select_first=False,selection_key='saved:'+str(folder))
            self.load_dimer_snapshot({**summary, 'summary': summary, 'folder': str(folder), 'counterpoise': summary.get('settings', {}).get('counterpoise', False)})
            key = 'saved:' + str(folder)
            if key in self.dimer_rows:
                self._selected_dimer = key
                self.dimer_list.select_keys(key)
                self.dimer_list.scrollToItem(self.dimer_list.records[key])
        self.preview.fit_view()
        self.result_preview = self.preview
        self.figure = None

    def show_dimer_energy(self, summary):
        self.presentationChanged.emit()
        self.dimer_summary = summary
