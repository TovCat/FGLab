"""Project graphs, shared Worksheet bindings and one transaction journal."""
from copy import deepcopy
from dataclasses import dataclass, field, replace
import time

import numpy as np

from .geometry_memory import require_memory
from .plot_adapter import PlotAdapter, PLOTS, line_style
from .plot_document import PlotDocument, PlotObject
from .plot_formula import dependents, recalculate_derived
from .plot_workbook import Column, Workbook, DataBinding, check_size, MAX_WORKBOOK_CELLS, new_id, valid_id

MAX_GRAPHS = 32
HISTORY_BYTES = 192 * 1024**2
HISTORY_COMMANDS = 200
STYLES = ('Line', 'Scatter', 'Line + Symbols')


@dataclass(frozen=True)
class GraphDocument:
    name: str
    adapter: PlotAdapter
    id: str = field(default_factory=new_id)

    def __post_init__(self):
        if not valid_id(self.id) or not isinstance(self.name, str) or not self.name.strip() or len(self.name) > 128:
            raise ValueError('Некорректный ID или имя графика.')

    @property
    def document(self):
        return self.adapter.document

    @classmethod
    def blank(cls, name):
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg

        figure = Figure(figsize=(6, 4), dpi=100)
        FigureCanvasAgg(figure)
        figure.add_subplot().set(xlabel='X', ylabel='Y')
        return cls(name, PlotAdapter(figure, copy=False))


def check_graphs(graphs, active):
    if not 1 <= len(graphs) <= MAX_GRAPHS:
        raise ValueError(f'В проекте должно быть от 1 до {MAX_GRAPHS} графиков.')
    keys = {g.id for g in graphs}
    if len(keys) != len(graphs) or active not in keys:
        raise ValueError('Дубликат ID или отсутствующий активный график.')
    if len({g.name.strip().casefold() for g in graphs}) != len(graphs):
        raise ValueError('Имена графиков должны различаться.')


@dataclass(frozen=True)
class ProjectData:
    graphs: tuple[GraphDocument, ...]
    book: Workbook
    active: str
    page: str = 'graph'
    sheet: str | None = None
    workspace: tuple = ()

    def __post_init__(self):
        check_graphs(self.graphs, self.active)


@dataclass(frozen=True)
class GraphDelta:
    document: object
    before: dict
    after: dict

    @property
    def data_only(self):
        return all(self.before[key] is not None and record is not None and
                   all(value == self.before[key][name] for name, value in record.items() if name != 'data')
                   for key, record in self.after.items())


@dataclass(frozen=True)
class Transaction:
    label: str
    before_book: Workbook
    after_book: Workbook
    before_graphs: tuple
    after_graphs: tuple
    deltas: tuple[GraphDelta, ...]
    focus: tuple | None
    merge: object
    state: str = field(default_factory=new_id)


def plot_data(document, kind, x, y):
    if kind == 'line':
        return {'x': document.array(x), 'y': document.array(y)}
    return {'offsets': document.array(np.column_stack((x, y)))}


def xy_display(x,y):
    """View-only envelope for dense monotone, finite linear curves."""
    if len(x)<200_000 or not np.isfinite(x).all() or not np.isfinite(y).all():
        return None
    if not np.all(x[1:]>=x[:-1]) and not np.all(x[1:]<=x[:-1]):
        return None
    if x[0]==x[-1]:
        return None
    width=(len(x)+4095)//4096
    count=len(x)//width
    blocks=y[:count*width].reshape(count,width)
    starts=np.arange(count)*width
    picks=np.stack((starts,starts+blocks.argmin(axis=1),starts+blocks.argmax(axis=1),starts+width-1))
    tail=y[count*width:]
    indexes=picks.ravel()
    if tail.size:
        indexes=np.concatenate((indexes,[count*width,count*width+tail.argmin(),
                                         count*width+tail.argmax(),len(y)-1]))
    indexes=np.unique(indexes)
    return x[indexes],y[indexes]


@dataclass(frozen=True)
class PreparedXY:
    x: np.ndarray
    y: np.ndarray
    buffers: tuple
    display: tuple | None

    @classmethod
    def create(cls, x, y, kind):
        if kind=='line':
            buffers=tuple(PlotDocument.prepare_array(v,owned=True) for v in (x,y))
            return cls(x,y,buffers,xy_display(x,y))
        return cls(x,y,(PlotDocument.prepare_array(np.column_stack((x,y)),owned=True),),None)

    def register(self,document,kind):
        refs=tuple(document.register_array(item) for item in self.buffers)
        if kind=='scatter':
            return {'offsets':refs[0]}
        if self.display is not None:
            document.display_arrays[tuple(ref['array'] for ref in refs)]=self.display
        return dict(zip(('x','y'),refs))


