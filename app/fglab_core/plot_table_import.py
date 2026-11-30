"""Bounded, cancellable delimited-text parsing for Worksheet."""
from array import array
import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .geometry_memory import require_memory
from .plot_workbook import Column, Worksheet, check_size, letters, numeric

MAX_FILE = 64 * 1024**2
PREVIEW_ROWS = 12


@dataclass(frozen=True)
class ImportOptions:
    delimiter: str = ''
    decimal: str = '.'
    header: bool = True
    encoding: str = 'utf-8-sig'
    header_rows: int | None = None
    excel_sheet: str = ''
    first_row: int = 1
    last_row: int | None = None
    comment: str = ''
    missing_token: str = ''
    first_is_sample: bool = False

    def __post_init__(self):
        if (type(self.first_is_sample) is not bool or self.delimiter not in ('', ',', ';', '\t', '|', ' ') or self.decimal not in ('.', ',') or
                type(self.header) is not bool or not isinstance(self.encoding, str) or len(self.encoding) > 40 or
                (self.header_rows is not None and (type(self.header_rows) is not int or not 0 <= self.header_rows <= 20)) or
                type(self.first_row) is not int or not 1 <= self.first_row <= 1_000_000 or
                (self.last_row is not None and (type(self.last_row) is not int or not self.first_row <= self.last_row <= 1_000_000)) or
                not isinstance(self.excel_sheet, str) or len(self.excel_sheet) > 128 or
                any(not isinstance(v, str) or len(v) > 40 for v in (self.comment, self.missing_token))):
            raise ValueError('Некорректные параметры импорта.')

    @property
    def header_count(self):
        return int(self.header) if self.header_rows is None else self.header_rows


@dataclass
class ImportResult:
    headers: tuple[str, ...]
    preview: list
    issues: list
    rejected: int
    delimiter: str
    worksheet: Worksheet | None
    excel_sheets: tuple = ()


def read_table(path, options, cancel, *, preview=False):
    path = Path(path)
    size = path.stat().st_size
    if size > MAX_FILE:
        raise ValueError('Файл превышает 64 МиБ.')
    require_memory(min(size * 4, 128 * 1024**2), 'Импорт Worksheet')
    issues, shown, samples = [], [], []
    rejected = 0
    data = array('d')
    count = 0
    try:
        with path.open(encoding=options.encoding, newline='') as stream:
            delimiter = options.delimiter
            if not delimiter:
                sample = stream.read(65536)
                stream.seek(0)
                try:
                    delimiter = csv.Sniffer().sniff(sample, delimiters=',;\t').delimiter
                except csv.Error:
                    delimiter = '\t' if path.suffix.lower() == '.tsv' else (';' if ';' in sample.partition('\n')[0] else ',')
            reader = csv.reader(stream, delimiter=delimiter, strict=True)
            def records():
                while not cancel.is_set():
                    line = reader.line_num + 1
                    row = next(reader, None)
                    if row is None or (options.last_row and line > options.last_row):
                        break
                    if line >= options.first_row and not (options.comment and row and row[0].lstrip().startswith(options.comment)):
                        yield line, row
            records_iter = records()
            first_line, first = next(records_iter, (1, None))
            if not first:
                raise ValueError('Первая запись пуста.')
            width = len(first)
            check_size(0, width-int(options.first_is_sample))
            headers_in = [first] if options.header_count else []
            for _ in range(max(0, options.header_count - 1)):
                _, header_row = next(records_iter, (0, []))
                headers_in.append(header_row)
            headers = tuple(' · '.join(row[i].strip() for row in headers_in if i < len(row) and row[i].strip())
                            or letters(i) for i in range(width))

            def consume(row, line):
                nonlocal rejected, count
                invalid = {}
                if not row:
                    row = [''] * width
                if len(row) != width:
                    invalid[-1] = f'Полей {len(row)}, ожидалось {width}.'
                else:
                    converted = []
                    for index, cell in enumerate(row):
                        try:
                            if options.first_is_sample and index==0:
                                if len(cell)>256:raise ValueError('Идентификатор длиннее 256 символов.')
                                continue
                            converted.append(numeric('' if cell.strip().casefold() in ('nan', options.missing_token.casefold()) else cell, options.decimal))
                        except ValueError as exc:
                            invalid[index] = str(exc)
                if len(shown) < PREVIEW_ROWS:
                    shown.append((line, tuple(cell[:200] for cell in row[:width]), invalid))
                if invalid:
                    rejected += 1
                    if len(issues) < 30:
                        issues.extend((line, c, msg) for c, msg in list(invalid.items())[:30 - len(issues)])
                    return
                if not preview:
                    check_size(count + 1, width)
                    data.extend(converted)
                    if options.first_is_sample:samples.append(row[0])
                count += 1

            if not options.header_count:
                consume(first, first_line)
            for line, row in records_iter:
                if preview and len(shown) >= PREVIEW_ROWS:
                    break
                consume(row, line)
    except UnicodeError as exc:
        raise ValueError('Ошибка декодирования. Выберите кодировку файла.') from exc
    except csv.Error as exc:
        raise ValueError(f'Строка {reader.line_num}: {exc}') from exc
    if cancel.is_set():
        return None
    worksheet = None
    if not preview and count:
        require_memory(count * width * 16, 'Значения Worksheet')
        offset=int(options.first_is_sample)
        matrix=np.frombuffer(data,dtype=np.float64).reshape(count,width-offset)
        worksheet=Worksheet(path.stem or 'Импорт',tuple(Column(h,matrix[:,i],source_file=path.name,source_column=i+offset+1)
            for i,h in enumerate(headers[offset:])),sample_name=headers[0] if offset else '',samples=tuple(samples))
    return ImportResult(headers, shown, issues, rejected, delimiter, worksheet)


