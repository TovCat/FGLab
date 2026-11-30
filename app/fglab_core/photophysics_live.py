"""Relevant-data tokens: refresh existing views without rebuilding user controls."""
from .photophysics_model import signature

def token(study,kind):
    if not study:return ''
    model=study['active_model']
    if isinstance(kind,tuple) and kind[0]=='detail':
        row=study['states'].get(kind[1]);return signature(row)
    if kind=='spectra':
        return signature([(k,n.get('status'),n.get('finished'),n.get('outputs',{}).get('analysis_folder')) for k,n in study['nodes'].items() if n['model']==model])
    if kind=='tasks':
        return signature([(k,n.get('title'),n.get('status'),n.get('error'),n.get('dependencies'),n.get('finished')) for k,n in study['nodes'].items()])
    states={k:v for k,v in study['states'].items() if v['model']==model}
    transitions={k:v for k,v in study['transitions'].items() if v['model']==model}
    if kind=='kinetics':return signature({'states':states,'transitions':transitions,'binding':study.get('binding',{}).get('status')})
    return signature({'states':states,'geometries':study['geometries'],'crossings':study['crossings']})
