"""One optimized variant owns its properties; the source input remains a separate choice."""
from pathlib import Path
from .molecule_context import variant_label,metadata

def choices(records,project):
    groups={}
    for r in records:
        c=r.get('geometry_context',{})
        if c.get('category') in ('optimized','imported') and c.get('variant_id'):groups.setdefault(c['variant_id'],[]).append(r)
    result=[{'id':'input','label':'Неоптимизированная геометрия','record':None,'time':-1}]
    for key,rows in groups.items():
        context=rows[0]['geometry_context'];origin_key=context.get('optimization_folder') or context.get('result_folder');origin=Path(project)/origin_key if origin_key else None
        root=next((r for r in rows if origin and Path(r['folder']).resolve()==origin.resolve()),None)
        if root is None:continue
        try:stamp=(Path(root['folder'])/'summary.json').stat().st_mtime_ns
        except OSError:stamp=0
        result.append({'id':key,'label':variant_label(context),'record':root,'time':stamp})
    return [result[0]]+sorted(result[1:],key=lambda r:r['time'])

def matches(record,variant):
    c=record.get('geometry_context',{})
    return c.get('category')=='input' if variant=='input' else c.get('category') in ('optimized','imported') and c.get('variant_id')==variant

def geometry_only(record):
    data=metadata(record['folder']);return bool(data.get('optimized')) and (data.get('calculation')=='orbitals' or data.get('workflow_instance',{}).get('calculation')=='geometry')
