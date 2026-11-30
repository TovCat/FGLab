from pathlib import Path
import json
from shiboken6 import isValid
from .message_boxes import MessageBox
class HirshfeldActions:
    def calculate_esp(self):
        from .nci_dialogs import HSParameters
        return self.panel.studio.dialog('hs_esp',lambda:HSParameters(self,'esp'))

    def selected_surface_record(self):
        species = self.calculation_species.get()
        record = self.layers.records.get(species)
        if record:
            return record
        versions = self.layers.available().get(species, [])
        if versions:
            return {'folder': versions[0][0], 'visible': False, 'clones': False}
        if self.panel.crystal is None and self.folder and (self.hdata is not None):
            return {'folder': str(self.folder), 'visible': True, 'clones': False, **({'esp_folder': self.standalone_esp_folder} if getattr(self, 'standalone_esp_folder', None) else {})}
        return None

    def selected_field_kind(self):
        record = self.selected_surface_record()
        return 'esp' if record and record.get('esp_folder') else 'd_norm'

    def show_energy(self):
        c = self.panel.crystal
        if c is None:
            MessageBox.information(self, 'Сетка взаимодействий', 'Выберите CIF проекта.')
            return
        self.refresh_results()
        species = self.calculation_species.get()
        candidates = [r for r in self.result_records.values() if r['mode'] == 'framework' and c.instances[int(r['summary'].get('central', 0))].species == species]
        if candidates:
            r = candidates[0]
            self.load_energy_result(r['folder'], r['summary'])
        else:
            self.parameters('framework')

    def load_energy_result(self, folder, summary):
        self.network_summary = summary
        self.network_folder = Path(folder)
        self.network_visible = True
        self.framework_model_initialized = True
        central = int(summary.get('central', 0))
        c = self.panel.crystal
        self.panel.values['central'].set(str(central + 1))
        self.layers.update_selection()
        self.update_information()
        if c is not None:
            self.preview.crystal_context = (c, central)
        if self.preview.crystal_scope['scope'] == 'molecule':
            self.preview.crystal_scope = {'scope': 'radius', 'repeats': [1, 1, 1], 'radius': float(summary.get('settings', {}).get('cutoff_a', 4.0)), 'radius_mode': 'contact'}
        if self.hdata is None:
            self.folder = Path(folder)
            self.mode = 'framework'
        self._surface_geometry_key = None
        self.render_scene()
        self.update_energy_buttons()

    def hide_energy(self):
        if not self.network_visible:
            return
        self.network_visible = False
        self.preview.network_layer = None
        self._surface_geometry_key = None
        if self.hdata is None:
            self.mode = 'molecule'
        self.render_scene()
        self.update_energy_buttons()

    def esp_versions(self, folder):
        from fglab_core.hirshfeld_esp import digest
        pack = self.layers.read(folder)
        if 'npz_digest' not in pack:
            pack['npz_digest'] = digest(Path(folder) / 'hirshfeld.npz')
        rows = []
        for r in self.result_records.values():
            if r['mode'] == 'hirshfeld_esp' and r['summary'].get('hirshfeld_esp', {}).get('surface_sha256') == pack['npz_digest']:
                rows.append(r)
        return rows

    def load_esp_result(self, folder, summary):
        window = getattr(self.preview, 'drawing_window', None)
        if window is not None and isValid(window):
            window.close()
        from fglab_core.hirshfeld_esp import find_surface
        source = find_surface(folder, summary)
        if self.hdata is None or str(source) not in self.layers.cache:
            self.panel.load_result(source)
        pack = self.layers.read(source)
        from fglab_core.hirshfeld_esp import load_values
        load_values(folder, source, pack['mesh'][0])
        c = self.panel.crystal
        if c is None:
            self.standalone_esp_folder = str(folder)
        else:
            species = c.instances[int(pack['summary'].get('central', 0))].species
            self.layers.activate(source, pack['summary'])
            self.layers.records[species]['esp_folder'] = str(folder)
            self.panel.values['central'].set(str(pack['summary'].get('central', 0) + 1))
        self.refresh_results()
        self.layers.refresh_window()
        self._surface_geometry_key = None
        self.render_surface()
        self.update_information()