@dataclass(frozen=True)
class LinkedSource:
    path: str
    options: ImportOptions
    headers: tuple
    columns: tuple
    sha256: str

    def __post_init__(self):
        from pathlib import PurePosixPath, PureWindowsPath
        from .plot_workbook import MAX_COLUMNS, valid_id
        import re
        if (not isinstance(self.path, str) or not 1 <= len(self.path) <= 4096 or '\0' in self.path or
                not (PurePosixPath(self.path).is_absolute() or PureWindowsPath(self.path).is_absolute()) or
                not isinstance(self.headers, (list, tuple)) or not isinstance(self.columns, (list, tuple)) or
                not 1 <= len(self.headers) == len(self.columns) <= MAX_COLUMNS or
                any(not isinstance(h, str) or not 1 <= len(h) <= 1024 for h in self.headers) or
                not all(valid_id(k) for k in self.columns) or len(set(self.columns)) != len(self.columns) or
                not isinstance(self.sha256, str) or re.fullmatch(r'[0-9a-f]{64}', self.sha256) is None):
            raise ValueError('Некорректное описание подключённого файла.')
        if isinstance(self.options, dict):
            object.__setattr__(self, 'options', ImportOptions(**self.options))
        if not isinstance(self.options, ImportOptions):
            raise ValueError('Некорректный профиль импорта.')
        object.__setattr__(self, 'headers', tuple(self.headers))
        object.__setattr__(self, 'columns', tuple(self.columns))


def fingerprint(path, cancel):
    from hashlib import sha256
    digest = sha256()
    with path.open('rb') as stream:
        size = 0
        while chunk := stream.read(1024**2):
            if cancel.is_set():
                raise InterruptedError('Импорт отменён.')
            size += len(chunk)
            if size > MAX_FILE:
                raise ValueError('Файл превышает 64 МиБ.')
            digest.update(chunk)
    return digest.hexdigest()


def read_input(path, options, cancel, *, preview=False):
    if path.suffix.lower() == '.xlsx':
        return read_xlsx(path, options, cancel, preview=preview)
    return read_table(path, options, cancel, preview=preview)


def read_source(path, options, cancel):
    from dataclasses import replace
    digest = fingerprint(path, cancel)
    result = read_input(path, options, cancel)
    if result is None:
        raise InterruptedError('Импорт отменён.')
    if result.worksheet is None or result.rejected:
        raise ValueError(f'Подключение требует корректной таблицы. Отклонено строк: {result.rejected}.')
    if fingerprint(path, cancel) != digest:
        raise ValueError('Файл изменился при чтении. Повторите импорт.')
    sheet = result.worksheet
    return replace(sheet, source=LinkedSource(str(path.resolve()), options, result.headers[int(options.first_is_sample):],
                                              tuple(c.id for c in sheet.columns), digest))


def refresh_source(sheet, cancel, path=None):
    from dataclasses import replace
    old = sheet.source
    if old is None:
        raise ValueError('Лист не подключён к файлу.')
    path = path or Path(old.path)
    if not path.is_absolute():
        raise ValueError('Укажите новое расположение файла на этой системе.')
    revised = read_source(path, old.options, cancel)
    if revised.sample_name!=sheet.sample_name or revised.source.headers != old.headers:
        raise ValueError('Заголовки или порядок столбцов изменились. Импортируйте файл как новый лист.')
    if revised.source.sha256 == old.sha256 and revised.source.path == old.path:
        return sheet
    if sheet.masks and (sheet.samples!=revised.samples or sheet.rows != revised.rows or
            not np.array_equal(sheet.column(old.columns[0]).values, revised.columns[0].values, equal_nan=True)):
        raise ValueError('Изменилась сетка источника с исключёнными строками. Проверьте маски перед обновлением.')
    raw = dict(zip(old.columns, revised.columns))
    if any(c.derived or c.cell_formulas for c in sheet.columns if c.id in raw):
        raise ValueError('Подключённые столбцы содержат формулы. Отсоедините источник перед редактированием.')
    if revised.rows < sheet.rows:
        sheet = sheet.remove_rows(((revised.rows, sheet.rows),))
    def resized(c):
        if c.id in raw:
            return replace(c, values=raw[c.id].values, source_file=Path(revised.source.path).name)
        if revised.rows == sheet.rows:
            return c
        return replace(c, values=np.pad(c.values, (0, revised.rows-sheet.rows), constant_values=np.nan))
    return replace(sheet, columns=tuple(resized(c) for c in sheet.columns),
                   samples=revised.samples,source=replace(revised.source, columns=old.columns))


