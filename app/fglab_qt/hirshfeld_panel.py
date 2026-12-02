"""Qt Hirshfeld controller with the original surface and mapping algorithms."""
from pathlib import Path
import hashlib,json,numpy as np
from PySide6.QtWidgets import QWidget,QVBoxLayout,QLabel
from shiboken6 import isValid
from .panel_base import ScientificPanel
from .qt_state import field
from .record_table import RecordTable
from .geometry_selector import GeometrySelector
from .message_boxes import MessageBox
from .hirshfeld_actions import HirshfeldActions
from .fingerprint_window import FingerprintWindow,CONTACT_MODES
from fglab_core.render_mesh import CE_RESOLUTIONS,DEFAULT_BLUR_A,MAX_BLUR_A
DRAW_MODES={'Непрозрачная':'opaque','Прозрачная':'transparent','Сетка':'wireframe'}
class HirshfeldWorkspace(HirshfeldActions,ScientificPanel):
    def __init__(self,parent,panel):
        super().__init__(parent,panel.app);self.panel=panel;self.hdata=self.hsummary=self.fingerprint=self.fingerprint_window=None;self.contact_type=None;self.fingerprint_mode='combined';self.contact_surface_folder=None;self.network=None;self.mode=None;self.pending=None;self.dialogs={};self.surface_folder=self.network_folder=None;self.surface_catalog={};self.surface_views={};self.active_key=None;self._source_token=None;self.mesh=self.mesh_info=None;self.density_model=field('thakkar',self);self.normalize_h=field(True,self);self.central_display=field('',self);self.calculation_species=field(0,self);panel.values['central'].changed.connect(lambda *args:self.sync_central_label());self.view_mode=field('Поверхность',self);self.geometry_choice=GeometrySelector(self,self.app,panel.cif,{'.cif'},lambda path:panel.load_crystal_path(path,'hirshfeld'))
        from .molecule_preview import MoleculePreview
        self.preview=MoleculePreview(self,self.app,compact_toolbar=False);self.preview.information_provider=self.context_information;self.preview.on_crystal_scope=self.render_scene;self.result_records={};self.network_summary=None;self.framework_model_initialized=False;self._surface_geometry_key=None;self.contacts_visible=field(True,self);self.opacity=field(.8,self);self.render_mode=field('opaque',self);self.display_quality=field('Полная сетка',self);self._display_mesh_cache=None;self.blur=field(DEFAULT_BLUR_A,self);self.color_auto=field(True,self);self.color_low=field('-0.4',self);self.color_high=field('0.8',self);self._blur_cache=None;self.color_limits=None;self.network_visible=False;self.compute_esp=field(False,self);self.manual_field_kind='d_norm'
        from .surface_layers import SurfaceLayers
        self.layers=SurfaceLayers(self);self.preview.network_information_provider=self.network_information;self.preview.network_parameters_provider=lambda:self.parameters('framework');self.ready=True
    def show_surfaces(self):self.refresh_results();return self.layers.show()
    def select_preview(self,network=False):self.panel.result_preview=self.preview;self.panel.figure=None;self.view_mode.set('Сетка' if self.mode=='framework' else 'Поверхность')
    def parameters(self,mode):
        from .nci_dialogs import HSParameters
        return self.panel.studio.dialog('hs_'+mode,lambda:HSParameters(self,mode))
    def drawing_options(self):
        from .nci_dialogs import HSDrawing
        return self.panel.studio.dialog('hs_drawing',lambda:HSDrawing(self))
    def update_alpha_control(self):self.update_energy_buttons()
    def update_energy_buttons(self):self.layers.refresh_window()
    def surface_information(self):
        from .surface_information import show
        return show(self)
    def update_information(self):
        from .surface_information import update
        update(self);self.update_energy_buttons()

    def central_choices(self):
        c = self.panel.crystal
        self.representatives = []
        if c is not None:
            from fglab_core.crystal import independent_instances
            self.representatives = independent_instances(c)
        self.sync_central_label()

    def sync_central_label(self):
        c = self.panel.crystal
        if c is None:
            return
        try:
            index = int(self.panel.values['central'].get()) - 1
            species = c.instances[index].species
            if index < 0:
                raise ValueError()
            self.central_display.set(str(species + 1) + ' · ' + c.species[species].formula)
            self.calculation_species.set(species)
        except (ValueError, IndexError):
            self.central_display.set('')

    def select_species(self, species):
        crystal=self.panel.crystal
        if crystal is None:
            return
        from fglab_core.crystal import independent_instances
        index=independent_instances(crystal)[species]
        self.panel.values['central'].set(str(index+1))
        self.preview.crystal_context=(crystal,index)
        self.color_auto.set(True)
        self.update_information()
        self.render_scene()

    def display_molecules(self,molecule,*,bonds,groups,preserve_view):
        crystal=self.panel.crystal
        origin=None
        if crystal is not None and self.preview.crystal_scope['scope']=='molecule':
            from fglab_core.docking import Molecule
            keep=np.ones(len(molecule.xyz),bool)
            visibility=self.layers.molecule_visibility
            for member in self.preview.visible_instances:
                if not visibility.get(crystal.instances[member['index']].species,False):
                    keep[member['offset']:member['offset']+member['count']]=False
            if not keep.all():
                xyz=np.asarray(molecule.xyz)
                mapping=np.full(len(keep),-1,int)
                mapping[keep]=np.arange(int(keep.sum()))
                indices=np.flatnonzero(keep)
                bonds=np.asarray(bonds,int).reshape(-1,2)
                bonds=mapping[bonds[keep[bonds].all(axis=1)]]
                groups={key:[int(mapping[i]) for i in values if keep[i]] for key,values in groups.items()}
                origin=xyz.mean(0) if len(xyz) else None
                elements=[molecule.elements[i] for i in indices]
                molecule=Molecule(elements,xyz[keep],molecule.name,molecule.source)
                self.preview.selected=[int(mapping[i]) for i in self.preview.selected if 0<=i<len(keep) and keep[i]]
        self.preview.show(molecule,bonds=bonds,groups=groups,preserve_view=preserve_view,origin=origin)

    def calculate_esp(self):
        return self.parameters('esp')

    def _remember_view(self):
        if self.active_key and self.preview.molecule is not None:
            self.surface_views[self.active_key] = self.preview.view_state()

    def source_key(self, cif=None, block=None, index=None):
        cif = cif or self.panel.cif.get()
        if not cif or not Path(cif).is_file():
            return None
        c = self.panel.crystal
        block = block if block is not None else c.block if c is not None else ''
        index = int(self.panel.values['central'].get()) - 1 if index is None else int(index)
        return hashlib.sha256(Path(cif).read_bytes()).hexdigest() + ':' + block + ':' + str(index)

    def discover_surfaces(self):
        for record in self.app.store.calculations():
            if record['mode'] != 'hirshfeld':
                continue
            folder = Path(record['folder'])
            try:
                data = json.loads((folder / 'summary.json').read_text(encoding='utf8'))
                cif = data.get('source_cif')
                central = int(data.get('central', 0))
                if cif and Path(cif).is_file():
                    from fglab_core.crystal import read_crystal
                    c = read_crystal(cif)
                    h = data.get('hirshfeld', {})
                    import numpy as np
                    if not 0 <= central < len(c.instances):
                        continue
                    instance = c.instances[central]
                    if c.species[instance.species].elements != h.get('elements') or np.shape(instance.xyz) != np.shape(h.get('source_geometry_a', h.get('geometry_a'))) or (not np.allclose(instance.xyz, h.get('source_geometry_a', h['geometry_a']), atol=1e-05)):
                        continue
                    if data.get('source_cif_sha256') and hashlib.sha256(Path(cif).read_bytes()).hexdigest() != data['source_cif_sha256']:
                        continue
                    key = self.source_key(cif, c.block, central)
                    if key:
                        self.surface_catalog.setdefault(key, str(folder))
            except (OSError, ValueError, KeyError):
                continue

    def set_crystal(self, autoload=True):
        self.layers.refresh_window()
        c = self.panel.crystal
        if c is None:
            return
        token = self.source_key(index=0)
        changed = token != self._source_token
        if changed:
            self.clear()
            self._source_token = token
            self.panel.values['central'].set('1')
            self.panel.restoring = True
            try:
                for key, var in self.panel.values.items():
                    var.set(self.panel.defaults[key])
                self.panel.cp.set(False)
            finally:
                self.panel.restoring = False
            self.panel.atomic_basis.set('def2-svp')
        self.central_choices()
        self.refresh_results()
        self.layers.refresh_window()
        if autoload and (changed or self.preview.molecule is None):
            self.show_crystal(new_source=True)

    def show_crystal(self, new_source=False):
        c = self.panel.crystal
        if c is None:
            return
        index = int(self.panel.values['central'].get()) - 1
        if not 0 <= index < len(c.instances):
            index = 0
            self.panel.values['central'].set('1')
        self.unload_result()
        self.preview.crystal_scope = {'scope': 'molecule', 'repeats': [1, 1, 1], 'radius': 8.0}
        self.preview.crystal_context = (c, index)
        self.refresh_results()
        matches = []
        for label, row in self.result_records.items():
            if row['mode'] == 'hirshfeld':
                central = int(row['summary'].get('central', 0))
                if 0 <= central < len(c.instances) and c.instances[central].species == c.instances[index].species:
                    matches.append(row)
        if not matches and new_source:
            matches = list(self.result_records.values())
        if matches:
            self.panel.load_result(matches[-1]['folder'])
        else:
            self.render_scene(preserve=False)

    def refresh_results(self):
        token = self.source_key(index=0)
        gid = 'g_' + token.split(':', 1)[0] if token else None
        self.result_records = {}
        for record in self.app.store.calculations():
            if record.get('mode') not in ('hirshfeld', 'framework', 'hirshfeld_esp') or not any((l.get('id') == gid for l in record.get('geometry_links', []))):
                continue
            folder = Path(record['folder'])
            try:
                summary = json.loads((folder / 'summary.json').read_text(encoding='utf8'))
            except (OSError, ValueError):
                continue
            label = ('Поверхность Хиршфельда' if record['mode'] == 'hirshfeld' else 'Сетка взаимодействий') + ' · ' + folder.name
            if record['mode'] == 'hirshfeld':
                label += ' · молекула ' + str(int(summary.get('central', 0)) + 1)
            self.result_records[label] = {**record, 'summary': summary}

    def unload_result(self, keep_fingerprint=False, keep_network=False):
        network = (self.network_summary, self.network_folder, self.network_visible) if keep_network else (None, None, False)
        window = getattr(self.preview, 'drawing_window', None)
        if window is not None and isValid(window):
            window.close()
        if self.pending is not None:
            self.scheduler.cancel(self.pending)
            self.pending = None
        if self.fingerprint_window and (not keep_fingerprint):
            self.fingerprint_window.close(redraw=False)
        self.hdata = self.hsummary = self.fingerprint = self.mesh = self.mesh_info = None
        self.standalone_esp_folder = None
        self.contact_type = None
        self.contact_surface_folder = None
        self.folder = self.surface_folder = self.network_folder = None
        self.network_summary = None
        self.mode = 'molecule'
        self.active_key = None
        self._surface_geometry_key = None
        self._blur_cache = None
        self.color_limits = None
        self.preview.hirshfeld_active = False
        self.preview.atom_colors = None
        self.preview.network_layer = None
        self.panel.folder = None
        self.network_summary, self.network_folder, self.network_visible = network
        self.update_energy_buttons()
        self.update_information()

    def context_information(self):
        if self.mode == 'framework' and self.network_summary:
            return self.network_information()
        if self.mode == 'hirshfeld':
            return self.surface_information()
        MessageBox.information(self, 'Информация', 'Для выбранной геометрии результат не выбран.')

    def render_scene(self, preserve=True):
        self.layers.refresh_window()
        if self.hdata is not None:
            return self.render_surface(preserve)
        from fglab_core.crystal_geometry import geometry
        from fglab_qt.scientific_drawing import crystal_controls as controls
        c = self.panel.crystal
        if c is None:
            return
        index = self.preview.crystal_context[1] if self.preview.crystal_context else int(self.panel.values['central'].get()) - 1
        self.preview.crystal_context = (c, index)
        molecule, bonds, groups, members = self.layers.molecule_geometry(index, network=self.network_visible and self.network_summary is not None)
        self.preview.visible_instances = members
        from fglab_core.network_display import molecule_colors
        self.preview.atom_colors = molecule_colors(self.network_summary, c, members, len(molecule.xyz)) if self.network_visible and self.network_summary is not None else None
        self.preview.network_layer = self.network_summary if self.network_visible else None
        self.display_molecules(molecule,bonds=bonds,groups=groups,preserve_view=preserve)
        self.preview.crystal_context = (c, index)
        self.preview.crystal_provider = lambda frame: controls(self.preview, frame)
        from fglab_core.view_layers import sync_layers
        sync_layers(self.preview)
        self.select_preview()
        self.layers.update_molecule_controls()

    def ensure_framework_default(self):
        if not self.framework_model_initialized:
            self.panel.values['model'].set('CE-B3LYP')
            self.framework_model_initialized = True

    def scale_edited(self, event=None):
        values = (self.color_low.get(), self.color_high.get())
        if self.color_auto.get() and values == getattr(self, '_automatic_scale_text', None):
            return
        try:
            low, high = (float(v.replace(',', '.')) for v in values)
            if low >= high:
                return
        except ValueError:
            return
        self.manual_field_kind = self.selected_field_kind()
        self.color_auto.set(False)
        self.schedule_surface()

    def apply_manual_scale(self):
        self.manual_field_kind = self.selected_field_kind()
        self.color_auto.set(False)
        self.render_surface()

    def change_render_mode(self):
        self.update_alpha_control()
        self.render_surface()

    def _load_context(self, folder, summary):
        import numpy as np
        cif = summary.get('source_cif')
        index = summary.get('central')
        h = summary['hirshfeld']
        if not cif:
            try:
                cif = json.loads((folder / 'input.json').read_text(encoding='utf8')).get('cif')
            except (OSError, ValueError):
                pass
        if not cif and self.panel.crystal is not None:
            c = self.panel.crystal
            for i, instance in enumerate(c.instances):
                if c.species[instance.species].elements == h['elements'] and np.shape(instance.xyz) == np.shape(h.get('source_geometry_a', h['geometry_a'])) and np.allclose(instance.xyz, h.get('source_geometry_a', h['geometry_a']), atol=1e-05):
                    cif = self.panel.cif.get()
                    index = i
                    break
        if cif and Path(cif).is_file():
            from fglab_core.crystal import read_crystal
            c = read_crystal(cif)
            index = int(index or 0)
            if 0 <= index < len(c.instances) and c.species[c.instances[index].species].elements == h['elements'] and (np.shape(c.instances[index].xyz) == np.shape(h.get('source_geometry_a', h['geometry_a']))) and np.allclose(c.instances[index].xyz, h.get('source_geometry_a', h['geometry_a']), atol=1e-05) and (not summary.get('source_cif_sha256') or hashlib.sha256(Path(cif).read_bytes()).hexdigest() == summary['source_cif_sha256']):
                self.panel.cif.set(cif)
                self.panel.crystal = c
                self.central_choices()
                self.panel.values['central'].set(str(index + 1))
                return self.source_key(cif, c.block, index)
        self.panel.crystal = None
        return None

    def load_result(self, folder, summary):
        self.layers.refresh_window()
        import numpy as np
        from fglab_core.docking import find_bonds
        folder = Path(folder)
        if summary['mode'] == 'hirshfeld_esp':
            return self.load_esp_result(folder, summary)
        cif = summary.get('source_cif')
        record = next((r for r in self.app.store.calculations() if Path(r['folder']) == folder), None)
        if record:
            source = next((l['path'] for l in record.get('geometry_links', []) if Path(l['path']).suffix.lower() == '.cif' and Path(l['path']).is_file()), None)
            if source:
                cif = source
                summary = {**summary, 'source_cif': source}
        if cif and Path(cif).is_file():
            from fglab_core.crystal import read_crystal
            self.panel.cif.set(cif)
            self.panel.crystal = read_crystal(cif)
            self.set_crystal(autoload=False)
        if summary['mode'] == 'framework':
            self.load_energy_result(folder, summary)
            self.refresh_results()
            return
        preserve = self.preview.molecule is not None
        previous = self.active_key
        self.unload_result(keep_fingerprint=summary['mode'] == 'hirshfeld', keep_network=True)
        self.folder = folder
        self.mode = summary['mode']
        settings = summary.get('settings', {})
        self.panel.restoring = True
        try:
            keys = ('hirshfeld_step_a',) if self.mode == 'hirshfeld' else tuple((k for k in self.panel.values if k != 'central'))
            for key in keys:
                if key in settings:
                    self.panel.values[key].set(str(settings[key]))
            if self.mode == 'hirshfeld':
                self.panel.atomic_basis.set(settings.get('basis', 'def2-svp'))
                self.density_model.set(settings.get('hirshfeld_density', 'thakkar'))
                self.normalize_h.set(bool(settings.get('hirshfeld_normalize_h', True)))
        finally:
            self.panel.restoring = False
        if self.mode == 'hirshfeld':
            from fglab_core.fingerprint import FingerprintData
            from fglab_core.surface_mesh import prepare_mesh, contact_distances
            self.loaded_summary = summary
            self.surface_folder = self.folder
            h = summary['hirshfeld']
            self.active_key = self._load_context(self.folder, summary)
            if self.active_key:
                self.surface_catalog[self.active_key] = str(self.folder)
            with np.load(self.folder / 'hirshfeld.npz', allow_pickle=False) as data:
                self.hdata = {name: data[name] for name in data.files}
            d = self.hdata
            self.hsummary = h
            self.fingerprint = FingerprintData.from_arrays(d, h)
            self.contact_type = None
            if all((n in d for n in ('vertices_a', 'faces', 'vertex_normals', 'vertex_d_norm'))):
                vertices, faces, normals, dnorm = (d[n] for n in ('vertices_a', 'faces', 'vertex_normals', 'vertex_d_norm'))
                if vertices.ndim != 2 or vertices.shape[1] != 3 or faces.ndim != 2 or (faces.shape[1] != 3) or (normals.shape != vertices.shape) or (dnorm.shape != (len(vertices),)) or (faces.min() < 0) or (faces.max() >= len(vertices)) or (not all((np.isfinite(v).all() for v in (vertices, normals, dnorm)))):
                    raise ValueError('Повреждены вершины поверхности.')
                metrics = h.get('mesh_topology')
                if not metrics:
                    _, _, _, metrics = prepare_mesh(d['triangles_a'])
            else:
                vertices, faces, normals, metrics = prepare_mesh(d['triangles_a'])
                dnorm = contact_distances(vertices, h['elements'], h['geometry_a'], h['external_elements'], d['external_xyz_a'])
            if not h.get('surface_refinement'):
                from fglab_core.hirshfeld_refine import smooth_normals
                normals = smooth_normals(vertices, faces, normals)
            self._blur_cache = None
            self.mesh = (vertices, faces, normals, dnorm)
            self.mesh_info = metrics
            self.layers.seed(self.folder, summary, self.hdata, self.mesh, metrics)
            self._bonds = find_bonds(h['elements'], np.asarray(h['geometry_a']))
            if self.panel.crystal is not None:
                self.preview.crystal_context = (self.panel.crystal, int(self.panel.values['central'].get()) - 1)
            self.render_surface(preserve=preserve)
            if self.active_key in self.surface_views:
                self.preview.restore_view(self.surface_views[self.active_key])
            if self.fingerprint_window:
                self.fingerprint_window.set_data(self.folder)
            self.update_information()
        else:
            raise ValueError('Неизвестный тип результата кристалла.')
        self.panel.folder = self.folder
        self.refresh_results()

    def schedule_surface(self):
        if self.pending is None:
            self.pending = self.scheduler.call_later(60, self.render_surface)

    def render_surface(self, preserve=True):
        self.layers.refresh_window()
        if self.pending is not None:
            self.scheduler.cancel(self.pending)
            self.pending = None
        if self.hdata is None or self.mesh is None:
            return
        import numpy as np
        from fglab_core.docking import Molecule
        from fglab_core.crystal_geometry import geometry
        from fglab_qt.scientific_drawing import crystal_controls as controls
        from fglab_core.network_display import molecule_colors
        from fglab_core.view_layers import sync_layers
        h = self.hsummary
        c = self.panel.crystal
        scope = self.preview.crystal_scope
        network = self.network_summary if self.network_visible else None
        visible = tuple(((i, r['folder'], r['visible'], r.get('clones', False)) for i, r in sorted(self.layers.records.items())))
        geometry_key = (id(self.mesh), repr(scope), visible, tuple(self.layers.visible_molecules()), id(network), self.preview.crystal_context[1] if self.preview.crystal_context else None, bool(self.contacts_visible.get()))
        try:
            if geometry_key != self._surface_geometry_key:
                index = self.preview.crystal_context[1] if self.preview.crystal_context else int(self.panel.values['central'].get()) - 1
                surface_index = int(self.loaded_summary.get('central', index))
                if c is not None:
                    base, bonds, groups, members = self.layers.molecule_geometry(index, network=network is not None)
                else:
                    base = Molecule(list(h['elements']), np.asarray(h['geometry_a']), 'Хиршфельд', '')
                    bonds = self._bonds
                    groups = {'Молекула': range(len(base.elements))}
                    members = [{'index': surface_index, 'shift': [0, 0, 0], 'offset': 0, 'count': len(base.elements)}]
                if c is not None:
                    base, bonds, groups, members = self.layers.augment_geometry(base, bonds, groups, members)
                self.preview.visible_instances = members
                self.preview.atom_colors = molecule_colors(network, c, members, len(base.xyz)) if network is not None and c is not None else None
                self.display_molecules(base,bonds=bonds,groups=groups,preserve_view=preserve)
                if c is not None:
                    self.preview.crystal_context = (c, index)
                    self.preview.crystal_provider = lambda frame: controls(self.preview, frame)
                self._surface_geometry_key = geometry_key
            self.mode = 'hirshfeld'
            self.preview.network_layer = network
            self.preview.hirshfeld_active = True
            self.select_preview()
            triangles, colors, normals, probe = self.layers.compose((self.folder, *self.mesh[:3], None))
            self.preview.set_colored_surface(triangles, colors, normals, style='wireframe' if self.render_mode.get() == 'wireframe' else 'solid', probe=probe)
            sync_layers(self.preview)
            self.panel.figure = None
            record = self.selected_surface_record() or {'folder': str(self.folder)}
            pack = self.layers.read(record['folder'])
            if 'color_limits' not in pack:
                self.layers.render_data(record)
            self.color_limits = pack['color_limits']
            self.blur_info = pack['blur_info']
            kind = pack['field_kind']
            if self.color_auto.get():
                self._automatic_scale_text = tuple((f'{v:.7g}' for v in self.color_limits))
                self.color_low.set(self._automatic_scale_text[0])
                self.color_high.set(self._automatic_scale_text[1])
            if hasattr(self, 'scale_caption') and isValid(self.scale_caption):
                self.scale_caption.setText(('ESP, а.е.' if kind == 'esp' else 'd_norm') + f': {self.color_limits[0]:.5g} / 0 / {self.color_limits[1]:.5g}')
            if hasattr(self, 'display_mesh_caption') and isValid(self.display_mesh_caption):
                q = pack['quality']
                self.display_mesh_caption.setText(f"Треугольники: {q['display_faces']} / {q['original_faces']}")
            self.update_blur_caption()
            self.update_energy_buttons()
            self.layers.update_molecule_controls()
        except ValueError as error:
            MessageBox.warning(self, 'Отрисовка Хиршфельда', str(error))

    def update_blur_caption(self):
        if hasattr(self, 'blur_caption') and isValid(self.blur_caption):
            info = getattr(self, 'blur_info', {'effective_a': self.blur.get(), 'fallback': False})
            self.blur_caption.setText(f"Радиус: {float(self.blur.get()):.3f} Å · применён: {info['effective_a']:.3f} Å" + (' · автоматический подбор' if info['fallback'] else ''))


    def network_information(self):
        from fglab_core.network_display import table_rows
        from fglab_qt.energy_windows import window
        headers, rows, colors = table_rows(self.network_summary, self.panel.crystal)
        return window(self, 'Информация · Сетка взаимодействий', headers, rows, colors, compact_table=True, caption='Энергии в кДж/моль. Цвет соответствует уникальной паре; «—» — компонента не сохранена. Модель: ' + str(self.network_summary.get('settings', {}).get('model', 'не сохранена')))

    def change_view(self):
        self.render_scene()

    def select_contact_type(self, name, folder=None):
        from fglab_core.fingerprint import FingerprintData
        folder = str(folder or (self.fingerprint_window.folder if self.fingerprint_window else self.folder))
        if name is not None:
            pack = self.layers.read(folder)
            if 'fingerprint' not in pack:
                pack['fingerprint'] = FingerprintData.from_arrays(pack['data'], pack['summary']['hirshfeld'])
            if name not in pack['fingerprint'].types_for(self.fingerprint_mode):
                return
            c = self.panel.crystal
            if c is not None:
                species = c.instances[int(pack['summary'].get('central', 0))].species
                record = self.layers.records.get(species)
                if not record or record['folder'] != folder or (not record['visible']):
                    self.layers.activate(folder, pack['summary'])
                    self._surface_geometry_key = None
        target = folder if name else None
        changed = (name, target) != (self.contact_type, self.contact_surface_folder)
        self.contact_type = name
        self.contact_surface_folder = target
        if self.fingerprint_window and changed:
            self.fingerprint_window.draw()
        if changed and self.hdata is not None:
            self.render_surface()

    def show_fingerprint(self, folder=None):
        if self.fingerprint is None:
            MessageBox.information(self, 'Fingerprint', 'Сначала рассчитайте или откройте поверхность Хиршфельда.')
            return
        if self.fingerprint_window and isValid(self.fingerprint_window):
            if folder:
                self.select_contact_type(None)
                self.fingerprint_window.set_data(folder)
            self.fingerprint_window.raise_()
            return self.fingerprint_window
        self.fingerprint_window = FingerprintWindow(self, folder)
        return self.fingerprint_window

    def document(self):
        self._remember_view()
        return {'compute_esp': self.compute_esp.get(), 'manual_field_kind': self.manual_field_kind, 'network_visible': self.network_visible, 'surface_layers': self.layers.document(), 'molecule_visibility': {str(i): v for i, v in self.layers.molecule_visibility.items()}, 'display_quality': self.display_quality.get(), 'network_component': self.preview.network_component, 'network_radius_scale': self.preview.network_radius_scale, 'crystal_index': self.preview.crystal_context[1] if self.preview.crystal_context else None, 'crystal_scope': self.preview.crystal_scope, 'crystal_axes': self.preview.show_crystal_axes, 'selected_result': str(self.folder) if self.folder else None, 'display_blur_a': self.blur.get(), 'color_auto': self.color_auto.get(), 'color_low': self.color_low.get(), 'color_high': self.color_high.get(), 'density_model': self.density_model.get(), 'normalize_h': self.normalize_h.get(), 'folder': str(self.folder) if self.folder else None, 'surface_folder': str(self.surface_folder) if self.surface_folder else None, 'network_folder': str(self.network_folder) if self.network_folder else None, 'mode': self.mode, 'network_view': self.network.camera.snapshot() if self.network else None, 'contacts_visible': self.contacts_visible.get(), 'opacity': self.opacity.get(), 'render_mode': self.render_mode.get(), 'fingerprint_mode': self.fingerprint_mode, 'view': self.preview.view_state(), 'surface_catalog': self.surface_catalog, 'surface_views': self.surface_views}

    def restore(self, state):
        if not state:
            return
        if self.panel.cif.get() and Path(self.panel.cif.get()).is_file():
            from fglab_core.crystal import read_crystal
            self.panel.crystal = read_crystal(self.panel.cif.get())
            self.set_crystal(autoload=False)
        self.display_quality.set(state.get('display_quality', 'Полная сетка'))
        self.blur.set(max(0, min(MAX_BLUR_A, float(state.get('display_blur_a', DEFAULT_BLUR_A)))))
        self.color_auto.set(bool(state.get('color_auto', True)))
        self.color_low.set(state.get('color_low', '-0.4'))
        self.color_high.set(state.get('color_high', '0.8'))
        self.density_model.set(state.get('density_model', 'thakkar'))
        self.normalize_h.set(bool(state.get('normalize_h', True)))
        self.contacts_visible.set(bool(state.get('contacts_visible', True)))
        self.opacity.set(max(0.05, min(0.95, float(state.get('opacity', 0.8)))))
        mode = state.get('render_mode', 'opaque')
        self.render_mode.set(mode if mode in DRAW_MODES.values() else 'opaque')
        self.fingerprint_mode = state.get('fingerprint_mode', 'combined')
        if self.fingerprint_mode not in CONTACT_MODES.values():
            self.fingerprint_mode = 'combined'
        scope = state.get('crystal_scope', {'scope': 'molecule', 'repeats': [1, 1, 1], 'radius': 8.0})
        if scope.get('scope') in ('molecule', 'cells', 'radius'):
            self.preview.crystal_scope = scope
        self.preview.show_crystal_axes = bool(state.get('crystal_axes', False))
        folder = state.get('selected_result', state.get('folder'))
        allowed = {str(Path(r['folder'])) for r in self.result_records.values()}
        if folder and str(Path(folder)) in allowed and (Path(folder) / 'summary.json').is_file():
            self.panel.load_result(folder)
        elif self.panel.crystal is not None:
            self.render_scene(preserve=False)
        self.layers.restore(state.get('surface_layers'))
        self.layers.restore_molecules(state.get('molecule_visibility'))
        self.compute_esp.set(bool(state.get('compute_esp', False)))
        self.manual_field_kind = state.get('manual_field_kind', 'd_norm')
        nf = state.get('network_folder')
        if state.get('network_visible', state.get('mode') == 'framework') and nf and (Path(nf) / 'summary.json').is_file():
            self.load_energy_result(nf, json.loads((Path(nf) / 'summary.json').read_text(encoding='utf8')))
        else:
            self.network_visible = False
            self.update_energy_buttons()
        self.preview.network_radius_scale = max(0.01, min(25, float(state.get('network_radius_scale', 1.0))))
        from fglab_core.energy_exports import COMPONENTS
        self.preview.network_component = state.get('network_component', 'total_kjmol')
        if self.preview.network_component not in (*COMPONENTS.values(), 'all'):
            self.preview.network_component = 'total_kjmol'
        self.preview.crystal_scope = scope
        index = state.get('crystal_index')
        if index is not None and self.panel.crystal is not None and (0 <= int(index) < len(self.panel.crystal.instances)):
            self.panel.values['central'].set(str(int(index) + 1))
            self.preview.crystal_context = (self.panel.crystal, int(index))
            self.render_scene()
        if self.panel.crystal is not None:
            self.render_scene()
        if state.get('view'):
            self.preview.restore_view(state['view'])

    def clear(self):
        self.layers.clear()
        if self.pending is not None:
            self.scheduler.cancel(self.pending)
            self.pending = None
        if self.fingerprint_window:
            self.fingerprint_window.close(redraw=False)
        for window in self.dialogs.values():
            if isValid(window):
                window.close()
        self.dialogs = {}
        self.hdata = None
        self.hsummary = None
        self.fingerprint = None
        self.contact_type = None
        self.folder = None
        self.surface_folder = None
        self.network_folder = None
        self.mode = None
        self.mesh = None
        self.mesh_info = None
        self.surface_catalog = {}
        self.surface_views = {}
        self.active_key = None
        self._source_token = None
        self.preview.clear()
        if self.network:
            self.network.clear()
            self.network.close()
            self.network = None
        self.preview.hirshfeld_active = False
        self._blur_cache = None
        self.color_limits = None
        self.network_summary = None
        self.network_visible = False
        self.result_records = {}
        self.standalone_esp_folder = None
        self.compute_esp.set(False)
        self.update_energy_buttons()
        self.select_preview()
        self.contact_surface_folder = None
        self.calculation_species.set(0)
        self.contacts_visible.set(True)
        self.opacity.set(0.8)
        self.render_mode.set('opaque')
        self.fingerprint_mode = 'combined'
        self.density_model.set('thakkar')
        self.normalize_h.set(True)
        self.blur.set(DEFAULT_BLUR_A)
        self.color_auto.set(True)
        self.color_low.set('-0.4')
        self.color_high.set('0.8')
        self.preview.molecule_style = 'ball_stick'
        self.preview.atom_scale = 1.0
        self._surface_geometry_key = None
        self.framework_model_initialized = False
        self._display_mesh_cache = None
        self.display_quality.set('Полная сетка')
