"""Numeric worksheet values and stable identities, independent of Qt."""
from dataclasses import dataclass, field, replace
import math
import re
from uuid import uuid4

import numpy as np

MAX_ROWS = 1_000_000
MAX_COLUMNS = 256
MAX_CELLS = 4_000_000
MAX_SHEETS = 32
MAX_WORKBOOK_CELLS = 8_000_000
ROLES = ('', 'X', 'Y')
_NUMBER = r'[+-]?(?:[0-9]+(?:{0}[0-9]*)?|{0}[0-9]+)(?:[eE][+-]?[0-9]+)?'
_NUMBERS = {decimal: re.compile(_NUMBER.format(re.escape(decimal))) for decimal in ('.', ',')}


def new_id():
    return uuid4().hex


def valid_id(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{32}', value) is not None


def check_size(rows, columns):
    if not 0 <= rows <= MAX_ROWS or not 1 <= columns <= MAX_COLUMNS or rows * columns > MAX_CELLS:
        raise ValueError(f'Предел таблицы: {MAX_ROWS:,} строк, {MAX_COLUMNS} столбцов и {MAX_CELLS:,} ячеек.')


def numeric(text, decimal='.'):
    text = text.strip()
    if not text:
        return np.nan
    if not _NUMBERS[decimal].fullmatch(text):
        raise ValueError('Ожидается конечное число или пустая ячейка.')
    value = float(text.replace(decimal, '.'))
    if not math.isfinite(value):
        raise ValueError('Число вне диапазона float64.')
    return value


def letters(index):
    result = ''
    while index >= 0:
        index, digit = divmod(index, 26)
        result = chr(65 + digit) + result
        index -= 1
    return result


@dataclass(frozen=True, eq=False)
class Column:
    name: str
    values: np.ndarray
    id: str = field(default_factory=new_id)
    role: str = ''
    units: str = ''
    source_file: str = ''
    source_column: int | None = None
    formula: tuple | None = None
    analysis_id: str | None = None
    cell_formulas: tuple = ()
    cell_errors: tuple = ()
    gaps: int = field(default=0, init=False)
    dtype: str = field(default='float64', init=False)

    def __post_init__(self):
        if not valid_id(self.id) or self.role not in ROLES:
            raise ValueError('Некорректный ID или назначение столбца.')
        if any(not isinstance(value, str) or len(value) > 1024 for value in (self.name, self.units, self.source_file)):
            raise ValueError('Слишком длинные метаданные столбца.')
        if not self.name.strip() or (self.source_column is not None and (
                type(self.source_column) is not int or not 1 <= self.source_column <= MAX_COLUMNS)):
            raise ValueError('Некорректное имя или происхождение столбца.')
        values = np.asarray(self.values, dtype=np.float64)
        if values.ndim != 1 or np.isinf(values).any():
            raise ValueError('Столбец должен содержать одномерный массив конечных чисел и пропусков.')
        if values.flags.writeable or not values.flags.owndata:
            values = values.copy()
            values.setflags(write=False)
        object.__setattr__(self, 'values', values)
        if self.analysis_id is not None and (not valid_id(self.analysis_id) or self.formula is not None):
            raise ValueError('Некорректная принадлежность столбца анализу.')
        if self.formula is not None:
            from .plot_formula import canonical
            object.__setattr__(self, 'formula', canonical(self.formula))
        if self.cell_formulas:
            from .plot_cells import canonical_cell, MAX_FORMULAS
            if self.derived or len(self.cell_formulas)>MAX_FORMULAS:
                raise ValueError('Недопустимые формулы в вычисляемом столбце.')
            seen=set()
            pairs=[]
            for row,tree in self.cell_formulas:
                if type(row) is not int or not 0<=row<len(values) or row in seen:
                    raise ValueError('Некорректный адрес формулы ячейки.')
                seen.add(row)
                pairs.append((row,canonical_cell(tree)))
            object.__setattr__(self,'cell_formulas',tuple(sorted(pairs)))
        if self.derived:
            object.__setattr__(self, 'gaps', int(np.count_nonzero(np.isnan(values))))

    @property
    def derived(self):
        return self.formula is not None or self.analysis_id is not None


class SampleLabels(tuple):
    """Validated once, then shared by immutable sheet snapshots."""
    def __new__(cls, values):
        if isinstance(values,cls):return values
        if not isinstance(values,(tuple,list)) or len(values)>MAX_ROWS:
            raise ValueError('Некорректный список идентификаторов образцов.')
        if any(not isinstance(v,str) or len(v)>256 for v in values):
            raise ValueError('Идентификатор образца длиннее 256 символов.')
        encoded=sum(len(v.encode('utf-8'))+3 for v in values)
        if encoded>2*1024**2:
            raise ValueError('Идентификаторы образцов превышают 2 МиБ на лист.')
        result=super().__new__(cls,values)
        from sys import getsizeof
        result.storage_bytes=getsizeof(result)+sum(getsizeof(v) for v in values)
        return result

@dataclass(frozen=True, eq=False)
class Worksheet:
    name: str
    columns: tuple[Column, ...]
    id: str = field(default_factory=new_id)
    masks: tuple = ()
    source: object = None
    sample_name: str = ''
    samples: tuple = ()

    def __post_init__(self):
        object.__setattr__(self,'samples',SampleLabels(self.samples))
        if not isinstance(self.sample_name,str) or len(self.sample_name)>256 or (self.sample_name and len(self.samples)!=self.rows) or (self.samples and not self.sample_name):
            raise ValueError('Идентификаторы образцов не соответствуют строкам листа.')
        if self.source is not None:
            from .plot_table_import import LinkedSource
            if not isinstance(self.source, LinkedSource) or not set(self.source.columns) <= {c.id for c in self.columns}:
                raise ValueError('Некорректный источник листа.')
        if not isinstance(self.masks, (list, tuple)) or len(self.masks) > self.rows:
            raise ValueError('Некорректная маска листа.')
        reasons = {}
        for row, reason in self.masks:
            if type(row) is not int or not 0 <= row < self.rows or row in reasons or not isinstance(reason, str) or not 1 <= len(reason) <= 240:
                raise ValueError('Некорректная исключённая строка.')
            reasons[row] = reason
        object.__setattr__(self, 'masks', tuple(sorted(reasons.items())))
        check_size(self.rows, len(self.columns))
        if not valid_id(self.id) or not isinstance(self.name, str) or not self.name.strip() or len(self.name) > 1024:
            raise ValueError('Некорректный ID или имя листа.')
        if len({column.id for column in self.columns}) != len(self.columns):
            raise ValueError('Повторяющийся ID столбца.')
        if any(len(column.values) != self.rows for column in self.columns):
            raise ValueError('Столбцы листа должны иметь одинаковую длину.')

    @property
    def rows(self):
        return len(self.columns[0].values) if self.columns else 0

    @classmethod
    def blank(cls, name='Лист 1', rows=20):
        check_size(rows, 2)
        return cls(name, (Column('X', np.full(rows, np.nan), role='X'),
                          Column('Y', np.full(rows, np.nan), role='Y')))

    def column(self, ident):
        for column in self.columns:
            if column.id == ident:
                return column
        raise ValueError('Неизвестный столбец.')

    def update_block(self, row, col, values, *, mask=None):
        values = np.asarray(values, dtype=np.float64)
        height, width = values.shape
        if row < 0 or col < 0 or not height or not width:
            raise ValueError('Недопустимый диапазон ячеек.')
        rows = max(self.rows, row + height)
        count = max(len(self.columns), col + width)
        check_size(rows, count)
        result = []
        for index in range(count):
            old = self.columns[index] if index < len(self.columns) else None
            touched = col <= index < col + width
            selected = mask[:, index - col] if mask is not None and touched else slice(None)
            touched = touched and (mask is None or selected.any())
            if touched and old is not None and self.source and old.id in self.source.columns:
                raise ValueError('Подключённые данные доступны для чтения. Отсоедините файл для правки.')
            if self.source and rows != self.rows:
                raise ValueError('Число строк подключённого листа задаётся исходным файлом.')
            if touched and old is not None and old.derived:
                raise ValueError(f'«{old.name}» — вычисляемый столбец. Измените формулу или операцию анализа.')
            formulas=dict(old.cell_formulas) if old else {}
            if touched:
                formulas={i:t for i,t in formulas.items() if not (
                    row<=i<row+height and (mask is None or selected[i-row]))}
            if old is not None and rows == self.rows and len(formulas)==len(old.cell_formulas) and (
                    not touched or np.array_equal(old.values[row:row + height][selected],
                                                  values[:, index - col][selected], equal_nan=True)):
                result.append(old)
                continue
            updated = np.full(rows, np.nan)
            if old is not None:
                updated[:self.rows] = old.values
            if touched:
                updated[row:row + height][selected] = values[:, index - col][selected]
            result.append(replace(old, values=updated,cell_formulas=tuple(formulas.items())) if old else Column(letters(index), updated))
        return replace(self, columns=tuple(result), samples=(self.samples if rows==self.rows else self.samples+('',)*(rows-self.rows)) if self.sample_name else ())

    def update_column(self, index, **metadata):
        columns = list(self.columns)
        old = columns[index]
        if all(getattr(old, key) == value for key, value in metadata.items()):
            return self
        columns[index] = replace(old, **metadata)
        return replace(self, columns=tuple(columns))

    def update_cell_formula(self,row,col,tree):
        return self.update_cell_formulas(((row,col,tree),))

    def update_cell_formulas(self,updates):
        changed={}
        for row,col,tree in updates:
            column=self.columns[col]
            if not 0<=row<self.rows or column.derived or (self.source and column.id in self.source.columns):
                raise ValueError('Нельзя записать формулу в эту ячейку.')
            if col not in changed:changed[col]=dict(column.cell_formulas)
            changed[col][row]=tree
        return replace(self,columns=tuple(replace(c,cell_formulas=tuple(changed[i].items()))
            if i in changed else c for i,c in enumerate(self.columns)))

    def set_mask(self, rows, reason=None):
        masked = dict(self.masks)
        for row in rows:
            if reason is None:
                masked.pop(row, None)
            else:
                masked[row] = reason
        return replace(self, masks=tuple(masked.items()))

    def excluded_rows(self):
        return np.fromiter((row for row, _ in self.masks), dtype=np.intp, count=len(self.masks))

    def insert_row(self, index):
        from .plot_cells import relocate
        check_size(self.rows + 1, len(self.columns))
        def remap(row):return row+(row>=index)
        return replace(self, columns=tuple(replace(c,values=np.insert(c.values,index,np.nan),
            cell_formulas=tuple((remap(i),relocate(t,remap)) for i,t in c.cell_formulas)) for c in self.columns),
            samples=self.samples[:index]+('',)+self.samples[index:] if self.sample_name else (),
            masks=tuple((remap(row), reason) for row, reason in self.masks))

    def remove_rows(self, ranges):
        from .plot_cells import relocate
        keep=np.ones(self.rows,dtype=bool)
        for start,stop in ranges:keep[start:stop]=False
        index=np.cumsum(keep)-1
        def remap(row):return int(index[row]) if keep[row] else None
        return replace(self, columns=tuple(replace(c,values=c.values[keep],
            cell_formulas=tuple((remap(i),relocate(t,remap)) for i,t in c.cell_formulas if keep[i])) for c in self.columns),
            samples=tuple(v for i,v in enumerate(self.samples) if keep[i]),
            masks=tuple((remap(row), reason) for row, reason in self.masks if keep[row]))

    def insert_column(self, index):
        check_size(self.rows, len(self.columns) + 1)
        columns = list(self.columns)
        columns.insert(index, Column(letters(index), np.full(self.rows, np.nan)))
        return replace(self, columns=tuple(columns))


@dataclass(frozen=True)
class DataBinding:
    graph_id: str
    curve_id: str
    worksheet_id: str
    x_id: str
    y_id: str
    start: int | None = None
    stop: int | None = None
    missing: str = 'gap'
    roi: tuple | None = None

    def __post_init__(self):
        if not all(valid_id(key) for key in (self.graph_id, self.curve_id, self.worksheet_id,
                                              self.x_id, self.y_id)) or self.x_id == self.y_id:
            raise ValueError('Некорректные ссылки кривой.')
        if self.missing not in ('gap', 'skip') or any(
                n is not None and (type(n) is not int or not 0 <= n <= MAX_ROWS)
                for n in (self.start, self.stop)) or (self.stop is not None and self.stop <= (self.start or 0)):
            raise ValueError('Некорректный диапазон или политика пропусков.')

        if self.roi is not None:
            if (not isinstance(self.roi, (list, tuple)) or len(self.roi) != 2 or
                    any(type(v) not in (int, float) or not math.isfinite(v) for v in self.roi) or
                    self.roi[0] >= self.roi[1]):
                raise ValueError('Некорректная область X.')
            object.__setattr__(self, 'roi', tuple(self.roi))

    def columns(self, sheet):
        return sheet.column(self.x_id), sheet.column(self.y_id)

    def xy(self, sheet):
        x, y = (c.values[self.start:self.stop] for c in self.columns(sheet))
        valid = np.isfinite(x) & np.isfinite(y)
        if sheet.masks:
            rows = sheet.excluded_rows() - (self.start or 0)
            valid[rows[(rows >= 0) & (rows < len(valid))]] = False
        if self.missing == 'skip':
            return x[valid], y[valid]
        # Keep gaps at the original row positions. A missing X or Y breaks the line.
        return np.where(valid, x, np.nan), np.where(valid, y, np.nan)


@dataclass(frozen=True, eq=False)
class Workbook:
    name: str = 'Книга'
    worksheets: tuple[Worksheet, ...] = ()
    bindings: tuple[DataBinding, ...] = ()
    id: str = field(default_factory=new_id)
    revision: int = 0
    dirty: bool = False
    operations: tuple = ()
    layouts: tuple = ()

    origin: str = ''

    def __post_init__(self):
        if not isinstance(self.origin,str) or len(self.origin)>1024:raise ValueError('Недопустимое описание источника FGLab.')
        from .plot_layout import SavedLayout
        if (not isinstance(self.layouts, tuple) or len(self.layouts) > 24 or
                any(not isinstance(item, SavedLayout) for item in self.layouts) or
                len({item.id for item in self.layouts}) != len(self.layouts) or
                sum(len(item.spec_json.encode('utf8')) for item in self.layouts)>7*1024**2):
            raise ValueError('Некорректные макеты публикаций.')
        if not valid_id(self.id) or not isinstance(self.name, str) or not self.name.strip() or len(self.name) > 1024:
            raise ValueError('Некорректный ID или имя книги.')
        if (len(self.worksheets) > MAX_SHEETS or
                sum(sheet.rows * len(sheet.columns) for sheet in self.worksheets) > MAX_WORKBOOK_CELLS):
            raise ValueError('Книга превышает лимит числа листов или ячеек.')
        if len({s.id for s in self.worksheets}) != len(self.worksheets):
            raise ValueError('Повторяющийся ID листа.')
        if len({c.id for s in self.worksheets for c in s.columns}) != sum(len(s.columns) for s in self.worksheets):
            raise ValueError('Повторяющийся ID столбца в книге.')
        if len({(b.graph_id, b.curve_id) for b in self.bindings}) != len(self.bindings):
            raise ValueError('Кривая имеет несколько источников.')
        for binding in self.bindings:
            binding.columns(self.sheet(binding.worksheet_id))
        if self.operations or any(c.analysis_id for s in self.worksheets for c in s.columns):
            from .plot_analysis import MAX_OPERATIONS
            from .plot_formula import analysis_outputs
            if len(self.operations) > MAX_OPERATIONS or len({o.id for o in self.operations}) != len(self.operations):
                raise ValueError('Лимит или дубликат UUID операций анализа.')
            for op in self.operations:
                self.sheet(op.sheet_id)
            for sheet in self.worksheets:
                analysis_outputs(sheet, self.operations)

    def sheet(self, ident):
        for sheet in self.worksheets:
            if sheet.id == ident:
                return sheet
        raise ValueError('Неизвестный лист.')

    def change(self, **fields):
        return replace(self, revision=self.revision + 1, dirty=True, **fields)

    def put(self, sheet, **fields):
        sheets = tuple(sheet if old.id == sheet.id else old for old in self.worksheets)
        if all(old.id != sheet.id for old in sheets):
            sheets += (sheet,)
        return self.change(worksheets=sheets, **fields)
