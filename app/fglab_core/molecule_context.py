"""Durable geometry ownership of molecular results, independent of UI selections.

Input links stay immutable. A completed optimization owns a distinct variant;
postprocessing inherits its source context. Numerical geometry matches are used
only for explicit coordinates in the same atom order and same input lineage.
"""
from pathlib import Path
import hashlib,json
from .project_store import atomic_json

CATEGORIES={'input':'Неоптимизированная геометрия','optimized':'Оптимизированные геометрии','independent':'Независимые свойства','imported':'Импорт ORCA'}

def read(path):
    try:
        value=json.loads(Path(path).read_text(encoding='utf-8-sig'))
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError,UnicodeError):return {}

def geometry_key(elements,xyz):
    import numpy as np
    if not isinstance(elements,(list,tuple)):return None
    try:coords=np.asarray(xyz,float)
    except (ValueError,TypeError):return None
    if coords.shape!=(len(elements),3) or not len(elements) or not np.isfinite(coords).all():return None
    # Preserve orientation and atom order: no accidental association of conformers.
    return hashlib.sha256(json.dumps([elements,np.round(coords,7).tolist()],separators=(',',':')).encode()).hexdigest()

def metadata(folder):
    for name in ('summary.json','summary.partial.json','input.json'):
        data=read(Path(folder)/name)
        if data:return data
    return {}

