"""Versioned Worksheet + legacy plot project container."""
from dataclasses import asdict, dataclass, replace
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import zipfile

import numpy as np

from .export_render import atomic_image
from .geometry_memory import require_memory
from .plot_codec import check_npy, members, read_json, read_document, reconstruct, write_snapshot, MAX_ARCHIVE, MAX_MANIFEST, MAX_MEMBERS
from .plot_analysis import AnalysisOperation, MAX_OPERATIONS
from .plot_formula import recalculate_derived
from .plot_workbook import (Column, DataBinding, Workbook, Worksheet, MAX_COLUMNS,
                            MAX_ROWS, MAX_SHEETS, check_size, valid_id)
from .plot_worksheet_session import GraphDocument, ProjectData, MAX_GRAPHS, PreparedXY, xy_display

FORMAT = 'FGLab-PlotProject'


def array_digest(array):
    return hashlib.sha256(memoryview(np.ascontiguousarray(array)).cast('B')).hexdigest()


def snapshot_arrays(snapshot):
    """Only serialize arrays reachable from the current graph."""
    manifest, arrays = snapshot
    used = set()
    todo = [manifest['objects']]
    while todo:
        value = todo.pop()
        if isinstance(value, dict):
            if 'array' in value and isinstance(value['array'], str) and value['array'] in arrays:
                used.add(value['array'])
            todo.extend(value.values())
        elif isinstance(value, (list, tuple)):
            todo.extend(value)
    return manifest, {key: value for key, value in arrays.items() if key in used}


@dataclass(frozen=True)
class GraphSnapshot:
    id: str
    name: str
    plot: tuple


def owned_context(path,context):
    if context:
        root,ident=context
        root=Path(root).resolve()
        if Path(path).resolve().is_relative_to(root/'inputs'):
            return root,ident
    return None

def save_project(graphs, book, path, active, active_page, active_sheet, cancel=None, *, workspace=(), project_context=None):
    context=owned_context(path,project_context)
    event = cancel or Event()

    def write(temporary):
        version=4 if any(c.cell_formulas for sheet in book.worksheets for c in sheet.columns) else 3
        if (any(s.source or s.masks for s in book.worksheets) or any(b.roi for b in book.bindings) or
                any(op.start is not None or op.stop is not None for op in book.operations)):
            version = 5
        version = max(version, max((op.version+4 for op in book.operations if op.version>=2),default=version))
        if book.layouts:
            version=max(version,8)
        if any(sh.sample_name for sh in book.worksheets) or any(op.method in ('spectral_axis','anchor_background') for op in book.operations):version=9
        manifest = dict(format=FORMAT, version=version, id=book.id, name=book.name,
                        revision=book.revision, active_graph=active, active_page=active_page,
                        active_sheet=active_sheet, graphs=[], worksheets=[],
                        bindings=[asdict(binding) for binding in book.bindings],
                        operations=[asdict(op) for op in book.operations])
        if book.origin:manifest['fglab_origin']=book.origin
        if version>=8:
            manifest['layouts']=[asdict(item) for item in book.layouts]
        if version < 6:
            for op in manifest['operations']:
                del op['options']
                del op['summary']['metrics']
        if version < 5:
            for b in manifest['bindings']:
                del b['roi']
            for op in manifest['operations']:
                del op['start'], op['stop']
        if workspace:manifest['workspace']=workspace
        with TemporaryDirectory(dir=Path(path).parent) as directory, zipfile.ZipFile(
                temporary, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            total = 0
            for snapshot in graphs:
                if event.is_set():
                    return
                graph = Path(directory) / 'graph.fplot'
                write_snapshot(snapshot_arrays(snapshot.plot), graph, event)
                if event.is_set():
                    return
                with zipfile.ZipFile(graph) as nested:
                    total += sum(info.file_size for info in nested.infolist())
                if total > MAX_ARCHIVE:
                    raise ValueError('Графики превышают лимит проекта.')
                with graph.open('rb') as stream:
                    graph_hash = hashlib.file_digest(stream, 'sha256').hexdigest()
                manifest['graphs'].append(dict(id=snapshot.id, name=snapshot.name, sha256=graph_hash))
                archive.write(graph, f'plots/{snapshot.id}.fplot', compress_type=zipfile.ZIP_STORED)
            for sheet in book.worksheets:
                table = dict(id=sheet.id, name=sheet.name, rows=sheet.rows, columns=[])
                if sheet.sample_name:table.update(sample_name=sheet.sample_name,samples=sheet.samples)
                if sheet.masks:table['masks']=sheet.masks
                if sheet.source:
                    table['source']=asdict(sheet.source)
                    if context:
                        root,ident=context
                        local=Path(sheet.source.path).resolve()
                        if local.is_relative_to(root):
                            table['fglab_source']=[ident,local.relative_to(root).as_posix()]
                for column in sheet.columns:
                    if event.is_set():
                        return
                    array = np.asarray(column.values, dtype='<f8')
                    table['columns'].append(dict(id=column.id, name=column.name, role=column.role,
                        units=column.units, dtype=array.dtype.str, source_file=column.source_file,
                        source_column=column.source_column, sha256=array_digest(array), formula=column.formula,
                        analysis_id=column.analysis_id))
                    if column.cell_formulas:table['columns'][-1]['cell_formulas']=column.cell_formulas
                    with archive.open(f'tables/{column.id}.npy', 'w') as stream:
                        np.save(stream, array, allow_pickle=False)
                manifest['worksheets'].append(table)
            raw = json.dumps(manifest, ensure_ascii=False, allow_nan=False, sort_keys=True).encode('utf-8')
            if len(raw) > MAX_MANIFEST or len(archive.infolist()) + 1 > MAX_MEMBERS:
                raise ValueError('Метаданные проекта превышают лимит.')
            if total + len(raw) + sum(i.file_size for i in archive.infolist()
                                     if i.filename.startswith('tables/')) > MAX_ARCHIVE:
                raise ValueError('Проект превышает лимит 512 МиБ.')
            archive.writestr('manifest.json', raw)
    atomic_image(path, write, event)


def load_graph(raw, budget):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        document, size = read_document(archive, budget)
    return reconstruct(document), size


def load_project(path, cancel=None, *, project_context=None):
    event = cancel or Event()
    opened = []
    try:
        result = _load_project(path, event, opened, owned_context(path,project_context))
        if result is not None:
            opened.clear()
        return result
    except InterruptedError:
        if event.is_set():
            return None
        raise
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError, EOFError,
            RecursionError, zipfile.BadZipFile) as exc:
        raise ValueError('Некорректная структура проекта.') from exc
    finally:
        for adapter in opened:
            adapter.close()


