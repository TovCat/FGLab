"""Streaming ORCA cycle/geometry/convergence tables, never inferred Psi4 metrics."""
from pathlib import Path
import re,math
from .orca_output import N,num

METRICS={'Energy change':'energy_change_hartree','RMS gradient':'rms_gradient_au','MAX gradient':'max_gradient_au','RMS step':'rms_displacement_bohr','MAX step':'max_displacement_bohr'}
METRIC_KEYS=tuple(METRICS.values())

def output_steps(path):
    rows=[];current=None;coordinates=None;table=False
    if not Path(path).is_file():return rows
    with Path(path).open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            match=re.search(r'GEOMETRY\s+OPTIMIZATION\s+CYCLE\s+(\d+)',line,re.I)
            if match:
                current={'step':int(match[1]),'geometry_a':None,'energy_hartree':None,'tolerances':{},'criteria_converged':{},**{k:None for k in METRIC_KEYS}};rows.append(current);coordinates=None;table=False
            if current is None:continue
            if 'CARTESIAN COORDINATES (ANGSTROEM)' in line or 'CARTESIAN COORDINATES (ANGSTROM)' in line:coordinates=[];continue
            if coordinates is not None:
                match=re.match(r'^\s*(?:\d+\s+)?([A-Z][a-z]?)\s+('+N+r')\s+('+N+r')\s+('+N+r')\s*$',line)
                if match:coordinates.append((match[1],[num(v) for v in match.groups()[1:]]));continue
                if coordinates:
                    if current['geometry_a'] is None:current.update(elements=[e for e,p in coordinates],geometry_a=[p for e,p in coordinates])
                    coordinates=None
                elif line.strip() and not set(line.strip())<={'-'}:coordinates=None
            match=re.search(r'FINAL SINGLE POINT ENERGY\s+('+N+')',line)
            if match:current['energy_hartree']=num(match[1])
            if 'Geometry convergence' in line:table=True;continue
            if table:
                for title,key in METRICS.items():
                    match=re.match(r'^\s*'+re.escape(title)+r'\s+('+N+r')\s+('+N+r')\s+(YES|NO)\b',line,re.I)
                    if match:current[key]=num(match[1]);current['tolerances'][key]=num(match[2]);current['criteria_converged'][key]=match[3].upper()=='YES'
                if 'Max(Bonds)' in line or 'The optimization' in line:table=False
    return rows

def trajectory(path):
    rows=[]
    if not Path(path).is_file():return rows
    with Path(path).open(encoding='utf8') as stream:
        while True:
            head=stream.readline()
            if not head:break
            if not head.strip():continue
            n=int(head);comment=stream.readline();atoms=[stream.readline().split() for _ in range(n)]
            if any(len(row)<4 for row in atoms):raise ValueError('Неполный XYZ-кадр ORCA.')
            match=re.search(r'\bE(?:nergy)?\s*[:=]?\s*('+N+')',comment,re.I)
            # Native trajectories can contain only the numeric energy comment.
            if not match:match=re.fullmatch(r'\s*('+N+r')\s*',comment)
            rows.append({'elements':[r[0] for r in atoms],'geometry_a':[[num(v) for v in row[1:4]] for row in atoms],'energy_hartree':num(match[1]) if match else None})
    return rows

def steps(native_folder,elements=None):
    root=Path(native_folder);parsed=output_steps(root/'orca.out');frames=trajectory(root/'job_trj.xyz')
    if not parsed:
        return [{'step':i+1,**row,'tolerances':{},'criteria_converged':{},**{k:None for k in METRIC_KEYS},'source':'ORCA trajectory; convergence table unavailable'} for i,row in enumerate(frames)]
    for row in parsed:
        if row.get('geometry_a') is not None and elements is not None and row.get('elements')!=list(elements):raise ValueError('Порядок атомов в ORCA-истории изменился.')
        if row.get('geometry_a') is None:
            candidates=[frame for frame in frames if row['energy_hartree'] is not None and frame['energy_hartree'] is not None and math.isclose(row['energy_hartree'],frame['energy_hartree'],rel_tol=0,abs_tol=1e-7)]
            indexed=frames[row['step']-1] if 0<row['step']<=len(frames) else None
            frame=indexed if indexed is not None and any(indexed is p for p in candidates) else candidates[0] if len(candidates)==1 else None
            if frame is not None:row.update(geometry_a=frame['geometry_a'],elements=frame['elements'])
        row['source']='ORCA output cycle and native convergence table'
    return parsed
