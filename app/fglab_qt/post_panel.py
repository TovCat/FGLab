"""Native Qt geometry-bound density, topology and population postprocessing."""
from pathlib import Path
import json,numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget,QGridLayout,QComboBox,QLineEdit,QFileDialog
from .panel_base import ScientificPanel
from .qt_state import field,fields
from .selection_controls import set_options
from .molecule_selector import MoleculeSelector
from .message_boxes import MessageBox
from .spectral_tasks import SpectralTask
from .post_controls import PostControls
from .post_state import read_result,tool_for
from .post_studio import row,column,button,caption,apply_theme
from .post_results import PostResults
from .population_controls import PopulationControls
from .fukui_controls import FukuiControls
from fglab_core.density_properties import FIELDS
from fglab_core.population_matrix import LABELS
DEFAULTS = {'iri_rho_floor': '5e-5', 'iri_exponent': '1.1', 'sample_gradient': '0', 'spacing_a': '.15', 'padding_a': '3', 'rho_floor': '1e-10', 'rho_max': '.05', 'elf_regularizer': '1e-5', 'seed_spacing_a': '1', 'gradient_tolerance': '1e-8', 'cp_maxiter': '100', 'cp_rho_floor': '1e-6', 'path_step_a': '.03', 'path_length_a': '25', 'line_points': '400', 'plane_points': '140', 'plane_width_a': '10', 'isovalue': '.002', 'orbital_index': '1', 'spin': 'alpha'}
class PostSourceSelector(MoleculeSelector):
    """Include completed molecular results whose input is absent from the project."""
    def refresh(self,records=None):
        from PySide6.QtCore import QSignalBlocker
        super().refresh(records)
        known={r['id'] for r in self.rows}
        self.result_sources={}
        with QSignalBlocker(self):
            for rec in self.app.store.calculations():
                folder=Path(rec['folder']);ctx=rec.get('geometry_context',{})
                if rec.get('kind')!='molecule':continue
                ids=set(ctx.get('geometry_ids',[]))|{l.get('id') for l in rec.get('geometry_links',[])}
                if ids & known:continue
                key=str(folder/'summary.json')
                if not Path(key).is_file():continue
                from fglab_core.molecule_context import metadata
                data=metadata(folder)
                if not data.get('elements') or not data.get('geometry_a'):continue
                name=rec.get('name') or folder.name
                self.result_sources[key]=rec
                self.insertItem(len(self.rows),name)
                self.rows.append(dict(id='result:'+key,path=key,molecule_index=0,name=name,result_folder=str(folder)));self.labels.append(name)
        self.sync()

    def molecules_for(self,path):
        rec=getattr(self,'result_sources',{}).get(str(path))
        if rec is None:return super().molecules_for(path)
        from fglab_core.molecule_context import metadata
        from fglab_core.docking import Molecule
        data=metadata(rec['folder'])
        return [Molecule(data['elements'],np.array(data['geometry_a']),rec['name'],str(path))]