def _load_project(path, event, opened, context=None):
    with zipfile.ZipFile(path) as archive:
        names = members(archive)
        manifest = read_json(archive, 'manifest.json')
        version = manifest.get('version')
        if manifest.get('format') != FORMAT or type(version) is not int or version not in (1, 2, 3, 4, 5, 6, 7, 8, 9):
            raise ValueError('Неподдерживаемая версия проекта.')
        revision = manifest['revision']
        active_page = manifest['active_page']
        active_sheet = manifest['active_sheet']
        if type(revision) is not int or revision < 0 or active_page not in ('graph', 'table'):
            raise ValueError('Некорректное состояние проекта.')
        if not isinstance(manifest['bindings'], list) or len(manifest['bindings']) > MAX_MEMBERS:
            raise ValueError('Недопустимое число связей.')
        if not isinstance(manifest['worksheets'], list) or len(manifest['worksheets']) > MAX_SHEETS:
            raise ValueError('Недопустимое число листов.')

        if version == 1:
            from .plot_workbook import new_id
            active = new_id()
            graph_records = [(active, 'График 1', 'graph.fplot', manifest['graph_sha256'])]
        else:
            active = manifest['active_graph']
            records = manifest['graphs']
            if not isinstance(records, list) or not 1 <= len(records) <= MAX_GRAPHS:
                raise ValueError('Недопустимое число графиков.')
            graph_records = [(r['id'], r['name'], f"plots/{r['id']}.fplot", r['sha256']) for r in records]
            keys = {row[0] for row in graph_records}
            if len(keys) != len(graph_records) or not all(valid_id(key) for key in keys) or active not in keys:
                raise ValueError('Дубликат ID или отсутствующий активный график.')

        records = manifest['operations'] if version >= 3 else []
        if not isinstance(records, list) or len(records) > MAX_OPERATIONS:
            raise ValueError('Некорректный список операций анализа.')
        if version < 5 and any('start' in r or 'stop' in r for r in records):
            raise ValueError('Диапазоны строк анализа доступны в проекте v5.')
        if version < 6 and any(r.get('version') == 2 or r.get('options') or
                              (r.get('summary') or {}).get('metrics') for r in records):
            raise ValueError('Расширенные операции анализа требуют проекта v6.')
        if version < 7 and any(r.get('version') == 3 for r in records):
            raise ValueError('Операции 0.8 требуют проекта v7.')
        if version<8 and (manifest.get('layouts') or any(r.get('version')==4 for r in records)):
            raise ValueError('Макеты проекта и новые диагностики требуют формата v8.')
        if version<9 and any(r.get('method') in ('spectral_axis','anchor_background') for r in records):
            raise ValueError('Спектральная ось и фон по опорным участкам требуют формата v9.')
        from .plot_layout import SavedLayout
        layout_records=manifest.get('layouts',())
        if not isinstance(layout_records,(list,tuple)) or len(layout_records)>24:
            raise ValueError('Некорректный список макетов.')
        layouts=tuple(SavedLayout(**row) for row in layout_records)
        operations = tuple(AnalysisOperation(**record) for record in records)
        if len({op.id for op in operations}) != len(operations) or any(op.summary is None for op in operations):
            raise ValueError('Дубликат или незавершённая операция анализа.')
        verified_ops, cached_sheets = {}, {}
        expected = {'manifest.json', *(row[2] for row in graph_records)}
        worksheets = []
        for table in manifest['worksheets']:
            rows = table['rows']
            if type(rows) is not int or not 0 <= rows <= MAX_ROWS or not 1 <= len(table['columns']) <= MAX_COLUMNS:
                raise ValueError('Некорректный размер листа.')
            check_size(rows, len(table['columns']))
            columns = []
            for record in table['columns']:
                if event.is_set():
                    return None
                info = dict(record)
                if 'cell_errors' in info:
                    raise ValueError('Диагностика формул вычисляется при открытии.')
                key = info['id']
                digest = info.pop('sha256')
                if not valid_id(key) or info.pop('dtype') != '<f8':
                    raise ValueError('Некорректный ID или тип столбца.')
                if version < 4 and 'cell_formulas' in info:
                    raise ValueError('Формулы ячеек доступны в проекте v4.')
                if version < 3 and 'analysis_id' in info:
                    raise ValueError('Столбцы анализа доступны в проекте v3.')
                if version == 1 and 'formula' in info:
                    raise ValueError('Формулы доступны в проекте v2.')
                name = f'tables/{key}.npy'
                if name in expected:
                    raise ValueError('Повторяющийся ID столбца.')
                check_npy(archive, name, [rows], '<f8')
                array = np.load(io.BytesIO(archive.read(name)), allow_pickle=False)
                if digest != array_digest(array):
                    raise ValueError('Контрольная сумма столбца не совпала.')
                array.setflags(write=False)
                columns.append(Column(values=array, **info))
                expected.add(name)
            from .plot_table_import import LinkedSource
            if version < 5 and ('source' in table or 'masks' in table):
                raise ValueError('Источники и маски доступны в проекте v5.')
            source = LinkedSource(**table['source']) if 'source' in table else None
            ref=table.get('fglab_source')
            if source and context and isinstance(ref,list) and len(ref)==2 and ref[0]==context[1]:
                from pathlib import PurePosixPath,PureWindowsPath
                rel=ref[1]
                if not isinstance(rel,str) or not rel or len(rel)>4096 or '\x00' in rel or chr(92) in rel or ':' in rel or '..' in PurePosixPath(rel).parts or PureWindowsPath(rel).drive or PurePosixPath(rel).is_absolute():
                    raise ValueError('Недопустимый путь источника в проекте.')
                candidate=(context[0]/rel).resolve()
                if not candidate.is_relative_to(context[0]):raise ValueError('Источник за пределами проекта.')
                source=replace(source,path=str(candidate))
            if version<9 and ('sample_name' in table or 'samples' in table):raise ValueError('Идентификаторы требуют версии 9.')
            sheet = Worksheet(table['name'], tuple(columns), table['id'], table.get('masks', ()), source,table.get('sample_name',''),table.get('samples',()))
            cached_sheets[sheet.id] = sheet
            calculated, results = recalculate_derived(sheet, operations=operations, verify=True, cancel=event)
            worksheets.append(calculated)
            verified_ops.update((op.id, op) for op in results)
        if set(verified_ops) != {op.id for op in operations}:
            raise ValueError('Исходный лист операции анализа отсутствует.')
        if expected != names:
            raise ValueError('Набор файлов проекта не совпадает с манифестом.')

        budget = MAX_ARCHIVE - sum(i.file_size for i in archive.infolist() if not i.filename.endswith('.fplot'))
        graphs = []
        for key, name, entry, digest in graph_records:
            if event.is_set():
                return None
            raw = archive.read(entry)
            if digest != hashlib.sha256(raw).hexdigest():
                raise ValueError('Контрольная сумма графика не совпала.')
            adapter, size = load_graph(raw, budget)
            budget -= size
            opened.append(adapter)
            graphs.append(GraphDocument(name, adapter, key))
        graphs = tuple(graphs)

    bindings = []
    for row in manifest['bindings']:
        info = dict(row)
        if version < 5 and 'roi' in info:
            raise ValueError('Сохранённые области доступны в проекте v5.')
        if version == 1:
            page = graphs[0].document.objects.get(info.pop('document_id'))
            if page is None or page.kind != 'page':
                raise ValueError('Некорректная ссылка на страницу проекта v1.')
            info['graph_id'] = active
        bindings.append(DataBinding(**info))
    book = Workbook(manifest['name'], tuple(worksheets), tuple(bindings), manifest['id'], revision,
                    operations=tuple(verified_ops[op.id] for op in operations),layouts=layouts,origin=manifest.get('fglab_origin',''))
    if active_sheet is not None:
        book.sheet(active_sheet)
    elif worksheets:
        raise ValueError('Активный лист отсутствует.')

    by_id = {g.id: g for g in graphs}
    for binding in bindings:
        if event.is_set():
            return None
        graph = by_id[binding.graph_id]
        d = graph.document
        curve = d.objects[binding.curve_id]
        layer = d.objects[d.parent_layer(curve)]
        if curve.kind not in ('line', 'scatter') or layer.kind != 'layer' or d.objects[layer.parent].kind != 'page':
            raise ValueError('Некорректная ссылка на кривую.')
        sheet = book.sheet(binding.worksheet_id)
        cached = cached_sheets[binding.worksheet_id]
        x, y = binding.xy(cached)
        expected_data = {'x': x, 'y': y} if curve.kind == 'line' else {'offsets': np.column_stack((x, y))}
        for key, value in expected_data.items():
            actual = d.values(curve.data[key])
            if np.ma.isMaskedArray(actual) or actual.shape != value.shape or actual.dtype.kind != 'f' or actual.dtype.itemsize != 8:
                raise ValueError('Некорректный массив связанной кривой.')
            if not np.array_equal(actual, value, equal_nan=True):
                raise ValueError('Данные графика не совпадают с исходным Worksheet.')
        if any(a.values is not b.values for a, b in zip(binding.columns(cached), binding.columns(sheet))):
            curve.data.update(PreparedXY.create(*binding.xy(sheet),curve.kind).register(d,curve.kind))
            graph.adapter.update_xy_data(curve)
        elif curve.kind=='line':
            display=xy_display(x,y)
            if display is not None:
                d.display_arrays[(curve.data['x']['array'],curve.data['y']['array'])]=display
                graph.adapter.set_linked_line(graph.adapter.artists[curve.id],curve)
    for graph in graphs:
        graph.document.checkpoint()
    workspace=manifest.get('workspace',[])
    keys={('graph',g.id) for g in graphs}|{('table',s.id) for s in book.worksheets}
    valid=[]
    if isinstance(workspace,list) and len(workspace)<=len(keys):
        for item in workspace:
            if not isinstance(item,list) or len(item)!=4:
                continue
            kind,key,rect,state=item
            if (isinstance(kind,str) and isinstance(key,str) and (kind,key) in keys and
                    isinstance(rect,list) and len(rect)==4 and all(type(n) is int and abs(n)<=100_000 for n in rect)
                    and min(rect[2:])>=100 and state in ('normal','hidden','maximized','minimized')):
                valid.append((kind,key,tuple(rect),state))
                keys.remove((kind,key))
    return ProjectData(graphs,book,active,active_page,active_sheet,tuple(valid))