class ProjectSession:
    def __init__(self, data):
        self.graphs, self.active_id = data.graphs, data.active
        self.page, self.sheet = data.page, data.sheet
        self.workspace=data.workspace
        self._book = data.book
        self._origin_state = None
        self.history_trimmed = 0
        self._saved_state = None
        self._book_view = None
        self.history = []
        self.cursor = 0
        self.last_time = 0
        self.on_change = None
        self._known = {}
        self.worksheet_curves = {}
        for graph in self.graphs:
            self._attach(graph)
        for binding in data.book.bindings:
            self.worksheet_curves[binding.graph_id].add(binding.curve_id)

    @classmethod
    def single(cls, adapter):
        graph = GraphDocument('График 1', adapter)
        return cls(ProjectData((graph,), Workbook(), graph.id))

    def _attach(self, graph):
        self._known[graph.id] = graph.adapter
        self.worksheet_curves.setdefault(graph.id, set())
        graph.document.coordinator = self

    @property
    def state(self):
        return self.history[self.cursor - 1].state if self.cursor else self._origin_state

    @property
    def dirty(self):
        return self.state != self._saved_state

    @property
    def workbook(self):
        dirty = self.dirty
        if self._book.dirty == dirty:
            return self._book
        if self._book_view is None or self._book_view[0] is not self._book:
            self._book_view = (self._book, replace(self._book, dirty=dirty))
        return self._book_view[1]

    @property
    def document(self):
        return self.graph().document

    def graph(self, graph_id=None):
        key = graph_id or self.active_id
        for graph in self.graphs:
            if graph.id == key:
                return graph
        raise ValueError('График отсутствует в проекте.')

    def select_graph(self, graph_id):
        self.active_id = self.graph(graph_id).id
        if self.on_change is not None:
            self.on_change(())

    def mark_saved(self):
        self._saved_state = self.state
        self.last_time = 0

    def _prune_graphs(self):
        live = {g.id for g in self.graphs}
        for command in self.history:
            live.update(g.id for g in (*command.before_graphs, *command.after_graphs))
        for key in self._known.keys() - live:
            adapter = self._known.pop(key)
            adapter.document.coordinator = None
            adapter.close()
            self.worksheet_curves.pop(key, None)

    def rebase_sources(self,old,new):
        """Relocate local links, including undo states, without rewriting arrays."""
        from pathlib import Path
        cache={}
        def moved(book):
            if id(book) not in cache:
                sheets=[]
                for sh in book.worksheets:
                    p=Path(sh.source.path) if sh.source else None
                    if p and p.is_relative_to(old):
                        sh=replace(sh,source=replace(sh.source,path=str(new/p.relative_to(old))))
                    sheets.append(sh)
                cache[id(book)]=book if all(a is b for a,b in zip(sheets,book.worksheets)) else replace(book,worksheets=tuple(sheets))
            return cache[id(book)]
        self._book=moved(self._book)
        self._book_view=None
        self.history=[replace(entry,before_book=moved(entry.before_book),after_book=moved(entry.after_book)) for entry in self.history]

    def _history_storage(self):
        live_tables = {id(c.values):c.values.nbytes for s in self._book.worksheets for c in s.columns}
        live_tables.update((id(s.samples),s.samples.storage_bytes) for s in self._book.worksheets)
        live_refs = {}
        active_documents={graph.document for graph in self.graphs}
        for adapter in self._known.values():
            d=adapter.document
            used=live_refs.setdefault(d,set())
            for o in d.objects.values():
                d.array_refs(o.data,used)
            d.array_refs(d.baseline,used)
        layouts={}
        live_layouts={id(item.spec_json) for item in self._book.layouts}
        tables = {}
        refs = {d: set(keys) for d,keys in live_refs.items()}
        for cmd in self.history:
            for book in (cmd.before_book,cmd.after_book):
                for item in book.layouts:
                    if id(item.spec_json) not in live_layouts:
                        from sys import getsizeof
                        layouts[id(item.spec_json)]=getsizeof(item.spec_json)
                for sheet in book.worksheets:
                    tables[id(sheet.samples)]=sheet.samples.storage_bytes
                    for c in sheet.columns:
                        tables[id(c.values)] = c.values.nbytes
            for delta in cmd.deltas:
                used=refs.setdefault(delta.document,set())
                delta.document.array_refs(delta.before,used)
                delta.document.array_refs(delta.after,used)
        owned = {id(a) for d,keys in live_refs.items() if d in active_documents
                 for k in keys if (a:=d.arrays.get(k)) is not None}
        history_arrays = {id(a):a.nbytes for d,keys in refs.items() for k in keys
                          if (a:=d.arrays.get(k)) is not None and id(a) not in owned}
        bytes_used=sum(n for key,n in tables.items() if key not in live_tables)+sum(history_arrays.values())+sum(layouts.values())
        return refs,bytes_used

    def _prune_history(self):
        refs,size=self._history_storage()
        while self.cursor>1 and (len(self.history)>HISTORY_COMMANDS or size>HISTORY_BYTES):
            self._origin_state=self.history.pop(0).state
            self.cursor-=1
            self.history_trimmed+=1
            refs,size=self._history_storage()
        for document,keys in refs.items():
            document.prune_arrays(keys)

    def close(self):
        self.on_change = None
        for adapter in self._known.values():
            adapter.document.coordinator = None
            adapter.close()
        self._known.clear()
        self.history.clear()
        self.graphs = ()

    def _apply(self, command, forward):
        old_book, old_graphs, old_active = self._book, self.graphs, self.active_id
        self._book = command.after_book if forward else command.before_book
        self._book_view=None
        self.graphs = command.after_graphs if forward else command.before_graphs
        if command.focus is not None:
            self.active_id = command.focus[forward]
        applied = []
        deltas = command.deltas if forward else tuple(reversed(command.deltas))
        try:
            for delta in deltas:
                applied.append(delta)
                delta.document._apply(delta.after if forward else delta.before)
        except Exception:
            self._book, self.graphs, self.active_id = old_book, old_graphs, old_active
            for delta in reversed(applied):
                delta.document._apply(delta.before if forward else delta.after)
            raise

    def _notify(self, deltas):
        if self.on_change is not None:
            self.on_change(deltas)

    def commit(self, label, *, book=None, changes=None, graphs=None, active=None, merge=None):
        book = self._book if book is None else book
        graphs = self.graphs if graphs is None else graphs
        focus = None if active is None else (self.active_id, active)
        if graphs != self.graphs:
            check_graphs(graphs, active or self.active_id)
        deltas = []
        for document, patches in (changes or {}).items():
            before, after = document.prepare_changes(patches)
            changed = [key for key in after if before[key] != after[key]]
            if changed:
                deltas.append(GraphDelta(document, {key: before[key] for key in changed},
                                         {key: after[key] for key in changed}))
        if not deltas and book is self._book and graphs == self.graphs:
            return
        command = Transaction(label, self._book, book, self.graphs, graphs, tuple(deltas), focus, merge)
        now = time.monotonic()
        previous = self.history[self.cursor - 1] if self.cursor else None
        try:
            self._apply(command, True)
        except Exception:
            self._prune_history()
            raise
        branched = self.cursor < len(self.history)
        del self.history[self.cursor:]
        if merge is not None and previous is not None and previous.merge == merge and now - self.last_time < .6:
            old, new = previous.deltas[0], deltas[0]
            merged = GraphDelta(new.document, {**new.before, **old.before}, {**old.after, **new.after})
            self.history[-1] = replace(command, deltas=(merged,))
        else:
            self.history.append(command)
            self.cursor += 1
        self.last_time = now
        self._notify(command.deltas)
        trimmed=self.history_trimmed
        if branched:
            self._prune_graphs()
        self._prune_history()
        if self.history_trimmed!=trimmed:
            self._prune_graphs()

    def graph_changes(self, document, patches, label, merge=None):
        if not any(graph.document is document for graph in self.graphs):
            raise ValueError('График удалён из проекта.')
        self.commit(label, changes={document: patches}, merge=(document, merge) if merge else None)

    def undo(self):
        if self.cursor:
            command = self.history[self.cursor - 1]
            self._apply(command, False)
            self.cursor -= 1
            self.last_time = 0
            self._notify(command.deltas)

    def redo(self):
        if self.cursor < len(self.history):
            command = self.history[self.cursor]
            self._apply(command, True)
            self.cursor += 1
            self.last_time = 0
            self._notify(command.deltas)

    def unique_name(self):
        used = {g.name.casefold() for g in self.graphs}
        return next(f'График {i}' for i in range(1, MAX_GRAPHS + 2) if f'график {i}' not in used)

    def create_graph(self,adapter=None):
        check_graphs(self.graphs, self.active_id)
        if len(self.graphs) >= MAX_GRAPHS:
            raise ValueError(f'Достигнут предел: {MAX_GRAPHS} графиков.')
        graph = GraphDocument(self.unique_name(),adapter) if adapter is not None else GraphDocument.blank(self.unique_name())
        self._attach(graph)
        self.commit('Новый график', graphs=(*self.graphs, graph), active=graph.id)
        return graph.id

    def rename_graph(self, graph_id, name):
        graph = replace(self.graph(graph_id), name=name.strip())
        self.commit('Имя графика', graphs=tuple(graph if g.id == graph.id else g for g in self.graphs))

    def remove_graph(self, graph_id):
        self.graph(graph_id)
        graphs = tuple(g for g in self.graphs if g.id != graph_id)
        if not graphs:
            raise ValueError('В проекте нужен хотя бы один график.')
        book = self._book.change(bindings=tuple(b for b in self._book.bindings if b.graph_id != graph_id))
        self.commit('Удаление графика', book=book, graphs=graphs,
                    active=graphs[0].id if self.active_id == graph_id else None)

    def prepare_sheet(self, sheet, cancel=None, *, operations=None, force=()):
        """Read immutable input and compute only affected columns and XY pairs."""
        old_book = self._book
        previous = next((s for s in old_book.worksheets if s.id == sheet.id), None)
        operations = old_book.operations if operations is None else operations
        draft = old_book.put(sheet, operations=operations)
        sheet, revised = recalculate_derived(sheet, previous, operations=operations,
            old_operations=old_book.operations, force=force, cancel=cancel)
        local = {op.id: op for op in revised}
        operations = tuple(local.get(op.id, op) for op in operations)
        if previous and previous.name == sheet.name and previous.columns == sheet.columns and previous.masks == sheet.masks and previous.source == sheet.source and previous.samples == sheet.samples and previous.sample_name==sheet.sample_name and operations == old_book.operations:
            return old_book, old_book, ()
        book = replace(draft, worksheets=tuple(sheet if sh.id == sheet.id else sh for sh in draft.worksheets),
                       operations=operations)
        bindings = []
        for binding in book.bindings:
            if binding.worksheet_id != sheet.id or previous is None:
                continue
            if previous.masks != sheet.masks or not all(a.values is b.values for a, b in zip(binding.columns(previous), binding.columns(sheet))):
                bindings.append(binding)
        if bindings:
            require_memory(sum(series_size(sheet, b.start, b.stop) for b in bindings) * 64,
                           'Обновление связанных кривых')
        affected = []
        cache = {}
        for binding in bindings:
            if cancel is not None and cancel.is_set():
                raise InterruptedError('Вычисление отменено.')
            curve=self.graph(binding.graph_id).document.objects.get(binding.curve_id)
            if curve is None:
                raise ValueError('Кривая изменилась. Повторите расчёт.')
            kind=curve.kind
            spec = binding.x_id, binding.y_id, binding.start, binding.stop, binding.missing,kind
            if spec not in cache:
                cache[spec] = PreparedXY.create(*binding.xy(sheet),kind)
            affected.append((binding, cache[spec]))
        return old_book, book, tuple(affected)

    def apply_sheet(self, prepared, label, *, add=None):
        old_book, book, affected = prepared
        if old_book is not self._book:
            raise ValueError('Таблица уже изменилась. Повторите операцию.')
        changes = {}
        for binding, values in affected:
            d = self.graph(binding.graph_id).document
            curve = d.objects[binding.curve_id]
            data = values.register(d,curve.kind)
            if any(curve.data[key] != value for key, value in data.items()):
                changes.setdefault(d, {})[curve.id] = {'data': {**curve.data, **data}}
        new_bindings = ()
        graph = None
        if add is not None:
            sheet, graph_id, layer, curves, style = add
            if layer is None:
                if len(self.graphs)>=MAX_GRAPHS:
                    raise ValueError('Достигнут предел графиков проекта.')
                graph=replace(GraphDocument.blank(self.unique_name()),id=graph_id)
                layer=next(o.id for o in graph.document.objects.values() if o.kind=='layer')
                self._attach(graph)
            d = graph.document if graph else self.graph(graph_id).document
            try:
                new_bindings, patches = curve_patches(d,sheet,layer,style,curves,keep_limits=graph is None)
                changes.setdefault(d,{}).update(patches)
                book=replace(book,bindings=book.bindings+new_bindings)
            except Exception:
                if graph:
                    self._known.pop(graph.id,None)
                    self.worksheet_curves.pop(graph.id,None)
                    graph.adapter.close()
                raise
        try:
            self.commit(label,book=book,changes=changes,
                        graphs=(*self.graphs,graph) if graph else None,active=graph.id if graph else None)
        except Exception:
            if graph:
                self._known.pop(graph.id,None)
                self.worksheet_curves.pop(graph.id,None)
                graph.adapter.close()
            raise
        if new_bindings:
            self.worksheet_curves[graph_id].update(b.curve_id for b in new_bindings)

    def put_layout(self,layout):
        items=tuple(layout if item.id==layout.id else item for item in self._book.layouts)
        if all(item.id!=layout.id for item in items):
            items+= (layout,)
        self.commit('Сохранение макета',book=self._book.change(layouts=items))

    def remove_layout(self,ident):
        self.commit('Удаление макета',book=self._book.change(
            layouts=tuple(item for item in self._book.layouts if item.id!=ident)))

    def put(self, sheet, label):
        self.apply_sheet(self.prepare_sheet(sheet), label)

    def analysis(self, ident):
        for operation in self._book.operations:
            if operation.id == ident:
                return operation
        raise ValueError('Операция анализа отсутствует.')

    def prepare_analysis(self, operation, cancel=None, *, target=None, force=False):
        book = self._book
        sheet = book.sheet(operation.sheet_id)
        previous = next((op for op in book.operations if op.id == operation.id), None)
        if previous is None:
            from .plot_analysis import MAX_OPERATIONS, output_labels
            count = len(operation.outputs)
            check_size(sheet.rows, len(sheet.columns) + count)
            if len(book.operations) >= MAX_OPERATIONS or sum(
                    sh.rows * len(sh.columns) for sh in book.worksheets) + count * sheet.rows > MAX_WORKBOOK_CELLS:
                raise ValueError('Лимит книги при добавлении результатов анализа.')
            require_memory(sheet.rows * (128 + count * 8), 'Новые результаты анализа')
            source = sheet.column(operation.y_id).name
            labels = output_labels(operation.method,operation.options)
            columns = tuple(Column((f'{source} · {label}')[:1024], np.full(sheet.rows, np.nan),
                                   id=key, role='X' if key==operation.output_x else 'Y', analysis_id=operation.id)
                            for key, label in zip(operation.outputs, labels))
            sheet = replace(sheet, columns=sheet.columns + columns)
            operations = book.operations + (operation,)
        else:
            if (operation.outputs, operation.sheet_id, operation.method, operation.x_id, operation.y_id) != (
                    previous.outputs, previous.sheet_id, previous.method, previous.x_id, previous.y_id):
                raise ValueError('Существующая операция должна сохранить метод и выходы.')
            if previous.output_x != operation.output_x:
                raise ValueError('Для новой сетки X создайте отдельную операцию.')
            operations = tuple(operation if op.id == operation.id else op for op in book.operations)
        prepared = self.prepare_sheet(sheet, cancel, operations=operations,
                                      force=(operation.id,) if force else ())
        add = None
        if target is not None:
            graph_id, layer = target
            current = prepared[1].sheet(sheet.id)
            style = 'Scatter' if operation.method=='peaks' else 'Line'
            from .plot_analysis import NONLINEAR
            ids = (operation.outputs[::2] if operation.method=='joint' else
                   (operation.outputs[0],*operation.outputs[2:]) if operation.method in NONLINEAR else operation.outputs[:1])
            curves = self.prepare_curves(current, operation.output_x, ids,
                                         style, None, None, graph_id, cancel)
            add = (current, graph_id, layer, curves, style)
        return prepared, add

    def prepare_all_analysis(self, cancel):
        book = self._book
        sheets, updates, affected = {}, {}, []
        for sheet in book.worksheets:
            ids = tuple(op.id for op in book.operations if op.sheet_id==sheet.id)
            if ids:
                original, revised, curves = self.prepare_sheet(sheet,cancel,force=ids)
                if original is not book:
                    raise ValueError('Проект изменился во время пересчёта.')
                sheets[sheet.id] = revised.sheet(sheet.id)
                updates.update((op.id,op) for op in revised.operations if op.sheet_id==sheet.id)
                affected.extend(curves)
        result = replace(book,worksheets=tuple(sheets.get(s.id,s) for s in book.worksheets),
                         operations=tuple(updates.get(op.id,op) for op in book.operations))
        if result == book:
            result = book
        return book,result,tuple(affected)

    def materialize_analysis(self, ident):
        op = self.analysis(ident)
        sheet = self._book.sheet(op.sheet_id)
        sheet = replace(sheet, columns=tuple(replace(c, analysis_id=None) if c.id in op.outputs else c
                                              for c in sheet.columns))
        book = self._book.put(sheet, operations=tuple(o for o in self._book.operations if o.id != ident))
        self.commit('Материализация анализа', book=book)

    def dependent_columns(self, sheet, sources):
        initial = set(sources)
        impacted = set(initial)
        operations = self._book.operations
        while True:
            extra = dependents(sheet, impacted, operations)
            for op in operations:
                if op.sheet_id == sheet.id and set(op.outputs) & impacted:
                    extra.update(op.outputs)
            if extra <= impacted:
                return impacted - initial
            impacted.update(extra)

    def remove_source(self, sheet, column_ids=None, *, strategy=None):
        book = self._book
        if column_ids is None:
            sheets = tuple(s for s in book.worksheets if s.id != sheet.id)
            bindings = tuple(b for b in book.bindings if b.worksheet_id != sheet.id)
            operations = tuple(op for op in book.operations if op.sheet_id != sheet.id)
        else:
            columns = set(column_ids)
            derived = self.dependent_columns(sheet, columns)
            if derived and strategy not in ('materialize', 'delete'):
                raise ValueError('Выберите, что сделать с зависимыми столбцами.')
            if strategy == 'delete':
                columns.update(derived)
            from .plot_cells import referenced_columns
            order=[c.id for c in sheet.columns]
            if any(referenced_columns(tree,order)&columns for c in sheet.columns if c.id not in columns
                   for _,tree in c.cell_formulas):
                raise ValueError('Столбец используется в формулах ячеек этого листа.')
            detached = columns | derived
            operations = tuple(op for op in book.operations if op.sheet_id != sheet.id or
                               not set(op.outputs) & detached)
            remaining = tuple(replace(c, formula=None, analysis_id=None)
                              if strategy == 'materialize' and c.id in derived else c
                              for c in sheet.columns if c.id not in columns)
            updated = replace(sheet, columns=remaining)
            sheets = tuple(updated if s.id == sheet.id else s for s in book.worksheets)
            bindings = tuple(b for b in book.bindings if b.worksheet_id != sheet.id or
                             not {b.x_id, b.y_id} & columns)
        self.commit('Удаление источника', book=book.change(worksheets=sheets, bindings=bindings,
                                                           operations=operations))

    def add_curve(self, sheet, x_id, y_id, layer, style, start=None, stop=None):
        return self.add_curves(sheet, x_id, (y_id,), layer, style, start, stop)[0]

    def prepare_curves(self, sheet, x_id, y_ids, style, start, stop, graph_id, cancel=None):
        if style not in STYLES or not y_ids or len(set(y_ids)) != len(y_ids):
            raise ValueError('Выберите тип графика и разные столбцы Y.')
        require_memory(len(y_ids) * series_size(sheet, start, stop) * 64, 'Построение связанных кривых')
        result = []
        for y_id in y_ids:
            if cancel is not None and cancel.is_set():
                raise InterruptedError('Построение отменено.')
            binding = DataBinding(graph_id, new_id(), sheet.id, x_id, y_id, start, stop,
                                  'skip' if style == 'Scatter' else 'gap')
            x, y = binding.xy(sheet)
            if not (np.isfinite(x) & np.isfinite(y)).any():
                raise ValueError(f'Для «{sheet.column(y_id).name}» нет пар чисел X/Y.')
            result.append((binding, PreparedXY.create(x,y,'scatter' if style=='Scatter' else 'line')))
        return tuple(result)

    def add_curves(self, sheet, x_id, y_ids, layer, style, start=None, stop=None, *, graph_id=None, new=False):
        graph_id = new_id() if new else self.graph(graph_id).id
        prepared = self.prepare_curves(sheet, x_id, y_ids, style, start, stop, graph_id)
        return self.apply_curves(sheet, layer, style, graph_id, new, prepared)

    def apply_curves(self, sheet, layer, style, graph_id, new, prepared):
        if self._book.sheet(sheet.id) is not sheet:
            raise ValueError('Таблица уже изменилась. Повторите построение.')
        if new and len(self.graphs) >= MAX_GRAPHS:
            raise ValueError(f'Достигнут предел: {MAX_GRAPHS} графиков.')
        graph = replace(GraphDocument.blank(self.unique_name()), id=graph_id) if new else self.graph(graph_id)
        d = graph.document
        try:
            if new:
                layer = next(o.id for o in d.objects.values() if o.kind == 'layer')
            bindings, patches = curve_patches(d, sheet, layer, style, prepared)
            if new:
                self._attach(graph)
            book = self._book.change(bindings=self._book.bindings + bindings)
            self.commit('Построение XY', book=book, changes={d: patches},
                        graphs=(*self.graphs, graph) if new else None, active=graph.id if new else None)
        except Exception:
            if new:
                self._known.pop(graph.id, None)
                self.worksheet_curves.pop(graph.id, None)
                graph.document.coordinator = None
                graph.adapter.close()
            raise
        ids = [b.curve_id for b in bindings]
        self.worksheet_curves[graph.id].update(ids)
        return ids

    def set_roi(self, binding, limits):
        current = self.binding(binding.curve_id, binding.graph_id)
        if current is None:
            raise ValueError('Кривая больше не связана с листом.')
        revised = replace(current, roi=limits)
        if revised != current:
            self.commit('Область анализа X', book=self._book.change(
                bindings=tuple(revised if b == current else b for b in self._book.bindings)))

    def binding(self, curve_id, graph_id=None):
        graph_id = graph_id or self.active_id
        return next((b for b in self._book.bindings if b.curve_id == curve_id and b.graph_id == graph_id), None)

    def change_source(self, curve_id, sheet, x_id, y_id, start=None, stop=None):
        previous = self.binding(curve_id)
        if previous is None:
            raise ValueError('Связь кривой с таблицей отсутствует.')
        updated = replace(previous, worksheet_id=sheet.id, x_id=x_id, y_id=y_id, start=start, stop=stop)
        if updated == previous:
            return
        x, y = updated.xy(sheet)
        if not (np.isfinite(x) & np.isfinite(y)).any():
            raise ValueError('В выбранных столбцах нет пар чисел X/Y.')
        d = self.document
        curve = d.objects[curve_id]
        data = {**curve.data, **plot_data(d, curve.kind, x, y)}
        book = self._book.change(bindings=tuple(updated if b == previous else b for b in self._book.bindings))
        self.commit('Изменение источника кривой', book=book, changes={d: {curve_id: {'data': data}}})

    def remove_curves(self, ids):
        selected = {curve for curve in ids if self.binding(curve)}
        if selected:
            book = self._book.change(bindings=tuple(b for b in self._book.bindings
                if b.graph_id != self.active_id or b.curve_id not in selected))
            self.commit('Удаление кривых', book=book, changes={self.document: dict.fromkeys(selected)})

    def reset_plot(self):
        d = self.document
        keep = self.worksheet_curves[self.active_id]
        patches = {key: deepcopy(d.baseline.get(key)) for key in set(d.objects) | set(d.baseline) if key not in keep}
        for key in keep & d.objects.keys():
            curve = d.objects[key]
            record = d.baseline.get(key)
            parent = d.parent_layer(curve) if curve.parent and patches.get(curve.parent, True) is None else curve.parent
            patches[key] = {'parent': parent, 'properties': record['properties'] if record else {}}
        d.changes(patches, 'Исходное оформление')