def read_xlsx(path, options, cancel, *, preview=False):
    from contextlib import ExitStack
    from zipfile import ZipFile
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ValueError('Для импорта XLSX требуется openpyxl.') from exc
    if path.stat().st_size > MAX_FILE:
        raise ValueError('Файл превышает 64 МиБ.')
    with ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > 4096 or sum(e.file_size for e in entries) > 128 * 1024**2:
            raise ValueError('Книга XLSX превышает допустимый распакованный размер.')
    with ExitStack() as stack:
        def open_book(data_only):
            book = load_workbook(path, read_only=True, data_only=data_only, keep_links=False)
            stack.callback(book.close)
            return book
        book = open_book(True)
        name = options.excel_sheet or book.sheetnames[0]
        if name not in book.sheetnames:
            raise ValueError('Указанный лист отсутствует в книге XLSX.')
        values, formulas = book[name], open_book(False)[name]
        width = values.max_column
        if width is None:
            raise ValueError('В XLSX отсутствует размер таблицы.')
        check_size(0, width-int(options.first_is_sample))
        end = options.last_row or values.max_row
        if end is None or end < options.first_row:
            raise ValueError('Недопустимый диапазон строк XLSX.')
        bounds = dict(min_row=options.first_row, max_row=end, max_col=width)
        rows = zip(values.iter_rows(**bounds), formulas.iter_rows(**bounds))
        names = [[] for _ in range(width)]
        for _ in range(options.header_count):
            pair = next(rows, None)
            if pair is None:
                break
            for i, cell in enumerate(pair[0]):
                if cell.value is not None:
                    names[i].append(str(cell.value).strip())
        headers = tuple(' · '.join(filter(None, labels)) or letters(i) for i, labels in enumerate(names))
        shown, issues, data, samples = [], [], array('d'), []
        count = rejected = 0
        for line, (cells, original) in enumerate(rows, options.first_row + options.header_count):
            if cancel.is_set():
                return None
            errors, converted = {}, []
            for i, (cell, raw) in enumerate(zip(cells, original)):
                try:
                    if raw.data_type == 'f' and cell.value is None:
                        raise ValueError('У формулы Excel нет сохранённого результата.')
                    if options.first_is_sample and i==0:
                        if cell.data_type=='e':raise ValueError('Ошибка в идентификаторе Excel.')
                        value='' if cell.value is None else str(cell.value)
                        fmt=str(getattr(cell,'number_format','') or '')
                        if type(cell.value) is int and fmt and len(fmt)<=256 and not fmt.strip('0'):value=value.zfill(len(fmt))
                        if len(value)>256:raise ValueError('Идентификатор длиннее 256 символов.')
                        continue
                    if cell.data_type == 'e' or isinstance(cell.value, bool):
                        raise ValueError('Ожидается числовая ячейка Excel.')
                    text = '' if cell.value is None else str(cell.value)
                    converted.append(numeric(text, '.' if isinstance(cell.value, (int, float)) else options.decimal))
                except ValueError as error:
                    errors[i] = str(error)
            if len(shown) < PREVIEW_ROWS:
                shown.append((line, tuple('' if c.value is None else str(c.value)[:200] for c in cells), errors))
            if errors:
                rejected += 1
                issues.extend((line, col, message) for col, message in list(errors.items())[:max(0, 30-len(issues))])
            elif not preview:
                count += 1
                check_size(count, width)
                data.extend(converted)
                if options.first_is_sample:samples.append(value)
            if preview and len(shown) >= PREVIEW_ROWS:
                break
        sheet = None
        if count:
            offset=int(options.first_is_sample)
            matrix=np.frombuffer(data,dtype=np.float64).reshape(count,width-offset)
            sheet=Worksheet(f'{path.stem} · {name}',tuple(Column(h,matrix[:,i],source_file=path.name,source_column=i+offset+1)
                for i,h in enumerate(headers[offset:])),sample_name=headers[0] if offset else '',samples=tuple(samples))
        return ImportResult(headers, shown, issues, rejected, name, sheet, tuple(book.sheetnames))