class DensityPostprocessingPanel(PostResults,FukuiControls,PopulationControls,PostControls,ScientificPanel):
    def __init__(self,parent,services):
        super().__init__(parent,services)
        self.saved={};self.wave_folder=None;self.source_molecule=None;self.source_stamp=None;self.context_ref={}
        self.source_key=None;self.wave_stamp=None;self.wave_doc={};self.wave_profile=None;self.wave_error=''
        self.source_bonds=np.empty((0,2),int);self._result_generation=0;self.parameter_labels={};self.source_health='Выберите геометрию';self.preparation=None;self._local_pending=False
        self._binding=True;self._draft_timer=None;self.tool='fields';self.drafts={};self._fit_sampling_once=False
        self.source=field('',self);self.source_index=field(0,self)
        self.field=field(FIELDS['density'][0],self);self.overlay=field(FIELDS['esp'][0],self)
        self.decorate=field(False,self);self.both=field(True,self);self.values=fields(dict(DEFAULTS),self)
        self.points=[field(v,self) for v in ('0 0 0','1 0 0','0 1 0')]
        self.variant_rows=[];self.wave_rows=[];self.result_rows={};self.packet={};self.dialogs=[]
        self.all_results={};self._result_cache={};self._result_store=None;self.return_page=None;self._result_camera=None
        self.icon_buttons=[];self.chrome=QWidget(self);outer=column(self);outer.addWidget(self.chrome)
        self.root=column(self.chrome,(5,5,5,4),6)
        self.build_source();self.build_controls();self.build_population_controls()
        from .post_scatter import add_page
        add_page(self)
        from PySide6.QtWidgets import QSizePolicy
        for widget in [*self.left.findChildren(QComboBox),self.catalog,self.variant,self.wave]:
            widget.setMinimumWidth(0);widget.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
            widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            widget.setMinimumContentsLength(3)
        self.views.currentChanged.connect(self.refresh_view_actions)
        self.reader.close();self.reader=SpectralTask(self,track=False)
        from .workers import LatestWorker
        self.preflight=LatestWorker(self);self.preflight.ready.connect(self.wave_profile_ready)
        self.preflight.failed.connect(self.wave_profile_failed)
        self._fukui_probe=LatestWorker(self);self._fukui_probe.ready.connect(self.fukui_profile_ready)
        self._fukui_probe.failed.connect(self.fukui_profile_failed)
        self._pair_signature=None;self._pair_error=None
        self.app.host.server.finished.connect(self.preparation_finished)
        self.app.host.server.failed.connect(self.preparation_failed)
        self._defaults=self.capture_draft()
        for v in (*self.values.values(),*self.points,self.both,self.field,self.decorate,self.overlay,self.render_mode,
                  self.plane_orientation,self.ring_mode,*[v for k,v in self.analysis_vars.items() if k!='threshold'],self.population_refine):
            v.changed.connect(self.queue_draft_changed)
        self.ready=True;self._binding=False
        from fglab_core.gui_themes import palette
        self.theme(palette(self.app.preferences));self.update_recipe();self.update_viewer()
        if not self.app.defer_startup_data('catalog',self.refresh_catalog):self.refresh_catalog()

    def theme(self,p):apply_theme(self,p)

    def build_source(self):
        self.source_bar=QWidget();self.source_bar.setObjectName('postSource');self.root.addWidget(self.source_bar)
        self.source_layout=QGridLayout(self.source_bar);self.source_layout.setContentsMargins(8,5,7,6)
        self.source_layout.setHorizontalSpacing(7);self.source_layout.setVerticalSpacing(3)
        self.catalog=PostSourceSelector(self,self.app,self.source,self.source_index,self.select_source)
        self.variant=QComboBox();self.variant.activated.connect(lambda *a:self.select_variant())
        self.wave=QComboBox();self.wave.setPlaceholderText('Только геометрия');self.wave.activated.connect(self.choose_wave)
        self.source_boxes=[]
        for title,widget in [('Молекула',self.catalog),('Геометрия',self.variant),('Волновая функция',self.wave)]:
            box=QWidget();v=column(box,spacing=3);label=caption(title,'heading');label.setBuddy(widget);v.addWidget(label);v.addWidget(widget)
            self.source_boxes.append(box);widget.currentTextChanged.connect(widget.setToolTip)
        box=QWidget();h=row(box);self.source_state=caption('','subtle');self.source_state.setMinimumWidth(78);h.addWidget(self.source_state,1)
        info=button('',self.source_info);info.setToolTip('Сведения об источнике');info.setAccessibleName(info.toolTip());info.setFixedWidth(29)
        h.addWidget(info);self.icon_buttons.append((info,'mol_more'));self.source_boxes.append(box)
        self._source_compact=None;self.reflow_source(False)

    def reflow_source(self,compact):
        if compact==self._source_compact:return
        self._source_compact=compact
        for i,box in enumerate(self.source_boxes):
            self.source_layout.removeWidget(box)
            self.source_layout.addWidget(box,i//2 if compact else 0,i%2 if compact else i,Qt.AlignmentFlag.AlignBottom)
        for i in range(4):self.source_layout.setColumnStretch(i,1 if i<(2 if compact else 3) else 0)

    def resizeEvent(self,event):
        if hasattr(self,'source_boxes'):self.reflow_source(event.size().width()<680)
        super().resizeEvent(event)

    def ensure_ui(self):return None
    def safe(self,fn):return self.guarded('Постпроцессинг',fn)
    def entry(self,parent,title,key):
        if parent.layout() is None:column(parent)
        self.parameter_labels[key]=title
        box=QWidget();line=row(box)
        label=caption(title);line.addWidget(label,1)
        edit=QLineEdit(str(self.values[key].get()));edit.setFixedWidth(77);label.setBuddy(edit);edit.setAccessibleName(title)
        edit.textEdited.connect(self.values[key].set);self.values[key].changed.connect(lambda v:edit.setText(str(v)))
        line.addWidget(edit);parent.layout().addWidget(box);return edit

    def open_dialog(self,dialog):
        self.dialogs.append(dialog);dialog.finished.connect(lambda *a:self.dialogs.remove(dialog) if dialog in self.dialogs else None);dialog.show();return dialog
    def parameters(self):
        from .post_dialogs import PrecisionDialog
        return self.open_dialog(PrecisionDialog(self))
    def scatter(self):
        from .post_scatter import window
        return window(self)
    def load(self,folder):return self.load_result(folder)
    def idle(self):return self.reader.idle()
    def cancel_local(self):self.cancel()

    def shutdown(self):
        self.cancel();self.scheduler.close();self.reader.close();self.preflight.close();self._fukui_probe.close();self.scatter_task.close()
        self.cp_window.close()
        for dialog in tuple(self.dialogs):dialog.reject()

    def refresh_catalog(self):
        if not self.ready:return
        with self.app.store.catalog_snapshot():
            self.catalog.refresh()
            if self.catalog.currentIndex()<0 and self.catalog.rows:
                ids=set()
                for rec in self.app.store.calculations():
                    if rec.get('kind')=='molecule' and (Path(rec['folder'])/'wavefunction.json').is_file():
                        ids.update(rec.get('geometry_context',{}).get('geometry_ids',[]));ids.update(l.get('id') for l in rec.get('geometry_links',[]))
                def has_wave(r):
                    folder=r.get('result_folder')
                    return r.get('id') in ids or bool(folder and (Path(folder)/'wavefunction.json').is_file())
                src=next((r for r in self.catalog.rows if has_wave(r)),self.catalog.rows[0])
                self.source.set(src['path']);self.source_index.set(src['molecule_index'])
            self.select_source(preserve=True)

    def select_source(self,index=0,preserve=False):
        from fglab_core.molecule_variants import choices
        old=self.variant_rows[self.variant.currentIndex()]['id'] if self.variant_rows and self.variant.currentIndex()>=0 else None
        previous=getattr(self,'source_row',None)
        self.source_row=next((q for q in self.catalog.rows if Path(q['path'])==Path(self.source.get()) and q['molecule_index']==self.source_index.get()),None)
        src=self.source_row;self.all_ion_records=self.app.store.calculations() if src else []
        records=[r for r in self.all_ion_records if r.get('kind')=='molecule' and (src.get('result_folder')==str(r['folder']) or src['id'] in r.get('geometry_context',{}).get('geometry_ids',[]) or any(l.get('id')==src['id'] for l in r.get('geometry_links',[])))]
        if src and Path(src['path']).suffix.lower()=='.cif':
            from fglab_core.molecule_context import geometry_key
            m=self.catalog.molecules_for(src['path'])[src['molecule_index']];key=geometry_key(m.elements,m.xyz)
            records=[r for r in records if (r.get('geometry_context',{}).get('input_geometry_key') or r.get('geometry_context',{}).get('geometry_key'))==key
                     or not r.get('geometry_context',{}).get('input_geometry_key') and r.get('geometry_context',{}).get('molecule_index')==src['molecule_index']]
        self.records=records;self.variant_rows=choices(records,self.app.store.root)
        # A transferred project can retain a property but lack its originating optimization.
        seen={r['id'] for r in self.variant_rows}
        from fglab_core.molecule_context import variant_label
        for r in reversed(records):
            c=r.get('geometry_context',{});vid=c.get('variant_id')
            if vid and vid not in seen and c.get('category') in ('optimized','imported'):
                self.variant_rows.append(dict(id=vid,label=variant_label(c),record=r,time=0));seen.add(vid)
        set_options(self.variant,[r['label'] for r in self.variant_rows])
        from fglab_core.molecule_variants import matches
        waves=[r for r in records if (Path(r['folder'])/'wavefunction.json').is_file()]
        default=next((i for i in reversed(range(len(self.variant_rows))) if any(matches(r,self.variant_rows[i]['id']) for r in waves)),len(self.variant_rows)-1)
        preserve=preserve and previous==src and old is not None
        self.variant.setCurrentIndex(next((i for i,r in enumerate(self.variant_rows) if r['id']==old),default) if preserve else default)
        self.select_variant(preserve=preserve)

    def choose_wave(self,index):
        self._geometry_only_key=self.source_key[1:4] if index==0 and self.source_key else None
        self.select_wave()
    def select_variant(self,preserve=False):
        from fglab_core.molecule_variants import matches
        old=self.wave_folder;variant=self.variant_rows[max(0,self.variant.currentIndex())]['id']
        self.wave_rows=[r for r in self.records if r['kind']=='molecule' and matches(r,variant) and (Path(r['folder'])/'wavefunction.json').is_file()]
        labels=[self.wave_label(r) for r in self.wave_rows]
        set_options(self.wave,['(только геометрия)',*labels] if self.source_row else [])
        default=1 if self.wave_rows else 0
        same_lineage=self.source_key and (str(self.source.get()),self.source_index.get(),variant)==self.source_key[1:4]
        self.wave.setCurrentIndex(next((i+1 for i,r in enumerate(self.wave_rows) if Path(r['folder'])==old),0 if preserve and old is None and same_lineage and self.source_key[1:4]==getattr(self,'_geometry_only_key',None) else default))
        self.select_wave(preserve=preserve)

    @staticmethod
    def wave_label(record):
        c=record.get('geometry_context',{})
        return ' / '.join(str(c.get(k) or '—') for k in ('method','basis','solvent'))+' · '+Path(record['folder']).name

    def source_label(self):
        return self.wave.currentText() or ('Только геометрия' if self.source_molecule else 'Источник не выбран')

    def select_wave(self,preserve=False):
        from fglab_core.molecule_context import geometry_key,input_reference,metadata,read
        from fglab_core.docking import Molecule
        i=self.wave.currentIndex()-1;record=self.wave_rows[i] if 0<=i<len(self.wave_rows) else None
        folder=Path(record['folder']) if record else None
        context={};mol=None;doc={};stamp=None
        variant=self.variant_rows[max(0,self.variant.currentIndex())]
        if record:
            doc=read(folder/'wavefunction.json').get('result',{})
            stamps=[]
            for name in ('wavefunction.json','orca_state/job.json','orca_state/job.gbw'):
                try:t=(folder/name).stat();stamps.append((name,t.st_size,t.st_mtime_ns,t.st_ino))
                except OSError:stamps.append((name,))
            stamp=tuple(stamps)
            if doc.get('elements') and doc.get('geometry_a'):
                mol=Molecule(doc['elements'],np.asarray(doc['geometry_a']),folder.name,'')
            context=record.get('geometry_context',{})
        elif self.source_row:
            if variant['record']:
                rec=variant['record'];data=metadata(rec['folder']);context=rec.get('geometry_context',{})
                mol=Molecule(data['elements'],np.asarray(data['geometry_a']),variant['label'],self.source.get())
            else:
                try:mol=self.catalog.molecules_for(self.source.get())[int(self.source_index.get())]
                except (IndexError,ValueError,OSError,RuntimeError,ImportError) as error:
                    self.app.log('Геометрия: '+str(error));mol=None
                context=(self.catalog.result_sources.get(str(self.source.get()),{}).get('geometry_context') or input_reference(self.app.store,self.source.get(),self.source_index.get()) or {})
        fingerprint=geometry_key(mol.elements,mol.xyz) if mol is not None else None
        key=(self.app.store.identity,str(self.source.get()),self.source_index.get(),variant['id'],fingerprint,str(folder or ''))
        if key==self.source_key and stamp==self.wave_stamp:
            self.refresh_results();self.refresh_fukui_status();return
        old_key=self.source_key
        if old_key:self.save_draft()
        keep=key==old_key
        if not keep:self.cancel();self.hide_result(cancel=False,redraw=False)
        elif self._local_pending:self.cancel()
        self.source_key=key;self.wave_stamp=stamp
        self.wave_folder=folder;self.wave_doc=doc;self.wave_profile=None;self.wave_error=''
        self.source_molecule=mol;self.source_stamp=fingerprint;self.context_ref=context
        if not keep:
            self._restore_draft_for_tool()
            self._show_source(False)
        self.source_status()
        self.refresh_results();self.update_recipe();self.update_viewer();self.refresh_fukui_status()
        if not keep and old_key is not None:self.enable_sampling_if_needed()
        if not keep and not self.app._restoring_project and not self._binding:self.app.autosave_project()

    def _show_source(self,preserve=True):
        self.clear_scientific_layers(False)
        self.preview.molecule_style='ball_stick';self.preview.atom_colors=None
        self.preview.selected=[]
        if self.source_molecule is None:
            self.source_bonds=np.empty((0,2),int);self.preview.clear()
        else:
            self.preview.show(self.source_molecule,preserve_view=preserve)
            self.source_bonds=self.preview.bonds.copy()

    def clear_scientific_layers(self,sync=True):
        self.preview.extra_world_lines=None;self.preview.extra_world_labels=[];self.preview.vector_mesh=None
        if self.preview.colored_surface is not None or self.preview.iso is not None:self.preview.clear_surface()
        if sync:
            from fglab_core.view_layers import sync_layers
            sync_layers(self.preview)

    def from_atoms(self,kind):
        n=2 if kind=='line' else 3;ids=list(self.preview.selected)
        if self.preview.molecule is None or len(ids)!=n:
            MessageBox.information(self,'Точки',f'Выберите на 3D-холсте {n} атома в нужном порядке.');return
        if kind=='plane':self.plane_orientation.set('По трём точкам')
        for i,ident in enumerate(ids):self.points[i].set(' '.join(format(v,'.12g') for v in self.preview.molecule.xyz[ident]))
        self.schedule_sampling_preview()

    def point_from_atom(self,index):
        if self.preview.molecule is None or not self.preview.selected:
            self.status.set('Выберите атом на 3D-холсте.');return
        ident=self.preview.selected[-1]
        self.points[index].set(' '.join(format(v,'.12g') for v in self.preview.molecule.xyz[ident]))

    def set_plane(self,title):
        self.plane_orientation.set(title)
        self.schedule_sampling_preview()

    def begin_sampling_preview(self):
        if not self._sampling_preview:
            self.return_page=self.views.currentWidget() if self.summary else None
            self._result_camera=self.preview.view_state() if self.summary else None
            self._sampling_preview=True;self._fit_sampling_once=True
            self.cp_window.hide()
            same=self.result_matches(self.summary)
            selected=self.preview.selected.copy() if same else []
            if self.summary:self._show_source(same)
            self.preview.set_selection(selected)
            self.sync_views()
            self.update_viewer();self.render_results()
        self.views.setCurrentWidget(self.geometry_page)

    def return_to_result(self):
        if not self._sampling_preview:return
        self.scheduler.cancel(self._preview_after);self._preview_after=None
        self._sampling_preview=False;page=self.return_page;camera=self._result_camera
        self.return_page=self._result_camera=None
        if self.summary:
            self.show_result_geometry(redraw=True);self.preview.restore_view(camera)
            self.sync_views()
            if page is not None and self.views.isTabEnabled(self.views.indexOf(page)):self.views.setCurrentWidget(page)
        else:
            self.clear_scientific_layers();self.sync_views()
        self.update_viewer();self.render_results()

    def cancel(self):
        self.epoch+=1
        if self._local_pending:
            self._local_pending=False;self.status.set('Локальный расчёт отменён.')
        self.app.client_compute.cancel('density-postprocessing');self.reader.cancel()
        if hasattr(self,'build_button'):self.update_gate()

    def start(self):return self.safe(self._start)

    def _start(self):
        from .post_launch import launch
        return launch(self)

    def source_status(self):
        from .post_launch import source_status
        source_status(self)

    def update_gate(self,*unused):
        from .post_launch import update_gate
        update_gate(self)

    def wave_profile_ready(self,packet):
        key,metadata=packet
        if key!=self.wave_stamp:return
        self.wave_profile=metadata;self.wave_error='';self.update_gate()

    def wave_profile_failed(self,error):
        self.wave_error=str(error);self.update_gate()

    def preparation_finished(self,job):
        from .post_launch import finish_preparation
        finish_preparation(self,job)

    def preparation_failed(self,error):
        if self.preparation and self.preparation[0] is None:
            self.preparation=None;self.status.set(str(error));self.update_gate()

    def load_result(self,folder,adopt=True,view=None,restore_state=None):
        self._result_generation+=1
        target=Path(folder);identity=self.app.store.identity;epoch=self.epoch
        def read(cancel):
            summary=read_result(target)
            if not isinstance(summary.get('elements'),list) or not summary.get('geometry_a'):
                raise ValueError('В результате отсутствует сохранённая геометрия.')
            if summary['mode'] in LABELS:
                return summary,read_result_packet(target/'population.json')
            if summary['mode']=='topology':
                return summary,read_result_packet(target/'topology.json')
            from fglab_core.memory_budget import load_npz_array
            file=target/('mesh.npz' if summary['mode']=='isosurface' else 'sampling.npz')
            import zipfile
            with zipfile.ZipFile(file) as z:keys=[Path(n).stem for n in z.namelist()]
            return summary,{k:load_npz_array(file,k) for k in keys if not cancel.is_set()}
        def apply(result):
            if identity!=self.app.store.identity or epoch!=self.epoch:return
            summary,packet=result
            if adopt and not self.result_matches(summary):self.adopt_source(summary)
            self.scheduler.cancel(self._preview_after);self._preview_after=None
            self.close_result_tools()
            self.folder=target;self.summary=summary;self.packet=packet;self._sampling_preview=False
            self._result_camera=self.return_page=None
            if restore_state is None:self.select_tool(tool_for(summary['mode'],summary.get('field','density')),preview=False)
            self.clear_plot();self.sync_views()
            from fglab_core.density_plot_scale import DEFAULT
            self.plot_options={**DEFAULT,**((restore_state or {}).get('plot') or {})}
            self.show_result_geometry(redraw=False)
            if summary['mode'] in LABELS:self.show_atomic_analysis()
            elif summary['mode']=='topology':
                self.load_topology()
            elif summary['mode'] in ('line','plane'):
                self.draw_plot();self.views.setCurrentWidget(self.plot_page)
            else:self.views.setCurrentWidget(self.geometry_page)
            if view:
                page={'geometry':self.geometry_page,'plot':self.plot_page,'table':self.population_result_page,'distribution':self.scatter_page}.get(view)
                if page is not None and self.views.isTabEnabled(self.views.indexOf(page)):self.views.setCurrentWidget(page)
            self.status.set(' · '.join(summary.get('warnings',[])) or 'Результат открыт.')
            self.refresh_results();self.update_viewer();self.update_gate();self.app.autosave_project()
            if (restore_state or {}).get('active_preview'):self.schedule_sampling_preview()
        def failed(error):
            if epoch==self.epoch and identity==self.app.store.identity:self.status.set(str(error));MessageBox.warning(self,'Постпроцессинг',str(error))
        self.reader.submit(read,apply,failed)

    def adopt_source(self,summary):
        wave=summary.get('source_wavefunction')
        wave=str((self.app.store.root/wave).resolve()) if wave else None
        reference=summary.get('geometry_reference') or {}
        records=self.app.store.calculations()
        record=next((r for r in records if wave and Path(r['folder']).resolve()==Path(wave)),None)
        if record:reference={**reference,**record.get('geometry_context',{})}
        ids=reference.get('geometry_ids',[]);variant=reference.get('variant_id') or 'input'
        from fglab_core.molecule_context import geometry_key
        wanted=reference.get('input_geometry_key') or (geometry_key(summary.get('elements'),summary.get('geometry_a')) if variant=='input' and not record else None)
        self.catalog.refresh()
        matches=[r for r in self.catalog.rows if r['id'] in ids]
        if reference.get('molecule_index') is not None:matches=[r for r in matches if r['molecule_index']==reference['molecule_index']]
        for r in matches:
            if wanted:
                try:m=self.catalog.molecules_for(r['path'])[r['molecule_index']]
                except (OSError,ValueError,IndexError,RuntimeError):continue
                if geometry_key(m.elements,m.xyz)!=wanted:continue
            elif Path(r['path']).suffix.lower()=='.cif' and len(matches)>1:
                # Older records can lack the input key but use the same
                # orientation and atom order as the source CIF molecule.
                try:m=self.catalog.molecules_for(r['path'])[r['molecule_index']]
                except (OSError,ValueError,IndexError,RuntimeError):continue
                if geometry_key(m.elements,m.xyz)!=geometry_key(summary.get('elements'),summary.get('geometry_a')):continue
            self.source.set(r['path']);self.source_index.set(r['molecule_index']);self.catalog.sync()
            self.select_source(preserve=True)
            index=next((i for i,v in enumerate(self.variant_rows) if v['id']==variant),None)
            if index is None:break
            self.variant.setCurrentIndex(index);self.select_variant(preserve=True)
            index=next((i+1 for i,v in enumerate(self.wave_rows) if wave and Path(v['folder']).resolve()==Path(wave)),0)
            self.wave.setCurrentIndex(index);self.select_wave()
            if not wave or self.wave_folder and str(self.wave_folder.resolve())==wave:return
            break
        # The record is still usable for viewing with its own frozen geometry.
        # Do not silently run from the previously selected source.
        self.source.set('');self.source_index.set(0);self.catalog.sync();self.select_source()

    def close_result_tools(self):
        self.cp_window.hide()
        if getattr(self,'plot_settings_window',None):
            self.plot_settings_window.reject();self.plot_settings_window.deleteLater();self.plot_settings_window=None
        self.scatter_task.cancel();self._scatter_folder=None

    def show_result_geometry(self,redraw):
        from fglab_core.docking import Molecule
        s=self.summary;self.clear_scientific_layers(False);self.preview.molecule_style='ball_stick'
        self.preview.atom_colors=None;self.preview.selected=[]
        self.preview.show(Molecule(s['elements'],np.array(s['geometry_a']),'Молекула',''),preserve_view=False)
        if s['mode']=='isosurface':self.draw_surface(select=False)
        if redraw and s['mode']=='topology':self.draw_topology()
        if redraw and s['mode'] in LABELS:
            self.draw_atomic_analysis();self.population_pick()

    def hide_result(self,cancel=True,redraw=True):
        if cancel:self._result_generation+=1;self.reader.cancel()
        self.scheduler.cancel(self._preview_after);self._preview_after=None
        self.close_result_tools();self.summary=None;self.folder=None;self.packet={}
        self._sampling_preview=False;self.return_page=self._result_camera=None
        self.cp_table.clear();self.clear_plot()
        if redraw:self._show_source(True)
        self.sync_views();self.update_viewer();self.render_results()
        if cancel and not self.app._restoring_project:self.app.autosave_project()

    def view_key(self,page):
        return {self.geometry_page:'geometry',self.plot_page:'plot',self.population_result_page:'table',self.scatter_page:'distribution'}.get(page,'geometry')

    def sync_views(self):
        mode=self.summary['mode'] if self.summary and not self._sampling_preview else None
        policy=((self.plot_page,mode in ('line','plane')),
                (self.population_result_page,mode in LABELS or mode=='topology'),
                (self.scatter_page,bool(mode and self.scatter_available())))
        for page,on in policy:
            index=self.views.indexOf(page);self.views.setTabEnabled(index,on);self.views.setTabVisible(index,on)
        if not self.views.isTabEnabled(self.views.currentIndex()):self.views.setCurrentWidget(self.geometry_page)
        self.refresh_view_actions();self.changed.emit()

    def clear_plot(self):
        if hasattr(self, 'figure'):
            self.figure._fglab_result_folder=None
            self.figure.clear()
            self.canvas.draw_idle()
        self.views.setCurrentWidget(self.geometry_page)
        self.views.setTabEnabled(self.views.indexOf(self.plot_page),False)
        if hasattr(self, 'population_result_page'):
            self.views.setTabEnabled(self.views.indexOf(self.population_result_page),False)

    def draw_surface(self,select=True):
        p = self.packet
        t = p['triangles']
        values = p.get('values')
        norm = p['normals']
        from matplotlib.colors import to_rgba
        if values is not None and values.size:
            from fglab_core.scalar_colors import rgba
            low = min(float(np.min(values)), 0)
            high = max(float(np.max(values)), 0)
            style = {'minimum': low if low < 0 else -1e-12, 'maximum': high if high > 0 else 1e-12, 'negative': '#124acb', 'positive': '#dc2929', 'neutral': '#31c559' if self.summary.get('overlay') == 'signed' else '#ffffff', 'smoothing_a': 0}
            style_file = self.folder / 'display-style.json'
            if style_file.is_file():
                style.update(json.loads(style_file.read_text(encoding='utf-8-sig')))
            from fglab_core.surface_diffusion import smooth
            from fglab_core.project_store import atomic_json
            self.preview.set_colored_surface(t, rgba(smooth(t, values, style.get('smoothing_a', 0)), style, 0.8), norm)
            self.preview.surface_scalar = {'triangles': t, 'values': values, 'normals': norm, 'style': style, 'units': FIELDS[self.summary['overlay']][1], 'save_style': lambda value: atomic_json(style_file, value)}
        else:
            colors = np.array([to_rgba('#dc2929' if sign > 0 else '#124acb', 0.8) for sign in p['phase']]).reshape(-1, 4)
            self.preview.set_colored_surface(t, colors, norm)
        self.preview.fit_view()
        if select:self.views.setCurrentWidget(self.geometry_page)

    def draw_plot(self):
        from fglab_qt.density_plot import draw
        draw(self)

    def plot_settings(self):
        from fglab_qt.density_plot import settings_window
        window=settings_window(self)
        if not getattr(window,'_post_autosave',False):
            for value in window.plot_vars.values():value.changed.connect(lambda *a:self.app.autosave_project())
            window._post_autosave=True
        return window

    def load_topology(self):
        self.cp_table.clear();self.topology_table.clear()
        for r in self.packet['critical_points']:
            self.topology_table.add_record(key=str(r['id']), values=(r['id'],r['kind'],f"{r['rho']:.5g}",f"{r['laplacian']:.5g}",f"{r['gradient_norm']:.2g}"))
            self.cp_table.add_record(key=str(r['id']), values=(r['id'], r['kind'], f"{r['rho']:.5g}", f"{r['laplacian']:.5g}", f"{r['gradient_norm']:.2g}"))
        p = self.packet
        c = p['counts']
        value = p['poincare_hopf']
        self.topology_note.set(f"Пуанкаре–Хопф: N−B+R−C = {c['NCP']} − {c['BCP']} + {c['RCP']} − {c['CCP']} = {value}; ожидается 1 — " + ('совпадает.' if value == 1 else 'не совпадает.') + '\nКонечный поиск: равенство не доказывает полноту найденных CP.')
        self.table_stack.setCurrentWidget(self.topology_table_page)
        self.draw_topology()
        self.views.setCurrentWidget(self.geometry_page)

    def draw_topology(self):
        if self._sampling_preview or not self.summary or self.summary['mode'] != 'topology':
            return
        p = self.packet
        segments = []
        colors = []
        for path in p['paths'] if self.cp_visible['paths'].get() else []:
            points = np.array(path['points_a'])
            segments.extend(np.stack((points[:-1], points[1:]), axis=1))
            colors.extend(['#89562e' if path['complete'] else '#e29837'] * (len(points) - 1))
        from matplotlib.colors import to_rgba
        self.preview.extra_world_lines = (np.array(segments).reshape(-1, 2, 3), np.asarray([to_rgba(c) for c in colors]).reshape(-1, 4), np.full(len(segments), 2.0))
        selected = self.cp_table.selected_keys()
        palette = {'NCP': '#7354ba', 'BCP': '#dc2929', 'RCP': '#22a358', 'CCP': '#206bce'}
        self.preview.extra_world_labels = [(r['xyz_a'], str(r['id']), '#e4aa00' if str(r['id']) in selected else palette[r['kind']]) for r in p['critical_points'] if self.cp_visible[r['kind']].get()]
        from fglab_core.gl_scene import unit_sphere
        unit = unit_sphere(10).reshape(-1, 3, 3)
        triangles = []
        shades = []
        for r in p['critical_points']:
            if not self.cp_visible[r['kind']].get():
                continue
            color = '#e4aa00' if str(r['id']) in selected else palette[r['kind']]
            triangles.append(unit * (0.085 if str(r['id']) in selected else 0.055) + np.asarray(r['xyz_a']) - self.preview.origin)
            shades.append(np.tile(to_rgba(color), (len(unit), 3, 1)))
        self.preview.vector_mesh = (np.concatenate(triangles), np.concatenate(shades), np.tile(unit, (len(triangles), 1, 1))) if triangles else None
        self.preview.molecule_style = 'wire'
        self.preview.refresh_appearance()
        from fglab_core.view_layers import sync_layers
        sync_layers(self.preview)

    def export_csv(self):
        if not self.folder or not hasattr(self, 'packet'):
            return
        file = QFileDialog.getSaveFileName(self,'CSV','','CSV (*.csv)')[0]
        if not file:
            return
        import csv
        with open(file, 'w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream)
            p = self.packet
            s = self.summary
            if s['mode'] in LABELS:
                from fglab_core.population_analysis import csv_rows
                writer.writerows(csv_rows(p))
                return
            if s['mode'] == 'topology':
                writer.writerow(['id', 'type', 'x_A', 'y_A', 'z_A', 'rho_e_bohr3', 'laplacian_e_bohr5', 'gradient_au'])
                writer.writerows(([r['id'], r['kind'], *r['xyz_a'], r['rho'], r['laplacian'], r['gradient_norm']] for r in p['critical_points']))
            elif s['mode'] == 'line':
                writer.writerow(['distance_A', s['field'] + ' [' + FIELDS[s['field']][1] + ']'] + ([s['overlay'] + ' [' + FIELDS[s['overlay']][1] + ']'] if s.get('overlay') else []))
                writer.writerows(zip(p['distance_a'], p['values'], *([p['mapped']] if s.get('overlay') else [])))
            elif s['mode'] == 'plane':
                writer.writerow(['u_A', 'v_A', s['field'] + ' [' + FIELDS[s['field']][1] + ']'] + ([s['overlay'] + ' [' + FIELDS[s['overlay']][1] + ']'] if s.get('overlay') else []))
                for i, u in enumerate(p['axis_a']):
                    for j, v in enumerate(p['axis_a']):
                        writer.writerow([u, v, p['values'][i, j]] + ([p['mapped'][i, j]] if s.get('overlay') else []))
            else:
                writer.writerow(['x_A', 'y_A', 'z_A'] + ([s['overlay'] + ' [' + FIELDS[s['overlay']][1] + ']'] if s.get('overlay') else []))
                writer.writerows(([*point, *([p['values'].ravel()[i]] if s.get('overlay') else [])] for i, point in enumerate(p['triangles'].reshape(-1, 3))))

    def export_png(self):
        if not self.folder:
            return
        file = QFileDialog.getSaveFileName(self,'PNG','','PNG (*.png)')[0]
        if file:
            if self.views.currentWidget() is self.scatter_page:
                self.scatter_figure.savefig(file,dpi=180,bbox_inches='tight')
            elif self.views.currentWidget() is self.plot_page and hasattr(self,'figure'):
                self.figure.savefig(file, dpi=180, bbox_inches='tight')
            else:
                self.preview.export_png(file)

    def export_cube(self):
        if not self.folder or not (self.folder / 'field.cube').is_file():
            MessageBox.information(self, 'CUBE', 'CUBE сохраняется для 3D-сетки.')
            return
        file = QFileDialog.getSaveFileName(self,'CUBE','','Gaussian CUBE (*.cube)')[0]
        if file:
            __import__('shutil').copyfile(self.folder / 'field.cube', file)

    def document(self):
        from .post_drafts import document
        return document(self)

    def restore(self,document):
        from .post_drafts import restore
        return restore(self,document)

    def restore_source(self,d):
        from .post_drafts import restore_source
        return restore_source(self,d)

    def clear(self):
        self.saved={};self.cancel();self.preflight.cancel();self._fukui_probe.cancel()
        self.source_key=None;self.wave_stamp=None;self.source_molecule=None;self.wave_folder=None
        self.source_stamp=None;self.context_ref={};self.drafts.clear();self._draft_timer=None
        self.wave_ready=False;self.wave_can_prepare=False;self._grid_hint=None;self.wave_doc={};self.wave_error='';self.wave_profile=None
        self.fukui_sources={};self.preparation=None;self._pair_signature=None;self._pair_error=None;self._ion_catalog=None
        self.all_results={};self._result_cache.clear();self.hide_result(cancel=False,redraw=False)
        self.source.set('');self.source_index.set(0);self.preview.clear()
        self._binding=True
        try:self.tool='fields';self.apply_draft(self._defaults)
        finally:self._binding=False
        self.refresh_catalog()

    from .post_drafts import (capture_draft,apply_draft,save_draft,_restore_draft_for_tool,
        select_tool,queue_draft_changed,reset_recipe,take_parameters,new_contour,parameter_notes)
    from .post_scatter import scatter_available,refresh_scatter
    from .post_picking import pick_result,select_cp

def read_result_packet(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))