def series_size(sheet, start, stop):
    return max(0, min(stop if stop is not None else sheet.rows, sheet.rows) - (start or 0))


def curve_patches(document, sheet, layer, style, prepared, *, keep_limits=False):
    if (layer not in document.objects or document.objects[layer].kind != 'layer' or
            document.objects[layer].properties.get('projection') != 'rectilinear'):
        raise ValueError('Для XY-кривой выберите декартов слой.')
    plots = [o for o in document.objects.values() if o.kind in PLOTS and document.parent_layer(o) == layer]
    patches = {}
    for index, (binding, values) in enumerate(prepared):
        curve = make_curve(document, binding, layer, sheet.column(binding.y_id).name,
                           style, len(plots) + index, values)
        if keep_limits:
            curve.properties['linestyle'] = '--'
        patches[curve.id] = curve.record()
    patches.update(preserve_legend_membership(document, layer))
    if not plots and not keep_limits:
        patches.update(initial_limits(document, layer, [(values.x, values.y) for _,values in prepared]))
        first=prepared[0][0]
        x=sheet.column(first.x_id)
        ys=[sheet.column(binding.y_id) for binding,_ in prepared]
        y_unit=ys[0].units if all(col.units==ys[0].units for col in ys) else ''
        labels={'x':x.name+(' ['+x.units+']' if x.units else ''),
                'y':(ys[0].name if len(ys)==1 else 'Y')+(' ['+y_unit+']' if y_unit else '')}
        for axis in document.objects.values():
            if (axis.kind=='axis' and document.parent_layer(axis)==layer and not axis.data.get('linked') and
                    axis.properties.get('label') in ('','X','Y','x','y')):
                patches.setdefault(axis.id,{}).setdefault('properties',{})['label']=labels[axis.data['coordinate']]
    return tuple(binding for binding, _ in prepared), patches


