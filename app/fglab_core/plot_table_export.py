"""Export immutable worksheet snapshots with explicit missing values and provenance."""
import csv
from dataclasses import asdict
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from threading import Lock

import numpy as np

from .plot_analysis import checkpoint


_publish_lock=Lock()


def passport_path(path):
    return Path(str(path)+'.analysis.json')


def export_table(path, sheet, column_ids, delimiter, cancel, operation=None, *,
                 rows=None, include_metadata=False):
    path = Path(path)
    if delimiter not in (',', '\t') or not column_ids or len(set(column_ids)) != len(column_ids):
        raise ValueError('Выберите столбцы и формат CSV или TSV.')
    columns = tuple(sheet.column(key) for key in column_ids)
    selection = range(sheet.rows) if rows is None else tuple(rows)
    if rows is not None and (not selection or tuple(sorted(set(selection)))!=selection or
                             selection[0]<0 or selection[-1]>=sheet.rows):
        raise ValueError('Проверьте выделенные строки.')
    masks = dict(sheet.masks)
    sidecar = passport_path(path)
    with TemporaryDirectory(prefix='.plot-export-', dir=path.parent) as staging:
        folder = Path(staging)
        table = folder / 'table'
        with table.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream, delimiter=delimiter, lineterminator='\r\n')
            writer.writerow(([sheet.sample_name] if sheet.sample_name else [])+[c.name for c in columns])
            for index, number in enumerate(selection):
                row = (column.values[number] for column in columns)
                if index % 1024 == 0:
                    checkpoint(cancel)
                writer.writerow(([sheet.samples[number]] if sheet.sample_name else [])+['NaN' if np.isnan(value) else repr(float(value)) for value in row])
        if operation is None and not include_metadata:
            with _publish_lock:
                checkpoint(cancel)
                stale=folder/'discarded-passport'
                if sidecar.exists():
                    sidecar.replace(stale)
                try:
                    table.replace(path)
                except OSError:
                    if stale.exists():
                        stale.replace(sidecar)
                    raise
            return
        metadata = folder / 'passport'
        with metadata.open('w', encoding='utf-8') as stream:
            json.dump({
                'format': 'FGLab-AnalysisPassport', 'version': 1,
                'file': path.name, 'worksheet': {'id': sheet.id, 'name': sheet.name,'sample_label':sheet.sample_name},
                'encoding': 'UTF-8', 'delimiter': delimiter, 'missing': 'NaN',
                'columns': [{'id': c.id, 'name': c.name, 'units': c.units, 'role': c.role,
                             'analysis_id': c.analysis_id} for c in columns],
                'operation': asdict(operation) if operation is not None else None,
                'worksheet_rows': [i+1 for i in selection] if rows is not None else None,
                'excluded_rows': [{'row': row+1,'reason':masks[row]} for row in selection if row in masks],
            }, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write('\n')
        with _publish_lock:
            checkpoint(cancel)
            backup = folder / 'previous-passport'
            if sidecar.exists():
                copyfile(sidecar, backup)
            checkpoint(cancel)
            # Each rename is atomic. Restore the sidecar if table publication fails.
            metadata.replace(sidecar)
            try:
                table.replace(path)
            except OSError:
                if backup.exists():
                    backup.replace(sidecar)
                else:
                    sidecar.unlink(missing_ok=True)
                raise


def export_xlsx(path,sheet,column_ids,rows,cancel,operation=None):
    """Typed Excel exchange, with original row numbers and an explicit data dictionary."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from .export_render import atomic_image

    if not column_ids or len(set(column_ids))!=len(column_ids):
        raise ValueError('Выберите разные столбцы.')
    columns = tuple(sheet.column(key) for key in column_ids)
    masks = dict(sheet.masks)
    selected = range(sheet.rows) if rows is None else tuple(rows)
    if rows is not None and (not selected or tuple(sorted(set(selected)))!=selected or
                             selected[0]<0 or selected[-1]>=sheet.rows):
        raise ValueError('Проверьте выделенные строки.')

    def write(target):
        book = Workbook(write_only=True)
        data = book.create_sheet('Данные')
        metadata = book.create_sheet('Метаданные')

        def text(page,value):
            cell = WriteOnlyCell(page,value=value)
            cell.data_type = 's'
            return cell

        try:
            data.append([text(data,'Строка листа'),*([text(data,sheet.sample_name)] if sheet.sample_name else []),*(text(data,c.name) for c in columns),text(data,'Исключение')])
            for index,i in enumerate(selected):
                if index%1024==0:
                    checkpoint(cancel)
                data.append([i+1,*([text(data,sheet.samples[i])] if sheet.sample_name else []),*(float(c.values[i]) if np.isfinite(c.values[i]) else None for c in columns),
                             text(data,masks.get(i,''))])
            metadata.append(['Лист',text(metadata,sheet.name),sheet.id])
            metadata.append(['Столбец','Единицы','Роль','ID','Операция'])
            for c in columns:
                metadata.append([text(metadata,c.name),text(metadata,c.units),c.role,c.id,c.analysis_id])
            if operation is not None:
                metadata.append(['Метод',operation.method,operation.id])
                metadata.append(['Параметры',text(metadata,json.dumps(dict(operation.options),ensure_ascii=False))])
                for key,value in operation.summary.metrics:
                    metadata.append([text(metadata,key),value])
            book.save(target)
        finally:
            for page in (data,metadata):
                if page._writer is not None and not page.closed:
                    page.close()
                if page._writer is not None and Path(page._writer.out).exists():
                    page._writer.cleanup()
            book.close()
    atomic_image(path,write,cancel)
