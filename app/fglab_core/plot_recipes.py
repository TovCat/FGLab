"""Portable data-free recipes and recoverable folder runs."""
import csv
from dataclasses import asdict, replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from threading import Event

import numpy as np

from .export_render import atomic_image
from .plot_analysis import AnalysisOperation, METHODS, checkpoint, output_labels
from .plot_formula import recalculate_derived, topology
from .plot_table_export import export_table
from .plot_table_import import ImportOptions, read_source
from .plot_workbook import Column, Workbook, check_size, new_id

FORMAT = 'FGLab-AnalysisRecipe'
RUN_FORMAT = 'FGLab-BatchRun'
MAX_STEPS = 64
MAX_FILES = 1000
EXTENSIONS = {'.csv', '.tsv', '.txt', '.xlsx'}
OP_FIELDS = ('method','version','low','high','window','degree','start','stop')


def read_json(path, limit=4*1024**2):
    with Path(path).open('rb') as stream:
        raw = stream.read(limit+1)
    if len(raw)>limit:
        raise ValueError('Файл настроек или журнала слишком большой.')
    try:
        value = json.loads(raw)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ValueError('Не удалось прочитать JSON.') from exc
    if not isinstance(value,dict):
        raise ValueError('Ожидается объект JSON.')
    return value


def write_json(path, data):
    def write(tmp):
        Path(tmp).write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
    atomic_image(Path(path),write,Event())


def make_recipe(sheet, operations, selected=None):
    local = tuple(op for op in operations if op.sheet_id==sheet.id)
    by_output = {key:op for op in local for key in op.outputs}
    ordered = tuple(dict.fromkeys(by_output[key].id for key,_ in topology(sheet,local) if key in by_output))
    owners = {op.id:op for op in local}
    needed = set(ordered if selected is None else (selected,))
    for ident in reversed(ordered):
        if ident in needed:
            needed.update(by_output[k].id for k in owners[ident].inputs if k in by_output)
    steps, results = [], {}
    def selector(key):
        if key in results:
            step, output = results[key]
            return {'step':step,'output':output}
        col = sheet.column(key)
        if col.derived or col.cell_formulas:
            raise ValueError(f'Вход «{col.name}» зависит от формулы листа. Для рецепта нужен входной столбец данных.')
        # File headers can differ from display titles edited in a linked sheet.
        name = (sheet.source.headers[sheet.source.columns.index(key)]
                if sheet.source and key in sheet.source.columns else col.name)
        return {'header':name}
    for ident in ordered:
        if ident not in needed:
            continue
        op = owners[ident]
        fields = {name:getattr(op,name) for name in OP_FIELDS}
        fields.update(x=selector(op.x_id),y=selector(op.y_id),
                      options={k:selector(v) if k.endswith('_id') and v else v for k,v in op.options})
        results.update((key,(len(steps),index)) for index,key in enumerate(op.outputs))
        steps.append(fields)
    options = sheet.source.options if sheet.source else ImportOptions()
    recipe = {'format':FORMAT,'version':1,'import':asdict(options),'steps':steps}
    validate_recipe(recipe)
    return recipe


def validate_recipe(recipe):
    if (not isinstance(recipe,dict) or set(recipe)!={'format','version','import','steps'} or
            recipe['format']!=FORMAT or type(recipe['version']) is not int or recipe['version']!=1 or
            not isinstance(recipe['steps'],list) or not 1<=len(recipe['steps'])<=MAX_STEPS or
            not isinstance(recipe['import'],dict)):
        raise ValueError('Некорректный рецепт или версия. Допустимо 1–64 операции.')
    try:
        options = ImportOptions(**recipe['import'])
        specs = instantiate(recipe['steps'],None)
    except (TypeError, KeyError, IndexError) as exc:
        raise ValueError('Некорректная структура рецепта.') from exc
    return options, specs


