"""Explicit no-iteration native ORCA analysis of a saved state."""
from pathlib import Path
import shutil,time,traceback
from dataclasses import replace
import numpy as np
from .models import InputError
from .project_store import atomic_json

def run(source_folder,settings,log=print):
    from .result_discovery import discover
    from .orbital_store import load,save,stored_field
    from .orca_backend import calculate
    from .molecule_settings import MoleculeSettings
    from .projects import create_result_folder,project_name
    from .qc import charges_from_result
    from .molecule_calc import write_results
    from .electronic_analysis import collect
    source=Path(source_folder).resolve();summary=discover(source);state=load(source)
    allowed={'charge_method','chelpg_step_a','chelpg_overage_a','mbis_d_convergence','cores','memory_gb','memory_per_core_mb','output','project_name'}
    raw={k:v for k,v in summary['settings'].items() if k in MoleculeSettings.__dataclass_fields__};raw.update({k:v for k,v in settings.items() if k in allowed});params=MoleculeSettings(**raw)
    folder=create_result_folder(params.output,project_name(summary.get('molecule',''),params.project_name)+'_properties').resolve();(folder/'STATUS.txt').write_text('RUNNING\n');started=time.time()
    try:
        result=calculate(state['elements'],state['geometry_a'],state['charge'],state['multiplicity'],params,folder/'quantum',log,charges=params.charge_method,restart=Path(state['folder'])/'job.gbw',point_charges=stored_field(state),export=True)
        summary.update(calculation='charges',settings=params.to_dict(),source_scf=str(source),analysis_without_scf=True,elapsed_seconds=time.time()-started)
        if settings.get('electronic_analysis'):collect(result,summary,folder,log,bond_indices=bool(settings.get('bond_indices')))
        else:
            q,info=charges_from_result(result,params.charge_method,params.charge);summary.update(charges_e=q.tolist(),charge_method=params.charge_method,charge_diagnostics=info)
        atomic_json(folder/'input.json',{'format':'FGLab-molecule','schema_version':2,'source_scf':str(source),'settings':params.to_dict(),'molecule':{'elements':state['elements'],'xyz_a':state['geometry_a']}})
        save(result,folder);atomic_json(folder/'summary.json',summary);write_results(folder,summary);(folder/'STATUS.txt').write_text('COMPLETE\n');log('MOLECULE_DONE '+str(folder));return folder
    except BaseException:
        (folder/'STATUS.txt').write_text('FAILED\n');(folder/'error.txt').write_text(traceback.format_exc(),encoding='utf8');raise
