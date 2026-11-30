"""Choose whole CIF disorder groups, never an atom-by-atom hybrid geometry.

Positive disorder groups within one assembly are mutually exclusive local
configurations (IUCr coreCIF). This creates one ordered approximation, not
an occupancy-weighted SCF or a statistical disorder average.
"""
import math
from .models import InputError

EMPTY={'','.','?','0'}
OCC_TOL=1e-5
GROUP_OCC_TOL=0.02

def _codes(block,tag,count):
    import gemmi
    values=list(block.find_values(tag))
    if not values:return ['']*count
    if len(values)!=count:raise InputError(f'Несогласованная колонка {tag} в CIF.')
    return [gemmi.cif.as_string(value).strip() for value in values]

def select_ordered_sites(sites,block):
    """Return retained indices, warnings and serializable selection metadata.

    Compare occupancy per configuration rather than its sum over atoms.
    Ties are deterministic. Unidentified vacancies and symmetry-generated
    disorder need explicit ordered input rather than invented coordinates.
    """
    groups=_codes(block,'_atom_site_disorder_group',len(sites))
    assemblies=_codes(block,'_atom_site_disorder_assembly',len(sites))
    alternatives={};retained=set();empty_sites=[]
    for index,site in enumerate(sites):
        occupancy=float(site.occ);group=groups[index]
        if not math.isfinite(occupancy) or not 0<=occupancy<=1+OCC_TOL:
            raise InputError(f'{site.label}: некорректная occupancy={occupancy}.')
        if occupancy<=OCC_TOL:
            empty_sites.append(site.label)
            if group in EMPTY or group.startswith('-'):continue
        if group.startswith('-'):
            raise InputError(f'{site.label}: разупорядоченность около специальной позиции '
                             f'(группа {group}) требует явно упорядоченной модели со сниженной симметрией.')
        if group in EMPTY:
            if abs(occupancy-1)>OCC_TOL:
                raise InputError(f'{site.label}: occupancy={occupancy}, но альтернативы не размечены '
                                 'через disorder_group. Нужна явно упорядоченная модель; '
                                 'вакансию нельзя автоматически считать полным атомом.')
            retained.add(index)
        else:
            assembly=assemblies[index] if assemblies[index] not in EMPTY else ''
            alternatives.setdefault(assembly,{}).setdefault(group,[]).append(index)
    selections=[];warnings=[]
    for assembly,choices in sorted(alternatives.items()):
        scores={}
        for group,indices in choices.items():
            occupancies=[float(sites[index].occ) for index in indices]
            if max(occupancies)-min(occupancies)>GROUP_OCC_TOL:
                raise InputError(f'Разупорядоченность {assembly or "без assembly"}/{group}: '
                                 'заселённости атомов одной конфигурации существенно различаются. '
                                 'Проверьте разметку disorder_group.')
            scores[group]=sum(occupancies)/len(occupancies)
        if len(choices)<2 and abs(next(iter(scores.values()))-1)>OCC_TOL:
            raise InputError(f'Разупорядоченность {assembly or "без assembly"}: найдена только одна '
                             'конфигурация. Нужна явно упорядоченная модель или разметка альтернатив.')
        if abs(sum(scores.values())-1)>GROUP_OCC_TOL:
            raise InputError(f'Разупорядоченность {assembly or "без assembly"}: сумма заселённостей '
                             'конфигураций не равна 1. Автоматический выбор при вакансиях неоднозначен.')
        best=max(scores.values());tied=sorted(group for group,value in scores.items() if abs(value-best)<=OCC_TOL)
        selected=tied[0];retained.update(choices[selected])
        discarded=sorted(index for group,indices in choices.items() if group!=selected for index in indices)
        label=assembly or 'без assembly'
        warnings.append(f'Разупорядоченность {label}: выбрана целиком группа {selected} '
                        f'(occupancy={scores[selected]:.6g}); исключено атомных позиций: {len(discarded)}. '
                        'Расчёт использует одну упорядоченную конфигурацию, без усреднения по заселённостям.')
        if len(tied)>1:warnings.append(f'Разупорядоченность {label}: заселённости равны; детерминированно выбрана группа {selected}.')
        selections.append({'assembly':assembly,'selected_group':selected,'occupancy':scores[selected],
                           'group_occupancies':scores,'selected_labels':[sites[index].label for index in choices[selected]],
                           'discarded_labels':[sites[index].label for index in discarded],
                           'equal_occupancy_groups':tied if len(tied)>1 else []})
    if empty_sites:warnings.append(f'Исключены позиции с нулевой occupancy: {", ".join(empty_sites)}.')
    if not retained:raise InputError('После отбора заселённых конфигураций в CIF нет атомов.')
    info={'policy':'highest-occupancy-whole-group-v1','selections':selections,'zero_occupancy_labels':empty_sites,
          'input_site_count':len(sites),'retained_site_count':len(retained)}
    return sorted(retained),warnings,info
