"""Plot Studio document: immutable data, serializable objects and delta commands."""
from dataclasses import dataclass,field
from copy import deepcopy
import hashlib,time,uuid
import numpy as np

@dataclass
class PlotObject:
    id:str;kind:str;parent:str|None;name:str;properties:dict=field(default_factory=dict);data:dict=field(default_factory=dict)
    def record(self):return {'id':self.id,'kind':self.kind,'parent':self.parent,'name':self.name,'properties':deepcopy(self.properties),'data':deepcopy(self.data)}

class PlotDocument:
    def __init__(self):
        self.objects={};self.arrays={};self._array_hashes={};self.display_arrays={};self.provenance={};self.warnings=[];self.history=[];self.cursor=0;self.listeners=[];self.baseline=None;self.last_time=0;self.data_only=set();self.coordinator=None
    @property
    def state(self):
        if self.coordinator is not None:return self.coordinator.state
        return self.history[self.cursor-1]['state'] if self.cursor else None
    def add(self,kind,parent,name,properties=None,data=None,ident=None):
        ident=ident or uuid.uuid4().hex;obj=PlotObject(ident,kind,parent,name,deepcopy(properties or {}),deepcopy(data or {}));self.objects[ident]=obj;return obj
    @staticmethod
    def prepare_array(array, *, owned=False):
        value=np.ascontiguousarray(array)
        if value.dtype.hasobject:
            raise ValueError('Нечисловой массив не может быть сохранён как научные данные.')
        if not owned or not value.flags.owndata:
            value=value.copy()
        value.setflags(write=False)
        fingerprint=(value.dtype.str,value.shape,hashlib.sha256(memoryview(value.reshape(-1)).cast('B')).digest())
        return value,fingerprint

    def register_array(self, prepared):
        value,fingerprint=prepared
        key=self._array_hashes.get(fingerprint)
        if key is None:
            key=uuid.uuid4().hex
            self.arrays[key]=value
            self._array_hashes[fingerprint]=key
        return {'array':key}

    def array(self,array):
        a=np.asanyarray(array)
        result=self.register_array(self.prepare_array(np.ma.getdata(a)))
        if np.ma.isMaskedArray(a):
            result['mask']=self.array(np.ma.getmaskarray(a))
        return result

    @staticmethod
    def array_refs(value, used):
        if isinstance(value,dict):
            if isinstance(value.get('array'),str):
                used.add(value['array'])
            for child in value.values():
                PlotDocument.array_refs(child,used)
        elif isinstance(value,(tuple,list)):
            for child in value:
                PlotDocument.array_refs(child,used)

    def prune_arrays(self, used):
        for key in self.arrays.keys()-used:
            del self.arrays[key]
        self._array_hashes={digest:key for digest,key in self._array_hashes.items() if key in self.arrays}
        self.display_arrays={key:value for key,value in self.display_arrays.items() if all(k in used for k in key)}

    def values(self,ref):
        a=self.arrays[ref['array']]
        return np.ma.array(a,mask=self.values(ref['mask']),copy=False) if 'mask' in ref else a
    def checkpoint(self):self.baseline={k:v.record() for k,v in self.objects.items()};self.history=[];self.cursor=0
    def prepare_changes(self,patches):
        """Validate and prepare object records for local or project history."""
        patches=deepcopy(patches)
        from .plot_text import clear_stale_scripts, synchronize_captions
        synchronize_captions(self,patches)
        clear_stale_scripts(self,patches)
        for key,patch in list(patches.items()):
            obj=self.objects.get(key)
            if obj is None or obj.kind!='axis' or obj.data.get('linked') or patch is None:continue
            common={k:v for k,v in patch.get('properties',{}).items() if k in ('minimum','maximum','scale','auto','inverted')}
            if not common:continue
            coord=obj.data['coordinate']
            if any(o.kind=='axis' and o.data.get('render_only') and self.parent_layer(o)==self.parent_layer(obj) for o in self.objects.values()) and any(obj.properties.get(k)!=v for k,v in common.items()):raise ValueError('Нестандартная связанная ось сохранена как защищённое отображение; изменение диапазона недоступно.')
            def root(o):
                layer=self.objects[self.parent_layer(o)];seen=set()
                while 'share'+coord in layer.data and layer.id not in seen:seen.add(layer.id);layer=self.objects[layer.data['share'+coord]]
                return layer.id
            origin=root(obj)
            for sibling in self.objects.values():
                if sibling.kind=='axis' and not sibling.data.get('linked') and sibling.data['coordinate']==coord and root(sibling)==origin and sibling.id!=key:patches.setdefault(sibling.id,{}).setdefault('properties',{}).update(common)
        from .plot_color_state import synchronize
        synchronize(self,patches)
        before={k:self.objects[k].record() if k in self.objects else None for k in patches};after={}
        for key,patch in patches.items():
            if patch is None:after[key]=None;continue
            value=deepcopy(before[key]) if before[key] else deepcopy(patch)
            if before[key]:
                for p,v in patch.items():
                    if p=='properties':value[p].update(deepcopy(v))
                    else:value[p]=deepcopy(v)
            after[key]=value
        return before,after

    def changes(self,patches,label='Изменение',merge=None):
        if self.coordinator is not None:
            return self.coordinator.graph_changes(self,patches,label,merge)
        before,after=self.prepare_changes(patches)
        if before==after:return
        old_history=self.history;old_cursor=self.cursor;old_time=self.last_time
        now=time.monotonic();self.history=self.history[:self.cursor]
        if merge and self.cursor and self.history[-1]['merge']==merge and now-self.last_time<.6:
            command=deepcopy(self.history[-1]);self.history[-1]=command
            for k,v in before.items():command['before'].setdefault(k,v)
            command['after'].update(after)
            command['state']=uuid.uuid4().hex
        else:
            self.history.append(dict(before=before,after=after,label=label,merge=merge,state=uuid.uuid4().hex))
            self.cursor+=1
        self.last_time=now
        try:self._apply(after)
        except Exception:
            self.history=old_history;self.cursor=old_cursor;self.last_time=old_time
            self._apply(before)
            raise

    def _apply(self,records):
        data_only=set()
        for key,value in records.items():
            if value is None:
                self.objects.pop(key,None)
            else:
                old=self.objects.get(key)
                if old and old.kind==value['kind'] and old.kind in ('line','scatter') and (
                        old.properties==value['properties'] and old.parent==value['parent'] and
                        old.name==value['name'] and old.data!=value['data']):
                    data_only.add(key)
                self.objects[key]=PlotObject(**deepcopy(value))
        self.data_only=data_only
        try:
            for call in self.listeners:call(set(records))
        finally:
            self.data_only=set()

    def undo(self):
        if self.coordinator is not None:return self.coordinator.undo()
        if self.cursor:
            command=self.history[self.cursor-1];self.cursor-=1;self.last_time=0
            try:self._apply(command['before'])
            except Exception:
                self.cursor+=1
                self._apply(command['after'])
                raise

    def redo(self):
        if self.coordinator is not None:return self.coordinator.redo()
        if self.cursor<len(self.history):
            command=self.history[self.cursor];self.cursor+=1;self.last_time=0
            try:self._apply(command['after'])
            except Exception:
                self.cursor-=1
                self._apply(command['before'])
                raise

    def reset(self):
        if self.baseline:self.changes({k:deepcopy(self.baseline.get(k)) for k in set(self.objects)|set(self.baseline)},'Исходное оформление')
    def members(self,ids):
        result=[]
        for key in ids:
            if key not in self.objects:continue
            node=self.objects[key]
            if node.kind=='group':result.extend(self.members([k for k,v in self.objects.items() if v.parent==key]))
            else:result.append(key)
        return list(dict.fromkeys(result))
    def group(self,ids):
        ids=self.members(ids);objects=[self.objects[k] for k in ids]
        if len(objects)<2 or len({o.parent for o in objects})!=1 or any(o.kind not in ('line','scatter','bar','errorbar') for o in objects):raise ValueError('Выберите ≥2 совместимые кривые одного слоя.')
        key=uuid.uuid4().hex;group=PlotObject(key,'group',objects[0].parent,'Группа',{'visible':True});patch={key:group.record(),**{k:{'parent':key} for k in ids}};self.changes(patch,'Группировка');return key
    def ungroup(self,ids):
        patch={}
        for key in ids:
            o=self.objects[key]
            if o.kind!='group':continue
            patch[key]=None
            for k,v in self.objects.items():
                if v.parent==key:patch[k]={'parent':o.parent}
        self.changes(patch,'Разгруппировка')
    def style(self,ids,properties,merge=None):self.changes({k:{'properties':properties} for k in self.members(ids)},'Оформление',merge)
    def parent_layer(self,obj):
        while obj.kind not in ('layer','page') and obj.parent in self.objects:obj=self.objects[obj.parent]
        return obj.id
