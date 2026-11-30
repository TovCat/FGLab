"""Photophysics is a geometry-bound project property, not a separate file type."""
from pathlib import Path
import copy,hashlib,json
import numpy as np
from .models import InputError
from .molecule_context import geometry_key,input_reference,metadata,optimized_reference
from .photophysics_model import signature


def geometry_context(store,source,index=0,variant=None):
 from .molecule_io import load_molecules
 row=next((r for r in store.geometries() if Path(r['path'])==Path(source)),None)
 if row is None:raise InputError('Выберите геометрию текущего проекта.')
 molecule=load_molecules(source)[int(index)];reference=input_reference(store,source,index)
 if variant and variant.get('record'):
  record=variant['record'];packet=metadata(record['folder'])
  from .docking import Molecule
  molecule=Molecule(packet['elements'],np.asarray(packet['geometry_a']),packet.get('molecule',row['name']),str(source));reference=copy.deepcopy(record['geometry_context'])
 charge=int((reference or {}).get('charge',0));mult=int((reference or {}).get('multiplicity',1))
 if Path(source).suffix.lower()=='.fgeom' and not (variant and variant.get('record')):
  from geometry_editor.io import load_file
  original=load_file(source)[0][int(index)];charge,mult=original.charge,original.multiplicity
 key=geometry_key(molecule.elements,molecule.xyz)
 binding={'schema':1,'geometry_id':row['id'],'source':str(source),'source_sha256':row['sha256'],'molecule_index':int(index),'variant_id':(reference or {}).get('variant_id') or 'input','geometry_key':key,'charge':charge,'multiplicity':mult,'geometry_reference':copy.deepcopy(reference),'status':'current','reason':''}
 binding['key']=signature({k:binding[k] for k in ('geometry_id','molecule_index','variant_id','geometry_key','charge','multiplicity')})
 return molecule,binding


def validate_binding(study,store):
 binding=study.get('binding')
 if not binding:return {'status':'unbound','reason':'Исследование ещё не привязано к геометрии проекта.'}
 try:
  source=Path(binding['source']);row=next((r for r in store.geometries(True) if r['id']==binding['geometry_id'] and r['available']),None)
  if row is None:raise InputError('Исходная геометрия удалена или изменена; сохранённые результаты оставлены в архиве проекта.')
  if row['sha256']!=binding['source_sha256']:raise InputError('Содержимое исходной геометрии изменилось.')
  reference=binding.get('geometry_reference') or {};variant=None
  if binding['variant_id']!='input':
   origin=reference.get('optimization_folder')
   if not origin:raise InputError('Отсутствует источник производной геометрии.')
   folder=Path(origin);folder=folder if folder.is_absolute() else store.root/folder
   packet=metadata(folder)
   if geometry_key(packet.get('elements',[]),packet.get('geometry_a',[]))!=binding['geometry_key']:raise InputError('Производная геометрия изменилась или её расчёт недоступен.')
  else:
   from .molecule_io import load_molecules
   molecule=load_molecules(row['path'])[binding['molecule_index']]
   if geometry_key(molecule.elements,molecule.xyz)!=binding['geometry_key']:raise InputError('Координаты / порядок атомов исходной геометрии изменились.')
  return {'status':'current','reason':'','source':row['path']}
 except (OSError,ValueError,KeyError,IndexError) as error:return {'status':'stale','reason':str(error)}


