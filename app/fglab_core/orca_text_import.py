"""Read a single completed ORCA output; no engine, generated wavefunction or guessed properties."""
import hashlib
import math
import re
from pathlib import Path
from .orca_output import N,num,parse,ops_row,canonical_element
from .models import InputError

COORD=re.compile(r'^\s*([A-Za-z]{1,2})\s+('+N+r')\s+('+N+r')\s+('+N+r')\s*$')
IR=re.compile(r'^\s*\d+:\s+('+N+r')\s+('+N+r')\s+('+N+r')\s+')
TERM=re.compile(r'^\s*(Total Enthalpy|Final Gibbs free energy|Final entropy term|Zero point energy)\s*[:.]*\s*('+N+r')\s+(?:Eh|Hartree)',re.I)


def theory(keys,details):
    from .molecule_catalog import METHODS,BASES,normalized
    known={normalized(v):v for v in METHODS+('MP2','SCS-MP2','CCSD','CCSD(T)','DLPNO-CCSD(T)','HF-3c','B97-3c','PBEh-3c','GFN1-xTB','GFN2-xTB','GFN-FF','AM1','PM3')}
    orbital={v.casefold():v for v in BASES}
    basis=next((orbital.get(k.casefold(),k) for k in keys if k.casefold() in orbital or re.match(r'^(?:(?:ma|jun|aug|d-aug)-)?(?:def2-|cc-p|6-3[11](?:\+|G)|pc[SJ]?seg-)',k,re.I) and not re.search(r'/(?:J|C|JK)$',k,re.I)),details.get('basis',''))
    method=next((known[normalized(k)] for k in keys if normalized(k) in known),details.get('functional',''))
    correction=next((k.upper() for k in keys if k.upper() in ('D3','D3BJ','D4','D3ZERO')),None)
    if method and correction and not method.lower().endswith(('d3','d3bj','d4','3c')):method+='-'+correction
    solvent=details.get('solvent','не указан' if details.get('solvation_model') else 'gas')
    model=details.get('solvation_model','')
    for k in keys:
        m=re.fullmatch(r'(CPCM|SMD|COSMO)\((.+)\)',k,re.I)
        if m:model=m[1].lower();solvent=m[2];break
    return dict(functional=method or 'Не указан в выводе',basis=basis,solvent=solvent,solvation_model=model)


