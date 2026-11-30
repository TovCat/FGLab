"""Defined one-electron properties from the current/saved density; no SCF."""
from pathlib import Path
import hashlib,json
import numpy as np
from .models import BOHR
from .project_store import atomic_json


def provenance(summary):
    s=summary.get('settings',{});xyz=summary.get('geometry_a',[])
    return {'method':s.get('functional'),'basis':s.get('basis'),'charge':s.get('charge'),'multiplicity':s.get('multiplicity'),'solvent':summary.get('wavefunction_environment',s.get('solvent','gas')),'geometry_sha256':hashlib.sha256(json.dumps(xyz,separators=(',',':')).encode()).hexdigest(),'geometry_units':'angstrom','energy_hartree':summary.get('observables_energy_hartree',summary.get('energy_hartree')),'electronic_state':summary.get('observables_state',summary.get('electronic_state','ground reference')),'engine':summary.get('engine')}


def collect(result,summary,folder,log=print,bond_indices=False,restored=False):
    properties=dict(summary.get('electronic_properties',{}))
    for method,q in result.get('charges',{}).items():properties[method]={'charges_e':q,'definition':'ORCA native '+method,'units':'e'}
    for key in ('quadrupole','mayer','wiberg_lowdin'):
        if key in result:properties[key]=result[key]
    summary['electronic_properties']=properties;summary['property_provenance']=provenance(summary);summary['property_unavailable']={}
    atomic_json(Path(folder)/'electronic-properties.json',{'properties':properties,'provenance':summary['property_provenance'],'unavailable':summary['property_unavailable']})
    return properties