def make_curve(d, binding, layer, name, style, index, values):
    from matplotlib import colormaps
    from matplotlib.colors import to_hex, to_rgba
    from matplotlib.lines import Line2D
    from matplotlib.markers import MarkerStyle

    family, color_index = divmod(index, 10)
    ink = to_hex(colormaps['tab10'](color_index))
    symbol = ('o', 's', '^', 'D', 'v', 'P', 'X', '<', '>', '*')[family % 10]
    dash = ('-', '--', '-.', ':')[family % 4]
    kind = 'scatter' if style == 'Scatter' else 'line'
    data = values.register(d,kind)
    if kind == 'line':
        properties = line_style(Line2D([], [], color=ink, linestyle=dash,
                                       marker=symbol if style == 'Line + Symbols' else 'None'))
    else:
        marker = MarkerStyle(symbol)
        path = marker.get_path().transformed(marker.get_transform())
        rgba = d.array([to_rgba(ink)])
        data.update(sizes=d.array([36.]), facecolors=rgba, edgecolors=rgba,
                    paths=[{'vertices': d.array(path.vertices), 'codes': d.array(path.codes)}])
        properties = dict(color=ink, edgecolor=ink, linewidth=1., markersize=6., marker=symbol,
                          visible=True, alpha=1., zorder=2.)
    return PlotObject(binding.curve_id, kind, layer, name, properties, data)