def read_output(path,cancel):
    def cancelled():
        if cancel.is_set():raise InterruptedError('Импорт ORCA отменён.')
    start=final=None;coordinates=None;terminated=0;keywords=[];details={};q=mult=None
    ir=[];ir_table=False;absorption=False;uv={};legacy=[];nmr_table=False;shieldings={}
    thermo={};numerical_frequency=False;version=None
    def finish_table():
        nonlocal start,final,coordinates
        if coordinates:
            elements=[e for e,_ in coordinates];xyz=[p for _,p in coordinates]
            if start is None:start=(elements,xyz)
            if elements!=start[0]:raise InputError('ORCA: порядок или состав атомов меняется в файле. Выберите вывод одного расчёта.')
            final=(elements,xyz)
        coordinates=None
    with Path(path).open(encoding='utf-8-sig',errors='replace') as stream:
        for ns,line in enumerate(stream):
            if ns%512==0:cancelled()
            t=line.strip()
            if m:=re.search(r'\bProgram Version\s+([\d.]+)',t):version=m[1]
            if 'ORCA TERMINATED NORMALLY' in t:terminated+=1
            # Numerical Hessian displacements must not become an imported geometry.
            if final is not None and re.fullmatch(r'(?:ORCA )?NUMERICAL (?:FREQUENC(?:Y|IES)(?: CALCULATION)?|HESSIAN)',t,re.I):numerical_frequency=True
            if re.fullmatch(r'CARTESIAN COORDINATES \(ANGSTR(?:OEM|OM)\)',t,re.I):
                finish_table()
                if not numerical_frequency:coordinates=[]
                continue
            if coordinates is not None:
                if m:=COORD.fullmatch(line):
                    coordinates.append((canonical_element(m[1]),[num(v) for v in m.groups()[1:]]));continue
                if coordinates or t and set(t)!={'-'}:finish_table()
            if m:=re.match(r'^\s*(?:\|\s*\d+\s*>\s*)?!\s*(.+)',line):
                keywords.extend(m[1].split('#',1)[0].split())
            elif m:=re.search(r'\*\s*(?:xyz(?:file)?|int(?:ernal)?|gzmt(?:file)?)\s+([-+]?\d+)\s+(\d+)\b',t,re.I):
                if q is None:q,mult=map(int,m.groups())
            for name,pattern in [('q',r'Total Charge\s+(?:Charge\s+)?'),('m',r'Multiplicity\s+(?:Mult\s+)?')]:
                if m:=re.fullmatch(pattern+r'[.:=\s]+([-+]?\d+)',t,re.I):
                    if name=='q':q=int(m[1])
                    else:mult=int(m[1])
            if 'SOLVATION MODEL' in t.upper():
                if 'CPCM' in t.upper():details['solvation_model']='cpcm'
                elif 'SMD' in t.upper():details['solvation_model']='smd'
                elif 'COSMO' in t.upper():details['solvation_model']='cosmo'
            if m:=re.match(r'Solvent\s+(?:(?:name|identifier)\s+)?[.:=\s]+([\w -]+)$',t,re.I):details['solvent']=m[1].strip()
            if m:=re.search(r'(?:Orbital|Primary|Main) basis(?: set)?\s*[.:=]+\s*(\S+)',t,re.I):details['basis']=m[1]
            if m:=re.search(r'(?:DFT|Exchange-correlation) functional\s*[.:=]+\s*(\S+)',t,re.I):details['functional']=m[1]

            if t.upper()=='CHEMICAL SHIELDING SUMMARY':nmr_table=True;shieldings={};continue
            if nmr_table:
                if m:=re.fullmatch(r'\s*(\d+)\s+([A-Za-z]{1,2})\s+('+N+r')\s+('+N+r')\s*',line):
                    index=int(m[1]);value=num(m[3])
                    if math.isfinite(value):shieldings[index]=(canonical_element(m[2]),value)
                elif shieldings and (not t or t.isupper() and set(t)!={'-'}):nmr_table=False
            if t=='IR SPECTRUM':ir_table=True;ir=[];continue
            if ir_table:
                if m:=IR.match(line):
                    f,i=num(m[1]),num(m[3])
                    if f>0 and i>=0 and math.isfinite(f) and math.isfinite(i):ir.append((f,i))
                elif ir and (not t or t.isupper() and set(t)!={'-'}):ir_table=False
            if 'SOC CORRECTED' in t:absorption=False
            elif 'ABSORPTION SPECTRUM VIA TRANSITION ELECTRIC DIPOLE MOMENTS' in t:absorption=True;uv={};legacy=[];continue
            elif absorption and 'SPECTRUM' in t:absorption=False
            if absorption:
                row=ops_row(t)
                if row and row['initial']==0 and len(row['values'])>=4:
                    e,_,nm,f=row['values'][:4]
                    if e>0 and all(map(math.isfinite,(e,nm,f))) and nm>0 and f>=0:
                        uv[(row['multiplicity'],row['index'])]=dict(index=row['index'],spin='singlet',multiplicity=row['multiplicity'],energy_ev=e,wavelength_nm=nm,oscillator_strength=f)
                elif (parts:=t.split()) and len(parts)==8 and parts[0].isdigit():
                    try:
                        cm,nm,f=map(num,parts[1:4])
                        if cm>0 and nm>0 and f>=0 and all(map(math.isfinite,(cm,nm,f))):legacy.append((int(parts[0]),nm,f))
                    except ValueError:pass
            if m:=TERM.match(t):
                value=num(m[2])
                if math.isfinite(value):thermo[{'total enthalpy':'enthalpy_hartree','final gibbs free energy':'gibbs_hartree','final entropy term':'entropy_term_hartree','zero point energy':'zpe_hartree'}[m[1].lower()]]=value
    finish_table()
    cancelled()
    if not version or terminated!=1 or not final:raise InputError('Укажите текстовый вывод одного завершённого расчёта ORCA с координатами в ангстремах.')
    if q is None or mult is None or mult<1 or not all(math.isfinite(x) for row in final[1] for x in row):
        raise InputError('В выводе нет пригодных координат, заряда или мультиплетности.')
    elements,xyz=final
    result=parse(path,len(elements));cancelled()
    observed=theory(keywords,details);observed.update(charge=q,multiplicity=mult)
    extra={}
    if ir:extra['ir']={'frequencies_cm1':[f for f,_ in ir],'intensities_kmmol':[i for _,i in ir],'engine':'ORCA output (printed IR lines)'}
    if thermo:extra['thermochemistry']=thermo
    sigma=[{'atom_index':i,'element':e,'shielding_ppm':v} for i,(e,v) in sorted(shieldings.items()) if 0<=i<len(elements) and elements[i]==e]
    if sigma:extra['printed_shielding']=sigma
    states=[v for (multiplicity,idx),v in sorted(uv.items()) if multiplicity==mult]
    if not uv:states=[dict(index=i,spin='singlet',multiplicity=mult,energy_ev=1239.841984332/w,wavelength_nm=w,oscillator_strength=f) for i,w,f in legacy]
    if states:
        spin={1:'singlet',2:'doublet',3:'triplet',4:'quartet'}.get(mult,str(mult))
        extra['excited_states']=[dict(row,spin=spin,printed_oscillator_strength=True) for row in states]
    return start,final,result,observed,extra,keywords


