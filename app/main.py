import os
import sys

# -I deliberately removes the script directory; add only our own trusted code.
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from bootstrap import setup, stage, doctor, probe, report_exception

setup()
try:
    import faulthandler
    faulthandler.enable(all_threads=True)
except (OSError,RuntimeError):pass
from fglab_core import __version__
stage('FGLab application '+__version__)

def main():
    import argparse
    import json
    from pathlib import Path
    parser = argparse.ArgumentParser(description='FGLab '+__version__)
    parser.add_argument('--smoke-test',action='store_true')
    parser.add_argument('--server',action='store_true')
    parser.add_argument('--headless',action='store_true')
    parser.add_argument('--run')
    parser.add_argument('--interaction')
    parser.add_argument('--molecule')
    parser.add_argument('--molecule-properties')
    parser.add_argument('--polymer')
    parser.add_argument('--fukui')
    parser.add_argument('--intermol')
    parser.add_argument('--transport')
    parser.add_argument('--crystal-analysis')
    parser.add_argument('--exciton')
    parser.add_argument('--photophysics')
    parser.add_argument('--atomic-density')
    parser.add_argument('--field-cube')
    parser.add_argument('--orbital-cube')
    parser.add_argument('--prepare-fields')
    parser.add_argument('--doctor', '--diagnose', action='store_true')
    parser.add_argument('--inspect')
    parser.add_argument('--probe', choices=('python', 'qt', 'numpy', 'scipy', 'gemmi', 'orca', 'occ'))
    args = parser.parse_args()
    from fglab_core.job_monitor import for_request
    with for_request(args):return execute(args)

