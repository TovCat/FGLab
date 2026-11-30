"""Text object metadata and a backwards-compatible axis-caption projection."""
from uuid import NAMESPACE_URL, uuid5

AXIS_STYLE = {'label': 'text', 'labelsize': 'fontsize', 'fontfamily': 'fontfamily',
              'fontweight': 'fontweight', 'fontstyle': 'fontstyle'}


def caption_id(axis_id):
    return uuid5(NAMESPACE_URL, f'fglab:plot:axis-caption:{axis_id}').hex


def clear_stale_scripts(document,patches):
    for key,patch in patches.items():
        obj=document.objects.get(key)
        if obj is None or patch is None or 'data' in patch:
            continue
        field,scripts=('text','scripts') if obj.kind=='text' else ('title','title_scripts')
        values=patch.get('properties',{})
        if scripts in obj.data and field in values and obj.properties.get(field)!=values[field]:
            patch['data']={k:v for k,v in obj.data.items() if k!=scripts}


def synchronize_captions(document, patches):
    """Keep the legacy axis API readable while caption objects own the edit."""
    for key, patch in tuple(patches.items()):
        obj = document.objects.get(key)
        if obj is None or patch is None or obj.kind != 'axis':
            continue
        child = caption_id(key)
        if child not in document.objects:
            continue
        values = {text: patch['properties'][axis] for axis, text in AXIS_STYLE.items()
                  if axis in patch.get('properties', {})}
        if values:
            dest = patches.setdefault(child, {}).setdefault('properties', {})
            for name, value in values.items():
                dest.setdefault(name, value)
            if 'text' in values and 'data' not in patches[child]:
                data = document.objects[child].data.copy()
                if data.pop('scripts', None):
                    patches[child]['data'] = data
    for key, patch in tuple(patches.items()):
        obj = document.objects.get(key)
        if obj is None or patch is None or obj.data.get('transform') != 'axis-label':
            continue
        axis = document.objects[obj.parent]
        values = patch.get('properties', {})
        mapped = {prop: values[text] for prop, text in AXIS_STYLE.items() if text in values}
        if mapped:
            patches.setdefault(axis.id, {}).setdefault('properties', {}).update(mapped)
        if any(c in values for c in ('x','y')) and 'data' not in patch:
            patch['data']={**obj.data,'automatic':False}
        if 'data' in patch and 'automatic' in patch['data'] and (
                patch['data']['automatic'] != obj.data.get('automatic') or 'x' in values or 'y' in values):
            data = patches.setdefault(axis.id, {}).setdefault('data',axis.data.copy())
            if patch['data']['automatic']:
                data.pop('label_xy',None)
            else:
                data['label_xy']=[values.get(c,obj.properties[c]) for c in ('x','y')]


def styled_text(text, scripts):
    """Keep unstyled text verbatim; MathText provides baseline shifts for runs."""
    if not scripts:
        return text
    result = []
    previous = 0
    for start, end, mode in scripts:
        result.append(text[previous:start].replace('$', r'\$'))
        marker = '_' if mode == 'sub' else '^'
        for i, part in enumerate(text[start:end].split('\n')):
            if i:
                result.append('\n')
            if part:
                escaped = (part.replace('\\', r'\textbackslash ').replace('{', r'\{')
                           .replace('}', r'\}').replace('$', r'\$'))
                result.append(r'${}' + marker + r'{\text{' + escaped + r'}}$')
        previous = end
    result.append(text[previous:].replace('$', r'\$'))
    return ''.join(result)


def validate_scripts(text, scripts):
    if not isinstance(scripts, list):
        raise ValueError('Некорректные индексы текста.')
    previous = 0
    for run in scripts:
        if (not isinstance(run, list) or len(run)!=3 or
                type(run[0]) is not int or type(run[1]) is not int or
                not previous <= run[0] < run[1] <= len(text) or run[2] not in ('sub', 'super')):
            raise ValueError('Некорректный диапазон подстрочного или надстрочного текста.')
        previous = run[1]
