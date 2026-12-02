"""Independent HS layer model, used by the Qt studio and fingerprints."""
from pathlib import Path
import json,numpy as np
from fglab_core.surface_transforms import transform,transformed_mesh
class SurfaceLayers:
    def __init__(self,workspace):self.w=workspace;self.records={};self.molecule_visibility={};self.cache={}
    def clear(self):self.records={};self.molecule_visibility={};self.cache={};self.refresh_window()
    def refresh_window(self):
        if hasattr(self.w.panel,'studio'):self.w.panel.studio.changed()
    def update_selection(self):self.refresh_window()
    def update_molecule_controls(self):self.refresh_window()
    def show(self):self.refresh_window();return self.w

    def visible_molecules(self):
        c = self.w.panel.crystal
        if c is None:
            return []
        active=self.w.calculation_species.get()
        self.molecule_visibility={i:bool(self.molecule_visibility.get(i,i==active)) for i in range(len(c.species))}
        return [i for i,on in self.molecule_visibility.items() if on] or [active]

    def toggle_molecule(self,species,value):
        self.molecule_visibility[species]=bool(value)
        self.w._surface_geometry_key=None
        self.w.render_scene()
        self.refresh_window()
        self.w.app.autosave_project()

    def molecule_geometry(self, index, network=False):
        """Selected independent molecules; crystal scopes ignore checkbox masks."""
        from fglab_core.crystal_geometry import geometry
        from fglab_core.docking import Molecule, find_bonds
        c = self.w.panel.crystal
        scope = self.w.preview.crystal_scope
        if scope['scope'] != 'molecule':
            return geometry(c, index, **scope, return_instances=True)
        elements = []
        points = []
        bonds = []
        groups = {}
        members = []
        offset = 0
        for species in self.visible_molecules():
            target = index if c.instances[index].species == species else next((i for i, m in enumerate(c.instances) if m.species == species))
            p = c.instances[target].xyz
            e = c.species[species].elements
            record = self.records.get(species)
            if record and record['visible']:
                pack = self.read(record['folder'])
                if int(pack['summary'].get('central', 0)) == target:
                    p = np.asarray(pack['summary']['hirshfeld']['geometry_a'])
            elements.extend(e)
            points.append(p)
            bonds.extend((find_bonds(e, p) + offset).tolist())
            groups[f'Молекула {species + 1}'] = range(offset, offset + len(e))
            members.append({'index': target, 'shift': [0, 0, 0], 'offset': offset, 'count': len(e)})
            offset += len(e)
        return (Molecule(elements, np.vstack(points), 'Независимые молекулы', ''), np.asarray(bonds, int).reshape(-1, 2), groups, members)

    def restore_molecules(self, state):
        if isinstance(state, dict):
            self.molecule_visibility = {int(k): bool(v) for k, v in state.items() if str(k).isdigit()}
        self.visible_molecules()
        self.update_molecule_controls()
        self.w._surface_geometry_key = None

    def available(self):
        c = self.w.panel.crystal
        rows = {i: [] for i in range(len(c.species))} if c is not None else {}
        for row in self.w.result_records.values():
            summary = row['summary']
            index = int(summary.get('central', 0))
            if row['mode'] == 'hirshfeld' and c is not None and (0 <= index < len(c.instances)):
                rows[c.instances[index].species].append((str(row['folder']), summary))
        return rows

    def activate(self, folder, summary):
        c = self.w.panel.crystal
        if c is None:
            return
        index = int(summary.get('central', 0))
        species = c.instances[index].species
        old = self.records.get(species, {})
        self.records[species] = {'folder': str(folder), 'visible': True, 'clones': bool(old.get('clones', False)), **({'esp_folder': old['esp_folder']} if old.get('folder') == str(folder) and old.get('esp_folder') else {})}
        self.refresh_window()
        self.w.update_information()

    def seed(self, folder, summary, data, mesh, metrics):
        self.cache[str(folder)] = {'summary': summary, 'data': data, 'mesh': mesh, 'metrics': metrics, 'render_cache': None}
        self.activate(folder, summary)

    def read(self, folder):
        key = str(folder)
        if key in self.cache:
            return self.cache[key]
        path = Path(folder)
        summary = json.loads((path / 'summary.json').read_text(encoding='utf8'))
        h = summary['hirshfeld']
        with np.load(path / 'hirshfeld.npz', allow_pickle=False) as archive:
            data = {k: archive[k] for k in archive.files}
        from fglab_core.surface_mesh import prepare_mesh, contact_distances
        if all((k in data for k in ('vertices_a', 'faces', 'vertex_normals', 'vertex_d_norm'))):
            v, f, n, field = (data[k] for k in ('vertices_a', 'faces', 'vertex_normals', 'vertex_d_norm'))
        else:
            v, f, n, _ = prepare_mesh(data['triangles_a'])
            field = contact_distances(v, h['elements'], h['geometry_a'], h['external_elements'], data['external_xyz_a'])
        if v.ndim != 2 or v.shape[1] != 3 or f.ndim != 2 or (f.shape[1] != 3) or (not len(f)) or (f.min() < 0) or (f.max() >= len(v)) or (field.shape != (len(v),)) or (n.shape != v.shape):
            raise ValueError('Повреждённая поверхность ' + path.name)
        if not all((np.isfinite(a).all() for a in (v, n, field))):
            raise ValueError('Неконечные данные поверхности.')
        if not h.get('surface_refinement'):
            from fglab_core.hirshfeld_refine import smooth_normals
            n = smooth_normals(v, f, n)
        result = {'summary': summary, 'data': data, 'mesh': (v, f, n, field), 'metrics': h.get('mesh_topology', {}), 'render_cache': None}
        self.cache[key] = result
        return result

    def visible(self):
        return [(i, r) for i, r in self.records.items() if r['visible']]

    def copies(self, record, members):
        pack = self.read(record['folder'])
        source = int(pack['summary'].get('central', 0))
        c = self.w.panel.crystal
        if not record.get('clones'):
            return [(source, (0, 0, 0))]
        return [(m['index'], m['shift']) for m in members if c.instances[m['index']].species == c.instances[source].species]

    def augment_geometry(self, molecule, bonds, groups, members):
        from fglab_core.docking import Molecule, find_bonds
        from fglab_core.scene_layers import append_missing_contacts
        elements = list(molecule.elements)
        xyz = np.asarray(molecule.xyz)
        bonds = np.asarray(bonds, int).reshape(-1, 2)
        groups = dict(groups)
        members = list(members)
        keys = {(m['index'], *m['shift']) for m in members}
        for species, record in self.visible():
            pack = self.read(record['folder'])
            source = int(pack['summary'].get('central', 0))
            h = pack['summary']['hirshfeld']
            if (source, 0, 0, 0) not in keys:
                offset = len(elements)
                p = np.asarray(h['geometry_a'])
                elements.extend(h['elements'])
                xyz = np.r_[xyz, p]
                bonds = np.r_[bonds, find_bonds(h['elements'], p) + offset]
                members.append({'index': source, 'shift': [0, 0, 0], 'offset': offset, 'count': len(p)})
                keys.add((source, 0, 0, 0))
                groups['Поверхность ' + str(species + 1)] = range(offset, offset + len(p))
        self.w.contact_atoms_added = 0
        if self.w.contacts_visible.get():
            from scipy.spatial import cKDTree
            for species, record in self.visible():
                pack = self.read(record['folder'])
                h = pack['summary']['hirshfeld']
                d = pack['data']
                v, f, n, field = pack['mesh']
                external = d['external_xyz_a']
                if not len(external):
                    continue
                if 'contacts' not in pack:
                    pack['contacts'] = np.unique(np.r_[d['outer_atom'][d['d_norm'] < 0], cKDTree(external).query(v[field < 0])[1]]).astype(int)
                ids = pack['contacts']
                source = int(pack['summary'].get('central', 0))
                for target, shift in self.copies(record, members):
                    rotation, translation = transform(self.w.panel.crystal, source, target, shift)
                    elements, xyz, added = append_missing_contacts(elements, xyz, [h['external_elements'][i] for i in ids], external[ids] @ rotation + translation)
                    self.w.contact_atoms_added += added
        return (Molecule(elements, xyz, molecule.name, ''), bonds, groups, members)

    def render_data(self, record, full=False):
        from fglab_core.surface_decoration import smooth_field, ce_colors
        from fglab_core.display_mesh import simplify, aggregate
        from fglab_core.render_mesh import CE_RESOLUTIONS
        w = self.w
        pack = self.read(record['folder'])
        v, f, n, raw = pack['mesh']
        esp = record.get('esp_folder')
        kind = 'esp' if esp else 'd_norm'
        manual = not w.color_auto.get() and w.manual_field_kind == kind
        limits = (float(w.color_low.get().replace(',', '.')), float(w.color_high.get().replace(',', '.'))) if manual else None
        key = (full, esp, float(w.blur.get()), manual, limits, w.opacity.get(), w.render_mode.get(), w.display_quality.get())
        if pack['render_cache'] is not None and pack['render_cache'][0] == key:
            return pack['render_cache'][1]
        if esp:
            from fglab_core.hirshfeld_esp import load_values
            if esp not in pack.setdefault('esp_values', {}):
                pack['esp_values'][esp] = load_values(esp, record['folder'], v)[0]
            sample_raw = raw_esp = pack['esp_values'][esp]
            blur_key = (esp, float(w.blur.get()))
            if pack.get('esp_blur_cache', ())[0:1] != (blur_key,):
                value, blur_info = smooth_field(v, f, raw_esp, float(w.blur.get()), return_info=True)
                pack['esp_blur_cache'] = (blur_key, value, blur_info)
            _, value, blur_info = pack['esp_blur_cache']
            if limits is None:
                limit = max(float(np.max(abs(value))), 1e-12)
                limits = (-limit, limit)
        else:
            sample_raw = raw
            if pack.get('blur_cache') is None or pack['blur_cache'][0] != float(w.blur.get()):
                value, blur_info = smooth_field(v, f, raw, float(w.blur.get()), return_info=True)
                pack['blur_cache'] = (float(w.blur.get()), value, blur_info)
            value = pack['blur_cache'][1]
            blur_info = pack['blur_cache'][2]
        alpha = float(w.opacity.get()) if w.render_mode.get() == 'transparent' else 1.0
        rgba, used = ce_colors(value, limits, alpha)
        step = 0 if full else CE_RESOLUTIONS.get(w.display_quality.get().split(' · ')[0], 0)
        v, f, n, mapping, quality = simplify(v, f, n, step)
        if mapping is not None:
            rgba, _ = ce_colors(aggregate(value, mapping, len(v)), used if used[0] < used[1] else None, alpha)
            sample_raw = aggregate(sample_raw, mapping, len(v))
        result = (v, f, n, rgba, sample_raw)
        pack['render_cache'] = (key, result)
        pack['color_limits'] = used
        pack['field_kind'] = kind
        pack['quality'] = quality
        pack['blur_info'] = blur_info
        return result

    def contact_mask(self, pack):
        from fglab_core.fingerprint import FingerprintData, contact_codes
        w = self.w
        data = pack['data']
        h = pack['summary']['hirshfeld']
        v, f, _, _ = pack['mesh']
        if 'fingerprint' not in pack:
            pack['fingerprint'] = FingerprintData.from_arrays(data, h)
        fp = pack['fingerprint']
        if len(fp.codes) != len(f):
            if 'mesh_fingerprint' not in pack:
                from scipy.spatial import cKDTree
                centers = v[f].mean(axis=1)
                di, i = cKDTree(h['geometry_a']).query(centers)
                de, j = cKDTree(data['external_xyz_a']).query(centers)
                types, codes = contact_codes(i, j, h['elements'], h['external_elements'])
                pack['mesh_fingerprint'] = FingerprintData(di, de, np.ones(len(f)), codes, types)
            fp = pack['mesh_fingerprint']
        return fp.mask(w.contact_type, w.fingerprint_mode)

    def compose(self, primary):
        triangles = []
        colors = []
        normals = []
        samples, units = [], []
        w = self.w
        c = w.panel.crystal
        members = getattr(w.preview, 'visible_instances', [])
        records = self.visible() if c is not None else [(0, {'folder': str(primary[0]), **({'esp_folder': w.standalone_esp_folder} if getattr(w, 'standalone_esp_folder', None) else {})})]
        for species, record in records:
            selected = w.contact_type is not None and str(record['folder']) == str(w.contact_surface_folder)
            v, f, n, rgba, values = self.render_data(record, full=selected)
            pack = self.read(record['folder'])
            source = int(pack['summary'].get('central', 0))
            mask = self.contact_mask(pack) if selected else None
            copies = self.copies(record, members) if c is not None else [(None, None)]
            for target, shift in copies:
                vv, ff, nn = transformed_mesh(v, f, n, *transform(c, source, target, shift)) if c is not None else (v, f, n)
                triangle_colors = rgba[ff].copy()
                if mask is not None:
                    triangle_colors[~mask, :, :3] = 0.86
                triangles.append(vv[ff])
                normals.append(nn[ff])
                colors.append(triangle_colors)
                samples.append(values[ff]);units.append(np.full(len(ff), bool(record.get('esp_folder')), dtype=np.uint8))
        if not triangles:
            return (np.empty((0, 3, 3)), np.empty((0, 3, 4)), np.empty((0, 3, 3)), None)
        probe={'values':np.concatenate(samples),'units':('d_norm','Eh/e'),'unit_ids':np.concatenate(units)}
        return np.concatenate(triangles), np.concatenate(colors), np.concatenate(normals), probe

    def hide_all(self):
        for record in self.records.values():
            record['visible'] = False
        self.refresh_window()

    def document(self):
        return {str(i): dict(record) for i, record in self.records.items()}

    def restore(self, state):
        if state is None:
            return
        available = self.available()
        self.records = {}
        for key, value in state.items():
            species = int(key)
            if any((folder == value.get('folder') for folder, _ in available.get(species, []))):
                self.records[species] = {'folder': value['folder'], 'visible': bool(value.get('visible', False)), 'clones': bool(value.get('clones', False)), **({'esp_folder': value['esp_folder']} if value.get('esp_folder') and (Path(value['esp_folder']) / 'summary.json').is_file() else {})}
        self.refresh_window()

    def choose(self, species, path, visible, clones):
        if not path:
            return
        pack = self.read(path)
        c = self.w.panel.crystal
        index = int(pack['summary'].get('central', 0))
        if c is None or c.instances[index].species != species:
            raise ValueError('Поверхность относится к другой независимой молекуле.')
        previous = self.records.get(species)
        self.records[species] = {'folder': str(path), 'visible': True, 'clones': clones.get()}
        visible.set(True)
        self.w._remember_view()
        self.w.preview.clear_surface()
        self.w._surface_geometry_key = None
        self.w.contact_type = None
        self.w.contact_surface_folder = None
        if not self.w.panel.load_result(path):
            if previous is None:
                self.records.pop(species, None)
            else:
                self.records[species] = previous
            self.w._surface_geometry_key = None
            self.w.render_scene()
