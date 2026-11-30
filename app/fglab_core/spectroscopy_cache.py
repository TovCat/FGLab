"""Server-owned, exact-input native-stage cache; every result stays portable."""
from pathlib import Path
import hashlib,json,shutil,time
from .project_store import atomic_json
from .models import InputError

def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()

def contract(elements,xyz,charge,multiplicity,s,options,version):
    from .orca_input import render
    # Resources are execution metadata, not electronic-structure identity.
    native=render(elements,xyz,charge,multiplicity,s,{'ranks_per_worker':1,'maxcore_mb_per_rank':512},**{k:v for k,v in options.items() if k not in ('extra_files','export')})
    return {'format':'FGLab-native-stage','schema':1,'orca_version':version,'input':native,'file_sha256':{k:digest(v) for k,v in options.get('extra_files',{}).items()},'exports':bool(options.get('export'))}

class StageRunner:
    def __init__(self,folder,log,reuse=True):
        self.folder=Path(folder);self.log=log;self.reuse=reuse;self.rows=[]
    def save(self):atomic_json(self.folder/'spectroscopy-stages.json',{'format':'FGLab-spectroscopy-stages','schema':1,'stages':self.rows})
    def validate_native(self,result,s,options):
        folder=Path(result['folder'])
        if options.get('frequency'):
            from .vibronic_calculation import checked_hessian
            checked_hessian(folder/'job.hess',result['elements'],result['geometry_a'])
        if options.get('epr'):
            from .orca_epr import parse,nuclei
            e=options['epr'];parse(folder/'orca.out',result['elements'],want_g=e.get('g'),expected=nuclei(s,result['elements']) if e.get('hfc') else (),want_zfs=e.get('zfs'))
        if options.get('photo') and options['photo'].get('operation') in ('isc','risc','ic','phosp'):
            from .photophysics_orca import rate
            rate(folder/'orca.out',options['photo']['operation'])
        if options.get('esd'):
            from .orca_esd import read_spectrum
            files=list(folder.glob('job.spectrum*'))
            if not files and not s.esd_writehess:raise InputError('ORCA не записала ESD-спектр. Стадия не будет опубликована в кэше: '+str(folder))
            if s.esd_writehess and not list(folder.glob('job.*.hess')) and not (options['esd'].get('prepared') and (folder/'es.hess').is_file()):raise InputError('WRITEHESS: ORCA не записала подготовленные ES/GS гессианы: '+str(folder))
            for file in files:read_spectrum(file)
    def calculate(self,elements,xyz,charge,multiplicity,settings,folder,log=None,**options):
        from .orca_runtime import discover,configuration
        from .orca_backend import calculate
        from .nmr_calculation import reference_lock
        target=Path(folder);target.mkdir(parents=True,exist_ok=True)
        c=contract(elements,xyz,charge,multiplicity,settings,options,discover().version)
        key=hashlib.sha256(json.dumps(c,sort_keys=True,separators=(',',':')).encode()).hexdigest();cache=configuration().parent/'spectroscopy-cache'/key
        row={'stage':str(target.relative_to(self.folder)),'cache_key':key,'contract':c,'status':'running','started':time.time(),'reused':False};self.rows.append(row);self.save()
        try:
            with reference_lock(cache.parent/(key+'.lock')):
                manifest=cache/'cache.json';valid=False
                if self.reuse and manifest.is_file():
                    try:
                        old=json.loads(manifest.read_text());valid=old['contract']==c and all((cache/name).is_file() and digest(cache/name)==sha for name,sha in old['files'].items())
                    except (OSError,ValueError,KeyError):valid=False
                if valid:
                    self.log('Спектроскопия: совместимая нативная стадия из кэша · '+row['stage']);shutil.copytree(cache,target,dirs_exist_ok=True)
                    result=json.loads((target/'result.json').read_text());result['folder']=str(target.resolve());atomic_json(target/'result.json',result);row['reused']=True
                else:
                    result=calculate(elements,xyz,charge,multiplicity,settings,target,self.log,**options)
                    self.validate_native(result,settings,options)
                    # Publish a cache only after complete native parsing. Interrupted
                    # copies have no manifest and are never accepted as successful.
                    if cache.exists():shutil.rmtree(cache)
                    cache.mkdir(parents=True)
                    shutil.copytree(target,cache,dirs_exist_ok=True)
                    files={str(p.relative_to(cache)):digest(p) for p in cache.rglob('*') if p.is_file() and p.name!='cache.json'}
                    atomic_json(manifest,{'contract':c,'files':files,'created':time.time()})
                self.validate_native(result,settings,options)
                row.update(status='completed',finished=time.time());self.save();return result
        except BaseException as error:
            row.update(status='failed',error=str(error),finished=time.time());self.save();raise
