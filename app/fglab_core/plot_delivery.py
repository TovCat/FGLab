"""Conflict-free delivery of graph, worksheet and portable project snapshots."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from zipfile import ZIP_DEFLATED, ZipFile

from .export_render import atomic_image
from .plot_analysis import checkpoint
from .plot_layout import detached
from .plot_project import save_project
from .plot_recipes import make_recipe,write_json
from .plot_table_export import export_table,export_xlsx

MAX_SOURCES_BYTES = 512 * 1024**2


def batch_exports(parent, graphs, sheets, options, extension, cancel, *, table_extension='csv'):
    """Each run has its own folder. Completed items remain available on failure."""
    if extension not in ('svg','pdf','png','tiff') or table_extension not in ('csv','xlsx') or not (graphs or sheets):
        raise ValueError('Выберите объекты и формат рисунка.')
    folder = Path(mkdtemp(prefix='Plot-Studio-',dir=parent))
    entries = []
    for i, graph in enumerate(graphs,1):
        entries.append(dict(file=f'graph-{i:03}.{extension}',name=graph.name,status='ожидает',id=graph.id))
    for i, sheet in enumerate(sheets,1):
        entries.append(dict(file=f'worksheet-{i:03}.{table_extension}',name=sheet.name,status='ожидает',id=sheet.id))
    try:
        for item, entry in zip((*graphs,*sheets),entries):
            checkpoint(cancel)
            path = folder/entry['file']
            try:
                if path.suffix=='.csv':
                    export_table(path,item,tuple(c.id for c in item.columns),',',cancel,include_metadata=True)
                elif path.suffix=='.xlsx':
                    export_xlsx(path,item,tuple(c.id for c in item.columns),None,cancel)
                else:
                    from .plot_export import PlotModel
                    adapter = detached(item.plot)
                    try:
                        model = PlotModel(adapter.figure)
                    finally:
                        adapter.close()
                    atomic_image(path,lambda target:model.save(target,model.state,publication=options),cancel)
                checkpoint(cancel)
                entry['status'] = 'готово'
            except (OSError,ValueError,MemoryError) as error:
                entry.update(status='ошибка',error=str(error))
    except InterruptedError:
        for entry in entries:
            if entry['status']=='ожидает':
                entry['status']='отменено'
        raise
    finally:
        from dataclasses import asdict
        write_json(folder/'exports.json',dict(format='FGLab-ExportRun',version=1,settings=asdict(options),files=entries))
    return folder


def _copy_hashed(source, target, cancel, limit):
    size = 0
    digest = hashlib.sha256()
    while True:
        checkpoint(cancel)
        chunk = source.read(1024*1024)
        if not chunk:
            return size,digest.hexdigest()
        size += len(chunk)
        if size>limit:
            raise ValueError('Файлы превышают лимит архива передачи.')
        digest.update(chunk)
        target.write(chunk)


def transfer_archive(path, graphs, book, active, page, sheet, workspace, embed_sources, cancel):
    path = Path(path)
    def write(temporary):
        def add_json(archive,name,data,hashes):
            raw = json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False).encode('utf8')
            archive.writestr(name,raw)
            hashes[name] = hashlib.sha256(raw).hexdigest()
            return len(raw)

        with TemporaryDirectory(dir=path.parent) as staging:
            native = Path(staging)/'project.fplotproj'
            save_project(graphs,book,native,active,page,sheet,cancel,workspace=workspace)
            checkpoint(cancel)
            links,files = [],{}
            with ZipFile(temporary,'w',compression=ZIP_DEFLATED) as archive:
                with native.open('rb') as source, archive.open('project.fplotproj','w') as destination:
                    size,files['project.fplotproj'] = _copy_hashed(source,destination,cancel,MAX_SOURCES_BYTES)
                available = MAX_SOURCES_BYTES-size
                notes = []
                for i, worksheet in enumerate(book.worksheets,1):
                    if any(op.sheet_id==worksheet.id for op in book.operations):
                        try:
                            recipe = make_recipe(worksheet,book.operations)
                            available-=add_json(archive,f'recipes/{i:03}.fglabrecipe.json',recipe,files)
                            if available<0:
                                raise ValueError('Превышен общий лимит архива передачи.')
                        except ValueError as error:
                            if available<0:
                                raise
                            notes.append({'worksheet':worksheet.id,'recipe':str(error)})
                    src = worksheet.source
                    if src is None:
                        continue
                    reference = {'worksheet':worksheet.id,'original_path':src.path,'original_sha256':src.sha256}
                    if embed_sources:
                        with Path(src.path).open('rb') as source:
                            ext = Path(src.path).suffix.lower()
                            ext = ext if ext in ('.csv','.tsv','.txt','.xlsx') else '.dat'
                            name = f'sources/{i:03}{ext}'
                            with archive.open(name,'w') as destination:
                                size,digest = _copy_hashed(source,destination,cancel,available)
                        if digest!=src.sha256:
                            raise ValueError(f'Файл «{Path(src.path).name}» изменён. Обновите связанный лист.')
                        available -= size
                        files[name] = digest
                        reference['embedded'] = name
                    links.append(reference)
                metadata=json.dumps(dict(format='FGLab-Transfer',version=1,hashes=files,sources=links,
                                         notes=notes),ensure_ascii=False,indent=2).encode('utf8')
                if len(metadata)>available:
                    raise ValueError('Превышен общий лимит архива передачи.')
                archive.writestr('manifest.json',metadata)
    atomic_image(path,write,cancel)


def restore_transfer(path,parent,cancel):
    """Verify a transfer and publish one new project folder with relocated sources."""
    from dataclasses import replace
    from uuid import uuid4
    from .plot_codec import members,read_json
    from .plot_project import GraphSnapshot,load_project
    from .plot_codec import freeze

    parent=Path(parent)
    target=parent/('Plot-Studio-transfer-'+uuid4().hex[:10])
    with TemporaryDirectory(prefix='.plot-transfer-',dir=parent) as temporary:
        staging=Path(temporary)/'project'
        staging.mkdir()
        with ZipFile(path) as archive:
            names=members(archive)
            manifest=read_json(archive,'manifest.json')
            if (manifest.get('format')!='FGLab-Transfer' or type(manifest.get('version')) is not int or
                    manifest['version']!=1 or not isinstance(manifest.get('hashes'),dict) or
                    not isinstance(manifest.get('sources'),list)):
                raise ValueError('Неизвестный архив передачи проекта.')
            hashes=manifest['hashes']
            if set(hashes)|{'manifest.json'}!=names or 'project.fplotproj' not in hashes:
                raise ValueError('Состав архива не совпадает с контрольными суммами.')
            for name,digest in hashes.items():
                checkpoint(cancel)
                if not isinstance(digest,str) or len(digest)!=64:
                    raise ValueError('Некорректная контрольная сумма архива.')
                output=staging/name
                output.parent.mkdir(parents=True,exist_ok=True)
                with archive.open(name) as source,output.open('wb') as destination:
                    _,actual=_copy_hashed(source,destination,cancel,MAX_SOURCES_BYTES)
                if actual!=digest:
                    raise ValueError(f'Контрольная сумма не совпала · {name}')
        data=load_project(staging/'project.fplotproj',cancel)
        if data is None:
            raise InterruptedError('Восстановление отменено.')
        try:
            sources={}
            for row in manifest['sources']:
                if not isinstance(row,dict) or not isinstance(row.get('worksheet'),str):
                    raise ValueError('Некорректное описание источника.')
                if 'embedded' in row:
                    name=row['embedded']
                    if (not isinstance(name,str) or name not in hashes or not name.startswith('sources/') or
                            row.get('original_sha256')!=hashes[name] or row['worksheet'] in sources):
                        raise ValueError('Источник архива не соответствует контрольной сумме.')
                    sources[row['worksheet']]=str(target/name)
            unknown=set(sources)-{sheet.id for sheet in data.book.worksheets if sheet.source}
            if unknown:
                raise ValueError('Источник не соответствует листу проекта.')
            sheets=tuple(replace(sheet,source=replace(sheet.source,path=sources[sheet.id]))
                         if sheet.id in sources else sheet for sheet in data.book.worksheets)
            book=replace(data.book,worksheets=sheets)
            graphs=tuple(GraphSnapshot(g.id,g.name,freeze(g.adapter)) for g in data.graphs)
            save_project(graphs,book,staging/'project.fplotproj',data.active,data.page,data.sheet,cancel,workspace=data.workspace)
        finally:
            for graph in data.graphs:
                graph.adapter.close()
        checkpoint(cancel)
        old=hashes['project.fplotproj']
        with (staging/'project.fplotproj').open('rb') as stream:
            hashes['project.fplotproj']=hashlib.file_digest(stream,'sha256').hexdigest()
        manifest['source_project_sha256']=old
        write_json(staging/'manifest.json',manifest)
        checkpoint(cancel)
        staging.rename(target)
    return target/'project.fplotproj'