def migrate(study,store):
 """Explicit additive migration: retain unbound and ambiguous data intact."""
 if study.get('binding',{}).get('status')=='unbound':return study
 if study.get('binding'):
  study['binding'].update(validate_binding(study,store));return study
 from .molecule_io import load_molecules
 matches=[];original=study['geometries'][study['initial_geometry']];key=geometry_key(original['elements'],original['xyz_a'])
 for row in store.geometries():
  try:
   for i,molecule in enumerate(load_molecules(row['path'])):
    if geometry_key(molecule.elements,molecule.xyz)==key:matches.append((row,i))
  except (OSError,ValueError):continue
 # Prefer the recorded input if duplicate coordinate files are in the project.
 source=study.get('molecule',{}).get('source');preferred=[p for p in matches if source and Path(p[0]['path'])==Path(source)]
 if len(preferred)==1:matches=preferred
 if len(matches)==1:
  row,index=matches[0];_,binding=geometry_context(store,row['path'],index);study['binding']=binding
  study.setdefault('migrations',[]).append({'from':'unbound-schema-1','to':'project-geometry-binding-1','method':'exact coordinates and atom order','geometry_id':binding['geometry_id']})
 else:
  # Earlier studies created from the Molecule canvas may start at an optimum,
  # whose coordinates are intentionally different from the input file.
  from .photophysics_model import family
  candidates={};rows=store.geometries();active=study['models'][study['active_model']]
  for record in store.calculations():
   context=record.get('geometry_context',{})
   if record['kind']!='molecule' or context.get('category')!='optimized':continue
   packet=metadata(record['folder'])
   if geometry_key(packet.get('elements',[]),packet.get('geometry_a',[]))!=key:continue
   try:
    if family(packet['settings'])!=family(active['settings']):continue
   except KeyError:continue
   origin=context.get('optimization_folder');origin=(store.root/origin).resolve() if origin else None
   anchor=next((r for r in rows if source and Path(r['path'])==Path(source) and r['id'] in context.get('geometry_ids',[])),None)
   anchors=[r for r in rows if r['id'] in context.get('geometry_ids',[])]
   if anchor is None and len(anchors)==1:anchor=anchors[0]
   if anchor is None or not origin or not origin.is_dir():continue
   inputs=load_molecules(anchor['path']);rootkey=context.get('input_geometry_key');indices=[i for i,m in enumerate(inputs) if not rootkey or geometry_key(m.elements,m.xyz)==rootkey]
   if len(indices)!=1:continue
   actual={'folder':str(origin),'geometry_context':context};_,binding=geometry_context(store,anchor['path'],indices[0],{'record':actual});candidates[binding['key']]=binding
  if len(candidates)==1:
   study['binding']=next(iter(candidates.values()));study.setdefault('migrations',[]).append({'from':'unbound-schema-1','to':'project-geometry-binding-1','method':'exact saved derivative, electronic model and original input lineage','geometry_id':study['binding']['geometry_id']})
  else:study['binding']={'schema':1,'status':'unbound','reason':'Не удалось однозначно сопоставить геометрию старого исследования. Данные сохранены; выберите исходную геометрию и импортируйте результат проекта.'}

 return study


def nested_results(root):
 """Expose completed native property folders through the common catalogue."""
 root=Path(root);candidates=[]
 for file in (root/'results').glob('*/study.json'):
  try:study=json.loads(file.read_text(encoding='utf8'))
  except (OSError,ValueError):continue
  for node in study.get('nodes',{}).values():
   value=node.get('outputs',{}).get('analysis_folder')
   if node.get('status')!='completed' or not value:continue
   folder=Path(value);folder=(root/folder).resolve() if not folder.is_absolute() else folder.resolve()
   if not folder.is_relative_to(root/'results') or not (folder/'summary.json').is_file():continue
   candidates.append(((study['id'],node['id']),folder))
 # Materialized native caches are copies of the same property, not new results.
 candidates.sort(key=lambda pair:('reused' in pair[1].parts,-(pair[1]/'summary.json').stat().st_mtime_ns))
 seen=set();folders=set()
 for identity,folder in candidates:
  if identity in seen or folder in folders:continue
  seen.add(identity);folders.add(folder);yield folder


def result_reference(study,node,result,folder,project):
 """Attach a native node result to its input or to an existing optimum."""
 reference=copy.deepcopy(study.get('binding',{}).get('geometry_reference') or {})
 source=study.get('binding',{}).get('geometry_id')
 if source:reference['geometry_ids']=sorted(set(reference.get('geometry_ids',[]))|{source})
 key=geometry_key(result['elements'],result['geometry_a'])
 for geometry in study['geometries'].values():
  if geometry['kind']!='optimized' or geometry_key(geometry['elements'],geometry['xyz_a'])!=key:continue
  owner=study['nodes'].get(geometry.get('source_node'),{});origin=owner.get('folder')
  if origin and Path(origin)!=Path(folder) and (Path(origin)/'summary.json').is_file():
   reference=optimized_reference(origin,project,reference);break
 reference['input_geometry_key']=study.get('binding',{}).get('geometry_reference',{}).get('input_geometry_key') or study.get('binding',{}).get('geometry_key')
 return reference
