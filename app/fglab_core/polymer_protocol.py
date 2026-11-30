"""Series planning and validation shared by the editor and server coordinator."""
from itertools import islice
from .polymer_analysis import next_length
from .models import InputError

BLOCKS = {
    'ip_ev': ('ip_ea', 'hole'), 'ea_ev': ('ip_ea', 'electron'),
    'fundamental_gap_ev': ('ip_ea', 'both'),
    'lambda_hole_ev': ('reorganization', 'hole'), 'lambda_electron_ev': ('reorganization', 'electron'),
    'alpha_per_unit': ('polarizability', None), 'alpha_parallel_per_unit': ('polarizability', None),
    'optical_ev': ('uv', None),
}
LABELS = {'ip_ea':'Вертикальный IP/EA','reorganization':'Энергия реорганизации',
          'polarizability':'Поляризуемость','uv':'УФ-спектр с синглетами'}
def required_block(key):
    block, carrier = BLOCKS.get(key, ('orbitals',None))
    return LABELS.get(block, 'SCF / орбитальные энергии') + {
        'hole':' (катион)','electron':' (анион)','both':' (катион и анион)',None:''}[carrier]

def validate_target(template, options):
    key=options.get('property','ks_gap_ev')
    if key not in BLOCKS:return
    block, carrier=BLOCKS[key]
    rows=[row['settings'] for row in template.get('properties',[]) if row['id']==block]
    carriers={row.get('cycle_carriers','both') for row in rows}
    carriers=carriers|({'hole','electron'} if 'both' in carriers else set())
    needed={'hole','electron'} if carrier=='both' else {carrier} if carrier else set()
    okay=bool(rows) and needed<=carriers
    if key=='fundamental_gap_ev':okay=okay and 'both' in carriers
    if key=='optical_ev':
        selected=options.get('state_selection',{})
        required=int(selected.get('index',1)) if selected.get('rule')=='index' else 1
        okay=any(int(row.get('singlets',0))>=required for row in rows)
    if not okay:raise InputError('Для цели серии добавьте или настройте расчёт: '+required_block(key)+'.')

def series_schedule(options):
    start=int(options.get('start',1)); maximum=int(options.get('maximum',16))
    if start<1 or maximum<start or maximum>10**9:raise InputError('Проверьте начальное и максимальное n.')
    if options.get('selected_lengths') is not None:
        selected=tuple(sorted({int(n) for n in options['selected_lengths']}))
        if not selected or any(n<start or n>maximum for n in selected):raise InputError('Повторяемые n вне диапазона.')
        return selected
    if options.get('length_policy')=='fixed':return range(start,maximum+1)
    done=[]
    while (n:=next_length(done,start,maximum)) is not None:done.append(n)
    return tuple(done)

def plan_labels(options, limit=32):
    schedule=series_schedule(options)
    shown=', '.join(str(n) for n in islice(schedule,limit))
    return shown+('…' if len(schedule)>limit else ''), len(schedule)

def confirmation(record,key):
    options=record.get('series',{})
    if key!=options.get('property'):return False
    row=record.get('convergence_confirmation')
    if row is None:return bool(record.get('convergence_confirmed'))
    return (row.get('property')==key and row.get('protocol')==record.get('protocol')
            and row.get('state_selection')==options.get('state_selection',{})
            and row.get('charge_mode')==options.get('charge_mode','fixed')
            and row.get('absolute')==float(options.get('absolute',.03))
            and row.get('relative')==float(options.get('relative',.01))
            and row.get('min_points')==int(options.get('min_points',6))
            and any(p.get('n')==row.get('verification_n') and p.get('status')=='completed' and key in p.get('values',{}) for p in record.get('points',[])))
