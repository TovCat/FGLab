"""Prepare a detached crystal dimer catalog. No Qt objects enter the worker."""
from pathlib import Path
import hashlib
import json

import numpy as np
from fglab_core.dimer_geometry import result_kind, same_geometry
from fglab_core.dimer_table import energy_text
from .ui_metrics import span


def check(cancel):
    if cancel.is_set():
        raise InterruptedError('Подготовка кристалла отменена.')


def crystal_input(store, source, cancel):
    from fglab_core.crystal import read_crystal
    check(cancel)
    with span('qt_data_operation', 'nci.CIF.parse'):
        path = store.import_input(source)
        crystal = read_crystal(path)
    check(cancel)
    return str(path), crystal


def crystal_dimers(store, source, radius, previous, cancel):
    from fglab_core.contacts import all_contacts
    from fglab_core.pair_symmetry import pair_orbits

    check(cancel)
    path = store.import_input(source)
    stat = path.stat()
    revision = (store.identity, str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    if previous and previous[0] == revision:
        _, gid, crystal, old_radius, pairs = previous
    else:
        with span('qt_data_operation', 'nci.CIF.parse'):
            gid = 'g_' + hashlib.sha256(path.read_bytes()).hexdigest()
            _, crystal = crystal_input(store, path, cancel)
        old_radius = None
    if old_radius != radius:
        with span('qt_data_operation', 'dimer.contacts'):
            check(cancel)
            contacts = all_contacts(crystal, radius)
            check(cancel)
            pairs = [contacts[g['representative']] for g in pair_orbits(crystal, contacts)]
    with span('qt_data_operation', 'dimer.index'):
        rows = result_rows(store, gid, crystal, pairs, cancel)
    return (revision, gid, crystal, radius, pairs), rows


def result_rows(store, gid, crystal, pairs, cancel):
    from collections import defaultdict
    from fglab_core.project_store import atomic_json

    records = []
    for row in store.calculations():
        check(cancel)
        if row.get('mode') != 'dimer' or not any(l.get('id') == gid for l in row.get('geometry_links', [])):
            continue
        folder = Path(row['folder'])
        try:
            summary = json.loads((folder / 'summary.json').read_text(encoding='utf8'))
            if result_kind(summary, folder) != 'crystal':
                continue
            origin = np.asarray(summary['a']['xyz_a']).mean(axis=0)
            normalized = {k: {**summary[k], 'xyz_a': np.asarray(summary[k]['xyz_a']) - origin} for k in ('a','b')}
            signature = tuple(tuple(summary[k]['elements']) for k in ('a','b'))
            value = energy_text(summary)
        except (ValueError, KeyError, TypeError, OSError):
            continue
        try:
            n = int(json.loads((folder / 'dimer-entry.json').read_text())['number'])
        except (ValueError, KeyError, TypeError, OSError):
            n = None
        records.append((folder, summary, normalized, signature, value, n))

    index = defaultdict(list)
    for folder, summary, normalized, signature, value, _ in records:
        index[signature].append((folder, summary, normalized, value))

    rows = []
    for i, pair in enumerate(pairs):
        check(cancel)
        origin = np.asarray(pair['xyz_a']).mean(axis=0)
        elements = [crystal.species[pair[k]].elements for k in ('species_i', 'species_j')]
        signature = tuple(tuple(e) for e in elements)
        payload = {'pair': pair}
        value = '—'
        matches = index.get(signature)
        if matches:
            candidate = {k: {'elements': e, 'xyz_a': np.asarray(pair['xyz_' + k]) - origin,
                             'charge': 0, 'multiplicity': 1} for k, e in zip(('a','b'), elements)}
            for folder, summary, normalized, energy in matches:
                if same_geometry(candidate, normalized):
                    payload.update(summary=summary, energy_folder=str(folder))
                    value = energy
                    break
        shift = ','.join(str(x) for x in pair['shift'])
        label = f"Пара {i+1} · {pair['i']+1}→{pair['j']+1} [{shift}]"
        rows.append((f'pair{i}', label, value, payload))

    number = max((r[-1] for r in records if r[-1] is not None), default=0)
    for folder, summary, _, _, value, n in reversed(records):
        check(cancel)
        if n is None:
            number += 1
            n = number
            # The label is still usable if the result folder is read-only.
            try:
                atomic_json(folder / 'dimer-entry.json', {'number': n})
            except OSError:
                pass
        rows.append(('saved:' + str(folder), f'Новый димер {n}', value,
                     {'folder': str(folder), 'summary': summary}))
    return rows
