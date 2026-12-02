"""Numerical 2D gestures ported from 0.8.0-66 SketchCanvas.

The original chemical operations, ring proposals and stereo checks are retained.
Events, document transactions and painting are supplied by the native Qt host.
No Tk widgets or Tk event loop are imported here.
"""
import math
import numpy as np
from structure_editor.model import Structure, BOND_LENGTH
from structure_editor import render, groups, editing
BONDS={'single':(1.,'plain'),'double':(2.,'plain'),'triple':(3.,'plain'),'wedge':(1.,'up'),'hash':(1.,'down')}
RINGS={'benzene':6,'cyclopentadiene':5,**{'ring'+str(n):n for n in range(3,9)}}

def drag_direction(delta,free=False):
    angle=math.atan2(delta[1],delta[0])
    if not free:angle=round(angle/(math.pi/12))*(math.pi/12)
    return np.array([math.cos(angle),math.sin(angle)])

class SketchGestures:
    def end_point(self,event,anchor,order=1.):
        p=self.panel.s.pos(anchor);target=self.hit_atom(event.x,event.y,anchor)
        if target is not None:return self.panel.s.pos(target),target
        d=self.world(event.x,event.y)-p
        if event.state&1:point=p+d
        else:point=p+BOND_LENGTH*(drag_direction(d) if np.linalg.norm(d)>1e-8 else self.panel.s.direction(anchor,order))
        # Also close a cycle when the snapped endpoint lands on an existing atom.
        ids=[i for i in self.panel.s.visible_ids if i!=anchor]
        if ids:
            distances=np.linalg.norm(np.array([self.panel.s.pos(i) for i in ids])-point,axis=1);idx=int(np.argmin(distances))
            if distances[idx]<BOND_LENGTH*.22:return self.panel.s.pos(ids[idx]),ids[idx]
        return point,None
    def bond_geometry(self,event,g):
        s=self.panel.s;anchor=g['anchor'];start=s.pos(anchor) if anchor is not None else self.world(*g['start']);order=BONDS.get(g['tool'],(1.,))[0]
        moved=np.linalg.norm(np.array([event.x,event.y])-g['start'])>5
        target=self.hit_atom(event.x,event.y,anchor) if moved else None
        delta=self.world(event.x,event.y)-start
        if target is not None and anchor is not None and s.bond(anchor,target) is not None:
            ray=s.pos(target)-start
            den=np.linalg.norm(ray)*np.linalg.norm(delta)
            # An occupied ray is actionable only when the drag is aimed at it.
            # Nearby 15-degree alternatives must remain available at any zoom.
            if den>1e-8 and (ray@delta)/den<math.cos(math.pi/24):target=None
        if target is not None:return start,s.pos(target),target
        if moved:direction=drag_direction(delta,bool(event.state&1))
        elif anchor is not None:direction=s.direction(anchor,order)
        else:direction=drag_direction((np.sqrt(3),1))
        end=start+BOND_LENGTH*direction
        prepared=self.drawing();ids=prepared.index.visible_ids
        if ids:
            distance=np.linalg.norm(prepared.xy-end,axis=1)
            if anchor in ids:distance[ids.index(anchor)]=np.inf
            idx=int(np.argmin(distance))
            if distance[idx]<.22*BOND_LENGTH:return start,s.pos(ids[idx]),ids[idx]
        return start,end,None
    def ring_target(self,event,atom,bond=None):
        from structure_editor.rings import free_valence
        if atom is not None and free_valence(self.panel.s,atom)>0:return None
        return self.pick_ring(event,bond)
    def pick_ring(self,event,bond=None):
        from structure_editor import rings
        key=(id(self.panel.s),self._revision,self.panel.tool)
        if key!=self._ring_pick_key:self._ring_pick_key=key;self._ring_pick_cache={}
        return rings.pick(self.panel.s,RINGS[self.panel.tool],self.world(event.x,event.y),aromatic=self.panel.tool=='benzene',diene=self.panel.tool=='cyclopentadiene',tolerance=max(16/self.scale,.95*BOND_LENGTH),cache=self._ring_pick_cache,edge=(bond.a,bond.b) if bond is not None else None)
    def pivot_for(self):
        ids=self.panel.selection
        from structure_editor.rings import methylene_pivot
        pivot=methylene_pivot(self.panel.s,ids)
        if pivot is not None:return pivot
        return np.mean([self.panel.s.pos(i) for i in ids],axis=0) if ids else None
    def join_ids(self,hit):return [hit[1]] if hit and hit[0]=='atom' else list(hit[1]) if hit else []
    def join_hit(self,a,b):return ('atom',a) if a is not None else ('bond',tuple(sorted((b.a,b.b)))) if b is not None else None
    def join_hover(self,a,b,force_bond=False,source_override=None):
        target=self.join_hit(a,b);source=source_override or self.join_source;s=self.panel.s
        if not force_bond and source and source[0]=='bond' and self.join_target_atom is not None and a is not None and a!=self.join_target_atom and s.bond(self.join_target_atom,a):target=('bond',tuple(sorted((self.join_target_atom,a))))
        ids=self.join_ids(source)+self.join_ids(target)
        if self.join_target_atom is not None and not force_bond:ids.append(self.join_target_atom)
        key=(id(s),self._revision,source,target,self.join_flip,force_bond,self.join_target_atom)
        if key!=self._join_key:
            self._join_key=key;self.join_proposal=None;self.preview=None
            if source and target and source!=target:
                if not force_bond and source[0]=='atom' and target[0]=='atom' and s.bond(source[1],target[1]):
                    self.panel.status.set('Щелчок по соседнему атому выбирает связь источника; затем выберите связь второго фрагмента.')
                elif not force_bond and source[0]=='bond' and target[0]=='atom':self.panel.status.set('Выберите связь второго фрагмента щелчком по ней или по двум её атомам.')
                else:
                    try:
                        self.join_proposal=editing.join(s,source,target,self.join_flip,force_bond=force_bond);self.preview=self.join_proposal.preview
                        self.panel.status.set(('Предпросмотр четырёхчленного цикла через две новые связи. ' if self.join_proposal.connection=='bridge' else 'Предпросмотр соединения одинарной связью. ' if self.join_proposal.connection=='bond' else 'Предпросмотр совмещения связей. ' if source[0]=='bond' else 'Предпросмотр склейки. ')+('Отпустите ЛКМ для применения; Esc — отменить.' if force_bond else 'Щелчок — применить; Tab — ориентация; Esc — отменить.'))
                    except ValueError as error:self.panel.status.set(str(error))
        self.set_hover(ids);self.redraw()
    def commit_join(self):
        if self.join_proposal is None:return False
        result=self.join_proposal.structure;connection=self.join_proposal.connection
        self.panel.edit(lambda:setattr(self.panel.history,'structure',result));self.panel.status.set(('Фрагменты соединены двумя связями в четырёхчленный цикл.' if connection=='bridge' else 'Фрагменты соединены одинарной связью.' if connection=='bond' else 'Фрагменты склеены.')+' Ctrl+Z отменяет всю операцию.');return True
    def join_click(self,target):
        if target is None:return
        source=self.join_source;s=self.panel.s
        if source==target:
            self.join_source=None;self.join_target_atom=None;self.join_proposal=None;self.preview=None;self._join_key=None;self.set_hover([]);self.panel.status.set('Выделение источника склейки снято.');self.redraw();return
        if source is None:self.join_source=target;self.join_target_atom=None
        elif source[0]=='atom' and target[0]=='atom' and s.bond(source[1],target[1]):self.join_source=('bond',tuple(sorted((source[1],target[1]))));self.join_target_atom=None
        elif source[0]=='bond' and target[0]=='atom':
            ident=target[1]
            if ident in source[1]:self.join_source=('atom',next(i for i in source[1] if i!=ident));self.join_target_atom=None
            elif self.join_target_atom==ident:self.join_target_atom=None
            elif self.join_target_atom is not None and s.bond(self.join_target_atom,ident):
                self.join_hover(ident,None)
                if self.commit_join():return
            else:self.join_target_atom=ident
        else:
            if target[0]=='bond':bond=s.bond(*target[1]);self.join_hover(None,bond)
            else:self.join_hover(target[1],None)
            if self.commit_join():return
            return
        self._join_key=None;self.join_proposal=None;self.preview=None;self.set_hover(self.join_ids(self.join_source)+([self.join_target_atom] if self.join_target_atom is not None else []));self.redraw()
        self.panel.status.set('Выбран первый атом цели. Щёлкните по соседнему атому этой связи.' if self.join_target_atom is not None else 'Выбрана связь источника. Щёлкните по связи второго фрагмента или выберите два её атома.' if self.join_source and self.join_source[0]=='bond' else 'Выберите второй атом, связь источника или протяните от атома к атому для соединения связью.')
    def flip_join(self,event=None):
        if self.panel.tool!='join':return None
        self.join_flip=not self.join_flip
        if self.pointer:
            x,y=self.pointer;a=self.hit_atom(x,y);g=self.gesture;drag=bool(g and g['op']=='join' and g['dragging']);self.join_hover(a,None if a is not None else self.hit_bond(x,y),force_bond=drag,source_override=g['hit'] if drag else None)
        return 'break'
    def select_branch(self,anchor,end):
        try:
            ids=editing.branch(self.panel.s,anchor,end);self.panel.selection=[i for i in ids if i in self.panel.s.visible_ids];self.panel.tool='select';self.panel.refresh_tools();self.panel.status.set('Выбрана ветвь; вращение — за верхний маркер, вокруг атома присоединения.');self.redraw()
        except ValueError as error:self.panel.status.set(str(error))
    def press(self,event,button=1):
        if self.delete_before is not None and button==1:self.delete_motion(event);return
        self.focus_canvas();self.cancel(clear_join=False);p=self.panel;s=p.s;a=self.hit_atom(event.x,event.y);b=None if a is not None else self.hit_bond(event.x,event.y);before=s.data();self.pointer=(event.x,event.y)
        common={'start':(event.x,event.y),'before':before,'button':button,'last':(event.x,event.y)}
        if button in (2,3):self.set_hover([]);self.gesture={**common,'op':'pan','offset':self.offset.copy()};return
        tool=p.tool
        if tool=='join':
            self.gesture={**common,'op':'join','anchor':a,'hit':self.join_hit(a,b),'dragging':False}
            self.set_hover(self.join_ids(self.join_source)+self.join_ids(self.gesture['hit']));return
        alt=bool(event.state&8)
        if tool in ('select','lasso'):
            bounds=self.bounds();rotate=bounds is not None and np.linalg.norm(np.array([event.x,event.y])-bounds[2])<=11
            inside=bounds is not None and np.all(np.array([event.x,event.y])>=bounds[0]-6) and np.all(np.array([event.x,event.y])<=bounds[1]+6)
            if rotate:
                pivot=self.pivot_for();d=self.world(event.x,event.y)-pivot
                self.gesture={**common,'op':'rotate','pivot':pivot,'angle':np.arctan2(d[1],d[0]),'ids':s.expand_ids(p.selection)}
            elif a is not None or b is not None or inside and tool=='select':
                if a is not None:
                    if event.state&1:p.selection=[i for i in p.selection if i!=a] if a in p.selection else p.selection+[a]
                    elif a not in p.selection:p.selection=[a]
                elif b is not None and not inside:p.selection=[b.a,b.b]
                self.gesture={**common,'op':'move','ids':s.expand_ids(p.selection)}
            else:
                if not event.state&(1|4):p.selection=[]
                self.gesture={**common,'op':'lasso' if tool=='lasso' else 'rect','selection':p.selection[:],'points':[(event.x,event.y)],'subtract':bool(event.state&4)}
            if self.gesture and self.gesture['op'] in ('move','rotate'):
                ids=set(self.gesture['ids']);atoms=[a for a in s.atoms if a.id in ids]
                self.gesture.update(atoms=atoms,originals=np.array([[a.x,a.y] for a in atoms]).reshape(-1,2),bounds=self.bounds(),last_delta=np.zeros(2))
                if self.gesture['op']=='move':pass
            self.redraw();return
        p.selection=[]
        if tool=='label':
            if a is not None:self.edit_label(a)
            return
        if tool=='erase':
            self.gesture={**common,'op':'erase'};self.erase_at(event.x,event.y);return
        if tool in ('plus','minus','radical'):
            if a is not None:
                self.gesture={**common,'op':'marker','anchor':a,'tool':tool,'angle':None}
                self.set_hover([a])
            return
        if tool=='chain':
            if b is not None:p.status.set('Цепь начинается на атоме или в пустом месте; на связи не рисуется.');return
            if a is not None and len(s.neighbours(a))>=12:p.status.set('Достигнут предел: 12 связей у атома.');return
            start=s.pos(a) if a is not None else self.world(event.x,event.y)
            self.gesture={**common,'op':'chain','anchor':a,'points':[start],'sealed':None};self.set_hover([a] if a is not None else []);return
        if tool in RINGS:
            placement=self.ring_target(event,a,b)
            if b is not None and placement is None:
                p.status.set('С этой стороны нет допустимого варианта достройки цикла. Сместите указатель к другой стороне.');return
            self.gesture={**common,'op':'ring','anchor':None if placement is not None else a,'edge':None,'tool':tool,'placement':placement}
            try:self.ring_preview(event)
            except ValueError as error:self.gesture=None;p.status.set(str(error))
            return
        if tool in BONDS or tool in ('atom','group'):
            if b is not None and tool in BONDS:
                order,style=BONDS[tool]
                if tool=='single':order=2. if b.order==1. and b.style=='plain' else 1.
                def replace():
                    x,z=(b.b,b.a) if style!='plain' and b.style==style else (b.a,b.b);s.set_bond(x,z,order,style)
                p.edit(replace);return
            self.gesture={**common,'op':'bond','anchor':a,'tool':tool};self.set_hover([a] if a is not None else [])
    def erase_at(self,x,y):
        s=self.panel.s;a=self.hit_atom(x,y);b=None if a is not None else self.hit_bond(x,y)
        if a is not None:self.set_hover([a]);s.delete([a])
        elif b is not None:self.set_hover([b.a,b.b]);s.bonds.remove(b)
        else:return False
        self.invalidate();self.redraw();return True
    def make_ring(self,event):
        g=self.gesture
        if g.get('placement') is not None:
            self._ring_shared=g['placement'].shared;return g['placement'].structure.copy()
        s=Structure.from_data(g['before']);anchor=g['anchor'];edge=g['edge'];moved=np.linalg.norm(np.array([event.x,event.y])-g['start'])>5
        direction=None
        if anchor is not None:
            if moved:
                end,_=self.end_point(event,anchor);direction=end-s.pos(anchor)
            else:direction=s.direction(anchor)
        elif moved:
            d=self.world(event.x,event.y)-self.world(*g['start']);direction=drag_direction(d,bool(event.state&1))
        ringids=s.ring(RINGS[g['tool']],self.world(event.x,event.y) if edge else self.world(*g['start']),anchor=anchor,edge=edge,aromatic=g['tool']=='benzene',spiro=not moved,direction=direction,diene=g['tool']=='cyclopentadiene')
        self._ring_shared=[i for i in ringids if i in self.panel.s.visible_ids]
        return s
    def ring_preview(self,event):
        s=self.make_ring(event);old={(min(b.a,b.b),max(b.a,b.b)) for b in self.panel.s.bonds}
        self.preview=[(s.pos(b.a),s.pos(b.b)) for b in s.bonds if (min(b.a,b.b),max(b.a,b.b)) not in old]
        g=self.gesture;self.set_hover(self._ring_shared+([g['anchor']] if g['anchor'] is not None else []));self.redraw()
    def _motion(self,event):
        self.pointer=(event.x,event.y);g=self.gesture
        if not g:return
        dx,dy=event.x-g['start'][0],event.y-g['start'][1];s=self.panel.s
        if g['op']=='join':
            if g['hit'] is not None and (g['dragging'] or np.hypot(dx,dy)>5):
                g['dragging']=True;a=self.hit_atom(event.x,event.y);b=None if a is not None else self.hit_bond(event.x,event.y)
                # The gesture owns the tool from press through release. It can
                # never fall through into normal bond drawing, even on empty
                # space or on a target of the wrong type.
                self.join_hover(a,b,force_bond=True,source_override=g['hit'])
                if self.join_hit(a,b) is None:
                    start=np.mean([s.pos(i) for i in self.join_ids(g['hit'])],axis=0);self.preview=[(start,self.world(event.x,event.y))];self.panel.status.set('Отпустите на атоме или связи второго фрагмента того же типа; Esc — отменить.')
            self.redraw();return
        if g['op']=='marker':
            if np.hypot(dx,dy)>5:
                direction=self.world(event.x,event.y)-s.pos(g['anchor'])
                if np.linalg.norm(direction)>1e-9:g['angle']=float(np.arctan2(direction[1],direction[0]))
            self.redraw();return
        if g['op']=='pan':self.offset=g['offset']+[dx,dy]
        elif g['op'] in ('move','rotate'):
            angle=0.
            if g['op']=='rotate':
                d=self.world(event.x,event.y)-g['pivot'];angle=np.arctan2(d[1],d[0])-g['angle']
                if not event.state&1:angle=round(angle/(np.pi/12))*np.pi/12
            transform=(dx,dy) if g['op']=='move' else angle
            if g.get('transform')==transform:return
            g['transform']=transform
            c,t=np.cos(angle),np.sin(angle);rotation=np.array([[c,-t],[t,c]])
            points=g['originals']+np.array([dx/self.scale,-dy/self.scale]) if g['op']=='move' else g['pivot']+(g['originals']-g['pivot'])@rotation.T
            for atom,point in zip(g['atoms'],points):atom.x,atom.y=map(float,point)
            if g['op']=='move':
                delta=np.array([dx/self.scale,-dy/self.scale]);increment=delta-g['last_delta'];g['last_delta']=delta
                self.drawing().translate(set(g['ids']),increment);pass
            else:self.drawing().reposition(g['ids'],points);None
            if g['op']=='move':
                pairs=editing.nearby_pairs(s,g['ids']);self.set_hover([i for pair in pairs for i in pair])
                if pairs:self.panel.status.set('Совпадающие атомы подсвечены. Ctrl при отпускании — склеить; без Ctrl — только переместить.')
        elif g['op']=='rect':g['last']=(event.x,event.y)
        elif g['op']=='lasso':
            if np.linalg.norm(np.array([event.x,event.y])-g['points'][-1])>3:g['points'].append((event.x,event.y))

        elif g['op']=='ring':
            try:self.ring_preview(event)
            except ValueError as error:self.preview=None;self.panel.status.set(str(error))
        elif g['op']=='chain':
            from structure_editor import chains
            target=self.world(event.x,event.y);points,sealed=chains.advance(s,g['points'],target,g['anchor'],g.get('sealed'),radius=max(.25*BOND_LENGTH,min(.5*BOND_LENGTH,12/self.scale)),free=bool(event.state&1))
            g['points']=points;g['sealed']=sealed;self.preview=list(zip(points[:-1],points[1:]));count=len(points)-(1 if g['anchor'] is not None else 0)-(1 if sealed else 0);self.preview_label=(points[-1],str(max(0,count)))
            if sealed:self.panel.status.set('Цепь замкнута или присоединена. Дальнейшее рисование остановлено; движение назад по последней связи отменяет замыкание.')
        elif g['op']=='erase':
            a=np.array(g['last']);b=np.array([event.x,event.y]);count=max(1,int(np.linalg.norm(b-a)/5))
            for xy in np.linspace(a,b,count+1):self.erase_at(*xy)
            g['last']=(event.x,event.y)
        elif g['op']=='bond':
            anchor=g['anchor'];start,end,target=self.bond_geometry(event,g)
            self.preview=[(start,end)];self.set_hover(([anchor] if anchor is not None else [])+([target] if target is not None else []))
        self.redraw()
    def release(self,event,button=1):
        self._motion_event=None
        # Release coordinates are authoritative, even without a final Motion.
        self._motion(event)
        g=self.gesture
        if not g or g['button']!=button:return
        p=self.panel;s=p.s;moved=np.linalg.norm(np.array([event.x,event.y])-g['start'])>5
        if g['op']=='join':
            self._motion(event);self.gesture=None
            if g['dragging']:
                if not self.commit_join():self.preview=None;self.join_proposal=None;self._join_key=None
            elif not moved:self.join_click(g['hit'])
            else:self.panel.status.set('Протягивание соединительной связи начинается на атоме.')
            self.redraw();return
        try:
            if g['op']=='marker':
                a=s.atom(g['anchor']);angle=g['angle'];tool=g['tool']
                if tool=='radical':
                    if angle is None:a.radicals=0 if a.radicals else 1
                    else:a.radicals=max(1,a.radicals);a.radical_angle=angle
                    if not a.radicals:a.radical_angle=None
                else:
                    if angle is None or not a.charge or (a.charge>0)!=(tool=='plus'):
                        a.charge+=1 if tool=='plus' else -1
                    if angle is not None:a.charge_angle=angle if a.charge else None
                    if not a.charge:a.charge_angle=None
            elif g['op']=='chain':
                from structure_editor import chains
                self._motion(event);chains.commit(s,g['points'],g['anchor'],g.get('sealed'));p.selection=[]
            elif g['op']=='ring':p.history.structure=self.make_ring(event);p.selection=[]
            elif g['op']=='bond':
                tool=g['tool'];anchor=g['anchor'];order,style=BONDS.get(tool,(1.,'plain'))
                if tool=='group' and not moved:
                    direction=s.direction(anchor) if anchor is not None else np.array([1.,0.]);point=s.pos(anchor)+BOND_LENGTH*direction if anchor is not None else self.world(*g['start']);groups.insert(s,p.group,point,anchor,direction,expanded=True)
                elif anchor is not None and not moved and tool=='atom':
                    s.delete([a.id for a in s.atoms if a.parent==anchor]);a=s.atom(anchor);a.element=p.element;a.label=''
                else:
                    start,end,target=self.bond_geometry(event,g)
                    if anchor is None:
                        anchor=s.add_atom(p.element if tool=='atom' else 'C',start)
                        if not moved and tool=='atom':order=None
                    if order is not None:
                        if tool=='group':groups.insert(s,p.group,end,anchor,end-start,expanded=True)
                        else:
                            existing=s.bond(anchor,target) if target is not None else None
                            if moved and tool=='single' and existing is not None:
                                order=2. if existing.order==1. and existing.style=='plain' else existing.order
                                style='plain' if order==2. else existing.style
                            if target is None:target=s.add_atom(p.element if tool=='atom' else 'C',end)
                            if existing is None or tool!='single' or order!=existing.order:s.set_bond(anchor,target,order,style)
                p.selection=[]
            elif g['op']=='rotate':self._motion(event)
            elif g['op']=='move':
                self._motion(event)
                if event.state&4:
                    pairs=editing.nearby_pairs(s,g['ids'])
                    if pairs:p.history.structure=editing.merge_pairs(s,pairs);p.selection=[i for i in p.selection if i in p.s.visible_ids]
            elif g['op']=='lasso':
                polygon=g['points']+[(event.x,event.y)];inside=[i for i in s.visible_ids if editing.inside_polygon(self.screen(s.pos(i)),polygon)]
                p.selection=[i for i in g['selection'] if i not in inside] if g['subtract'] else list(dict.fromkeys(g['selection']+inside))
            elif g['op']=='rect':
                a,z=np.minimum(g['start'],[event.x,event.y]),np.maximum(g['start'],[event.x,event.y]);p.selection=list(dict.fromkeys(g['selection']+[i for i in s.visible_ids if np.all(self.screen(s.pos(i))>=a) and np.all(self.screen(s.pos(i))<=z)]))
            if g['op'] not in ('pan','rect','lasso'):p.s.validate();p.history.record(g['before'])
            self.gesture=None;self.preview=None;self.preview_label=None
            if g['op'] in ('pan','rect','lasso'):self.redraw()
            else:p.changed()
            if g['op']=='ring' and g.get('placement') is not None:
                ring_ids=set(g['placement'].ids)
                external=[b for b in g['before']['bonds'] if b['order']==2 and ((b['a'] in ring_ids)!=(b['b'] in ring_ids)) and p.s.bond(b['a'],b['b']).order==1]
                if external:p.status.set('Бензольное кольцо достроено; экзоциклическая терминальная C=C заменена на одинарную для согласования валентности. Ctrl+Z отменяет всю операцию.')
            self.hover(event)
            if g['op']=='pan' and button==3 and not moved:self.context_menu(event)
        except (ValueError,TypeError) as error:
            p.history.structure=Structure.from_data(g['before']);self.gesture=None;self.preview=None;self.preview_label=None;p.changed(autosave=False)
            if '12 связей' in str(error) or 'свободного направления' in str(error):p.status.set(str(error))
            else:p.error(error)
        self.redraw()
