"""Periodic frameworks, component bundles and symmetry-pair molecule colours."""
import numpy as np
from matplotlib.colors import to_rgba
from .energy_exports import COMPONENTS,PAIR_COLORS

COMPONENT_COLORS={'electrostatic':'#D9534F','polarization':'#D69B30','dispersion':'#3C9B57','exchange_repulsion':'#A55DB6','total_kjmol':'#3579C2'}


def group_key(pair):
    if 'symmetry_group' in pair:return 'group:'+str(pair['symmetry_group']).zfill(6)
    return 'pair:'+str(pair.get('representative_key',pair.get('key',(pair['i'],pair['j'],*pair.get('shift',[0,0,0])))))


def groups(summary,crystal):
    root=int(summary.get('central',0));species=crystal.instances[root].species;result={}
    for pair in summary['pairs']:
        if crystal.instances[int(pair['i'])].species!=species and crystal.instances[int(pair['j'])].species!=species:continue
        key=group_key(pair);result.setdefault(key,[]).append(pair)
    out={}
    import colorsys
    for i,key in enumerate(sorted(result)):
        color=PAIR_COLORS[i] if i<len(PAIR_COLORS) else '#'+''.join(f'{round(x*255):02X}' for x in colorsys.hsv_to_rgb((i*.61803398875)%1,.65,.78))
        out[key]={'number':i+1,'color':color,'pairs':result[key]}
    return out


def visible_edges(summary,crystal,members):
    central=int(summary.get('central',0));species=crystal.instances[central].species;centers=np.array([m.xyz.mean(axis=0) for m in crystal.instances]);visible={}
    for m in members:
        key=(int(m['index']),*map(int,m['shift']));visible[key]=centers[key[0]]+np.array(key[1:])@crystal.cell
    adjacency={i:[] for i,m in enumerate(crystal.instances) if m.species==species}
    for pair in summary['pairs']:
        i,j=int(pair['i']),int(pair['j']);shift=pair.get('shift')
        if shift is None:shift=np.rint((centers[i]+np.array(pair['displacement_a'])-centers[j])@np.linalg.inv(crystal.cell)).astype(int)
        shift=np.array(shift,int)
        if i in adjacency:adjacency[i].append((j,shift,pair))
        if j in adjacency:adjacency[j].append((i,-shift,pair))
    seen=set();result=[]
    for key,start in visible.items():
        for j,shift,pair in adjacency.get(key[0],[]):
            other=(j,*map(int,np.array(key[1:])+shift));edge=tuple(sorted((key,other)))
            if other not in visible or edge in seen:continue
            seen.add(edge);result.append((key,other,start,visible[other],pair))
    return result


def cylinders(summary,crystal,members,scale=1.,component='total_kjmol'):
    scale=float(scale)
    if not np.isfinite(scale) or not .01<=scale<=25:raise ValueError('Множитель цилиндров: 0.01…25.')
    if component not in (*COMPONENTS.values(),'all'):raise ValueError('Неизвестная компонента энергии.')
    lines=[];colors=[];radii=[];energies=[]
    for key,other,a,b,pair in visible_edges(summary,crystal,members):
        selected=list(COMPONENTS.values()) if component=='all' else [component]
        values=[(c,float(pair['energy'][c])) for c in selected if pair['energy'].get(c) is not None and np.isfinite(pair['energy'][c]) and pair['energy'][c]!=0]
        axis=b-a;length=np.linalg.norm(axis)
        if length<1e-10:continue
        axis/=length;u=np.cross(axis,[0,0,1] if abs(axis[2])<.9 else [0,1,0]);u/=np.linalg.norm(u);v=np.cross(axis,u)
        bundle=max([.01*abs(e)*scale for _,e in values]+[0])*1.9
        for i,(c,energy) in enumerate(values):
            offset=np.zeros(3) if component!='all' or len(values)==1 else bundle*(u*np.cos(2*np.pi*i/len(values))+v*np.sin(2*np.pi*i/len(values)))
            lines.append([a+offset,b+offset]);radii.append(.01*abs(energy)*scale);energies.append(energy)
            colors.append(to_rgba(COMPONENT_COLORS[c] if component=='all' else '#3579c2' if energy<0 else '#d34b45'))
    return np.asarray(lines,float).reshape(-1,2,3),np.asarray(radii),np.asarray(colors).reshape(-1,4),energies


def molecule_colors(summary,crystal,members,count):
    palette=groups(summary,crystal);anchor=(int(summary.get('central',0)),0,0,0);anchor_center=crystal.instances[anchor[0]].xyz.mean(axis=0);choices={}
    # Prefer the pair to the original central molecule, then the nearest root.
    # A molecule with several graph neighbours still gets one stable colour.
    for root,other,a,b,pair in visible_edges(summary,crystal,members):
        group=palette[group_key(pair)]
        for target,source,point in ((other,root,a),(root,other,b)):
            if target==anchor:continue
            priority=(0 if source==anchor else 1,float(np.linalg.norm(point-anchor_center)),group['number'])
            if target not in choices or priority<choices[target][0]:choices[target]=(priority,group['color'])
    colors=[]
    for m in members:
        key=(int(m['index']),*map(int,m['shift']));elements=crystal.species[crystal.instances[key[0]].species].elements
        color=choices.get(key,(None,None))[1];colors.extend([color for e in elements])
    if len(colors)>count:return None
    return colors+[None]*(count-len(colors))


def table_rows(summary,crystal):
    rows=[];colors=[]
    for group in groups(summary,crystal).values():
        p=group['pairs'][0];e=p['energy'];rows.append([group['color'],group['number'],f"{p['i']+1} → {p['j']+1}",str(p.get('shift','')),len(group['pairs']),*[e.get(k) for k in ('electrostatic','polarization','dispersion','exchange_repulsion','total_kjmol')]]);colors.append(group['color'])
    return ['Цвет','Уникальная пара','Молекулы','Сдвиг','Кратность','Электростатика, кДж/моль','Поляризация, кДж/моль','Дисперсия, кДж/моль','Обмен / отталкивание, кДж/моль','Всего, кДж/моль'],rows,colors
