"""Original semantic SVG icons on a 24-unit optical grid.

No font or generated image is needed. Elements are outlined paths. Small
variants increase optical stroke width; PNGs are rasterized from the same SVG
at their final physical size, so a triple bond still has three separate strokes.
"""
from pathlib import Path
import math, base64, weakref
_PHOTOS = []
INK = '#EBF1F9'
LABELS = {'select': 'Выбор / перемещение', 'erase': 'Удалить атом или связь', 'single': 'Одинарная связь · 1', 'double': 'Двойная связь · 2', 'triple': 'Тройная связь · 3', 'aromatic': 'Ароматическая связь', 'wedge': 'Клиновидная связь: к наблюдателю', 'hash': 'Штриховая клиновидная: от наблюдателя', 'benzene': 'Бензольное кольцо', 'plus': 'Увеличить заряд атома', 'minus': 'Уменьшить заряд атома', 'new': 'Очистить 2D-структуру', 'open': 'Открыть 2D-структуру', 'save': 'Сохранить структуру', 'undo': 'Отменить · Ctrl+Z', 'redo': 'Вернуть · Ctrl+Y', 'clean': 'Выровнять 2D-рисунок', 'fit': 'Вписать · F', 'zoom_in': 'Увеличить', 'zoom_out': 'Уменьшить', 'smiles': 'Импорт SMILES', 'export': 'Экспорт изображения SVG / PNG', 'from3d': 'Получить 2D из текущей 3D-геометрии', 'to3d': 'Экспорт в 3D', 'element': 'Другой элемент'}
LABELS.update(charge_numbers='Числа зарядов', charge_colors='Цвета зарядов', dipole_overlay='Вектор диполя')
LABELS.update(bond_length='Изменение связи: выбрать 2 атома', bond_angle='Изменение угла: выбрать 3 атома', dihedral='Изменение двухгранного угла: выбрать 4 атома', atom_list='Список атомов')
for n in range(3, 9):
    LABELS['ring' + str(n)] = f'{n}-членный цикл; щелчок по связи — конденсация'
for e in ('C', 'N', 'O', 'S', 'P', 'F', 'Cl', 'Br', 'H', 'B'):
    LABELS['atom_' + e] = 'Элемент ' + e
LABELS.pop('aromatic')
LABELS.update(cyclopentadiene='Циклопентадиен: 5-членный цикл с двумя двойными связями', copy='Копировать выделенный фрагмент · Ctrl+C / Ctrl+С', paste='Вставить фрагмент · Ctrl+V / Ctrl+М')
LABELS['element'] = 'Элемент или сокращённая группа: CF3, COOH, Ph…'
LABELS['radical'] = 'Радикальная точка: добавить / убрать неспаренный электрон у атома'
LABELS['chain'] = 'Рисовать алифатическую цепь · Shift — следовать за мышью'
LABELS['expand'] = 'Раскрыть сокращённые группы в выделении'
LABELS.update(move3d='Перемещение выбранных атомов', orbit3d='Вращение камеры', connect='Связать два выбранных атома', disconnect='Удалить связь между выбранными атомами', hydrogens='Достроить водороды', perceive='Связность по расстояниям', orders='Распознать порядки связей', project='Добавить геометрию в проект', calculate='Передать геометрию к расчёту', check='Проверить структуру', freeze='Зафиксировать выбранные атомы', unfreeze='Освободить выбранные атомы', component='Выбрать молекулу', all='Выбрать все атомы', side='Выбрать сторону связи', translate='Сдвинуть выбранное', rotate='Повернуть выбранное', apply='Применить', stop='Отменить подготовку', labels='Метки атомов', aromatic3d='Порядок связи 1.5 (3D)', xy='Вид XY', xz='Вид XZ', yz='Вид YZ')
LABELS.update(lasso='Лассо · Shift добавить, Ctrl вычесть', pivot='Точка вращения · щелчок по атому или холсту', join='Склеить фрагменты по атомам или связям · Tab сменить ориентацию')
LABELS['clean'] = 'Выровнять выделенное; без выделения — весь рисунок'
LABELS['fit'] = 'Вписать рисунок'
LABELS['label'] = 'Метка: элемент или сокращённая группа'
TIPS = {name: label for name, label in LABELS.items()}
TIPS['label'] = 'Метка'
TIPS.update(label='Метка (T)',select='Выбор', lasso='Лассо', pivot='Точка вращения', join='Склеить фрагменты', erase='Ластик', single='Одинарная связь (1)', double='Двойная связь (2)', triple='Тройная связь (3)', wedge='Клиновидная связь', hash='Штриховой клин', benzene='Бензол (6)', cyclopentadiene='Циклопентадиен', plus='Увеличить заряд (+)', minus='Уменьшить заряд (−)', radical='Радикальная точка (.)', new='Очистить холст (Ctrl+N)', open='Открыть файл (Ctrl+O)', save='Сохранить файл (Ctrl+S)', undo='Отменить (Ctrl+Z)', redo='Повторить (Ctrl+Y)', copy='Копировать (Ctrl+C)', paste='Вставить (Ctrl+V)', expand='Раскрыть группы', clean='Выровнять', fit='Вписать рисунок', smiles='Импорт SMILES', export='Экспорт рисунка', from3d='Импорт 3D', to3d='Экспорт в 3D', element='Группы', chain='Алифатическая цепь')
for n in range(3, 9):
    TIPS['ring' + str(n)] = f'{n}-членный цикл' + (' (5)' if n == 5 else '')
