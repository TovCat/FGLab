"""Qt dimer selection and project snapshots."""
from pathlib import Path
import copy,json,uuid
from PySide6.QtWidgets import QWidget,QVBoxLayout,QStackedWidget,QComboBox
from .record_table import RecordTable
from .geometry_selector import GeometrySelector,MOLECULE_FORMATS
from .selection_controls import set_options,options
from .message_boxes import MessageBox
from fglab_core.dimer_geometry import result_kind,same_geometry
class DimerPicker:
    def initialize_picker(self):
        self._dimer_kind='crystal'
        self._dimer_sessions={}
        self.independent_dimers=[]
        self.independent_entry_id=None
        self.source_indices={slot:0 for slot in ('A','B')}
        self.source_options={slot:[] for slot in ('A','B')}
        self.source_choices={}
        self.source_selectors={}
        self.dimer_geometry_choice=GeometrySelector(self.dimer,self.app,self.dimer_cif,{'.cif'},lambda path:self.load_crystal_path(path,'dimer'))
        self.dimer_list=RecordTable(self.dimer,[('value','E, кДж/моль')],tree=True)
        self.dimer_list.recordSelected.connect(self.select_contact)
        self.dimer_list.recordActivated.connect(lambda key:self.open_dimer_details(self.dimer_list,key))
        for slot in ('A','B'):
            self.source_selectors[slot]=GeometrySelector(self.dimer,self.app,self.molecule_sources[slot],MOLECULE_FORMATS,lambda path,slot=slot:self.load_molecule_path(slot,path))
            combo=QComboBox(self.dimer)
            combo.activated.connect(lambda index,slot=slot:self.choose_source_molecule(slot))
            self.source_choices[slot]=combo
        self.independent_list=RecordTable(self.dimer,[('value','E, кДж/моль')],tree=True)
        self.independent_list.recordSelected.connect(self.select_independent_dimer)
        self.independent_list.recordActivated.connect(lambda key:self.open_dimer_details(self.independent_list,key))

    def open_dimer_details(self,tree,key=None):
        key=key or next(iter(tree.selected_keys()),None)
        if not key:return
        tree.select_keys(key);row=next((row for row in self.independent_dimers if row['id']==key),{}).get('state',{}) if tree is self.independent_list else self.dimer_rows.get(key,{});summary=row.get('summary');folder=row.get('folder',row.get('energy_folder'))
        if not summary:MessageBox.information(self,'Энергия димера','Для этого димера энергия ещё не рассчитана.');return
        from .energy_windows import dimer
        return dimer(self,summary,folder)
    def sync_source_choices(self,slot,index=0):
        from fglab_core.molecule_io import load_molecules
        file=self.molecule_sources[slot].get();items=load_molecules(file) if file and Path(file).is_file() else [];self.source_options[slot]=items;choice=self.source_choices[slot];set_options(choice,[mol.name for mol in items]);self.source_indices[slot]=min(max(0,int(index or 0)),max(0,len(items)-1));choice.setCurrentIndex(self.source_indices[slot] if items else -1)
    def clear_picker(self):
        self._dimer_kind='crystal';self._dimer_sessions={};self.independent_dimers=[];self.independent_entry_id=None;self.independent_list.clear()
        for slot in ('A','B'):self.source_indices[slot]=0;self.source_options[slot]=[];self.source_choices[slot].clear()

    def set_dimer_mode(self, kind):
        if kind == self._dimer_kind:
            return
        if self.pose_pending is not None:
            self.scheduler.cancel(self.pose_pending)
            self.pose_pending = None
        self._dimer_sessions[self._dimer_kind] = self.current_dimer_snapshot()
        self._dimer_kind = kind
        state = self._dimer_sessions.get(kind)
        if state and state.get('a') and state.get('b'):
            self.load_dimer_snapshot(state)
        else:
            self.a = self.b = None
            self.dimer_folder = self.dimer_summary = None
            self.independent_entry_id = None
            self.preview.clear()
            if kind == 'crystal' and self.dimer_list.selected_keys():
                self._selected_dimer = None
                self.select_contact()
        if kind == 'independent':
            self.refresh_independent_dimers()
        self.presentationChanged.emit()

    def current_dimer_snapshot(self):
        state = {'settings': {k: v.get() for k, v in self.values.items()}, 'counterpoise': self.cp.get(), 'entry_id': self.independent_entry_id, 'folder': str(self.dimer_folder) if self.dimer_folder else None, 'view': self.preview.view_state(), 'summary': copy.deepcopy(self.dimer_summary)}
        if self.a is None or self.b is None:
            return state
        try:
            a, b = self.transformed()
        except ValueError:
            return state
        for slot, xyz in [('a', a), ('b', b)]:
            m = getattr(self, slot)
            state[slot] = {'elements': list(m.elements), 'xyz_a': xyz.tolist(), 'source': m.source, 'name': m.name, 'charge': int(self.charges['charge_' + slot].get()), 'multiplicity': int(self.charges['mult_' + slot].get()), 'source_index': self.source_indices[slot.upper()]}
        if state.get('summary') and (not same_geometry(state, state['summary'])):
            state['folder'] = None
            state['summary'] = None
        return state

    def load_independent_source(self, slot, file):
        self.set_dimer_mode('independent')
        file = self.app.own_input(file)
        self.molecule_sources[slot].set(file)
        self.sync_source_choices(slot)
        self.choose_source_molecule(slot)

    def choose_source_molecule(self, slot):
        try:
            options = self.source_options[slot]
            index = self.source_choices[slot].currentIndex()
            if not 0 <= index < len(options):
                return
            self.source_indices[slot] = index
            setattr(self, slot.lower(), options[index])
            variables = self.pose_a if slot == 'A' else self.pose
            for key, var in variables.items():
                var.set('4' if key == 'z' and slot == 'B' else '0')
            self.charges['charge_' + slot.lower()].set('0')
            self.charges['mult_' + slot.lower()].set('1')
            self.independent_entry_id = None
            self.dimer_folder = self.dimer_summary = None
            self.independent_list.clearSelection()
            self.preview_pose()
            if self.a is not None and self.b is not None:
                self.preview.fit_view()
        except Exception as error:
            MessageBox.warning(self, 'Геометрия димера', str(error))

    def load_dimer_snapshot(self, state):
        import numpy as np
        from fglab_core.docking import Molecule
        previous = self.restoring
        self.restoring = True
        try:
            for key, value in state.get('settings', {}).items():
                if key in self.values:
                    self.values[key].set(str(value))
            self.cp.set(bool(state.get('counterpoise', False)))
            for slot, variables in [('a', self.pose_a), ('b', self.pose)]:
                d = state[slot]
                xyz = np.asarray(d['xyz_a'], float)
                setattr(self, slot, Molecule(list(d['elements']), xyz, d.get('name', slot.upper()), d.get('source', '')))
                for key, var in variables.items():
                    var.set(str(dict(zip(('x', 'y', 'z'), xyz.mean(axis=0))).get(key, 0)))
                self.charges['charge_' + slot].set(str(d.get('charge', 0)))
                self.charges['mult_' + slot].set(str(d.get('multiplicity', 1)))
                if self._dimer_kind == 'independent':
                    self.molecule_sources[slot.upper()].set(d.get('source', ''))
                    self.sync_source_choices(slot.upper(), d.get('source_index', 0))
        finally:
            self.restoring = previous
        self.independent_entry_id = state.get('entry_id')
        self.dimer_folder = Path(state['folder']) if state.get('folder') else None
        self.folder = self.dimer_folder
        self.dimer_summary = copy.deepcopy(state.get('summary')) if self.dimer_folder and (self.dimer_folder / 'summary.json').is_file() else None
        self.preview_pose()
        if state.get('view'):
            self.preview.restore_view(state['view'])

    def save_independent_dimer(self):
        try:
            state = self.current_dimer_snapshot()
            if not state.get('a') or not state.get('b'):
                raise ValueError('Проверьте геометрии и положение A и B.')
            old = next((r for r in self.independent_dimers if r['id'] == self.independent_entry_id and same_geometry(r['state'], state)), None)
            if old is None:
                number = max((r['number'] for r in self.independent_dimers), default=0) + 1
                old = {'id': uuid.uuid4().hex, 'number': number, 'state': state}
                self.independent_dimers.append(old)
            self.independent_entry_id = old['id']
            self.refresh_independent_dimers()
            self.independent_list.select_keys(old['id'])
            self.app.autosave_project()
            return old
        except Exception as error:
            MessageBox.warning(self, 'Сохранить димер', str(error))

    def register_independent_result(self, folder, summary):
        folder = str(folder)
        state = {k: copy.deepcopy(summary[k]) for k in ('a', 'b', 'settings')}
        state.update(folder=folder, summary=copy.deepcopy(summary), counterpoise=summary.get('settings', {}).get('counterpoise', False))
        from fglab_core.project_geometry import calculation_links
        for link in calculation_links(self.app.store, folder):
            for slot in ('a', 'b'):
                if link.get('role') == 'Молекула ' + slot.upper():
                    state[slot]['source'] = link['path']
        old = next((r for r in self.independent_dimers if r['state'].get('folder') == folder), None)
        if old is None:
            old = next((r for r in self.independent_dimers if not r['state'].get('folder') and same_geometry(r['state'], state)), None)
        if old is None:
            old = {'id': uuid.uuid4().hex, 'number': max((r['number'] for r in self.independent_dimers), default=0) + 1}
            self.independent_dimers.append(old)
        state['entry_id'] = old['id']
        old['state'] = state
        return old

    def refresh_independent_dimers(self):
        self.presentationChanged.emit()
        selected = self.independent_entry_id
        records = self.app.store.calculations()
        allowed = {r['folder'] for r in records if r.get('mode') == 'dimer'}
        self.independent_dimers = [r for r in self.independent_dimers if isinstance(r.get('state', {}).get('a'), dict) and isinstance(r.get('state', {}).get('b'), dict)]
        for row in self.independent_dimers:
            if not row['state'].get('folder') or row['state']['folder'] not in allowed:
                row['state']['folder'] = None
                row['state']['summary'] = None
        for record in reversed(records):
            if record.get('mode') != 'dimer':
                continue
            folder = Path(record['folder'])
            try:
                summary = json.loads((folder / 'summary.json').read_text(encoding='utf8'))
                if result_kind(summary, folder) == 'independent':
                    self.register_independent_result(folder, summary)
            except (OSError, ValueError, KeyError):
                continue
        self.independent_list.clear()
        for row in self.independent_dimers:
            from fglab_core.dimer_table import energy_text
            state = row['state']
            self.independent_list.add_record(key=row['id'], label='Димер ' + str(row['number']), values=(energy_text(state.get('summary')),))
        if selected and selected in self.independent_list.records:
            self.independent_list.select_keys(selected)

    def select_independent_dimer(self, event=None):
        if self._dimer_kind != 'independent':
            return
        selection = self.independent_list.selected_keys()
        if not selection or selection[0] == self.independent_entry_id:
            return
        row = next((r for r in self.independent_dimers if r['id'] == selection[0]))
        if self.pose_pending is not None:
            self.scheduler.cancel(self.pose_pending)
            self.pose_pending = None
        self.load_dimer_snapshot({**row['state'], 'entry_id': row['id']})
        self.preview.fit_view()

    def picker_document(self):
        sessions = copy.deepcopy(self._dimer_sessions)
        sessions[self._dimer_kind] = self.current_dimer_snapshot()
        return {'dimer_kind': self._dimer_kind, 'dimer_sessions': sessions, 'independent_dimers': copy.deepcopy(self.independent_dimers), 'independent_entry_id': self.independent_entry_id, 'independent_sources': {k: v.get() for k, v in self.molecule_sources.items()}, 'source_indices': dict(self.source_indices)}

    def restore_picker(self, data):
        self._dimer_kind = data.get('dimer_kind', 'crystal')
        self._dimer_sessions = copy.deepcopy(data.get('dimer_sessions', {}))
        self.independent_dimers = copy.deepcopy(data.get('independent_dimers', []))
        self.independent_entry_id = data.get('independent_entry_id')
        for slot in ('A', 'B'):
            if slot in data.get('independent_sources', {}):
                self.molecule_sources[slot].set(data['independent_sources'][slot])
            self.sync_source_choices(slot, data.get('source_indices', {}).get(slot, 0))
        self.refresh_independent_dimers()