def instantiate(steps, sheet, y_override=None):
    outputs, result = [], []
    sid = sheet.id if sheet else new_id()
    names = {}
    if sheet:
        for col in sheet.columns:
            names.setdefault(col.name,[]).append(col.id)
        if sheet.source:
            for header, ident in zip(sheet.source.headers,sheet.source.columns):
                if ident not in names.setdefault(header,[]):
                    names[header].append(ident)
    placeholders = {}

    def resolve(ref):
        if not isinstance(ref,dict):
            raise ValueError('Некорректная ссылка на столбец.')
        if set(ref)=={'step','output'}:
            i,j = ref['step'],ref['output']
            if type(i) is int and type(j) is int and 0<=i<len(outputs) and 0<=j<len(outputs[i]):
                return outputs[i][j]
            raise ValueError('Ссылка должна указывать на выход предыдущего шага.')
        if set(ref)!={'header'} or not isinstance(ref['header'],str) or not 1<=len(ref['header'])<=1024:
            raise ValueError('Некорректный заголовок столбца в рецепте.')
        name = ref['header']
        if not sheet:
            if name not in placeholders:
                placeholders[name] = new_id()
            return placeholders[name]
        keys = names.get(name,())
        if len(keys)!=1:
            raise ValueError(f'Ожидался один столбец «{name}», найдено: {len(keys)}.')
        return keys[0]

    for i, step in enumerate(steps):
        if not isinstance(step,dict) or set(step)!={*OP_FIELDS,'x','y','options'} or not isinstance(step['options'],dict):
            raise ValueError(f'Некорректный шаг рецепта {i+1}.')
        method = step['method']
        if not isinstance(method,str) or method not in METHODS:
            raise ValueError(f'Неизвестный метод в шаге {i+1}.')
        x_id = resolve(step['x'])
        y_id = y_override if y_override and step['y']==steps[0]['y'] else resolve(step['y'])
        parameters = {k:resolve(v) if k.endswith('_id') and v is not None else v
                      for k,v in step['options'].items()}
        keys = tuple(new_id() for _ in output_labels(method,parameters))
        result.append(AnalysisOperation(sheet_id=sid,x_id=x_id,y_id=y_id,outputs=keys,options=parameters,
                                       **{k:step[k] for k in OP_FIELDS}))
        outputs.append(keys)
    return tuple(result)


def attach_recipe(sheet, recipe, cancel=None, targets=()):
    validate_recipe(recipe)
    operations = tuple(op for target in targets or (None,) for op in instantiate(recipe['steps'],sheet,target))
    columns = list(sheet.columns)
    check_size(sheet.rows,len(columns)+sum(len(op.outputs) for op in operations))
    names = {c.id:c.name for c in columns}
    for index,op in enumerate(operations,1):
        checkpoint(cancel)
        for key,label in zip(op.outputs,output_labels(op.method,op.options)):
            name = f'{index:02d} · {names[op.y_id]} · {label}'[:1024]
            names[key] = name
            columns.append(Column(name,np.full(sheet.rows,np.nan),id=key,role='X' if key==op.output_x else 'Y',analysis_id=op.id))
    return replace(sheet,columns=tuple(columns)), operations


def prepare_recipe(session, sheet, recipe, cancel, targets=()):
    draft, ops = attach_recipe(sheet,recipe,cancel,targets)
    from .plot_analysis import MAX_OPERATIONS
    operations = session.workbook.operations+ops
    if len(operations)>MAX_OPERATIONS:
        raise ValueError('Лимит операций анализа в проекте.')
    return session.prepare_sheet(draft,cancel,operations=operations)


def project_report(book):
    return {'format':'FGLab-AnalysisProjectReport','version':1,'project':book.id,
            'worksheets':[{'id':s.id,'name':s.name,'rows':s.rows,'source':asdict(s.source) if s.source else None,
                           'masks':s.masks,'columns':[{'id':c.id,'name':c.name,'unit':c.units,
                              'formula':c.formula,'cell_formulas':c.cell_formulas,'analysis':c.analysis_id} for c in s.columns]}
                          for s in book.worksheets],
            'operations':[asdict(op) for op in book.operations],
            'bindings':[asdict(b) for b in book.bindings]}


def batch_files(folder):
    files = sorted((p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS
                   and not p.name.startswith(('.', '~$'))),key=lambda p:(p.name.casefold(),p.name))
    if not 1<=len(files)<=MAX_FILES:
        raise ValueError('В папке должно быть от 1 до 1000 файлов CSV, TSV, TXT или XLSX.')
    return files


