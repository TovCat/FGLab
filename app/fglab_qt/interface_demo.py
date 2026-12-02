"""Session-local UI examples. Invented electronic numbers are NEVER QC results.

Only the isolated capture runner instantiates this module. Normal project,
result readers and scientific algorithms do not acquire a demo branch.
"""
from pathlib import Path
import copy,json,shutil
import numpy as np
from fglab_core.project_store import atomic_json

NOTICE='ДЕМО-ДАННЫЕ для проверки интерфейса; квантовый расчёт не выполнялся.'

def stamp(document):
    return {**document,'ui_demo':True,'ui_demo_notice':NOTICE,'scientific_validation':False}

def save_result(folder,document):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True);atomic_json(folder/'summary.json',stamp(document));(folder/'STATUS.txt').write_text('COMPLETE\n');return folder

def molecular_result(folder,m,source,link):
    from fglab_core.molecule_settings import MoleculeSettings
    settings=MoleculeSettings().to_dict();settings.update(functional='PBE0',basis='def2-SVP',charge=0,multiplicity=1,solvent='gas')
    reference={'category':'input','geometry_ids':[link['id']],'variant_id':None}
    history={'attempts':[{'id':'demo-opt','stage':'Демо-оптимизация','attempt':1,'status':'converged'}], 'points':[]}
    for i in range(6):
        history['points'].append({'attempt_id':'demo-opt','step':i+1,'energy_hartree':-76.0-.08*(1-np.exp(-i)),'geometry_a':(m.xyz*(1+.08*np.exp(-i))).tolist(),'max_gradient_au':.01*np.exp(-i),'rms_gradient_au':.004*np.exp(-i),'max_displacement_bohr':.02*np.exp(-i),'rms_displacement_bohr':.01*np.exp(-i),'tolerances':{'max_gradient_au':.0003,'rms_gradient_au':.0001,'max_displacement_bohr':.004,'rms_displacement_bohr':.002}})
    summary={'format':'FGLab-molecule-result','schema_version':2,'engine':'ORCA UI DEMO (not calculated)','calculation':'optimization','optimized':True,'settings':settings,'molecule':m.name,'elements':m.elements,'geometry_a':m.xyz.tolist(),'energy_hartree':-76.08,'charge_method':'chelpg','charges_e':[-.8,.4,.4],'dipole_debye':[0,1.85,0],'electronic_properties':{'mulliken':{'charges_e':[-.7,.35,.35]},'lowdin':{'charges_e':[-.5,.25,.25]}},'optimization_history':history,'orbitals':{'alpha':{'energies_hartree':[-20.,-1.1,-.8,-.6,-.4,.1,.2,.4],'occupied':5}},'ir':{'frequencies_cm1':[1595.,3657.,3756.],'intensities_kmmol':[65.,15.,40.],'normal_modes_cartesian':[[[0,.04,0],[.1,-.02,0],[-.1,-.02,0]],[[0,-.02,0],[.07,.1,0],[-.07,.1,0]],[[0,0,0],[.1,.07,0],[.1,-.07,0]]]},'excited_states':[{'index':i+1,'energy_ev':e,'wavelength_nm':1239.841984/e,'oscillator_strength':f,'transition_dipole_au':[.2,f,.1],'multiplicity':1} for i,(e,f) in enumerate([(3.4,.12),(4.1,.7),(4.8,.3),(5.4,.5)])],'polarizability':{'tensor_au':[[10.,0,0],[0,12.,0],[0,0,8.]],'isotropic_au':10.},'geometry_reference':reference}
    save_result(folder,summary);atomic_json(Path(folder)/'input.json',{'molecule':{'source':str(source),'elements':m.elements,'xyz_a':m.xyz.tolist()},'geometry_reference':reference});return summary

