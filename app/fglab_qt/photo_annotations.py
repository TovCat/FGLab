"""Qt-independent captions and established transition colors."""
from fglab_core.photophysics_model import level,verified_minimum,compatible_channel,PROCESSES
COLORS = {'absorption': '#1498d2', 'fluorescence': '#ee8616', 'phosphorescence': '#9b65b3', 'isc': '#a56b35', 'risc': '#be8730', 'ic': '#16944c', 'triplet_nr': '#9d6670', 'custom': '#667785'}

def entity_caption(self, kind, key):
    if not self.study:
        return ''
    row = self.study[{'state': 'states', 'geometry': 'geometries', 'transition': 'transitions', 'crossing': 'crossings'}[kind]][key]
    if kind == 'state':
        ev = level(self.study, row)
        geo = self.study['geometries'][row['active_geometry']]
        vertical = level(self.study, row, row['reference_geometry'])
        return row['label'] + ' · ' + row['spin'] + '\n' + (f'E = {ev:.5f} eV' if ev is not None else 'Энергия неизвестна') + '\n' + ('Вертикальная: ' + f'{vertical:.5f} eV' if vertical is not None else '') + '\n' + geo['label'] + '\nМинимум: ' + ('проверен частотами' if verified_minimum(self.study, row, geo['id']) else 'не подтверждён частотами') + '\n' + row['identity_status']
    if kind == 'transition':
        ok, why = compatible_channel(self.study, row)
        value = (f"f = {row['oscillator_strength']:.5g}" if row.get('oscillator_strength') is not None else 'f неизвестна') if row['process'] == 'absorption' else f"k = {row['rate_s1']:.5g} s⁻¹" if row.get('rate_s1') is not None else 'k неизвестна'
        origin = row.get('provenance', {})
        return PROCESSES[row['process']] + '\n' + value + '\nИсточник: ' + origin.get('kind', 'не указан') + '\n' + origin.get('description', '') + ('' if ok or row['process'] == 'absorption' else '\n' + why)
    if kind == 'crossing':
        return row['kind'] + '\n' + str(row.get('method', '')) + '\nЗазор: ' + str(row.get('gap_hartree', 'неизвестен')) + ' Eh\n' + ('Зазор подтверждён' if row.get('gap_validated') else 'Предварительный результат / проверить зазор') + ('\nОтдельная энергетическая модель; шкала TDDFT не применяется.' if row.get('energy_model_separate') else '')
    return row.get('label', '') + '\n' + row.get('kind', '')
