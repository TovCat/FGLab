"""Restricted vector formulas with stable column UUIDs in a declarative tree."""
import ast
from dataclasses import replace
import math
from operator import add, sub, mul, truediv, pow, neg

import numpy as np

_BINARY = {ast.Add: ('+', add), ast.Sub: ('-', sub), ast.Mult: ('*', mul),
           ast.Div: ('/', truediv), ast.Pow: ('**', pow)}
_FUNCTIONS = {name: getattr(np, name) for name in ('abs', 'sqrt', 'log', 'log10', 'exp', 'sin', 'cos')}
_OPERATIONS = {symbol: (2, operation) for symbol, operation in _BINARY.values()}
_OPERATIONS.update({name: (1, func) for name, func in _FUNCTIONS.items()})
_OPERATIONS.update({'neg': (1, neg), 'max': (1, lambda x: np.max(
    np.where(np.isfinite(x), x, -np.inf), initial=-np.inf))})
MAX_NODES = 128
MAX_DEPTH = 24


def canonical(tree):
    """Validate an untrusted persisted expression and convert lists to tuples."""
    from .plot_workbook import valid_id

    count = 0

    def visit(node, depth):
        nonlocal count
        count += 1
        if count > MAX_NODES or depth > MAX_DEPTH:
            raise ValueError('Формула слишком сложна.')
        if not isinstance(node, (tuple, list)) or not node or not isinstance(node[0], str):
            raise ValueError('Некорректная структура формулы.')
        op, *args = node
        if op == 'number' and len(args) == 1 and type(args[0]) in (int, float) and math.isfinite(args[0]):
            return op, float(args[0])
        if op == 'column' and len(args) == 1 and valid_id(args[0]):
            return op, args[0]
        if op in _OPERATIONS and len(args) == _OPERATIONS[op][0]:
            return (op, *(visit(child, depth + 1) for child in args))
        raise ValueError('Недопустимая операция или ссылка в формуле.')

    try:
        return visit(tree, 0)
    except OverflowError as exc:
        raise ValueError('Число вне диапазона float64.') from exc


def parse(text, references):
    """References are the per-dialog mapping of c1/c2 labels to column UUIDs."""
    if not 1 <= len(text.strip()) <= 2048:
        raise ValueError('Введите формулу длиной до 2048 символов.')

    def convert(node, depth=0):
        if depth > MAX_DEPTH:
            raise ValueError('Формула слишком сложна.')
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return 'number', node.value
        if isinstance(node, ast.Name):
            if node.id not in references:
                raise ValueError(f'Неизвестная ссылка «{node.id}». Выберите столбец из списка.')
            return 'column', references[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
            return (_BINARY[type(node.op)][0], convert(node.left, depth + 1), convert(node.right, depth + 1))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return 'neg', convert(node.operand, depth + 1)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and
                node.func.id in _FUNCTIONS.keys() | {'max'} and len(node.args) == 1 and not node.keywords):
            return node.func.id, convert(node.args[0], depth + 1)
        raise ValueError('Допустимы ссылки c1, c2, числа, арифметика и функции из подсказки.')

    try:
        return canonical(convert(ast.parse(text.strip(), mode='eval').body))
    except (SyntaxError, RecursionError, OverflowError) as exc:
        raise ValueError('Ошибка синтаксиса формулы.') from exc


def references(tree):
    op, *args = tree
    if op == 'column':
        return {args[0]}
    if op == 'number':
        return set()
    return set().union(*(references(child) for child in args))


def expression(tree, aliases):
    op, *args = tree
    if op == 'column':
        return aliases[args[0]]
    if op == 'number':
        return repr(args[0]).removesuffix('.0')
    rendered = [expression(child, aliases) for child in args]
    if op == 'neg':
        return f'(-{rendered[0]})'
    if len(args) == 2:
        return f'({rendered[0]} {op} {rendered[1]})'
    return f'{op}({rendered[0]})'


def analysis_outputs(sheet, operations):
    columns = {column.id: column for column in sheet.columns}
    outputs = {}
    for operation in operations:
        if operation.sheet_id != sheet.id:
            continue
        if not set(operation.inputs) <= columns.keys():
            raise ValueError('Вход анализа отсутствует на исходном листе.')
        for key in operation.outputs:
            if key in outputs or key not in columns or columns[key].analysis_id != operation.id:
                raise ValueError('Некорректный или дублированный выход анализа.')
            outputs[key] = operation
    if {column.id for column in sheet.columns if column.analysis_id} != outputs.keys():
        raise ValueError('Столбец анализа не связан с операцией.')
    return outputs


def topology(sheet, operations=()):
    """Return formulas and their direct dependencies in stable dependency order."""
    known = {column.id for column in sheet.columns}
    dependencies = {column.id: references(column.formula) for column in sheet.columns if column.formula}
    dependencies.update((key, set(op.inputs)) for key, op in analysis_outputs(sheet, operations).items())
    if any(not sources <= known for sources in dependencies.values()):
        raise ValueError('В формуле указан отсутствующий столбец.')
    order = []
    done = known - dependencies.keys()
    pending = dict(dependencies)
    while pending:
        ready = [key for key, sources in pending.items() if sources <= done]
        if not ready:
            raise ValueError('Циклическая зависимость вычисляемых столбцов.')
        for key in ready:
            order.append((key, pending.pop(key)))
        done.update(ready)
    return order


def dependents(sheet, sources, operations=()):
    impacted = set(sources)
    for key, inputs in topology(sheet, operations):
        if inputs & impacted:
            impacted.add(key)
    return impacted - set(sources)