def attach_contexts(store,records):
    by_folder={str(Path(r['folder']).resolve()):r for r in records}
    data={folder:metadata(folder) for folder in by_folder};contexts={};visiting=set()
    def context(folder):
        if folder in contexts:return contexts[folder]
        if folder in visiting:return None
        visiting.add(folder);row=by_folder[folder];summary=data[folder];settings=summary.get('settings',{});settings=settings if isinstance(settings,dict) else {};source=read(Path(folder)/'input.json')
        links=row.get('geometry_links',[]);ids=sorted({r['id'] for r in links});molecule=source.get('molecule',{})
        input_key=geometry_key(molecule.get('elements',[]),molecule.get('xyz_a',[])) if isinstance(molecule,dict) else None
        key=geometry_key(summary.get('elements',[]),summary.get('geometry_a',[]))
        result={'schema_version':1,'engine':summary.get('engine','ORCA'),'solvation_model':settings.get('solvation_model','cpcm'),'orca_acceleration':settings.get('orca_acceleration'),'geometry_ids':ids,'category':'input','variant_id':None,'geometry_key':key,'input_geometry_key':input_key,'optimization_folder':None,'electronic_state':summary.get('electronic_state','S0'),'method':settings.get('functional',''),'basis':settings.get('basis',''),'solvent':settings.get('solvent','gas'),'charge':settings.get('charge',0),'multiplicity':settings.get('multiplicity',1)}
        reference=summary.get('property_geometry_reference') or summary.get('geometry_reference') or source.get('geometry_reference') or {}
        if reference.get('input_geometry_key'):result['input_geometry_key']=reference['input_geometry_key']
        result['geometry_ids']=sorted(set(result['geometry_ids'])|set(reference.get('geometry_ids',[])))
        property_reference=summary.get('property_geometry_reference')
        if reference.get('category') in ('input','optimized','imported') and (not summary.get('optimized') or property_reference):
            result.update({k:v for k,v in reference.items() if k not in ('geometry_key','input_geometry_key')});result['geometry_ids']=sorted(set(result['geometry_ids'])|set(ids))
        source_folder=summary.get('source_scf') or summary.get('source_folder') or source.get('source_scf') or source.get('source_folder')
        if not source_folder and summary.get('optimization',{}).get('kind')=='reused':source_folder=summary['optimization'].get('source')
        if property_reference:
            result.update({k:v for k,v in property_reference.items() if k not in ('geometry_key',)});result['geometry_key']=key
            origin=property_reference.get('optimization_folder')
            if property_reference.get('category')=='optimized' and origin:
                target=str((store.root/Path(origin)).resolve())
                if target in by_folder:
                    inherited=context(target)
                    if inherited:
                        for name in ('variant_id','optimization_folder','input_geometry_key','electronic_state','geometry_ids'):result[name]=inherited[name]
        elif source_folder:
            p=Path(source_folder)
            if not p.is_absolute():p=(store.root/p).resolve()
            if str(p) in by_folder:
                inherited=context(str(p))
                if inherited:result={**inherited,'schema_version':1,'source_result':str(p),'geometry_ids':sorted(set(inherited['geometry_ids'])|set(ids)),'geometry_key':key or inherited.get('geometry_key'),'input_geometry_key':inherited.get('input_geometry_key') or input_key}
        elif row['kind']=='transport':result['category']='independent'
        elif summary.get('optimized'):
            result.update(category='optimized',variant_id='opt_'+hashlib.sha256((str(Path(folder).relative_to(store.root))+'|'+str(key)).encode()).hexdigest()[:24],optimization_folder=str(Path(folder).relative_to(store.root)))
        if summary.get('optimized') and not property_reference:
            # A new optimization is a sibling variant, even if its seed is optimized.
            root_ids=set(result['geometry_ids'])
            for ident in list(root_ids):
                relation=read(store.root/'geometry-relations.json').get(ident,{})
                target=str((store.root/relation.get('optimization_folder','')).resolve())
                if target in by_folder and target!=folder:
                    origin=context(target)
                    if origin and set(origin['geometry_ids'])-{ident}:root_ids.discard(ident);root_ids.update(set(origin['geometry_ids'])-{ident})
            result['geometry_ids']=sorted(root_ids)
            result.update(category='optimized',variant_id='opt_'+hashlib.sha256((str(Path(folder).relative_to(store.root))+'|'+str(key)).encode()).hexdigest()[:24],optimization_folder=str(Path(folder).relative_to(store.root)),geometry_key=key)
        if row['kind'] not in ('molecule','density-postprocessing'):result.update(category='independent',variant_id=None,optimization_folder=None)
        contexts[folder]=result;visiting.remove(folder);return result
    for folder in by_folder:context(folder)
    for result in contexts.values():
        for derived_id,relation in read(store.root/'geometry-relations.json').items():
            origin=(store.root/relation.get('optimization_folder','')).resolve()
            source_context=contexts.get(str(origin))
            if source_context and result['category']=='optimized' and result['variant_id']==source_context['variant_id'] and derived_id not in result['geometry_ids']:result['geometry_ids']=sorted(result['geometry_ids']+[derived_id])
    # Subsequent single points on exactly an optimized geometry inherit its
    # variant, even when they use a different electronic method or solvent.
    variants=[c for c in contexts.values() if c['category']=='optimized' and c['geometry_key']]
    for folder,result in contexts.items():
        if result['category']=='input' and result['geometry_key'] and not read(Path(folder)/'input.json').get('geometry_reference') and not data[folder].get('geometry_reference'):
            matches={v['variant_id']:v for v in variants if v['geometry_key']==result['geometry_key'] and set(v['geometry_ids'])&set(result['geometry_ids']) and v['charge']==result['charge'] and v['multiplicity']==result['multiplicity']}
            if len(matches)==1:
                v=next(iter(matches.values()));result.update(category='optimized',variant_id=v['variant_id'],optimization_folder=v['optimization_folder'],optimization_method={k:v[k] for k in ('method','basis','solvent')})
        path=Path(folder)/'molecule-context.json'
        if read(path)!=result:atomic_json(path,result)
        by_folder[folder]['geometry_context']=result
    return records

def variant_label(context):
    if context['category']=='imported':
        return 'ORCA · '+' / '.join(str(context.get(k) or '—') for k in ('method','basis','solvent'))
    if context['category']!='optimized':return CATEGORIES[context['category']]
    return (str(context.get('electronic_state','S0'))+' · q='+str(context.get('charge',0))+' · ')+ ' / '.join(str(context.get('optimization_method',context).get(k) or '—') for k in ('method','basis','solvent'))+' · '+str(context['variant_id'])[-8:]

