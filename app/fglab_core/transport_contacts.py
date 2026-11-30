"""Editable contact selection, closed under verified crystal symmetry."""
from .contacts import all_contacts,neighbors
from .pair_symmetry import pair_orbits
from .models import InputError

def choices(crystal,central,cutoff):
    full=all_contacts(crystal,cutoff);near=neighbors(crystal,central,cutoff)
    lookup={tuple(p['key']):p for p in near};rows=[]
    for orbit in pair_orbits(crystal,full):
        keys=[tuple(full[i]['key']) for i in orbit['members']]
        candidates=[lookup[k] for k in keys if k in lookup]
        if not candidates:continue
        representative=min(candidates,key=lambda p:(p['distance_a'],p['key']))
        rows.append({**representative,'orbit_keys':[list(k) for k in keys]})
    return sorted(rows,key=lambda p:(p['distance_a'],p['key']))

def selected_pairs(crystal,settings):
    cutoff=float(settings.get('cutoff_a',4.));full=all_contacts(crystal,cutoff)
    # Older jobs keep their original complete-network behavior.
    if 'selected_contact_keys' not in settings:return full
    rows=choices(crystal,int(settings.get('central',0)),cutoff)
    selected={tuple(k) for k in settings['selected_contact_keys']}
    valid={tuple(p['key']) for p in rows}
    if not selected<=valid:raise InputError('Список димеров устарел; создайте его заново для текущего CIF и радиуса.')
    keys={tuple(k) for row in rows if tuple(row['key']) in selected for k in row['orbit_keys']}
    result=[p for p in full if tuple(p['key']) in keys]
    if not result:raise InputError('Включите хотя бы один димер в расчёт подвижности.')
    return result
