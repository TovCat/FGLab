from pathlib import Path
def rows(workspace, selected_only=False):
    w = workspace
    c = w.panel.crystal
    available = w.layers.available()
    result = []
    if c is None:
        if w.hsummary:
            available = {0: [(str(w.folder), {'hirshfeld': w.hsummary})]}
        else:
            return []
    for species, versions in available.items():
        record = w.layers.records.get(species, {}) if c is not None else {'folder': str(w.folder), 'visible': True}
        selected = next(((p, s) for p, s in versions if p == record.get('folder')), versions[0] if versions else (None, {}))
        path, summary = selected
        h = summary.get('hirshfeld', {})
        m = h.get('mesh_topology', {})

        def number(value):
            return '—' if value is None else f'{float(value):.4f}'
        result.append([str(species + 1) + (' · ' + c.species[species].formula if c is not None else ''), Path(path).name if path else 'не рассчитана', number(m.get('area_a2', h.get('area_a2'))), number(m.get('volume_a3', h.get('volume_a3'))), number(h.get('step_a')), 'да' if record.get('visible') and record.get('folder') == path else 'нет'])
    return [r for i, r in enumerate(result) if not selected_only or i == w.calculation_species.get()]
