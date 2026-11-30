"""Pure, deterministic Jablonski geometry; physical energies never change for layout."""
from dataclasses import dataclass
from collections import defaultdict
import re

def state_text(value):
    return re.sub(r"\b([ST])(\d+)",lambda m:m[1]+m[2].translate(str.maketrans("0123456789","₀₁₂₃₄₅₆₇₈₉")),value)
from fglab_core.photophysics_model import level,verified_minimum

BASE=112.;PER_TRANSITION=18.;MARGIN=20.;LANE=18.
@dataclass
class Layout:
    levels:list
    arrows:dict
    columns:dict
    size:tuple
    low:float
    high:float
    top:float
    bottom:float
    def y(self,energy):return self.bottom-(energy-self.low)*(self.bottom-self.top)/max(self.high-self.low,1e-9)

def build_layout(study,model,viewport,zoom=1.):
    states={k:v for k,v in study['states'].items() if v['model']==model}
    transitions={k:r for k,r in study['transitions'].items() if r['model']==model and r.get('enabled',True) and r['source'] in states and r['target'] in states}
    records={};incidence=defaultdict(set);links={};groups=defaultdict(list)
    gids=defaultdict(list)
    for k,row in transitions.items():
        for side in ('source','target'):
            state=states[row[side]];gid=row.get(side+'_geometry') or state['active_geometry'];gids[state['id']].append(gid)
    for key,state in states.items():
        active=state['active_geometry'];ref=state['reference_geometry']
        for gid in dict.fromkeys([active,ref]+state.get('minima',[])+gids[key]):
            ev=level(study,state,gid)
            if ev is None:continue
            kind='min ✓' if verified_minimum(study,state,gid) else 'min ?' if gid in state.get('minima',[]) else 'vert'
            records[(key,gid)]={'state':key,'geometry':gid,'spin':state['spin'],'energy':ev,'label':state['label']+('' if state['label']=='S0' else ' · '+kind),'primary':gid==active,'kind':kind,'ground':state['label']=='S0'}
    for key,row in transitions.items():
        source=states[row['source']];target=states[row['target']]
        a=(row['source'],row.get('source_geometry') or source['active_geometry']);b=(row['target'],row.get('target_geometry') or target['active_geometry'])
        if a not in records or b not in records:continue
        vertical=source['spin']==target['spin'] or row['process']=='phosphorescence' and target['label']=='S0'
        spin=target['spin'] if row['process']=='absorption' else source['spin']
        links[key]={'source':a,'target':b,'vertical':vertical,'spin':spin,'process':row['process']}
        incidence[a].add(key);incidence[b].add(key)
        groups[spin if vertical else 'cross'].append(key)
    widths={key:BASE+PER_TRANSITION*len(incidence[key]) for key in records}
    colwidth={spin:max([BASE]+[widths[k] for k,r in records.items() if r['spin']==spin and not r['ground']]+[2*MARGIN+max(0,len(groups[spin])-1)*LANE]) for spin in ('singlet','triplet')}
    # Labels occupy explicit gutters. Large diagrams grow horizontally, never
    # compress lane spacing or move physical Y coordinates.
    left=180.;gap=100.;right_label=180.
    ground_width=max([0.]+[widths[key] for key,row in records.items() if row['ground']])
    gap=max(gap,ground_width-colwidth['singlet']-colwidth['triplet'])
    required=left+colwidth['singlet']+gap+colwidth['triplet']+right_label
    available=max(float(viewport[0]),required)
    extra=max(0.,available-required)
    columns={'singlet':(left,left+colwidth['singlet']),'triplet':(left+colwidth['singlet']+gap+extra,left+colwidth['singlet']+gap+extra+colwidth['triplet'])}
    anchors=defaultdict(list)
    for spin in ('singlet','triplet'):
        keys=sorted(groups[spin],key=lambda k:(links[k]['process'],states[links[k]['source'][0]]['root'],states[links[k]['target'][0]]['root'],k))
        center=sum(columns[spin])/2
        for i,key in enumerate(keys):
            x=center+(i-(len(keys)-1)/2)*LANE;links[key].update(xa=x,xb=x)
            anchors[links[key]['source']].append(x);anchors[links[key]['target']].append(x)
    for key,row in records.items():
        a,b=columns[row['spin']];center=(columns['singlet'][0]+columns['triplet'][1])/2 if row['ground'] else (a+b)/2;xs=anchors[key]
        lo=min([center-widths[key]/2]+[x-MARGIN for x in xs]);hi=max([center+widths[key]/2]+[x+MARGIN for x in xs])
        row.update(x1=lo,x2=hi,count=len(incidence[key]))
    # Cross-spin lanes attach at the inner ends of each actual level. Distinct
    # offsets separate reciprocal/parallel channels without changing energy.
    crossgroups=defaultdict(list)
    for key in groups['cross']:
        r=links[key];crossgroups[tuple(sorted((r['source'],r['target'])))].append(key)
    for keys in crossgroups.values():
        for n,key in enumerate(sorted(keys,key=lambda k:(links[k]['process'],k))):
            link=links[key]
            for side,field in [('source','xa'),('target','xb')]:
                row=records[link[side]];x=(row['x2']-MARGIN-n*LANE if row['spin']=='singlet' else row['x1']+MARGIN+n*LANE)
                link[field]=x;anchors[link[side]].append(x)
    for key,row in records.items():
        xs=anchors[key]
        if xs:row['x1']=min(row['x1'],min(xs)-MARGIN);row['x2']=max(row['x2'],max(xs)+MARGIN)
        if row['ground'] and row['primary']:row['x1']=min(columns['singlet'][0],row['x1']);row['x2']=max(columns['triplet'][1],row['x2'])
    values=[r['energy'] for r in records.values()];low=min([0.]+values);high=max([1.]+values);high+=max((high-low)*.08,.05)
    height=max(360.,float(viewport[1]));result=Layout(list(records.values()),links,columns,(available*zoom,height*zoom),low,high,155.*zoom,(height-94)*zoom)
    for row in result.levels:
        row['x1']*=zoom;row['x2']*=zoom;row['y']=result.y(row['energy']);row['width']=row['x2']-row['x1']
    for link in links.values():
        a,b=records[link['source']],records[link['target']];link.update(xa=link['xa']*zoom,xb=link['xb']*zoom,ya=a['y'],yb=b['y'])
    result.columns={spin:(a*zoom,b*zoom) for spin,(a,b) in columns.items()}
    return result