class DemoSession:
    def __init__(self,main,session):
        self.main=main;self.session=Path(session);self.store=main.molecule.store;self.started=set();self.stage={};self.common=False;self.paths={};self.errors={};self._pending_fixtures=set();self.workers={}
    def fixture_ready(self,value):
        key,data=value;self._pending_fixtures.discard(key)
        if key=='intermol':
            self.paths.update(data);self.stage[key]=None
        else:
            self.paths[key]=data;self.stage[key]='prepared'
    def fixture_failed(self,key,error):
        self._pending_fixtures.discard(key);self.errors[key]=error
    def start_fixture(self,key,operation):
        from .workers import LatestWorker
        worker=self.workers[key]=LatestWorker(self.main)
        worker.ready.connect(self.fixture_ready);worker.failed.connect(lambda error:self.fixture_failed(key,error))
        self._pending_fixtures.add(key)
        def prepare(cancel):
            from .ui_metrics import span
            with span('qt_data_operation','demo.prepare.'+key):return key,operation(cancel)
        worker.submit(prepare)
    def prepare(self,scene):
        if not self.common:self.seed_common();self.common=True
        key=scene.route.partition('.')[0]
        if not key:return True
        if key not in self.started:
            self.started.add(key)
            try:getattr(self,'seed_'+key,lambda:None)()
            except Exception as error:self.errors[key]=str(error);raise
        if key in self.errors:
            error=self.errors[key]
            if isinstance(error,Exception):
                self.errors[key]=str(error)
                raise error
            from .interface_capture import Unavailable
            raise Unavailable('Не удалось подготовить демо '+key+': '+error)
        if key in self._pending_fixtures:return False
        owner=self.main.pages.get(key)
        if owner and hasattr(owner,'idle') and not owner.idle():return False
        if key=='intermol':
            mode=scene.route.partition('.')[2] or 'dimer'
            if self.stage['intermol']!=mode:
                self.main.intermol.panel.load_result(self.paths[mode]);self.stage['intermol']=mode;return False
        if key=='postprocessing':
            mode='topology' if 'topology' in scene.key or scene.key=='demo-post-cp' else 'line' if 'post-line' in scene.key else 'isosurface' if scene.route.endswith('.geometry') else 'charges' if scene.route.endswith('.table') else 'plane'
            if self.stage['postprocessing']!=mode:
                self.main.postprocessing.panel.load_result(self.paths['post-'+mode]);self.stage['postprocessing']=mode;return False
        more=getattr(self,'finish_'+key,None)
        if more and not more():return False
        if key=='surface' and scene.route=='surface.potential' and self.paths.get('surface-potential') and not self.paths.get('surface-potential-loaded'):
            self.paths['surface-potential-loaded']=True;self.main.surface.load_result(self.paths['surface-potential']);return False
        if key=='surface' and scene.route=='surface.energy' and 'surface-energy' not in self.paths:
            from .interface_demo_surface import energy
            p=self.main.surface
            state=getattr(self,'surface_state',None)
            if state is None or state.surface is None or state.molecule is None:return False
            self.paths['surface-energy']=energy(self.store.root/'results/DEMO_energy',state)
            p.energy.load(self.paths['surface-energy']);return False
        if key=='crystal' and scene.route.endswith('.surface') and self.main.crystal.selected_hkl!='0 0 1':self.main.crystal.select_face('0 0 1');return False
        return True
    def seed_common(self):
        from geometry_editor.chemistry import build_smiles
        from geometry_editor.io import save_project
        from fglab_core.project_geometry import file_link
        from .molecule_data import ensure_project_manifest
        self.water=build_smiles('O',name='ДЕМО · вода');self.benzene=build_smiles('c1ccccc1',name='ДЕМО · бензол')
        file=self.store.job()/'DEMO_water.fgeom';save_project(self.water,file);self.source=self.store.import_input(file);self.link=file_link(self.store,self.source,'ДЕМО · вода')
        self.cif=self.store.import_input(Path(__file__).resolve().parent/'assets/demo_data/nfhsa_test_methane.cif')
        self.store.import_input(Path(__file__).resolve().parent/'assets/demo_data/formaldehyde_Zprime2_test.cif')
        self.molecule_folder=self.store.root/'results/DEMO_molecule';self.summary=molecular_result(self.molecule_folder,self.water,self.source,self.link);self.store.bind_result(self.molecule_folder,[self.link]);ensure_project_manifest(self.store)
        from .interface_demo_molecule import prepare
        self.extra_results=prepare(self)
        atomic_json(self.session/'demo-data.json',{'purpose':NOTICE,'project':str(self.store.root),'source':str(self.source),'crystal':str(self.cif),'modules':list(self.main.pages),'quantum_jobs':0})
        self.main.geometry.replace(self.benzene.copy());self.main.geometry.saved_signature=self.main.geometry.m.signature();self.main.refresh_project_catalogs()
    def seed_structure(self):
        self.main.drawing.import_smiles('CC(=O)Oc1ccccc1C(=O)O')
    def seed_molecule(self):
        self.main.molecule.bind_project_geometry(self.water.data(),self.link);self.stage['molecule']=0
    def finish_molecule(self):
        p=self.main.molecule
        if self.stage['molecule']==0:
            p.open_owned_result(str(self.molecule_folder),self.link['id']);self.stage['molecule']=1;return False
        if p.result is None:return False
        if self.stage['molecule']==2:return p.idle()
        p.dialog.bind(self.water.data(),self.store.root);p.dialog.model.optimize=True
        p.dialog.model.custom_geometry=True;p.dialog.model.geometry.update(functional='PBE0',basis='def2-SVP')
        for kind in ('uv','uv','ir','nmr','pes'):
            instance=p.dialog.model.add(kind);p.dialog.model.custom[instance]=True;p.dialog.model.properties[instance].update(functional='PBE0',basis='def2-SVP')
        p.dialog.render()
        self.stage['molecule']=2;return p.idle()
    def analysis_result(self,key):
        if key in self.extra_results:return self.extra_results[key]
        return self.main.molecule.result
    def describe(self,scene):
        key=scene.route.partition('.')[0];row={'kind':'synthetic_demo','scientific_validation':False,'populated':True}
        w=self.main
        if key=='structure':row['atoms']=len(w.drawing.canvas.structure.atoms);row['populated']=row['atoms']>0
        elif key=='geometry':row['atoms']=len(w.geometry.m.atoms);row['populated']=row['atoms']>0
        elif key=='molecule':row.update(atoms=len(w.molecule.viewport.molecule.atoms),result=bool(w.molecule.result));row['populated']=row['atoms']>0 and row['result']
        elif key=='polymer':row['links']=len((w.polymer.panel.meta or {}).get('links',[]));row['populated']=row['links']>0
        elif key=='photophysics':row['states']=len((w.photophysics.study or {}).get('states',{}));row['transitions']=len((w.photophysics.study or {}).get('transitions',{}));row['populated']=row['states']>1
        elif key=='crystal':row['facets']=len((w.crystal.summary or {}).get('morphology',{}).get('facets',[]));row['populated']=row['facets']>0
        elif key=='surface':row['surface']=w.surface.state.surface is not None;row['potential']=w.surface.data is not None;row['energy']=w.surface.energy.data is not None;row['populated']=row['energy'] if scene.route=='surface.energy' else row['surface']
        elif key=='transport':row['pairs']=len((w.transport.panel.summary or {}).get('pairs',[]));row['populated']=row['pairs']>0
        elif key=='exciton':row['spectrum']=w.exciton.panel._spectrum is not None;row['transport']=w.exciton.panel._transport is not None;row['populated']=row['spectrum']
        elif key=='intermol':
            p=w.intermol.panel;mode=scene.route.partition('.')[2] or 'dimer';row['mode']=mode;row['populated']=bool(p.dimer_summary) if mode=='dimer' else p.workspace.hdata is not None if mode=='hirshfeld' else bool(p.nfhsa.summary)
        elif key=='postprocessing':row['mode']=(w.postprocessing.panel.summary or {}).get('mode');row['populated']=bool(w.postprocessing.panel.packet)
        return row
    def seed_geometry(self):pass
    def seed_polymer(self):
        from geometry_editor.chemistry import build_smiles
        from fglab_core.polymer_geometry import build
        from geometry_editor.io import save_project
        self.main.polymer.ensure_ui();p=self.main.polymer.panel;m=build_smiles('CC',name='ДЕМО · звено');p.import_repeat(m)
        carbons=[a.id for a in m.atoms if a.element=='C'];p.rule.update(head=carbons[0],tail=carbons[1],head_leaving=[next(i for i in m.neighbours(carbons[0]) if m.atom(i).element=='H')],tail_leaving=[next(i for i in m.neighbours(carbons[1]) if m.atom(i).element=='H')])
        for n in (2,4):
            built,meta=build(m.data(),p.rule,n);folder=self.store.root/'.work/demo-polymer';folder.mkdir(parents=True,exist_ok=True);file=folder/f'n-{n}.fgeom';save_project(built,file);atomic_json(file.with_suffix('.polymer.json'),meta);p.cache[str(n)]={'path':str(file),'metadata_file':str(file.with_suffix('.polymer.json'))}
        p.n.set('4');p.load_cached('4')
    def seed_photophysics(self):
        self.main.photophysics.refresh_catalog();self.stage['photophysics']=0
    def finish_photophysics(self):
        p=self.main.photophysics
        if p.study is None:return False
        if self.stage['photophysics']:return p.idle()
        from fglab_core.photophysics_model import ground,add_state,assign_energy,transition
        s=p.study;s['ui_demo']=True;s['ui_demo_notice']=NOTICE;mid=s['active_model'];gid=s['initial_geometry'];gs=ground(s,mid,gid,'ui-demo');assign_energy(s,gs,gid,-76.,'ui-demo');s['models'][mid]['reference_geometry']=gid;self.photo_states={}
        for label,energy,spin in [('S1',2.8,'singlet'),('S2',4.1,'singlet'),('S3',4.8,'singlet'),('T1',2.1,'triplet'),('T2',3.4,'triplet')]:
            key=add_state(s,mid,label,int(label[1:]),spin,gid,'ui-demo');self.photo_states[label]=key;state=s['states'][key];assign_energy(s,state,gid,-76.+energy/27.211386245988,'ui-demo');state['minima']=[gid];state['frequencies'][gid]={'minimum_verified':True,'ui_demo':True};state['character']={'description':NOTICE}
            if spin=='singlet':transition(s,gs['id'],key,'absorption',provenance={'kind':'manual','description':NOTICE},oscillator_strength=.1+energy*.04)
        a=self.photo_states['S1'];t=self.photo_states['T1']
        for src,dst,process,rate in [(a,gs['id'],'fluorescence',1e8),(a,gs['id'],'ic',8e7),(a,t,'isc',2e7),(t,a,'risc',2e5),(t,gs['id'],'phosphorescence',1e3)]:transition(s,src,dst,process,rate,{'kind':'manual','description':NOTICE})
        s['nodes']['demo-spectrum']={'id':'demo-spectrum','model':mid,'kind':'vertical','title':'ДЕМО · сохранённый спектр','status':'completed','outputs':{'analysis_folder':str(self.molecule_folder)},'folder':str(self.molecule_folder),'dependencies':[],'finished':100.}
        p.refresh();p.select_entity('state',a);self.stage['photophysics']=1;return p.idle()
    def seed_crystal(self):
        from .original_crystal import DEFAULTS,parse_settings
        from fglab_core.crystal_analysis import run
        p=self.main.crystal;p.cif.set(str(self.cif));settings=parse_settings({**DEFAULTS,'output':str(self.store.root/'results'),'calculate_rugosity':True,'grid_step_a':1.,'offset_samples':3,'max_index':1,'max_families':6})
        folder=run({'cif':str(self.cif),'settings':settings,'facets':[[0,0,1],[1,0,0]]},log=lambda line:None);summary=json.loads((folder/'summary.json').read_text())
        from .interface_demo_crystal import add_illustrative_ae
        add_illustrative_ae(summary,self.cif);atomic_json(folder/'summary.json',stamp(summary));p._workspace_state['display_model']='bfdh';p.load(folder)
    def seed_surface(self):
        p=self.main.surface;p.open_scenario('point','prepare');p.values['cif']=str(self.cif);p.sync_fields();p.schedule_surface();p.load_guest(str(self.source));self.stage['surface']=0
    def finish_surface(self):
        p=self.main.surface
        if self.stage['surface']:return p.idle()
        if p.state.surface is None:return False
        from fglab_core.maps import PotentialMap
        from fglab_core.potential_cache import identity
        folder=self.store.root/'results/DEMO_potential';folder.mkdir(exist_ok=True);s=p.settings();s.output=str(self.store.root/'results');lattice=p.state.surface.lattice;uv=np.stack(np.meshgrid(np.arange(24)/24,np.arange(24)/24,indexing='ij'),axis=-1);field=.3*np.cos(2*np.pi*uv[...,0])+.2*np.sin(2*np.pi*uv[...,1]);x=np.linspace(0,float(lattice[:,0].sum()),24);y=np.linspace(0,float(lattice[:,1].sum()),24)
        if np.ptp(y)<1e-6:y=np.linspace(0,4,24)
        data=PotentialMap(field,lattice,x,y,np.zeros((24,24)),{});save_result(folder,{'settings':s.to_dict(),'planar_lattice_a':lattice.tolist(),'surface_frame_columns':p.state.surface.frame.tolist(),'probe_z_a':s.distance_a,'convergence':{'converged':True},'engine':'ORCA UI DEMO'});shutil.copy2(self.cif,folder/'input.cif');atomic_json(folder/'potential-request.json',identity(s.to_dict()));np.savez(folder/'potential.npz',x=x,y=y,potential_v=data.sample(x,y),lattice_a=lattice,periodic_field_v=field);self.surface_state=copy.deepcopy(p.state);self.paths['surface-potential']=folder;self.stage['surface']=1;return True
    def seed_transport(self):
        self.main.transport.ensure_ui();p=self.main.transport.panel;p.cif.set(str(self.cif));p.inspect();p.generate_contacts(4.1,0)
        from .interface_demo_mobility import transport
        folder=transport(p,self.store.root/'results/DEMO_transport');p.load(folder)
    def seed_exciton(self):
        self.main.exciton.ensure_ui();p=self.main.exciton.panel;p.cif.set(str(self.cif));p.inspect();self.stage['exciton']=0
    def finish_exciton(self):
        p=self.main.exciton.panel
        stage=self.stage['exciton']
        if stage==1:return self.main.exciton.idle()
        if stage=='prepared':p.load(self.paths['exciton']);self.stage['exciton']=1;return False
        if p.crystal is None:return False
        from .interface_demo_mobility import exciton
        for key,value in {'nroots':'1','cluster_radius_a':'4.1','neighbor_radius_a':'4.1','time_ps':'1','trajectories':'8','max_events':'10000'}.items():p.values[key].set(value)
        settings=p.settings();settings.update(output=str(self.store.root/'results'),cores=1,memory_gb=1,memory_per_core_mb=512)
        path,source,crystal=self.store.root/'DEMO_exciton_states',p.cif.get(),p.crystal
        self.start_fixture('exciton',lambda cancel:exciton(source,crystal,settings,path,cancel));return False
    def seed_intermol(self):
        self.main.intermol.ensure_ui();p=self.main.intermol.panel;p.load_crystal_path(str(self.cif),'dimer');p.load_crystal_path(str(self.cif),'hirshfeld');p.nfhsa.set_source(str(self.cif))
        from .interface_demo_nci import prepare
        cif,root=self.cif,self.store.root
        nf_settings={k:v.get() for k,v in p.nfhsa.values.items()}
        self.start_fixture('intermol',lambda cancel:prepare(cif,root,nf_settings,cancel))
    def seed_postprocessing(self):
        self.main.postprocessing.ensure_ui()
        self.main.postprocessing.panel.context_ref=self.summary['geometry_reference']
        from .interface_demo_post import prepare
        self.paths.update(prepare(self));self.stage['postprocessing']=None

