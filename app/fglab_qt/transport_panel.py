"""Native charge-transport controller and Pass 2 Qt view; original scientific API."""
from .ui_metrics import measured,span
from .workers import LatestWorker
from pathlib import Path
import json
import numpy as np
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QStackedWidget,QDialog,QFormLayout,QDoubleSpinBox,QPushButton,QFileDialog
from .panel_base import ScientificPanel
from .qt_state import field,fields
from .record_table import RecordTable
from .geometry_selector import GeometrySelector,import_external_file
from .message_boxes import MessageBox
from .molecule_preview import MoleculePreview
from .plots import ScientificCanvas

DEFAULTS={'reorganization_method':'four_point','embedding_cutoff_a':8.,'embedding_charge_method':'chelpg','functional':'B3LYP/G','basis':'Def2TZVP','cutoff_a':4.,'central':1,'plane':'ab','temperature_k':300.,'lambda_hole_ev':0,'lambda_electron_ev':0,'ewald_real_cut_a':18.,'ewald_kmax':5,'site_tolerance_ev':.005}
class TransportPanel(ScientificPanel):
    def __init__(self,parent,services):
        super().__init__(parent,services);self.defaults=dict(DEFAULTS);self.cif=field('',self);self.site=field(False,self);self.site_charge=field('CHELPG',self);self.values=fields({k:str(v) for k,v in DEFAULTS.items()},self);self.crystal=None;self.contact_rows=[];self.contact_enabled=set();self.contacts_source=None;self.preview_window=None;self._transport_loading=False;self.folders=[];self.figure=None;self.current_curve=None;self.analysis_rows=[]
        self.carrier=field('hole',self);self.table_carrier=field('hole',self);self.analysis_plane=field('ab',self)
        self.contact_reader=LatestWorker(self);self.contact_reader.ready.connect(self.contacts_ready);self.contact_reader.failed.connect(self.contacts_failed)
        self.result_reader=LatestWorker(self);self.result_reader.ready.connect(self.result_loaded);self.result_reader.failed.connect(self.contacts_failed)
        self._restore_contact_selection=None
        self.source_choice=GeometrySelector(self,services,self.cif,{'.cif'},lambda path:self.request_contacts(reset=True))
        self.carrier.changed.connect(self.draw_curve)
        self.analysis_plane.changed.connect(self.draw_curve)
        from fglab_core.client_routes import schedule_transport
        for key in ('temperature_k','lambda_hole_ev','lambda_electron_ev','plane'):self.values[key].changed.connect(lambda *unused:schedule_transport(self))
        from .transport_studio import TransportStudio
        self.studio=TransportStudio(self);self.ready=True
    def build_details(self,window,layout):
        from fglab_core.transport_analysis import TABLE_HEADERS
        columns=list(zip(('ij','shift','ei','ej','v','dg','lambda','rate'),TABLE_HEADERS))
        self.table=RecordTable(window,columns)
        layout.addWidget(self.table)
        self.table.recordActivated.connect(lambda key:self.show_result_dimer(index_key=key))
        self.table_carrier_choice=QComboBox(window)
        self.table_carrier_choice.addItems(['hole','electron'])
        layout.addWidget(self.table_carrier_choice)
        self.table_carrier_choice.currentTextChanged.connect(self.table_carrier.set)
        self.table_carrier.changed.connect(self.table_carrier_choice.setCurrentText)
        self.table_carrier.changed.connect(self.draw_table)

    def ensure_ui(self):return None
    def choose(self):return import_external_file(self.app,{'.cif'},lambda path:(self.cif.set(path),self.request_contacts(reset=True)))
    def close_preview(self):
        self.studio.clear_preview()
    def generate_dialog(self):return self.studio.generate()
    def _show_pair(self,pair,a,b,cell,title):return self.studio.show_pair(pair,a,b,cell,title)
    def cancel_local(self):
        super().cancel_local();self.contact_reader.cancel();self.result_reader.cancel();self._restore_contact_selection=None
    def clear(self):
        self.cancel_local();self.scheduler.cancel(getattr(self,'_local_timer',None));self._local_timer=None;self.app.client_compute.cancel('charge-transport');self.close_preview();self.crystal=None;self.contact_rows=[];self.contact_enabled=set();self.contacts_source=None;self.folder=self.summary=self.figure=None;self._result_species=None;self.analysis_rows=[];self.cif.set('');self.site.set(False);self.site_charge.set('CHELPG');self.carrier.set('hole');self.table_carrier.set('hole');self.analysis_plane.set('ab')
        for key,value in self.defaults.items():self.values[key].set(str(value))
        self.contacts.clear();self.table.clear();self.folders=[]
        self.studio.cleared()
    def draw_curve(self,*unused):
        if hasattr(self,'studio'):return self.studio.draw_curve()
    def export_csv(self):
        if not self.summary:return
        file=QFileDialog.getSaveFileName(self,'CSV',f'mobility_{self.carrier.get()}_{self.analysis_plane.get()}.csv','CSV (*.csv)')[0]
        if file:
            from fglab_core.transport_analysis import write_curve
            self.guarded('CSV',lambda:write_curve(file,self.summary,self.carrier.get(),self.analysis_plane.get()))
    def export_table_csv(self):
        if not self.summary:return
        file=QFileDialog.getSaveFileName(self,'CSV',f'transport_dimers_{self.table_carrier.get()}.csv','CSV (*.csv)')[0]
        if file:
            from fglab_core.transport_analysis import write_table
            self.guarded('CSV',lambda:write_table(file,self.summary,self.table_carrier.get()))

    def inspect(self):
        self.inspect_source()
        self.studio.inspected()

    @measured('qt_data_operation','transport.CIF')
    def inspect_source(self):
        if self.app.busy:
            return
        self.close_preview()
        self.contact_rows = []
        self.contact_enabled = set()
        self.contacts_source = None
        self.contacts.clear()
        self.crystal = None
        if not self.cif.get():
            return
        try:
            from fglab_core.crystal import read_crystal
            self.crystal = read_crystal(self.cif.get())
            self.contacts_source = self.cif.get()
        except Exception as error:
            MessageBox.warning(self, 'Димеры', str(error))
    
    def request_contacts(self,cutoff=None,central=None,selection=None,*,reset=False,after=None):
        source=self.cif.get()
        if not source:return
        crystal=None if reset or self.contacts_source!=source else self.crystal
        if reset:
            self.close_preview();self.contact_rows=[];self.contact_enabled=set();self.contacts_source=None;self.crystal=None;self.contacts.clear()
        self._restore_contact_selection=selection
        identity=self.app.store.identity
        self.status.set('Чтение CIF…' if cutoff is None else 'Подготовка списка димеров…')
        def read(cancel):
            from fglab_core.crystal import read_crystal
            from fglab_core.transport_contacts import choices
            current=crystal
            if current is None:
                with span('qt_data_operation','transport.CIF'):
                    current=read_crystal(source)
            if cancel.is_set():return None
            rows=None
            if cutoff is not None:
                with span('qt_data_operation','transport.contacts'):
                    rows=choices(current,central,cutoff)
                    if not rows:raise ValueError('В заданном радиусе нет димеров.')
            return identity,source,current,cutoff,central,selection,rows,after
        self.contact_reader.submit(read)

    def contacts_ready(self,packet):
        if not packet:return
        identity,source,crystal,cutoff,central,selection,rows,after=packet
        if identity!=self.app.store.identity or source!=self.cif.get():return
        self.crystal=crystal;self.contacts_source=source;self._restore_contact_selection=None
        if rows is not None:self.bind_contacts(cutoff,central,selection,rows)
        self.status.set('')
        if after:after()
        else:self.studio.inspected()

    def contacts_failed(self,error):
        self.status.set('Не удалось подготовить димеры: '+str(error))
        self.studio.changed()

    @measured('qt_data_operation','transport.contacts')
    def generate_contacts(self, cutoff, central, selection=None):
        from fglab_core.transport_contacts import choices
        rows = choices(self.crystal, central, cutoff)
        if not rows:
            raise ValueError('В заданном радиусе нет димеров.')
        self.bind_contacts(cutoff,central,selection,rows)

    def bind_contacts(self,cutoff,central,selection,rows):
        self.close_preview()
        self.contact_rows = rows
        self.contacts_source = self.cif.get()
        self.values['cutoff_a'].set(str(cutoff))
        self.values['central'].set(str(central + 1))
        allowed = {tuple(k) for k in selection} if selection is not None else {tuple(p['key']) for p in rows}
        self.contact_enabled = {i for i, p in enumerate(rows) if tuple(p['key']) in allowed}
        self.render_contacts()
    
    def render_contacts(self):
        self.contacts.clear()
        for i, p in enumerate(self.contact_rows):
            yes = i in self.contact_enabled
            self.contacts.add_record(key=str(i), values=('☑' if yes else '☐', f"{p['i'] + 1} → {p['j'] + 1}", str(p['shift']), f"{p['distance_a']:.3f}"))
        self.update_contact_info()
    
    def update_contact_info(self):
        self.studio.changed()
    
    def toggle_contact(self, item):
        if self.app.busy or not item:
            return
        index = int(item)
        if index in self.contact_enabled:
            self.contact_enabled.remove(index)
        else:
            self.contact_enabled.add(index)
        yes = index in self.contact_enabled
        values = list(self.contacts.cells(item))
        values[0] = '☑' if yes else '☐'
        self.contacts.update_record(item, values=values)
        self.update_contact_info()
        self.app.autosave_project()
        from fglab_core.client_routes import schedule_transport
        schedule_transport(self)
    
    def toggle_selected(self, event=None):
        for item in self.contacts.selected_keys():
            self.toggle_contact(item)
        return 'break'
    
    def show_dimer(self, event=None, index=None):
        if index is None:
            item = self.contacts.key_at(event.position().toPoint()) if event is not None else next(iter(self.contacts.selected_keys()), '')
            if not item:
                return
            index = int(item)
        if not 0 <= index < len(self.contact_rows):
            return
        p = self.contact_rows[index]
        a = self.crystal.species[p['species_i']].elements
        b = self.crystal.species[p['species_j']].elements
        return self._show_pair(p, a, b, self.crystal.cell, f'Димер {index + 1} · просмотр')
    
    def show_result_dimer(self, event=None,index_key=None):
        item = index_key if index_key is not None else self.table.key_at(event.position().toPoint()) if event is not None else next(iter(self.table.selected_keys()), '')
        if not item or not self.summary:
            return
        row = self.analysis_rows[int(item)]
        index = row['pair_index']
        if index is None:
            MessageBox.information(self, 'Димер', 'В старом результате не сохранены координаты этого димера.')
            return
        try:
            p = dict(self.summary['pairs'][index])
            xyz_a = p['xyz_a']
            xyz_b = p['xyz_b']
            elements = getattr(self, '_result_species', None)
            if elements is None:
                source = json.loads((self.folder / 'input.json').read_text(encoding='utf8'))
                path = Path(source['cif'])
                if not path.is_file():
                    from fglab_core.project_geometry import calculation_links
                    path = next((Path(v['path']) for v in calculation_links(self.app.store, self.folder) if Path(v['path']).is_file()), path)
                from fglab_core.crystal import read_crystal
                c = read_crystal(path, source.get('block', ''))
                elements = [v.elements for v in c.species]
                self._result_species = elements
            return self._show_pair(p, elements[p['species_i']], elements[p['species_j']], self.summary['cell_a'], f'Димер {index + 1} · {self.table_carrier.get()} · просмотр')
        except Exception as error:
            MessageBox.warning(self, 'Димер', str(error))
    
    def start(self):
        if self.app.busy:
            return
        try:
            from fglab_core.catalog import method_name, basis_name
            if not Path(self.cif.get()).is_file():
                raise ValueError('Выберите CIF.')
            if not self.contact_rows or self.contacts_source != self.cif.get():
                raise ValueError('Сначала создайте димеры.')
            if not self.contact_enabled:
                raise ValueError('Включите хотя бы один димер.')
            values = {k: v.get() for k, v in self.values.items()}
            values.update(project_root=str(self.app.store.root), functional=method_name(values['functional']), basis=basis_name(values['basis']), central=int(values['central']) - 1, cores=int(self.app.vars['cores'].get()), memory_gb=float(self.app.vars['memory_gb'].get()), output=self.app.vars['output'].get(), project_name=self.app.vars['project_name'].get(), site_energies=self.site.get(), site_charge_method={'MBIS': 'mbis', 'CHELPG': 'chelpg', 'Mulliken': 'mulliken', 'Löwdin': 'lowdin'}[self.site_charge.get()], selected_contact_keys=[p['key'] for i, p in enumerate(self.contact_rows) if i in self.contact_enabled])
            for key in ('cutoff_a', 'temperature_k', 'lambda_hole_ev', 'lambda_electron_ev', 'ewald_real_cut_a', 'site_tolerance_ev', 'embedding_cutoff_a'):
                values[key] = float(values[key])
            values['ewald_kmax'] = int(values['ewald_kmax'])
            values['transport_stage'] = 'quantum'
            directory = self.app.store.job()
            file = directory / 'input.json'
            file.write_text(json.dumps({'settings': values, 'cif': self.cif.get()}, ensure_ascii=False, indent=2), encoding='utf8')
            self.app.launch(['--transport', str(file)], file)
            return True
        except Exception as error:
            MessageBox.warning(self, 'Подвижность', str(error))
            return False
    
    def document(self):
        return {'cif': self.cif.get(), 'settings': {k: v.get() for k, v in self.values.items()}, 'site_energies': self.site.get(), 'site_charge_method': self.site_charge.get(), 'contact_selection': [p['key'] for i, p in enumerate(self.contact_rows) if i in self.contact_enabled] if self.contact_rows else self._restore_contact_selection,
                'qt_mobility':{'carrier':self.carrier.get(),'analysis_plane':self.analysis_plane.get()}}
    
    def apply_document(self, data):
        self.clear()
        self.cif.set(data.get('cif', ''))
        self.site.set(data.get('site_energies', False))
        for k, v in data.get('settings', {}).items():
            if k in self.values:
                self.values[k].set(str(v))
        self.site_charge.set(data.get('site_charge_method', 'CHELPG'))
        self._restore_contact_selection=data.get('contact_selection')
        if not self.app.defer_startup_data('contacts',lambda:self.restore_contacts(data)):
            self.restore_contacts(data)

        ui=data.get('qt_mobility',{})
        self.carrier.set(ui.get('carrier','hole'))
        self.analysis_plane.set(ui.get('analysis_plane',self.values['plane'].get()))
        self.studio.changed()

    def restore_contacts(self,data):
        if self.cif.get() and Path(self.cif.get()).is_file():
            selection=data.get('contact_selection')
            if selection is not None:
                try:self.request_contacts(float(self.values['cutoff_a'].get()),int(self.values['central'].get())-1,selection)
                except (TypeError,ValueError) as error:self.status.set(str(error))
            else:self.request_contacts()

    def refresh_catalog(self):
        rows = [r for r in self.app.store.calculations() if r['format'] == 'FGLab-transport']
        self.folders = [r['folder'] for r in rows]
        self.studio.changed()
        return rows
    
    def show_latest(self):
        rows = self.refresh_catalog()
        if rows:
            self.load(rows[0]['folder'])
    
    def request_load(self,folder):
        identity=self.app.store.identity;source=self.cif.get();path=Path(folder)
        def read(cancel):
            with span('qt_data_operation','transport.result'):
                data=json.loads((path/'summary.json').read_text(encoding='utf8'))
                if data.get('format')!='FGLab-transport':raise ValueError('Нужен результат подвижности FGLab.')
            return identity,source,path,data
        self.result_reader.submit(read)
    def result_loaded(self,packet):
        identity,source,folder,data=packet
        if identity==self.app.store.identity and self.cif.get()==source:self.load(folder,data)

    def load(self,folder,summary=None):
        prior=(self.folder,self.summary,self.cif.get(),{k:v.get() for k,v in self.values.items()},self.site.get(),self.site_charge.get())
        self.studio._sync=True
        if self.apply_result(folder,summary):
            self.studio._sync=False
            self.studio.loaded()
            return True
        self.folder,self.summary=prior[:2]
        self._transport_loading=True
        try:
            self.cif.set(prior[2])
            for key,value in prior[3].items():
                self.values[key].set(value)
            self.site.set(prior[4])
            self.site_charge.set(prior[5])
        finally:
            self._transport_loading=False
            self.studio._sync=False
        self.studio.changed()
        return False

    def apply_result(self, folder,summary=None):
        try:
            self._result_species = None
            self.folder = Path(folder)
            self.summary = summary if summary is not None else json.loads((self.folder / 'summary.json').read_text(encoding='utf8'))
            if self.summary.get('format') != 'FGLab-transport':
                raise ValueError('Нужен результат подвижности FGLab.')
            self._transport_loading = True
            for key, value in self.summary.get('settings', {}).items():
                if key in self.values:
                    self.values[key].set(str(int(value) + 1 if key == 'central' else value))
            self.site.set(bool(self.summary.get('site_model')))
            self.site_charge.set({'mbis': 'MBIS', 'chelpg': 'CHELPG', 'mulliken': 'Mulliken', 'lowdin': 'Löwdin'}.get(self.summary['settings'].get('site_charge_method', 'chelpg'), 'CHELPG'))
            self.cif.set(self.summary.get('source_cif', ''))
            self._transport_loading = False
            self._result_species = self.summary.get('species_elements')
            if self.contacts_source != self.cif.get():
                self.contact_rows = []
                self.contact_enabled = set()
                self.contacts_source = None
                self.contacts.clear()
            if self.summary.get('calculation_stage') == 'quantum' and (not self.summary.get('carriers')):
                from fglab_core.client_routes import reprocess_transport
                reprocess_transport(self)
                return True
            self.analysis_plane.set(self.summary.get('settings', {}).get('plane', 'ab'))
            self.draw()
            return True
        except Exception as error:
            MessageBox.warning(self, 'Подвижность', str(error))
    
    def draw(self):
        self.draw_curve()
        self.draw_table()
    
    def draw_table(self,*unused):
        if not self.summary:
            return
        from fglab_core.transport_analysis import transitions
        self.analysis_rows = transitions(self.summary, self.table_carrier.get())
        self.table.clear()
        for i, row in enumerate(self.analysis_rows):
            values = [f'{v:.6g}' if isinstance(v, float) else v for v in row['values']]
            self.table.add_record(key=str(i), values=values)
