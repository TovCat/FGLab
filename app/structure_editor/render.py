"""SVG scene, re-rendered through Cairo at the current viewport resolution.

All geometry, labels, transparency and feedback are vector primitives. Tk is
only the event surface and final display; zoom never scales an old bitmap.
"""
from html import escape
import math,re
import numpy as np
from . import labels as lettering

INK='#263d47'
SELECTION_DASH=(3,2)
SELECTION_OPACITY=.06
COLORS={'N':'#204ab9','O':'#c32f36','S':'#916a0e','P':'#a15119','F':'#268247','Cl':'#268247','Br':'#963e2e','H':'#586c75','B':'#a14b6e'}

def frame(s,selection,screen,scale=28.,details=None,prepared=None):
    visible=set(s.visible_ids);ids=[i for i in selection if i in visible]
    if not ids:return None
    points=screen([s.pos(i) for i in ids]);lo=points.min(axis=0)-22;hi=points.max(axis=0)+22
    for ident,xy in zip(ids,points):
        label=prepared.labels.get(ident) if prepared is not None else lettering.layout(s,ident,scale,details)
        if label:
            box=np.array(label.bounds);lo=np.minimum(lo,xy+box[:2]-10);hi=np.maximum(hi,xy+box[2:]+10)
    handle=np.array([(lo[0]+hi[0])/2,lo[1]-24]);return lo,hi,handle

def cycle_path(s,bond):
    key=(bond.a,bond.b);cache=getattr(s,'_cycle_paths',{})
    if key in cache:return cache[key]
    a,b=bond.a,bond.b;queue=[(a,[a])];seen={a}
    for ident,route in queue:
        for nxt in s.neighbours(ident):
            if {ident,nxt}=={a,b}:continue
            if nxt==b:cache[key]=route+[b];return cache[key]
            if nxt not in seen:seen.add(nxt);queue.append((nxt,route+[nxt]))
    cache[key]=None;return None


def double_side(s,bond,screen=None):
    """Choose in document coordinates, independent of zoom/translation.

    SVG/Tk use a downward y axis, hence the negated world cross product.
    """
    a,b=bond.a,bond.b;p,q=s.pos(a),s.pos(b);v=q-p;mid=(p+q)/2
    cross=lambda point:float(v[0]*(np.asarray(point)-mid)[1]-v[1]*(np.asarray(point)-mid)[0])
    path=cycle_path(s,bond)
    if path:
        value=cross(np.mean([s.pos(i) for i in path],axis=0))
    else:
        near=sorted({i for ident in (a,b) for i in s.neighbours(ident) if i not in (a,b)})
        values=[cross(s.pos(i)) for i in near];eps=1e-7*max(1.,float(v@v))
        count=sum(x>eps for x in values)-sum(x<-eps for x in values)
        value=float(count) if count else sum(values)
    eps=1e-7*max(1.,float(v@v))
    if abs(value)<=eps:
        # Stable tie for a symmetric junction, even with reversed endpoints.
        value=1. if a<b else -1.
    return -1 if value>0 else 1


def centred_double(s,bond):
    degrees=[len(s.neighbours(i)) for i in (bond.a,bond.b)]
    if degrees==[1,1]:return True
    # Cumulated double bonds share a centred pair, even at a substituted end.
    for a,b in ((bond.a,bond.b),(bond.b,bond.a)):
        u=s.pos(b)-s.pos(a)
        for c in s.neighbours(a):
            if c==b or s.bond(a,c).order!=2:continue
            v=s.pos(c)-s.pos(a);den=np.linalg.norm(u)*np.linalg.norm(v)
            if den>1e-10 and u@v/den<-.95:return True
    if 1 in degrees:return any(centered_junction(s,i) for i in (bond.a,bond.b))
    return False

def centered_junction(s,ident):
    others=s.neighbours(ident)
    return len(others)>=3 and sum(s.bond(ident,j).order for j in others)>=4