for symbol, name in {'C': 'Углерод', 'N': 'Азот', 'O': 'Кислород', 'S': 'Сера', 'P': 'Фосфор', 'F': 'Фтор', 'Cl': 'Хлор', 'Br': 'Бром', 'H': 'Водород', 'B': 'Бор'}.items():
    TIPS['atom_' + symbol] = name + (' (' + symbol + ')' if len(symbol) == 1 else '')
LABELS.update(select='Выбор', join='Склеить фрагменты', plus='Увеличить заряд', minus='Уменьшить заряд', radical='Радикальная точка', clean='Выровнять', fit='Вписать рисунок', element='Группы')
for n, name in enumerate(('Циклопропан', 'Циклобутан', 'Циклопентан', 'Циклогексан', 'Циклогептан', 'Циклооктан'), 3):
    LABELS['ring' + str(n)] = name
    TIPS['ring' + str(n)] = name + (' (5)' if n == 5 else '')
LABELS['periodic'] = 'Таблица элементов'
TIPS['periodic'] = 'Таблица элементов'
LABELS.update(surface='Поверхность', potential='Потенциал', position='Положение', energy='Энергия')
TIPS.update(surface='Поверхность', potential='Потенциал', position='Положение', energy='Энергия')
LABELS.update(save_png='Сохранить в PNG', atom_numbers='Номера атомов')
LABELS.update(settings='Параметры', result_nmr='ЯМР-спектр', result_epr='ЭПР')
LABELS.update(result_charges='Заряды и диполь', result_optimization='Результаты оптимизации', result_fields='Молекулярные изоповерхности', result_ir='ИК-спектр', result_uv='УФ-спектр')
TIPS.update({k: v for k, v in LABELS.items() if k.startswith('result_')})
LABELS.update(polymer_import='Импорт звена', polymer_rules='Правила сборки', polymer_series='Полимерный ряд', polymer_torsion='Межзвенные торсионы', polymer_mm='Молекулярная механика')
LABELS.update(photo_soc='Матрица SOC', photo_isc='ISC', photo_risc='RISC', photo_ic='Внутренняя конверсия', photo_ci='Коническое пересечение', photo_mecp='MECP', photo_gs='Оптимизация основного состояния', photo_es='Оптимизация возбуждённого состояния', photo_fluor='Флуоресценция', photo_phosp='Фосфоресценция')
LABELS.update(photo_plan='Фотофизический план', photo_states='Электронные состояния', photo_rates='Сеть переходов и кинетика', photo_tasks='Этапы исследования', photo_spectrum='Фотофизические спектры')
GLYPHS = {'C': 'M17 5H9L5 9V15L9 19H17', 'N': 'M6 19V5L18 19V5', 'O': 'M9 5H15L19 9V15L15 19H9L5 15V9Z', 'S': 'M18 5H9L5 9L8 12H16L19 15L15 19H5', 'P': 'M6 19V5H15L18 8V10L15 13H6', 'F': 'M6 19V5H19M6 12H16', 'H': 'M6 5V19M18 5V19M6 12H18', 'B': 'M6 19V5H13Q19 5 18 9Q18 12 13 12H6M13 12Q20 12 19 16Q19 19 13 19H6'}