def preserve_legend_membership(document, layer):
    patches = {}
    for legend in document.objects.values():
        if legend.kind != 'legend' or not legend.properties['visible'] or legend.properties['selected']:
            continue
        on_page = document.objects[legend.parent].kind == 'page'
        if not on_page and document.parent_layer(legend) != layer:
            continue
        members = [o.id for o in document.objects.values() if o.kind in ('line', 'scatter', 'bar', 'errorbar')
                   and (on_page or document.parent_layer(o) == layer)]
        if legend.data.get('custom_handles'):
            members.append('__custom__')
        patches[legend.id] = {'properties': {'selected': ' '.join(members) or '__none__'}}
    return patches


def initial_limits(document, layer, series):
    from matplotlib.transforms import nonsingular
    patches = {}
    for axis in document.objects.values():
        if axis.kind != 'axis' or axis.parent != layer or axis.data.get('linked'):
            continue
        p = axis.properties
        if (p['minimum'], p['maximum'], p['scale'], p['auto']) != (0., 1., 'linear', False):
            continue
        coord = 0 if axis.data['coordinate'] == 'x' else 1
        lo = min(float(np.nanmin(pair[coord])) for pair in series)
        hi = max(float(np.nanmax(pair[coord])) for pair in series)
        lo, hi = nonsingular(lo, hi, expander=.05)
        margin = (hi - lo) * .05
        if np.isfinite([lo - margin, hi + margin]).all():
            lo, hi = lo - margin, hi + margin
        patches[axis.id] = {'properties': {'minimum': float(lo), 'maximum': float(hi)}}
    return patches
