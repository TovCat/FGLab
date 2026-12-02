"""Chemical label layout shared by drawing, hit testing and selection bounds."""
from dataclasses import dataclass
from functools import lru_cache
import re
import numpy as np

# Only known chemical arrangements are reordered; aliases are never reversed
# as arbitrary text. The attachment atom remains centred on the graph vertex.
LEFT={'COO':'OOC','NMe3':'Me3N','CF3':'F3C','CCl3':'Cl3C','COOH':'HOOC','COOMe':'MeOOC','COOEt':'EtOOC','CHO':'OHC','CH3':'H3C','CH2OH':'HOCH2','OMe':'MeO','OEt':'EtO','OH':'HO','NH2':'H2N','NHMe':'MeNH','NMe2':'Me2N','NO2':'O2N','SH':'HS','SMe':'MeS'}
ROOTED=set(LEFT)|{'CN','NH','NH3','O','N','S','P','C','F','Cl','Br','I','H','B'}
def font_size(scale):return max(13,min(24,scale*.5))

@lru_cache(maxsize=4096)
def advance(text,size):
    # CairoSVG positions one glyph at a time; use the same Cairo face and
    # advances so clipping and hit areas match the actual rasterizer.
    import cairocffi as cairo
    context=cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32,1,1));context.select_font_face('Segoe UI');context.set_font_size(size)
    return sum(context.text_extents(letter)[4] for letter in text)

@dataclass
class Label:
    text:str
    runs:list
    bounds:tuple

def marker_position(angle,bounds,size):
    lo,top,hi,bottom=bounds
    # Radial anchor outside the chemical label, independent of the zoom.
    dx,dy=float(np.cos(angle)),-float(np.sin(angle))
    tx=(hi if dx>0 else -lo)/max(abs(dx),1e-8)
    ty=(bottom if dy>0 else -top)/max(abs(dy),1e-8)
    r=max(size*.50,min(tx,ty))+size*.38
    return dx*r,dy*r

def radical_points(atom,label,size):
    if atom.radical_angle is None:
        return [((label.bounds[2] if label else 5)+3+i*5,-size*.4) for i in range(atom.radicals)]
    x,y=marker_position(atom.radical_angle,label.bounds if label else (-5,-5,5,5),size)
    return [(x+i*5*np.sin(atom.radical_angle),y+i*5*np.cos(atom.radical_angle)) for i in range(atom.radicals)]

def layout(s,ident,scale,details=None,measure=None):
    advance=measure or globals()['advance']
    a=s.atom(ident);size=font_size(scale);visible=s.visible_set if hasattr(s,'visible_set') else set(s.visible_ids);neighbours=[i for i in s.neighbours(ident) if i in visible]
    vectors=[s.pos(i)-s.pos(ident) for i in neighbours];free=-sum((v/max(np.linalg.norm(v),1e-9) for v in vectors),np.zeros(2))
    left=free[0]<-.25;vertical=abs(free[1])>1.5*abs(free[0]) and abs(free[1])>.3
    label=a.label or (a.element if a.element!='C' or not neighbours or a.charge or a.radicals else '')
    if not label:return None
    charge=sum(atom.charge for atom in s.atoms if atom.id==ident or atom.parent==ident) if a.label else a.charge
    if a.label and label.endswith(('+','-','−')):label=label[:-1]
    h=(details or {}).get('hydrogens',{}).get(ident,a.hydrogens);runs=[]
    def width(text):return sum(advance(t,size*(.72 if t.isdigit() else 1)) for t in re.split(r'(\d+)',text))
    def add(text,x,y=0):
        for token in re.split(r'(\d+)',text):
            if not token:continue
            digit=token.isdigit();runs.append((token,x,y+size*(.22 if digit else 0),size*(.72 if digit else 1)));x+=advance(token,size*(.72 if digit else 1))
    if a.label:
        display=LEFT.get(label,label) if left else label
        root=a.element
        # A recognized formula keeps the attachment glyph at the graph vertex.
        rooted=label in ROOTED and root in display
        index=display.rfind(root) if left else display.find(root)
        x=-width(display[:index])-width(root)/2 if rooted else -width(display)+size*.3 if left else -size*.3
        add(display,x);label=display
    else:
        add(a.element,-width(a.element)/2)
        if h:
            hydrogen='H'+(str(h) if h>1 else '')
            if vertical:add(hydrogen,-width(hydrogen)/2,-size*1.05 if free[1]>0 else size*1.12)
            elif left:add(hydrogen,-width(a.element)/2-width(hydrogen))
            else:add(hydrogen,width(a.element)/2)
        label=a.element+('H'+(str(h) if h>1 else '') if h else '')
    if charge and a.charge_angle is None:
        right=max(x+advance(t,fs) for t,x,y,fs in runs);charge=(str(abs(charge)) if abs(charge)>1 else '')+('+' if charge>0 else '−');runs.append((charge,right+1,-size*.48,size*.73))
    lo=min(x for t,x,y,fs in runs)-3;hi=max(x+advance(t,fs) for t,x,y,fs in runs)+3
    top=min(y-size*.57 for t,x,y,fs in runs)-2;bottom=max(y+size*.5 for t,x,y,fs in runs)+2
    if charge and a.charge_angle is not None:
        x,y=marker_position(a.charge_angle,(lo,top,hi,bottom),size)
        charge=(str(abs(charge)) if abs(charge)>1 else '')+('+' if charge>0 else '−')
        runs.append((charge,x-advance(charge,size*.73)/2,y,size*.73))
    return Label(label,runs,(lo,top,hi,bottom))

def cut(label,direction,maximum,offset=None):
    """Leave a label's rectangle along a stroke with its own lateral offset."""
    if label is None:return 0.
    lo,top,hi,bottom=label.bounds;near,far=0.,float('inf')
    for d,o,a,b in zip(direction,(0.,0.) if offset is None else offset,(lo,top),(hi,bottom)):
        if abs(d)<1e-9:
            if not a<=o<=b:return 0.
            continue
        t,u=sorted(((a-o)/d,(b-o)/d));near=max(near,t);far=min(far,u)
    return min(maximum,far) if near<=far else 0.

def wide_cut(label,direction,maximum,normal,halfwidth):
    """Clip all of a wedge's width, so its broad end stays straight."""
    if label is None:return 0.
    lo,top,hi,bottom=label.bounds
    offsets=[-halfwidth,halfwidth,0.]
    offsets.extend(float(normal@p) for p in ((lo,top),(lo,bottom),(hi,top),(hi,bottom))
                   if abs(normal@p)<halfwidth)
    return max(cut(label,direction,maximum,normal*d) for d in offsets)