def shapes(name, color=INK):
    if name in SETTINGS_SHAPES:return SETTINGS_SHAPES[name]
    if name in SERVER_SHAPES:return SERVER_SHAPES[name]

    def path(d, **attrs):
        return '<path d="' + d + '" ' + ' '.join((f'''{k.replace('_', '-')}="{v}"''' for k, v in attrs.items())) + '/>'

    def line(a, b):
        return path(f'M{a[0]:g} {a[1]:g}L{b[0]:g} {b[1]:g}')

    def polygon(points, **attrs):
        return '<polygon points="' + ' '.join((f'{x:.3f},{y:.3f}' for x, y in points)) + '" ' + ' '.join((f'''{k.replace('_', '-')}="{v}"''' for k, v in attrs.items())) + '/>'
    from .molecule_icon_paths import SHAPES as MOLECULE_SHAPES
    if name in MOLECULE_SHAPES:
        return MOLECULE_SHAPES[name].replace('currentColor', color)
    from .studio_icon_paths import SHAPES
    if name in SHAPES:
        return SHAPES[name].replace('currentColor', color)
    from .icon_paths import PATHS
    if name in PATHS:
        return path(PATHS[name])
    if name in ('nav_collapse','nav_expand'):
        return path('M15 6L9 12L15 18' if name=='nav_collapse' else 'M9 6L15 12L9 18')
    if name == 'nav_menu':
        return path('M4 6H20M4 12H20M4 18H20')
    if name == 'app_menu':
        return ''.join((f'<circle cx="{x}" cy="12" r="1.5" fill="{color}" stroke="none"/>' for x in (5, 12, 19)))
    if name == 'periodic':
        return path('M2 3H6V7H2ZM18 3H22V7H18ZM2 9H22V21H2ZM6 9V21M10 9V21M14 9V21M18 9V21M2 15H22')
    if name == 'label':
        return path('M4 20L12 4L20 20M7 14H17')
    if name == 'radical':
        return '<circle cx="12" cy="12" r="3.5" fill="' + color + '" stroke="none"/>'
    if name == 'expand':
        return path('M4 9V4H9M15 4H20V9M20 15V20H15M9 20H4V15M9 12L12 9L15 12L12 15Z')
    if name.startswith('atom_'):
        e = name[5:]
        if e in GLYPHS:
            return path(GLYPHS[e])
        if e == 'Cl':
            return '<g transform="translate(-1 0) scale(.78 1)">' + path(GLYPHS['C']) + '</g>' + path('M20 5V19')
        if e == 'Br':
            return '<g transform="translate(-1 0) scale(.72 1)">' + path(GLYPHS['B']) + '</g>' + path('M18 19V10M18 13L21 10H23')
    if name in ('single', 'double', 'triple', 'aromatic'):
        ys = {'single': [12], 'double': [9, 15], 'triple': [7, 12, 17], 'aromatic': [9, 15]}[name]
        return ''.join((path(f'M4 {y}H20', **{'stroke_dasharray': '2.1 2.8'} if name == 'aromatic' and y == 15 else {}) for y in ys))
    if name == 'wedge':
        return polygon([(4, 12), (20, 6), (20, 18)], fill=color, stroke='none')
    if name == 'hash':
        return ''.join((line((x, 12 - (x - 3) * 0.36), (x, 12 + (x - 3) * 0.36)) for x in (4, 8, 12, 16, 20)))
    if name.startswith('ring') or name in ('benzene', 'cyclopentadiene'):
        n = 6 if name == 'benzene' else 5 if name == 'cyclopentadiene' else int(name[4:])
        radius = 9.0
        start = -math.pi / 2 if n % 2 else -math.pi / 2 + math.pi / n
        p = [(12 + radius * math.cos(start + 2 * math.pi * i / n), 12 + radius * math.sin(start + 2 * math.pi * i / n)) for i in range(n)]
        result = polygon(p)
        if name in ('benzene', 'cyclopentadiene'):
            for i in (0, 2, 4) if name == 'benzene' else (1, 3):
                a, b = (p[i], p[(i + 1) % n])
                a = (12 + (a[0] - 12) * 0.64, 12 + (a[1] - 12) * 0.64)
                b = (12 + (b[0] - 12) * 0.64, 12 + (b[1] - 12) * 0.64)
                result += line(a, b)
        return result
    if name == 'copy':
        return path('M8 3H21V17H17M3 7H17V21H3Z')
    if name == 'paste':
        return path('M8 5H4V21H20V5H16M8 3H16V8H8ZM8 12H16M8 16H16')
    if name in ('plus', 'minus'):
        return '<circle cx="12" cy="12" r="9"/>' + path('M7 12H17' + ('M12 7V17' if name == 'plus' else ''))
    if name == 'lasso':
        return path('M7 18C0 15 2 5 9 4C19 0 25 10 19 16C14 22 6 21 7 16C8 13 12 17 10 20L8 23', **{'stroke-dasharray': '2.4 2'})
    if name == 'pivot':
        return '<circle cx="12" cy="12" r="6"/>' + path('M12 2V8M12 16V22M2 12H8M16 12H22')
    if name == 'join':
        return path('M2 5L8 9L8 15L2 19M22 5L16 9L16 15L22 19M8 12H16M10 9L13 12L10 15')
    if name == 'select':
        return path('M6 3L19 13L13 14L10 21Z', fill=color, stroke='none')
    if name == 'erase':
        return path('M4 15L13 4L21 11L14 20H9ZM9 9L17 16M13 20H21')
    if name == 'new':
        return path('M6 3H15L20 8V21H6ZM15 3V8H20M9 14H17M13 10V18')
    if name == 'open':
        return path('M3 8V5H10L12 8H21V19H3ZM3 12H21')
    if name == 'save':
        return path('M4 3H18L21 6V21H4ZM8 3V10H17V3M8 21V14H17V21')
    if name in ('undo', 'redo'):
        p = path('M4 10H13Q21 10 20 19M4 10L9 5M4 10L9 15')
        return '<g transform="translate(24 0) scale(-1 1)">' + p + '</g>' if name == 'redo' else p
    if name == 'clean':
        return path('M4 20L17 7M14 4L20 10M5 3V9M2 6H8M18 15V21M15 18H21')
    if name == 'fit':
        return path('M3 9V3H9M15 3H21V9M21 15V21H15M9 21H3V15M8 12H16M12 8V16')
    if name in ('zoom_in', 'zoom_out'):
        return '<circle cx="10" cy="10" r="6"/>' + path('M15 15L21 21M7 10H13' + ('M10 7V13' if name == 'zoom_in' else ''))
    if name == 'smiles':
        return path('M8 4L3 12L8 20M16 4L21 12L16 20M14 6L10 18')
    if name == 'export':
        return path('M5 13V21H21V13M12 16V3M7 8L12 3L17 8')
    if name in ('from3d', 'to3d'):
        p = path('M3 15L8 12L13 15V21L8 23L3 20ZM8 12V18M3 15L8 18L13 15M8 18V23M5 4H21M17 1L21 4L17 7')
        return '<g transform="translate(24 24) rotate(180)">' + p + '</g>' if name == 'from3d' else p
    if name == 'element':
        return path('M6 20V4H13Q20 4 19 9Q19 13 13 13H6M12 13L20 20')
    if name == 'chain':
        return path('M2 16L6 9L10 16L14 9L18 16L22 9')
    raise KeyError(name)