def transfer_optimized(store,folder,summary):
    """Promote one final optimized structure; never duplicate XYZ and FGEOM."""
    if not summary.get('optimized'):raise ValueError('Нет итоговой оптимизированной геометрии.')
    return transfer_geometry(store,folder,summary,summary['geometry_a'],str(summary.get('molecule','Молекула'))+' · '+str(summary.get('electronic_state','S0'))+' · '+Path(folder).name,optimized=True)

def transfer_geometry(store,folder,summary,xyz,name,*,optimized=False,step=None):
    """Save one named FGEOM; an intermediate step is never a validated minimum."""
    from geometry_editor.model import Molecule
    from geometry_editor.io import load_file,save_project
    from .project_geometry import calculation_links
    molecule=None
    for link in calculation_links(store,folder):
        try:
            if Path(link['path']).suffix.lower()=='.fgeom':
                candidate=load_file(link['path'])[0][0]
                if candidate.elements==summary['elements']:molecule=candidate;break
        except (OSError,ValueError):continue
    if molecule is None:
        molecule=Molecule()
        for e,p in zip(summary['elements'],summary['geometry_a']):molecule.add_atom(e,p)
        molecule.perceive_connectivity()
    for atom,p in zip(molecule.atoms,xyz):atom.xyz=list(p)
    settings=summary.get('settings',{});molecule.charge=int(settings.get('charge',0));molecule.multiplicity=(3 if str(summary.get('electronic_state','')).startswith('T') else int(settings.get('multiplicity',1)));molecule.name=name
    molecule.provenance='FGLab ORCA geometry: '+Path(folder).name+(' · step '+str(step) if step is not None else '')
    from .projects import project_name
    file=store.job()/(project_name('',name)+'.fgeom');save_project(molecule,file);owned=store.import_input(file)
    file.unlink();file.parent.rmdir()
    geometry=next(r for r in store.geometries() if Path(r['path'])==owned)
    relations=read(store.root/'geometry-relations.json');relations[geometry['id']]={('optimization_folder' if optimized else 'source_geometry_folder'):str(Path(folder).relative_to(store.root)),**({} if optimized else {'optimization_step':step,'validated_minimum':False})}
    atomic_json(store.root/'geometry-relations.json',relations);return owned

def input_reference(store,path,index=0):
    """Freeze the user's reference geometry at submission, before any SCF."""
    row=next((r for r in store.geometries() if Path(r['path'])==Path(path)),None)
    if row is None:return None
    reference={'schema_version':1,'category':'input','geometry_ids':[row['id']],'variant_id':None,'molecule_index':int(index)}
    relation=read(store.root/'geometry-relations.json').get(row['id'])
    if relation and relation.get('optimization_folder'):
        origin=(store.root/relation['optimization_folder']).resolve()
        result=next((r for r in store.calculations() if Path(r['folder'])==origin),None)
        if result:reference.update(result['geometry_context']);reference['geometry_ids']=sorted(set(reference['geometry_ids'])|{row['id']})
    return reference


def optimized_reference(folder,project,reference=None):
    folder=Path(folder).resolve();project=Path(project).resolve();data=metadata(folder);key=geometry_key(data['elements'],data['geometry_a']);rel=folder.relative_to(project).as_posix();s=data.get('settings',{})
    source=read(folder/'input.json').get('molecule',{});input_key=(reference or {}).get('input_geometry_key') or geometry_key(source.get('elements',[]),source.get('xyz_a',[]))
    return {**(reference or {}),'input_geometry_key':input_key,'schema_version':1,'category':'optimized','variant_id':'opt_'+hashlib.sha256((rel+'|'+str(key)).encode()).hexdigest()[:24],'optimization_folder':str(folder),'geometry_key':key,'electronic_state':data.get('electronic_state','S0'),'charge':s.get('charge',0),'multiplicity':s.get('multiplicity',1),'method':s.get('functional',''),'basis':s.get('basis',''),'solvent':s.get('solvent','gas')}