def retry_files(report):
    if (report.get('format')!=RUN_FORMAT or report.get('version')!=1 or
            not isinstance(report.get('files'),list) or len(report['files'])>MAX_FILES):
        raise ValueError('Выберите журнал пакетного запуска.')
    validate_recipe(report.get('recipe'))
    files = []
    for row in report['files']:
        if not isinstance(row,dict) or row.get('status') not in ('ok','error','pending'):
            raise ValueError('Некорректная запись журнала.')
        if row['status']!='ok':
            value = row.get('file')
            if not isinstance(value,str) or not Path(value).is_absolute() or Path(value).suffix.lower() not in EXTENSIONS:
                raise ValueError('Некорректный путь в журнале.')
            files.append(Path(value))
    if not files:
        raise ValueError('В журнале нет файлов для повторного запуска.')
    return files


def render_result(path, sheet, op):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from .plot_export import RENDER_LOCK

    x,y = sheet.column(op.output_x),sheet.column(op.outputs[0])
    with RENDER_LOCK:
        fig = Figure(figsize=(7,4),dpi=120,layout='constrained')
        FigureCanvasAgg(fig)
        ax = fig.add_subplot()
        ax.plot(x.values,y.values,marker='o' if op.method=='peaks' else None)
        ax.set(xlabel=f'{x.name} [{x.units}]' if x.units else x.name,
               ylabel=y.units or 'Y',title=METHODS[op.method])
        fig.savefig(path,format='png')


def run_batch(recipe, files, output_parent, cancel, *, graphs=True):
    from zipfile import BadZipFile
    options,_ = validate_recipe(recipe)
    files = tuple(Path(p).resolve() for p in files)
    if not 1<=len(files)<=MAX_FILES or len(set(files))!=len(files):
        raise ValueError('Некорректный список входных файлов.')
    checkpoint(cancel)
    folder = Path(mkdtemp(prefix='PlotStudio-batch-',dir=output_parent))
    rows = [{'file':str(p),'status':'pending'} for p in files]
    report = {'format':RUN_FORMAT,'version':1,'recipe':recipe,'files':rows,'graphs':bool(graphs)}

    def journal():
        write_json(folder/'run.json',{**report,'files':[
            {k:v for k,v in row.items() if k!='operations'} for row in rows]})

    def summary_file():
        def save_summary(temp):
            with Path(temp).open('w',encoding='utf-8-sig',newline='') as stream:
                writer = csv.writer(stream)
                writer.writerow(('File','Status','Step','Method','Metric','Value','Message'))
                for entry in rows:
                    file = entry['file']
                    for step,op in enumerate(entry.get('operations',()),1):
                        summary = op['summary']
                        values = [('N',summary['n']),*summary['metrics']]
                        values += [(k,summary[k]) for k in ('area','r2','rmse') if summary[k] is not None]
                        values += [(f'c{i}',v) for i,v in enumerate(summary['coefficients'])]
                        writer.writerows((file,'ok',step,op['method'],k,v,'') for k,v in values)
                    if not entry.get('operations'):
                        writer.writerow((file,entry['status'],'','','','',entry.get('error','')))
        atomic_image(folder/'summary.csv',save_summary,Event())

    journal()
    for index,(path,row) in enumerate(zip(files,rows),1):
        if cancel.is_set():
            break
        try:
            sheet = read_source(path,options,cancel)
            draft, ops = attach_recipe(sheet,recipe,cancel)
            result, revised = recalculate_derived(draft,operations=ops,cancel=cancel)
            with TemporaryDirectory(dir=folder,prefix='.dataset-') as stage:
                staging = Path(stage)/'result'
                staging.mkdir()
                export_table(staging/'data.csv',result,tuple(c.id for c in result.columns),',',cancel)
                if graphs:
                    for i,op in enumerate(revised,1):
                        checkpoint(cancel)
                        render_result(staging/f'{i:02d}.png',result,op)
                checkpoint(cancel)
                name = f'{index:04d}'
                details = project_report(Workbook(worksheets=(result,),operations=revised))
                write_json(staging/'analysis.json',details)
                checkpoint(cancel)
                staging.rename(folder/name)
            row.update(status='ok',output=name,sha256=sheet.source.sha256,
                       operations=[asdict(op) for op in revised])
        except InterruptedError:
            if not cancel.is_set():
                raise
            break
        except (ValueError,TypeError,KeyError,OSError,BadZipFile,MemoryError) as exc:
            row.update(status='error',error=str(exc))
        journal()
    summary_file()
    return folder, rows