def svg(name, size=24, color=INK):
    if name.startswith('studio_atom_') and 12<=size<=768:
        from geometry_editor.element_names import ELEMENT_NAMES
        symbol=name.removeprefix('studio_atom_')
        if symbol in ELEMENT_NAMES:
            return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24">'
                    f'<rect x="2" y="2" width="20" height="20" rx="4" fill="none" stroke="{color}" stroke-width="1.5"/>'
                    f'<text x="12" y="16" text-anchor="middle" fill="{color}" font-family="sans-serif" font-size="12" font-weight="600">{symbol}</text></svg>')
    if name not in LABELS or not 12 <= size <= 768:
        raise ValueError('Неизвестная пиктограмма или размер.')
    stroke = 1.7 if name.startswith('settings_') else 1.9 if name.startswith('mol_') else 1.7 if name.startswith('studio_') else 2.0 if size <= 16 else 1.75
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="{size}" height="{size}"><g fill="none" stroke="{color}" stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">' + shapes(name, color) + '</g></svg>'

def png(name, size=24, color=INK):
    import cairosvg
    return cairosvg.svg2png(bytestring=svg(name, size, color).encode(), output_width=size, output_height=size)

def build(folder):
    import json
    from PIL import Image, ImageDraw, ImageFont
    import io
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for name in LABELS:
        (folder / (name + '.svg')).write_text(svg(name), encoding='utf8')
        for size in (16, 20, 24, 32, 48, 64, 96):
            dest = folder / str(size)
            dest.mkdir(exist_ok=True)
            (dest / (name + '.png')).write_bytes(png(name, size))
        manifest[name] = {'label': LABELS[name], 'svg': name + '.svg', 'sizes': [16, 20, 24, 32, 48, 64, 96]}
    (folder / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    try:
        font = ImageFont.truetype('DejaVuSans.ttf', 12)
    except OSError:
        font = ImageFont.load_default()
    cols = 8
    cellw = 150
    cellh = 106
    rows = math.ceil(len(LABELS) / cols)
    sheet = Image.new('RGB', (cols * cellw, rows * cellh + 40), '#151A22')
    d = ImageDraw.Draw(sheet)
    d.text((12, 10), 'FGLab · icons at 16 / 20 / 24 physical pixels', font=font, fill=INK)
    for i, name in enumerate(LABELS):
        x = i % cols * cellw
        y = i // cols * cellh + 40
        d.rounded_rectangle((x + 4, y + 3, x + cellw - 4, y + cellh - 4), radius=6, fill='#1D2430')
        d.text((x + 10, y + 10), name, font=font, fill=INK)
        for size, offset in ((16, 14), (20, 53), (24, 98)):
            icon = Image.open(io.BytesIO(png(name, size))).convert('RGBA')
            sheet.paste(icon, (x + offset, y + 45 + (32 - size) // 2), icon)
    sheet.save(folder / 'contact-sheet.png')
    return manifest
LABELS.update(nav_collapse='Свернуть', nav_expand='Развернуть', nav_menu='Рабочие режимы', app_menu='Проект и приложение')
from .studio_icon_paths import SHAPES as _STUDIO_SHAPES
LABELS.update({name: name.removeprefix('studio_') for name in _STUDIO_SHAPES})
from .molecule_icon_paths import SHAPES as _MOLECULE_SHAPES
LABELS.update({name: name.removeprefix('mol_') for name in _MOLECULE_SHAPES})

from .settings_icon_paths import SHAPES as SETTINGS_SHAPES
LABELS.update({name: name.removeprefix('settings_') for name in SETTINGS_SHAPES})

from .server_icon_paths import SHAPES as SERVER_SHAPES
LABELS.update({name: name.removeprefix("server_") for name in SERVER_SHAPES})