def publish_output(file,store,cancel):
    """Copy the source log and publish geometry and properties in the current project."""
    import shutil
    from tempfile import TemporaryDirectory
    from geometry_editor.model import Molecule
    from geometry_editor.io import save_project
    from fglab_core import __version__
    from .molecule_context import geometry_key
    from .project_store import atomic_json
    from .project_geometry import file_link
    from .projects import project_name
    from .molecule_calc import frontier_orbitals
    from .optimization_history import import_orca
    from types import SimpleNamespace

    source=Path(file)
    def make(data,settings,title):
        elements,xyz=data
        m=Molecule();m.name=title;m.charge=settings['charge'];m.multiplicity=settings['multiplicity']
        m.provenance='Импорт текстового вывода ORCA'
        for e,p in zip(elements,xyz):m.add_atom(e,p)
        return m
    with TemporaryDirectory(prefix='import-orca-',dir=store.root/'jobs') as tmp:
        stage=Path(tmp);output=stage/'orca.out';h=hashlib.sha256()
        with source.open('rb') as reader,output.open('wb') as writer:
            for block in iter(lambda:reader.read(1024*1024),b''):
                if cancel.is_set():raise InterruptedError('Импорт ORCA отменён.')
                h.update(block);writer.write(block)
        key=h.hexdigest();stem=project_name('',source.stem)[:70] or 'ORCA'
        target=store.root/'results'/f'{stem}-ORCA-{key[:12]}'

        initial,final,result,settings,extra,keywords=read_output(output,cancel)
        initial_molecule=make(initial,settings,source.stem+' · ORCA '+key[:8])
        initial_molecule.perceive_connectivity();initial_molecule.validate()
        if target.is_dir():
            from .molecule_context import read
            prior=read(target/'summary.json')
            if prior.get('import_provenance',{}).get('sha256')==key:
                links=store.geometries();ref=prior.get('geometry_reference',{})
                owner=next((row for row in links if row['id'] in ref.get('geometry_ids',[])),None)
                if owner:return str(target),owner['id'],initial_molecule.data()
            # A user may have deleted the linked input. Do not overwrite the
            # existing result; publish a separate record linked to the new input.
            from uuid import uuid4
            target=target.with_name(target.name+'-'+uuid4().hex[:8])

        summary={'format':'FGLab-molecule-result','schema_version':2,'version':__version__,
                 'engine':'ORCA '+result['version'],'calculation':'orca_import','molecule':source.stem,
                 'elements':final[0],'geometry_a':final[1],'energy_hartree':result['energy_hartree'],
                 'optimized':result['optimized'],'settings':settings,**extra,
                 'import_provenance':{'kind':'ORCA text output','file':source.name,'sha256':key,'keywords':keywords}}
        for method,values in result['charges'].items():
            summary.setdefault('electronic_properties',{})[method]={'charges_e':values,'provenance':'ORCA text output'}
        for prop in ('mayer','wiberg_lowdin','quadrupole'):
            if result.get(prop):summary.setdefault('electronic_properties',{})[prop]=result[prop]
        if 'dipole_au' in result and all(map(math.isfinite,result['dipole_au'])):
            summary['dipole_debye']=[x*2.541746473 for x in result['dipole_au']]
        if 'polarizability_au' in result and all(math.isfinite(x) for row in result['polarizability_au'] for x in row):
            t=result['polarizability_au'];summary['polarizability']={'tensor_au':t,'isotropic_au':sum(t[i][i] for i in range(3))/3}
        if result.get('orbitals'):summary['orbitals']=frontier_orbitals(result)
        geo=stage/f'{stem}-ORCA-{key[:8]}.fgeom';save_project(initial_molecule,geo)
        result_dir=stage/'result';result_dir.mkdir();shutil.move(output,result_dir/'orca.out')
        if result['optimized']:
            import_orca(result_dir,result_dir,'neutral',SimpleNamespace(**settings,calculation='orca_import',opt_convergence=None),dict(result,elements=final[0]))
        if cancel.is_set():raise InterruptedError('Импорт ORCA отменён.')
        # Final commit: geometry is project-owned; reference is portable.
        owned=store.import_input(geo);link=file_link(store,owned,'Стартовая геометрия · ORCA')
        reference=dict(category='input',geometry_ids=[link['id']],input_geometry_key=geometry_key(*initial))
        summary['source']=str(owned.relative_to(store.root));summary['geometry_reference']=reference
        if not result['optimized']:
            summary['property_geometry_reference']={**reference,'category':'imported',
                'variant_id':'orca_'+key[:24],'result_folder':str(target.relative_to(store.root))}
        data={'molecule':{'elements':initial[0],'xyz_a':initial[1],'source':str(owned)},'geometry_reference':reference,'settings':settings}
        atomic_json(result_dir/'input.json',data)
        atomic_json(result_dir/'summary.json',summary)
        (result_dir/'STATUS.txt').write_text('COMPLETE\n')
        result_dir.replace(target);store.bind_result(target,[link])
        return str(target),link['id'],initial_molecule.data()
