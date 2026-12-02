"""Detached state for the original four-step molecular wizard.

The workflow, recommendations, defaults and validation are the production
services. No calculation runs here. Instance IDs/drafts follow MoleculeWizard.
"""
from copy import deepcopy
from pathlib import Path
from fglab_core.molecule_settings import MoleculeSettings
from fglab_core.molecule_workflow import PROPERTIES, THEORY_KEYS, build, descriptions, input_previews


from fglab_core.orca_defaults import KEYWORDS


def new_draft():
    return dict(MoleculeSettings().to_dict(),orca_defaults=sorted(KEYWORDS))


def inherited_theory(data, source):
    data.update({key: source[key] for key in THEORY_KEYS})
    data['orca_defaults']=sorted((set(data.get('orca_defaults',()))-set(THEORY_KEYS)) |
                                  (set(source.get('orca_defaults',())) & set(THEORY_KEYS)))


def kind(instance):
    return instance.split('__', 1)[0]


class WizardModel:
    def __init__(self):
        self.allow_energy_only=False;self.allow_initial_theory=False;self.request_transform=None;self.request_summary_prefix=''
        self.snapshot = None
        self._molecule_cache = None
        self.project_root = ''
        self.geometry_reference = None
        self.default_resources = {'cores': 2, 'memory_per_core_mb': 512}
        self.restore({})

    def bind(self, snapshot, project_root, resources=None, reference=None):
        self.snapshot = deepcopy(snapshot)
        self._molecule_cache = None
        self.project_root = str(project_root)
        self.geometry_reference = deepcopy(reference)
        if resources:
            self.default_resources = dict(resources)
        self.geometry['charge'] = snapshot['charge']
        self.geometry['multiplicity'] = snapshot['multiplicity']
        self.update_spin()

    def molecule(self):
        from geometry_editor.model import Molecule as EditorMolecule
        from fglab_core.docking import Molecule
        from fglab_core.molecule_graph import from_editor
        if self.snapshot is None:
            raise ValueError('Выберите геометрию в основном режиме Молекула.')
        if self._molecule_cache is None:
            m = EditorMolecule.from_data(self.snapshot)
            self._molecule_cache=Molecule(m.elements,m.xyz.copy(),m.name,'',graph=from_editor(m))
        return self._molecule_cache

    def state_snapshot(self):
        snapshot = deepcopy(self.snapshot)
        snapshot.update(charge=int(self.geometry['charge']), multiplicity=int(self.geometry['multiplicity']))
        return snapshot

    def update_spin(self, force=False):
        from fglab_core.molecule_spin import electron_count, compatible
        if self.snapshot is None:
            return
        elements = [a['element'] for a in self.snapshot['atoms']]
        n = electron_count(elements, self.geometry['charge'])
        if force or not compatible(n, self.geometry['multiplicity']):
            self.geometry['multiplicity'] = 1 + n % 2
        for data in self.properties.values():
            for key, delta in [('cation_multiplicity', -1), ('anion_multiplicity', 1)]:
                if force or str(data[key]) in ('1', '2') or not compatible(n + delta, data[key]):
                    data[key] = 1 + (n + delta) % 2

    def epr_available(self):
        from fglab_core.molecule_spin import electron_count,compatible
        if not self.snapshot:return False
        try:
            count=electron_count([a['element'] for a in self.snapshot['atoms']],self.geometry['charge'])
            mult=self.geometry['multiplicity']
            return compatible(count,mult) and int(mult)>1
        except (ValueError,TypeError):return False

    def advice(self, instance=None, profile=None):
        from fglab_core.theory_recommendations import recommend
        geometry = self.geometry_settings(profile) if instance and self.optimize else None
        return recommend(kind(instance) if instance else 'geometry', self.molecule(),
                         self.geometry['charge'], self.geometry['multiplicity'], geometry,
                         profile=profile, options=self.properties.get(instance, {}),
                         budget=self.effective_resources(),
                         preference=self.preferences.get(instance or 'geometry', 'balanced'))

    def geometry_settings(self, profile=None):
        base = new_draft()
        base.update(self.advice(profile=profile)['settings'])
        if (self.optimize or self.allow_initial_theory) and self.custom_geometry:
            base.update(deepcopy(self.geometry))
        base.update(charge=self.geometry['charge'], multiplicity=self.geometry['multiplicity'],
                    **self.effective_resources(), output=str(Path(self.project_root) / 'results'),
                    project_root=self.project_root, project_name=self.snapshot['name'])
        # Frozen editor coordinates use the same mapping as the existing handoff.
        from .molecule_transfer import make_request
        return make_request(self.state_snapshot(), base)['settings']

    def effective_resources(self):
        source = self.default_resources if self.resources_default else self.resources
        return dict(source, memory_gb=int(source['cores']) * float(source['memory_per_core_mb']) / 1024)

    def add(self, property_kind):
        if property_kind not in PROPERTIES or property_kind=='epr' and not self.epr_available():
            raise ValueError('Свойство отсутствует в каталоге.')
        instance = property_kind
        i = 1
        while instance in self.requested:
            i += 1
            instance = f'{property_kind}__{i}'
        # A duplicate is an independent default draft, never another row's dict.
        self.properties[instance] = new_draft()
        self.custom[instance] = True
        self.targets[instance] = 'optimized' if self.optimize else 'initial'
        self.requested.append(instance)
        self.update_spin()
        return instance

    def title(self, instance):
        ordinal = sum(kind(k) == kind(instance) for k in self.requested[:self.requested.index(instance) + 1])
        return PROPERTIES[kind(instance)] + (f' №{ordinal}' if ordinal > 1 else '')

    def apply_advice(self, instance=None, profile=None):
        rec = self.advice(instance, profile)
        if instance:
            data = self.properties[instance]
            standard=MoleculeSettings().to_dict();standard.update(self.advice(profile=profile)['settings']);standard.update(rec['settings'])
            tracked=set(THEORY_KEYS)|set(rec['settings'])
            data.update({key:standard[key] for key in tracked if key in data})
            geometry = self.geometry_settings(profile)
            for key in ('solvent', 'solvation_model'):
                data[key] = geometry[key]
            self.custom[instance] = not rec['inherit_optimization'] or not self.optimize
        else:
            self.geometry.update(rec['settings'])
        self.recommendation_seeds[instance or 'geometry'] = ({**{key:deepcopy(data[key]) for key in tracked if key in data},'__custom':self.custom[instance]} if instance else deepcopy(rec['settings']))
        return rec

    def refresh_recommendations(self,profile):
        for instance in self.requested:
            seed=self.recommendation_seeds.get(instance)
            if seed is None:continue
            rec=self.advice(instance,profile);data=self.properties[instance]
            standard=MoleculeSettings().to_dict();standard.update(self.advice(profile=profile)['settings']);standard.update(rec['settings'])
            geometry=self.geometry_settings(profile)
            for key in ('solvent','solvation_model'):standard[key]=geometry[key]
            manual=set(seed.get('__user',[]))
            for key,value in list(seed.items()):
                if key.startswith('__') or key not in data:continue
                if str(data[key])!=str(value):manual.add(key)
                if key not in manual and key in standard:data[key]=standard[key];seed[key]=deepcopy(data[key])
            seed['__user']=sorted(manual)
            if self.custom[instance]!=seed.get('__custom'):seed['__mode_user']=True
            if not seed.get('__mode_user'):
                self.custom[instance]=not rec['inherit_optimization'] or not self.optimize;seed['__custom']=self.custom[instance]


    def request(self, profile=None):
        geometry = self.geometry_settings(profile)
        rows = []
        recs = {'geometry': self.advice(profile=profile), 'properties': {}}
        if self.optimize and not self.custom_geometry and not recs['geometry']['settings']:
            raise ValueError('Для этой структуры нет автоматического протокола оптимизации. Задайте свой уровень теории.')
        for instance in self.requested:
            data = deepcopy(self.properties[instance])
            if not self.custom[instance] and self.optimize:
                inherited_theory(data,geometry)
            target = self.targets[instance] if self.optimize else 'initial'
            rows.append({'id': kind(instance), 'instance_id': instance,
                         'settings': data, 'geometry_target': target})
            recs['properties'][instance] = self.advice(instance, profile)
        request = build(self.molecule(), geometry, self.optimize, rows, self.geometry_reference, single_point=self.allow_energy_only)
        records = [(recs['geometry'], request['settings'])] + [
            (recs['properties'][key], row['settings']) for key, row in zip(self.requested, request['properties'])]
        for rec, effective in records:
            from fglab_core.orca_input import identity
            keys = set(THEORY_KEYS) | set(rec['settings'])
            rec['effective_settings'] = {k: effective[k] for k in keys if k in effective}
            rec['user_overrides'] = {k: v for k, v in rec['effective_settings'].items()
                                     if k in rec['settings'] and str(v).lower() != str(rec['settings'][k]).lower()}
            rec['field_provenance'] = {k: 'user' if k in rec['user_overrides'] else
                                      'inherited' if rec['inherit_optimization'] and k in THEORY_KEYS else
                                      'recommended' if k in rec['settings'] else 'default'
                                      for k in rec['effective_settings']}
            rec['planned_identity'] = identity(effective)
            rec['executed_identity'] = None
        request['recommendations'] = recs
        return self.request_transform(request) if self.request_transform else request

    def prepare(self, profile=None):
        request = self.request(profile)
        return {'request': request, 'description': self.request_summary_prefix+descriptions(request),
                'previews': input_previews(request), 'snapshot': self.state_snapshot()}

    def document(self):
        # Same logical draft schema as the production wizard.
        return {'wizard_schema': 1, 'geometry_mode': 'optimize' if self.optimize else 'initial',
                'custom_geometry': self.custom_geometry, 'geometry_settings': deepcopy(self.geometry),
                'geometry_custom_draft': deepcopy(self.geometry_draft),
                'properties': deepcopy(self.properties), 'requested': list(self.requested),
                'custom_properties': dict(self.custom), 'property_geometry': dict(self.targets),
                'property_drafts': deepcopy(self.theory_drafts), 'resources_default': self.resources_default,
                'resources': dict(self.resources), 'advisor_preferences': dict(self.preferences),
                'recommendation_seeds': deepcopy(self.recommendation_seeds)}

    def restore(self, data):
        defaults = new_draft()
        def stored(values):
            return dict(defaults,orca_defaults=values.get('orca_defaults',[]),**{k:v for k,v in values.items() if k!='orca_defaults'})
        self.optimize = data.get('geometry_mode') == 'optimize'
        self.custom_geometry = bool(data.get('custom_geometry', False))
        self.geometry = stored(data['geometry_settings']) if data.get('geometry_settings') else new_draft()
        self.geometry_draft = deepcopy(data.get('geometry_custom_draft', {}))
        self.properties = {k: stored(v) for k, v in data.get('properties', {}).items() if kind(k) in PROPERTIES}
        self.requested = [k for k in data.get('requested', []) if kind(k) in PROPERTIES]
        for k in self.requested:
            self.properties.setdefault(k, deepcopy(defaults))
        self.custom = {k: bool(data.get('custom_properties', {}).get(k, not self.optimize)) for k in self.properties}
        self.targets = {k: data.get('property_geometry', {}).get(k, 'optimized' if self.optimize else 'initial') for k in self.properties}
        self.theory_drafts = deepcopy(data.get('property_drafts', {}))
        self.resources_default = bool(data.get('resources_default', True))
        self.resources = dict(self.default_resources, **data.get('resources', {}))
        self.preferences = dict(data.get('advisor_preferences', {}))
        self.recommendation_seeds = deepcopy(data.get('recommendation_seeds', {}))
