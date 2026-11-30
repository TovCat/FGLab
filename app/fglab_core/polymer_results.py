"""Read physical scalar labels and expose ordinary molecular child results."""
from pathlib import Path
import json
import numpy as np


def scalar_properties(summary,n,selection):
    values={};cycles=summary.get('charge_cycles',{})
    for target,source in [('ip_ev','IP_vertical_ev'),('ea_ev','EA_vertical_ev')]:
        if source in cycles:values[target]=float(cycles[source])
    if 'ip_ev' in values and 'ea_ev' in values:values['fundamental_gap_ev']=values['ip_ev']-values['ea_ev']
    for key in ('lambda_hole_ev','lambda_electron_ev'):
        if key in cycles:values[key]=float(cycles[key])
    if 'polarizability' in summary:
        values['alpha_per_unit']=float(summary['polarizability']['isotropic_au'])/n
        ends=selection.get('chain_ends')
        if ends:
            xyz=np.asarray(summary['geometry_a']);axis=xyz[ends[1]].mean(0)-xyz[ends[0]].mean(0);length=np.linalg.norm(axis)
            if length>1e-8:axis/=length;values['alpha_parallel_per_unit']=float(axis@np.asarray(summary['polarizability']['tensor_au'])@axis)/n
    states=[s for s in summary.get('excited_states',[]) if s['spin']=='singlet']
    rule=selection.get('rule','lowest');threshold=float(selection.get('bright_threshold',.01));index=int(selection.get('index',1));low=float(selection.get('window_min_ev',0));high=float(selection.get('window_max_ev',10))
    states.sort(key=lambda s:s['energy_ev'])
    if rule=='bright':states=[s for s in states if s['oscillator_strength']>=threshold]
    elif rule=='strongest':states=[s for s in states if low<=s['energy_ev']<=high];states.sort(key=lambda s:-s['oscillator_strength'])
    elif rule=='index':states=[s for s in states if s['index']==index]
    if states:values['optical_ev']=float(states[0]['energy_ev'])
    return values


def nested_results(root):
    root=Path(root).resolve()
    for file in (root/'results').glob('*/polymer-series.json'):
        try:data=json.loads(file.read_text(encoding='utf8'))
        except (OSError,ValueError):continue
        for point in data.get('points',[]):
            for value in point.get('folders',[]):
                folder=(file.parent/value).resolve()
                if folder.is_relative_to(root/'results') and (folder/'summary.json').is_file():yield folder


def read_points(folder):
    return json.loads((Path(folder)/'polymer-series.json').read_text(encoding='utf8'))