def evaluate(tree, values, rows, cancel=None):
    def calculate(node):
        if cancel is not None and cancel.is_set():
            raise InterruptedError('Вычисление отменено.')
        op, *args = node
        if op == 'number':
            return np.float64(args[0])
        if op == 'column':
            return values[args[0]]
        operands = [calculate(child) for child in args]
        result = _OPERATIONS[op][1](*operands)
        valid = np.isfinite(result)
        # Keep input gaps even for operations like NaN ** 0.
        if op != 'max':
            for operand in operands:
                valid = valid & np.isfinite(operand)
        return np.where(valid, result, np.nan)

    with np.errstate(all='ignore'):
        result = np.broadcast_to(calculate(tree), (rows,)).copy()
    result.setflags(write=False)
    return result


def recalculate(sheet, previous=None, *, verify=False, cancel=None):
    return recalculate_derived(sheet, previous, verify=verify, cancel=cancel)[0]


def recalculate_derived(sheet, previous=None, *, operations=(), old_operations=(),
                        force=(), verify=False, cancel=None):
    from .plot_analysis import METHODS, NONLINEAR, calculate, cache_close, checkpoint, same_summary
    from .plot_cells import recalculate_cells
    sheet=recalculate_cells(sheet,verify=verify,cancel=cancel)
    order = topology(sheet, operations)
    if not order:
        return sheet, ()
    checkpoint(cancel)
    columns = {c.id: c for c in sheet.columns}
    output_owners = analysis_outputs(sheet, operations)
    old = {c.id: c for c in previous.columns} if previous else {}
    excluded = sheet.excluded_rows()
    mask_changed = previous is not None and sheet.masks != previous.masks
    prior_operations = {op.id: op for op in old_operations}
    updated = {}
    dirty = {key for key, column in columns.items()
             if key not in old or column.formula != old[key].formula or
             column.analysis_id != old[key].analysis_id or column.values is not old[key].values}
    if sheet.rows >= 50_000 and (dirty or force or operations != old_operations):
        from .geometry_memory import require_memory
        require_memory(sheet.rows * 8 * (MAX_DEPTH + len(order) + 16), 'Расчёт Worksheet')
    values = {key: column.values for key, column in columns.items()}
    cached_values = dict(values) if verify else None
    for key, inputs in order:
        checkpoint(cancel)
        operation = output_owners.get(key)
        check_saved_inputs = verify and any(values[i] is not cached_values[i] for i in inputs)
        if operation is None:
            if key not in dirty and not inputs & dirty:
                continue
            result = evaluate(columns[key].formula, values, sheet.rows, cancel)
            if verify:
                expected = evaluate(columns[key].formula, cached_values, sheet.rows, cancel) if check_saved_inputs else result
                if not np.allclose(columns[key].values, expected, rtol=1e-12, atol=0, equal_nan=True):
                    raise ValueError(f'Кеш формулы «{columns[key].name}» не совпадает с исходными данными.')
            candidates = ((key, result, columns[key].units),)
        else:
            if operation.id in updated:
                continue
            units = operation.source_units(columns)
            operation.validate_units(columns)
            old_op = prior_operations.get(operation.id)
            if (not verify and not mask_changed and operation.id not in force and old_op is not None and
                    operation.settings() == old_op.settings() and units == operation.units and
                    not (set(operation.outputs) | inputs) & dirty):
                updated[operation.id] = operation
                continue
            def run(arrays):
                extra = {'auxiliary': {k:arrays[k] for k in operation.inputs[2:]}} if operation.inputs[2:] else {}
                return calculate(operation, arrays[operation.x_id], arrays[operation.y_id], cancel, excluded=excluded, **extra)
            try:
                arrays, summary = run(values)
            except ValueError as exc:
                raise ValueError(f'{METHODS[operation.method]} · {columns[operation.y_id].name}. {exc}') from exc
            revised = replace(operation, units=units, summary=summary)
            updated[operation.id] = revised
            candidates = tuple((output, result, revised.output_units(i)) for i,(output,result)
                               in enumerate(zip(operation.outputs, arrays)))
            if verify:
                y = cached_values[operation.y_id]
                expected_arrays, expected_summary = (run(cached_values)
                    if check_saved_inputs else (arrays, summary))
                scale = float(np.max(np.abs(y[np.isfinite(y)]), initial=0))
                portable=operation.version>=4 and operation.method in NONLINEAR
                legacy_fit=operation.version==3 and operation.method in NONLINEAR
                if units != operation.units or not portable and not same_summary(operation.summary, expected_summary, scale,legacy_fit=legacy_fit):
                    raise ValueError('Сохранённые метрики или единицы анализа не совпадают с расчётом.')
                for i,(output, expected) in enumerate(zip(operation.outputs, expected_arrays)):
                    tolerance = scale if operation.method in ('fit','wfit',*NONLINEAR) else None
                    close=(np.allclose(columns[output].values,expected,rtol=1e-6,atol=1e-8*scale,equal_nan=True)
                           if portable else np.allclose(columns[output].values,expected,rtol=1e-7,atol=1e-9*scale,equal_nan=True) if legacy_fit else cache_close(columns[output].values,expected,scale=tolerance))
                    if columns[output].units != revised.output_units(i) or not close:
                        raise ValueError(f'Кеш анализа «{columns[output].name}» не совпадает с расчётом.')
        for output, result, unit in candidates:
            current = columns[output]
            if not np.array_equal(current.values, result, equal_nan=True):
                values[output] = result
                columns[output] = replace(current, values=result, units=unit)
                dirty.add(output)
            elif current.units != unit:
                columns[output] = replace(current, units=unit)
    return replace(sheet, columns=tuple(columns[c.id] for c in sheet.columns)), tuple(
        updated[op.id] for op in operations if op.sheet_id == sheet.id)
