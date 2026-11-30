"""Analytic electronic inputs for isolated UI tests, not ORCA calculations."""
import json
from pathlib import Path
from .interface_demo import NOTICE,stamp

def transport(p,folder):
    from fglab_core.transport import analyze_prepared
    from fglab_core.contacts import all_contacts
    from fglab_core.catalog import method_name,basis_name
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    if 'cutoff_a' in p.values:p.values['cutoff_a'].set('4.1')
    s={k:v.get() for k,v in p.values.items()}
    for k,v in p.defaults.items():
        if isinstance(v,(float,int)):s[k]=float(s[k])
    s.update(central=int(s['central'])-1,ewald_kmax=int(s['ewald_kmax']),functional=method_name(s['functional']),basis=basis_name(s['basis']),cores=1,memory_gb=1,memory_per_core_mb=512,output=str(p.app.store.root/'results'),site_energies=False,site_charge_method='chelpg',lambda_hole_ev=.2,lambda_electron_ev=.2)
    records=[{**row,'couplings':{c:{'V_abs_ev':.01,'V_signed_ev':.01} for c in ('hole','electron')}} for row in all_contacts(p.crystal,float(s['cutoff_a']))]
    result={'format':'FGLab-transport','engine':'ORCA UI DEMO','schema_version':1,'settings':s,'cell_a':p.crystal.cell.tolist(),'species_elements':[sp.elements for sp in p.crystal.species],'source_cif':p.cif.get(),'pairs':records,'site_model':None,'lambda_ev':{c:[.2]*len(p.crystal.species) for c in ('hole','electron')},'lambda_site_ev':None,'ui_demo':True,'qa_fixture':NOTICE}
    result=stamp(analyze_prepared(result,p.crystal,s,lambda line:None))
    (folder/'summary.json').write_text(json.dumps(result));(folder/'quantum-network.json').write_text(json.dumps({k:result[k] for k in ('pairs','site_model','lambda_ev','lambda_site_ev')}));(folder/'input.json').write_text(json.dumps({'cif':p.cif.get(),'settings':s,'ui_demo':True}));(folder/'STATUS.txt').write_text('COMPLETE');return folder

def exciton(source,c,s,folder,cancel):
    from fglab_core.exciton import electronic_key,run
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    key=electronic_key(c.species[0],s,'6.1.0')
    state={'index':1,'energy_ev':3.,'wavelength_nm':1239.841984332/3,'oscillator_strength':2/3*3/27.211386245988,'transition_dipole_au':[0.,1.,0.],'multiplicity':1,'label':NOTICE}
    (folder/'states.json').write_text(json.dumps({'format':'FGLab-exciton-states','schema_version':1,'engine_version':'6.1.0','ui_demo':True,'molecules':{'0':{'key':key,'elements':c.species[0].elements,'geometry_a':c.species[0].xyz.tolist(),'charge':0,'multiplicity':1,'states':[state]}}}))
    data={'cif':source,'settings':s,'source_folder':str(folder),'stage':'spectrum'};result=run(data,log=lambda line:None)
    for stage in ('rates','kmc'):
        if cancel.is_set():raise InterruptedError('Подготовка демо отменена.')
        data.update(source_folder=str(result),stage=stage);result=run(data,log=lambda line:None)
    file=Path(result)/'summary.json';file.write_text(json.dumps(stamp(json.loads(file.read_text()))));return result