def scene(s,width,height,scale,offset,details=None,selection=(),hover=(),pulse=.65,preview=None,rectangle=None,empty_hint=False,issues=None,preview_label=None,background=True,molecule=True,feedback=True,pivot=None,lasso=None,prepared=None):
    width=max(1,int(width));height=max(1,int(height));offset=np.asarray(offset,float)
    screen=lambda xy:np.asarray(xy)*[scale,-scale]+offset
    content=['<rect width="100%" height="100%" fill="white"/>'] if background else []
    def line(a,b,color=INK,w=2.2,dash=None):
        extra=f' stroke-dasharray="{dash}"' if dash else ''
        content.append(f'<path d="M{a[0]:.3f},{a[1]:.3f} L{b[0]:.3f},{b[1]:.3f}" fill="none" stroke="{color}" stroke-width="{w}" stroke-linecap="round"{extra}/>')
    def text(x,y,value,size,color=INK,anchor='middle'):
        content.append(f'<text x="{x:.3f}" y="{y:.3f}" fill="{color}" font-family="Segoe UI,DejaVu Sans,sans-serif" font-size="{size}" text-anchor="{anchor}">{escape(str(value))}</text>')
    if prepared is None:
        from .drawing import Prepared
        prepared=Prepared(s,scale,details)
    s=prepared.index;labels=prepared.labels;font_size=lettering.font_size(scale)
    from .retained import bond_shape
    for b in s.bonds if molecule else ():
        if s.atom(b.a).parent or s.atom(b.b).parent:continue
        commands,origin=bond_shape(s,b,scale,prepared)
        for kind,points in commands:
            points=points+origin+offset
            if kind=='polygon':content.append('<polygon points="'+' '.join(f'{p[0]:.3f},{p[1]:.3f}' for p in points)+'" fill="'+INK+'"/>')
            else:line(*points)
    for ident,label in labels.items() if molecule else ():
        x,y=screen(s.pos(ident));color=INK if s.atom(ident).label else COLORS.get(s.atom(ident).element,INK);lo,top,hi,bottom=label.bounds
        content.append(f'<rect x="{x+lo+1:.3f}" y="{y+top:.3f}" width="{hi-lo-2:.3f}" height="{bottom-top:.3f}" fill="white" fill-opacity=".92"/>')
        for token,dx,dy,size in label.runs:text(x+dx,y+font_size*.34+dy,token,size,color,'start')
    for atom in s.atoms if molecule else ():
        if atom.parent or not atom.radicals:continue
        x,y=screen(s.pos(atom.id));w=labels[atom.id].bounds[2] if atom.id in labels else 5
        for i in range(atom.radicals):content.append(f'<circle cx="{x+w+3+i*5:.3f}" cy="{y-font_size*.4:.3f}" r="2.1" fill="{INK}"/>')
    for ident in hover if feedback else ():
        if ident not in s.visible_ids:continue
        x,y=screen(s.pos(ident));content.append(f'<circle cx="{x:.3f}" cy="{y:.3f}" r="14" fill="#f1747b" fill-opacity="{pulse*.28:.3f}" stroke="#dc565e" stroke-opacity="{pulse:.3f}"/>')
    for ident in (issues or {}) if molecule else ():
        if ident not in s.visible_ids:continue
        x,y=screen(s.pos(ident));label=labels.get(ident);w=max(17,max(abs(label.bounds[0]),abs(label.bounds[2]))+9) if label else 17;h=max(17,max(abs(label.bounds[1]),abs(label.bounds[3]))+6) if label else 17;corners=np.array([[x-w,y-h],[x+w,y-h],[x+w,y+h],[x-w,y+h],[x-w,y-h]])
        points=[]
        for a,b in zip(corners[:-1],corners[1:]):
            d=b-a;length=np.linalg.norm(d);normal=np.array([-d[1],d[0]])/length;steps=max(2,int(length/4))
            for j,t in enumerate(np.linspace(0,1,steps,endpoint=False)):points.append(a+t*d+normal*(2 if j%2 else -2))
        points.append(points[0]);content.append('<path class="atom-warning" d="M'+' L'.join(f'{p[0]:.3f},{p[1]:.3f}' for p in points)+'" stroke="#d82f3f" stroke-width="1.6" fill="none" stroke-linejoin="round"/>')
    bounds=frame(s,selection,screen,scale,details,prepared) if feedback and selection else None
    if bounds and feedback:
        lo,hi,handle=bounds
        content.append(f'<rect x="{lo[0]:.3f}" y="{lo[1]:.3f}" width="{hi[0]-lo[0]:.3f}" height="{hi[1]-lo[1]:.3f}" fill="#37a0a8" fill-opacity="{SELECTION_OPACITY}" stroke="#3e98a1" stroke-width="1.2" stroke-dasharray="3 2"/>')
        line([(lo[0]+hi[0])/2,lo[1]],handle,'#3e98a1',1.2)
        content.append(f'<circle cx="{handle[0]:.3f}" cy="{handle[1]:.3f}" r="8" fill="white" stroke="#3e98a1" stroke-width="1.5"/>')
        text(handle[0],handle[1]+4,'↻',13,'#277b87')
    if pivot is not None and selection and feedback:
        x,y=screen(pivot);content.append(f'<circle class="rotation-pivot" cx="{x:.3f}" cy="{y:.3f}" r="6" fill="white" stroke="#dd733c" stroke-width="1.5"/>');line([x-10,y],[x+10,y],'#dd733c',1.3);line([x,y-10],[x,y+10],'#dd733c',1.3)
    if lasso and feedback:
        content.append('<polygon class="lasso" points="'+' '.join(f'{x:.3f},{y:.3f}' for x,y in lasso)+'" fill="#37a0a8" fill-opacity=".08" stroke="#3e98a1" stroke-dasharray="5 4"/>')
    if preview and feedback:
        for a,b in preview:line(screen(a),screen(b),'#16838b',2.2,'5 4')
    if preview_label is not None and feedback:
        xy,value=preview_label;x,y=screen(xy);content.append(f'<rect x="{x+9:.3f}" y="{y-26:.3f}" width="38" height="23" rx="6" fill="white" stroke="#a9cfd0"/>');text(x+28,y-9,value,14,'#176e79')
    if rectangle and feedback:
        a,b=rectangle;lo=np.minimum(a,b);hi=np.maximum(a,b)
        content.append(f'<rect x="{lo[0]:.3f}" y="{lo[1]:.3f}" width="{hi[0]-lo[0]:.3f}" height="{hi[1]-lo[1]:.3f}" fill="#37a0a8" fill-opacity="{SELECTION_OPACITY}" stroke="#3e98a1" stroke-dasharray="3 2"/>')
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'+''.join(content)+'</svg>'

def picture(s,width=1200,height=850,details=None):
    ids=s.visible_ids;xy=np.array([s.pos(i) for i in ids]).reshape(-1,2)
    span=np.maximum(np.ptp(xy,axis=0),2.) if len(xy) else np.array([2,2])
    scale=min(52.,(width-180)/span[0],(height-180)/span[1]);center=(xy.min(axis=0)+xy.max(axis=0))/2 if len(xy) else np.zeros(2)
    offset=np.array([width/2,height/2])-center*[scale,-scale]
    return scene(s,width,height,scale,offset,details,empty_hint=False)
