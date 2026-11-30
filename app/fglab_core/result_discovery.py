"""Recover completed data from a run folder, even after a partial PES/crash."""
from pathlib import Path
import json
import numpy as np
from .models import InputError,HARTREE_KJMOL

def discover(folder):
    folder=Path(folder)
    if (folder/'summary.json').is_file():summary=json.loads((folder/'summary.json').read_text(encoding='utf8'))
    elif (folder/'summary.partial.json').is_file():
        summary=json.loads((folder/'summary.partial.json').read_text(encoding='utf8'));summary['incomplete']=True
    else:
        source=json.loads((folder/'input.json').read_text(encoding='utf8'))
        if source.get('format')!='FGLab-molecule' or source.get('schema_version')!=2:raise InputError('В папке нет результатов одной молекулы.')
        molecule=source['molecule'];summary={'format':'FGLab-molecule-result','schema_version':2,'engine':'ORCA','settings':source['settings'],'calculation':source['settings']['calculation'],'elements':molecule['elements'],'geometry_a':molecule['xyz_a'],'molecule':molecule.get('name','Незавершённый расчёт'),'incomplete':True}
    from .orca_policy import require_molecular_result
    require_molecular_result(summary)
    if 'energy_hartree' not in summary and (folder/'quantum/result.json').is_file():
        native=json.loads((folder/'quantum/result.json').read_text(encoding='utf8'))
        summary.update({k:native[k] for k in ('elements','geometry_a','energy_hartree','orbitals','optimized') if k in native});summary['engine']='ORCA '+native.get('version','')
    if (folder/'pes.npz').is_file() and 'pes' not in summary:
        with np.load(folder/'pes.npz',allow_pickle=False) as data:
            energy=data['energies_hartree'];best=int(np.argmin(energy));summary['geometry_a']=data['geometry_a'][best].tolist()
            summary['pes']={'atoms_1based':[int(i) for i in summary['settings']['pes_atoms'].split()],'minimum_point':best,'points':len(energy),'sampled_range_kjmol':float(np.ptp(energy)*HARTREE_KJMOL)}
    if 'vibronic' not in summary and (folder/'vibronic.partial.json').is_file():summary['vibronic']=json.loads((folder/'vibronic.partial.json').read_text(encoding='utf8'))
    if 'excited_optimization' not in summary and (folder/'excited-optimization.partial.json').is_file():summary['excited_optimization']=json.loads((folder/'excited-optimization.partial.json').read_text(encoding='utf8'))
    from .optimization_history import load
    history=load(folder)
    if history['points']:summary['optimization_history']=history
    if history['points'] and 'energy_hartree' not in summary:
        last=history['points'][-1];summary.update(energy_hartree=last['energy_hartree'],geometry_a=last['geometry_a'],geometry_status='last evaluated; not an asserted minimum')
    for key,name in [('vibronic','vibronic.json'),('epr','epr.json'),('nmr','nmr.json'),('excited_optimization','excited-optimization.json'),('soc','soc.json'),('polarizability','polarizability.json'),('thermochemistry','thermochemistry.json')]:
        if key not in summary and (folder/name).is_file():summary[key]=json.loads((folder/name).read_text(encoding='utf8'))
    if 'charge_cycles' not in summary and (folder/'charge_cycles.partial.json').is_file():
        cycle=json.loads((folder/'charge_cycles.partial.json').read_text(encoding='utf8'));summary['charge_cycles']={**cycle.get('results',{}),'states':cycle.get('states',{}),'partial':True}
    extra=folder/'electronic-properties.json'
    if extra.is_file():
        data=json.loads(extra.read_text(encoding='utf8'));summary['electronic_properties']=data.get('properties',{});summary['property_provenance']=data.get('provenance',{})
    try:summary['run_status']=(folder/'STATUS.txt').read_text().strip()
    except OSError:summary['run_status']='UNKNOWN'
    if summary['run_status']!='COMPLETE':summary['incomplete']=True
    return summary
