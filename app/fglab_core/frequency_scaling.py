"""Offline, versioned IR/ZPE factors with explicit exact/transfer/fallback provenance."""
from pathlib import Path
from functools import lru_cache
import re,json,math

def get(s,k,default=None):return s.get(k,default) if isinstance(s,dict) else getattr(s,k,default)
def method(value):
    v=str(value).strip().lower().replace('ω','w').replace('²','2').replace(' ','').replace('d3(bj)','d3bj')
    return v
def basis(value):
    v=str(value).lower().replace(' ','').replace('_','').replace('def2tz','def2-tz').replace('def2sv','def2-sv').replace('def2qz','def2-qz')
    return {'6-31g*':'6-31g(d)','6-31g**':'6-31g(d,p)','6-311++g**':'6-311++g(d,p)'}.get(v,v)
@lru_cache(1)
def database():return json.loads(Path(__file__).with_name('frequency_scales.json').read_text(encoding='utf8'))
def parent(m):
    for suffix in ('-d3bj','-d3','-d4'):
        if m.endswith(suffix):m=m[:-len(suffix)]
    return m.replace('/g','')
def method_distance(a,b):
    if a==b:return 0
    def dispersion(v):return next((s for s in ('-d3bj','-d3','-d4') if v.endswith(s)),'')
    return 1+(dispersion(a)!=dispersion(b))

def distance(a,b):
    if a==b:return 0
    # Prefer same basis family and cardinality, without claiming equality.
    za=4 if 'qz' in a else 3 if any(v in a for v in ('tz','311','mg3')) else 2
    zb=4 if 'qz' in b else 3 if any(v in b for v in ('tz','311','mg3')) else 2
    return abs(za-zb)*4+(0 if ('def2' in a)==('def2' in b) else 2)+(0 if ('aug' in a or a.startswith('ma-'))==('aug' in b or b.startswith('ma-')) else 1)

def lookup(functional,orbital_basis):
    db=database();m=method(functional);b=basis(orbital_basis)
    if m=='r2scan-3c':b='def2-mtzvpp'
    rows=db['rows'];exact=next((r for r in rows if method(r['method'])==m and basis(r['basis'])==b),None)
    candidates=[r for r in rows if parent(method(r['method']))==parent(m)]
    chosen=exact or min(candidates,key=lambda r:(method_distance(method(r['method']),m),distance(basis(r['basis']),b),r['source']!='tikhonov2024'),default=None)
    def record(value,row,match,note):return {'value':float(value),'match':match,'model':(row['method']+'/'+row['basis']) if row else None,'source':row['source'] if row else None,'citation':db['sources'].get(row['source']) if row else None,'note':note}
    if chosen:
        match='tabulated' if exact and chosen.get('profile_verified',True) else 'estimated_transfer';f=record(chosen['fundamental'],chosen,match,'Uniform absolute fundamental fit.' if match=='tabulated' else 'Transferred from nearest available functional convention/basis; not a calibrated match.')
    else:
        # Unknown functional: neutral identity is more defensible than mapping
        # an arbitrary name to an unrelated hybrid based on spelling.
        f=record(1.,None,'uncalibrated_identity','No defensible related fit; no empirical correction (1.0).')
    zrows=[r for r in candidates if 'zpe' in r];zrow=min(zrows,key=lambda r:(method_distance(method(r['method']),m),distance(basis(r['basis']),b)),default=None)
    if zrow:z=record(zrow['zpe'],zrow,'tabulated' if method(zrow['method'])==m and basis(zrow['basis'])==b and zrow.get('profile_verified',True) else 'estimated_transfer','ZPE fit; transferred conventions/basis are labelled estimates.')
    elif chosen:
        z=record(round(f['value']/.974,6),chosen,'estimated_ratio','ZPE estimated using the UMN reduced-model F/ZPE ratio 0.974; not an independently fitted ZPE coefficient.');z['ratio_source']=db['sources']['umn_v5']
    else:z=record(1.,None,'uncalibrated_identity','No defensible ZPE fit; no correction.')
    return {'database_version':db['version'],'requested':{'method':functional,'basis':orbital_basis},'spectrum':f,'thermochemistry':z}

def selection(s):
    if get(s,'frequency_scale_mode','')=='off':
        return {'database_version':database()['version'],**{k:{'value':1.,'match':'off'} for k in ('spectrum','thermochemistry')}}
    if get(s,'frequency_scale_mode','')=='auto' or get(s,'frequency_scale_mode','')!='manual' and get(s,'frequency_scale_auto',True):
        row=lookup(get(s,'functional',''),get(s,'basis',''));medium='gas' if get(s,'calculation')=='gibbs' or get(s,'ir_thermochemistry',False) else get(s,'solvent','gas')
        try:charge=int(get(s,'charge',0));mult=int(get(s,'multiplicity',1))
        except (ValueError,TypeError):charge=None;mult=None
        row['target_conditions']={'solvent':medium,'charge':charge,'multiplicity':mult,'calibration_scope':'neutral closed-shell gas-phase fits; other states/media are estimates'}
        if medium!='gas' or charge!=0 or mult!=1:
            for key in ('spectrum','thermochemistry'):
                if row[key]['match']=='tabulated':row[key]['match']='estimated_transfer'
                row[key]['note']+=' Transfer to a different charge/spin/medium has not been calibrated independently.'
        return row
    return {'database_version':database()['version'],'spectrum':{'value':float(get(s,'frequency_scale',1.)),'match':'manual'},'thermochemistry':{'value':float(get(s,'thermochemistry_scale',get(s,'frequency_scale',1.))),'match':'manual'}}
def resolve(s):
    mode=get(s,'frequency_scale_mode','')
    if mode not in ('','auto','manual','off'):raise ValueError('Выберите режим масштабирования частот.')
    auto=get(s,'frequency_scale_auto',True)
    if not isinstance(auto,bool):raise ValueError('Автомасштаб частот: требуется true/false.')
    item=selection(s)
    if mode in ('auto','off') or not mode and auto:
        for name,key in [('frequency_scale','spectrum'),('thermochemistry_scale','thermochemistry')]:
            if isinstance(s,dict):s[name]=item[key]['value']
            else:setattr(s,name,item[key]['value'])
    return item

def native_scale(s):
    if get(s,'calculation') in ('ir','gibbs'):return selection(s)['thermochemistry']['value']
    return float(get(s,'frequency_scale',1.))


def match_label(value):return {'tabulated':'табличный','estimated_transfer':'оценка по близкому уровню','estimated_ratio':'оценка F/ZPE','uncalibrated_identity':'нет калибровки','manual':'вручную','off':'без масштабирования'}.get(value,value)