def execute(args):
    import json
    from pathlib import Path
    if os.environ.get('FGLAB_GL_PROBE')=='1':
        os.environ['FGLAB_GL_DIAGNOSTICS']='1'
    if args.server or os.environ.get('FGLAB_ROLE')=='server' and not any((args.polymer,args.fukui,args.run,args.molecule,args.interaction,args.intermol,args.transport,args.crystal_analysis,args.exciton,args.photophysics,args.atomic_density,args.field_cube,args.orbital_cube,args.prepare_fields,args.molecule_properties,args.doctor,args.probe,args.inspect)):
        from fglab_qt.runtime import configure
        configure()
        from fglab_qt.server_window import run
        return run(Path(ROOT).parent,args.headless)
    if args.probe:
        probe(args.probe)
    elif args.doctor:
        if os.environ.get('FGLAB_WORKER')=='1':return doctor()
        from fglab_core.job_receipts import diagnostic
        return diagnostic(Path(ROOT).parent)
    elif args.atomic_density:
        from fglab_core.client_science import prepare_atomic_references
        data=json.loads(Path(args.atomic_density).read_text(encoding='utf8'));target=prepare_atomic_references(data,lambda line:print(line,flush=True));print('DONE '+str(target),flush=True)
    elif args.polymer or args.fukui:
        source=args.polymer or args.fukui
        if args.polymer:from fglab_core.polymer_series import run
        else:from fglab_core.fukui import prepare as run
        folder=run(json.loads(Path(source).read_text(encoding='utf8')),lambda line:print(line,flush=True));print('DONE '+str(folder),flush=True)
    elif args.photophysics:
        import json
        from fglab_core.photophysics_engine import run
        run(json.loads(Path(args.photophysics).read_text(encoding='utf8')))
    elif args.crystal_analysis or args.exciton:
        for key in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS'):os.environ[key]='1'
        source=args.crystal_analysis or args.exciton;data=json.loads(Path(source).read_text(encoding='utf8'))
        if args.crystal_analysis:
            from fglab_core.crystal_analysis import run
        else:
            from fglab_core.exciton import run
        target=run(data,lambda message:print(message,flush=True));print('DONE '+str(target),flush=True)
    elif args.intermol or args.transport:
        for key in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS'):os.environ[key]='1'
        from fglab_core.task_messages import event
        source=args.intermol or args.transport;data=json.loads(Path(source).read_text(encoding='utf8'))
        if args.intermol:
            from fglab_core.intermolecular import run
        else:
            from fglab_core.transport import run
        target=run(data,lambda message:print(message,flush=True))
        print('DONE '+str(target),flush=True)
    elif args.prepare_fields:
        from fglab_core.orbital_export import prepare_saved
        data=json.loads(Path(args.prepare_fields).read_text(encoding='utf8'));target=prepare_saved(**data);print('PREPARE_FIELDS_DONE '+str(target),flush=True)
    elif args.field_cube:
        from fglab_core.orbital_store import make_fields
        from fglab_core.task_messages import event
        data=json.loads(Path(args.field_cube).read_text(encoding='utf8'));event(print,'phase',phase='cube',message='Электронная плотность по сохранённой волновой функции');target=make_fields(**data)
        print('FIELD_CUBE_DONE '+str(target),flush=True);event(print,'finish',status='completed',message='Плотность и ESP сохранены.')
    elif args.orbital_cube:
        data=json.loads(Path(args.orbital_cube).read_text(encoding='utf8'))
        from fglab_core.orbital_store import make_cube
        from fglab_core.task_messages import event
        event(print,'phase',phase='cube',message='Вычисление орбитального поля по сохранённой волновой функции')
        target=make_cube(**data)
        print('ORBITAL_CUBE_DONE '+str(target),flush=True)
        event(print,'finish',status='completed',message='Орбитальный Cube сохранён; SCF не пересчитывался.')
    elif args.molecule_properties:
        data=json.loads(Path(args.molecule_properties).read_text(encoding='utf8'))
        from fglab_core.molecule_properties_run import run
        run(data['source_folder'],data['settings'],lambda message:print(message,flush=True))
    elif args.molecule:
        # Python postprocessing has its own small BLAS pool; ORCA uses PAL.
        for key in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','NUMEXPR_NUM_THREADS'):os.environ[key]='1'
        data=json.loads(Path(args.molecule).read_text(encoding='utf8'))
        if data.get('format')=='FGLab-molecule-workflow':
            from fglab_core.molecule_workflow import run as run_workflow
            run_workflow(data,lambda message:print(message,flush=True))
        else:
            if data.get('format')!='FGLab-molecule' or data.get('schema_version')!=1:raise ValueError('Неверный формат параметров одной молекулы.')
            from fglab_core.molecule_calc import run,MoleculeSettings
            from fglab_core.docking import Molecule
            settings=MoleculeSettings(**data['settings'])
            if settings.output and not Path(settings.output).is_absolute():settings.output=str(Path(args.molecule).resolve().parent/settings.output)
            run(Molecule.from_dict(data['molecule']),settings,lambda message:print(message,flush=True),geometry_reference=data.get('geometry_reference'))
    elif args.interaction:
        data=json.loads(Path(args.interaction).read_text(encoding='utf8'))
        if data.get('format')!='FGLab-interaction' or data.get('schema_version')!=1:
            raise ValueError('Неверный формат параметров взаимодействия.')
        # Native workers own the thread budget; Python/NumPy use one thread.
        for key in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS'):os.environ[key]='1'
        from fglab_core.docking import DockingState
        from fglab_core.interaction import InteractionSettings
        from fglab_core.interaction_pipeline import run
        settings=InteractionSettings(**data['settings'])
        if settings.output and not Path(settings.output).is_absolute():settings.output=str(Path(args.interaction).resolve().parent/settings.output)
        run(DockingState.from_dict(data['docking']),settings,lambda message:print(message,flush=True))
    elif args.run:
        data = json.loads(Path(args.run).read_text(encoding='utf8'))
        from fglab_core.projects import unpack_project, FORMAT
        if data.get('format')==FORMAT:settings, _, _, _ = unpack_project(data)
        else:
            from fglab_core.models import Settings
            settings=Settings(**data) # current worker request, not a project migration
        if data.get('format')==FORMAT:
            for key in ('cif', 'output'):
                value = getattr(settings, key)
                if value and not Path(value).is_absolute():
                    setattr(settings, key, str(Path(args.run).resolve().parent / value))
        settings.validate()
        for key in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS'):
            os.environ[key] = str(settings.cores)
        stage('Loading calculation modules (NumPy / SciPy / Gemmi)')
        from fglab_core.pipeline import run
        stage('Starting calculation')
        run(settings, lambda message: print(message, flush=True))
    elif args.inspect:
        stage('Loading CIF modules (NumPy / SciPy / Gemmi)')
        from fglab_core.crystal import read_crystal
        crystal = read_crystal(args.inspect)
        print(json.dumps({'block': crystal.block, 'group': crystal.spacegroup,
                         'independent_molecules':len(crystal.species),'molecules_per_cell': len(crystal.instances),
                         'species': [s.formula for s in crystal.species],
                         'warnings': crystal.warnings,'cif_disorder':crystal.disorder_info}, ensure_ascii=False), flush=True)
    else:
        stage('Starting Qt user interface')
        from qt_main import main as run_qt
        return run_qt(['--smoke-test'] if args.smoke_test else [])
    return 0

if __name__ == '__main__':
    try:
        import multiprocessing
        multiprocessing.freeze_support()
        sys.exit(main())
    except Exception:
        report_exception()
        sys.exit(1)

