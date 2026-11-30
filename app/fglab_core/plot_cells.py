"""Bounded spreadsheet expressions, evaluated before column transforms."""
import ast
import re
from collections import deque
from dataclasses import replace
import math
import operator

import numpy as np

CELL = r'([A-Z]{1,3})([1-9][0-9]{0,6})'
ADDRESS = re.compile(CELL, re.I)
RANGE = re.compile(rf'\b{CELL}\s*:\s*{CELL}\b', re.I)
OPS = {'+': operator.add, '-': operator.sub, '*': operator.mul, '/': operator.truediv,
       '**': operator.pow}
BINARY = {ast.Add: '+', ast.Sub: '-', ast.Mult: '*', ast.Div: '/', ast.Pow: '**'}
SCALAR = {'ABS': abs, 'SQRT': math.sqrt, 'LOG': math.log, 'LOG10': math.log10,
          'EXP': math.exp, 'SIN': math.sin, 'COS': math.cos}
REDUCE = {'SUM': math.fsum, 'AVERAGE': lambda v: math.fsum(v)/len(v), 'MIN': min,
          'MAX': max, 'COUNT': len}
MAX_RANGE = 10_000
MAX_FORMULAS = 20_000
MAX_REFERENCES = 300_000


def canonical_cell(tree):
    from .plot_workbook import valid_id, MAX_ROWS
    count=0
    def walk(node,depth):
        nonlocal count
        count+=1
        if count>128 or depth>24 or not isinstance(node,(list,tuple)) or not node:
            raise ValueError('Недопустимая или слишком сложная формула ячейки.')
        op,*args=node
        if op=='number' and len(args)==1 and type(args[0]) in (int,float) and math.isfinite(args[0]):
            return op,float(args[0])
        if op=='missing' and not args:
            return (op,)
        if op=='cell' and len(args)==2 and valid_id(args[0]) and type(args[1]) is int and 0<=args[1]<MAX_ROWS:
            return op,*args
        if op=='range' and len(args)==4 and all(valid_id(k) for k in (args[0],args[2])) and all(
                type(n) is int and 0<=n<MAX_ROWS for n in (args[1],args[3])):
            return op,*args
        if isinstance(op,str) and ((op in OPS and len(args)==2) or
                (op in SCALAR.keys()|{'neg'} and len(args)==1) or (op in REDUCE and args)):
            return op,*(walk(x,depth+1) for x in args)
        raise ValueError('Недопустимая операция формулы.')
    try:
        return walk(tree,0)
    except OverflowError as error:
        raise ValueError('Число вне диапазона float64.') from error


def parse_cell(text,sheet):
    from .plot_workbook import letters
    source=text.strip().removeprefix('=').strip()
    if not 1<=len(source)<=2048:
        raise ValueError('Введите формулу длиной до 2048 символов.')
    aliases={letters(i):c.id for i,c in enumerate(sheet.columns)}
    def cell(name):
        m=ADDRESS.fullmatch(name)
        if not m or m[1].upper() not in aliases or int(m[2])>sheet.rows:
            raise ValueError(f'Ячейка {name} находится за пределами листа.')
        return aliases[m[1].upper()],int(m[2])-1
    def convert(node,depth=0):
        if depth>24:
            raise ValueError('Формула слишком сложна.')
        child=lambda n:convert(n,depth+1)
        if isinstance(node,ast.Constant) and type(node.value) in (int,float):
            return 'number',node.value
        if isinstance(node,ast.Name):
            return ('missing',) if node.id=='_MISSING' else ('cell',*cell(node.id))
        if isinstance(node,ast.BinOp) and type(node.op) in BINARY:
            return BINARY[type(node.op)],child(node.left),child(node.right)
        if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.USub,ast.UAdd)):
            result=child(node.operand)
            return ('neg',result) if isinstance(node.op,ast.USub) else result
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and not node.keywords:
            op=node.func.id.upper()
            if op=='_RANGE' and len(node.args)==2 and all(isinstance(a,ast.Name) for a in node.args):
                return 'range',*cell(node.args[0].id),*cell(node.args[1].id)
            if op in SCALAR.keys()|REDUCE.keys():
                return op,*(child(x) for x in node.args)
        raise ValueError('Используйте адреса A1, диапазоны A1:B10, арифметику и функции из подсказки.')
    source=RANGE.sub(lambda m:f'_RANGE({m[1]}{m[2]},{m[3]}{m[4]})',source)
    try:
        return canonical_cell(convert(ast.parse(source.replace('^','**').replace(';',',')
                                                .replace('#REF!','_MISSING'),mode='eval').body))
    except (SyntaxError,RecursionError) as error:
        raise ValueError('Ошибка синтаксиса формулы.') from error


def cell_expression(tree,sheet):
    from .plot_workbook import letters
    names={c.id:letters(i) for i,c in enumerate(sheet.columns)}
    def addr(key,row):
        return f'{names[key]}{row+1}' if key in names else '#REF!'
    def show(node):
        op,*args=node
        if op=='missing':return '#REF!'
        if op=='number':return repr(args[0]).removesuffix('.0')
        if op=='cell':return addr(*args)
        if op=='range':return f'{addr(*args[:2])}:{addr(*args[2:])}'
        if op=='neg':return f'(-{show(args[0])})'
        if op in OPS:return f'({show(args[0])}{op}{show(args[1])})'
        return f'{op}({",".join(map(show,args))})'
    return '='+show(tree)


def relocate(tree,row_map,removed=()):
    op,*args=tree
    if op in ('number','missing'):
        return tree
    if op in ('cell','range'):
        references=[(key,row_map(row)) for key,row in zip(args[::2],args[1::2])]
        if any(key in removed or row is None for key,row in references):
            return ('missing',)
        return op,*(v for pair in references for v in pair)
    return op,*(relocate(a,row_map,removed) for a in args)


def referenced_columns(tree,order):
    op,*args=tree
    if op=='cell':return {args[0]}
    if op=='range':
        a,b=sorted((order.index(args[0]),order.index(args[2])))
        return set(order[a:b+1])
    if op in ('number','missing'):return set()
    return set().union(*(referenced_columns(child,order) for child in args))


def recalculate_cells(sheet,verify=False,cancel=None):
    formulas={(column.id,row):tree for column in sheet.columns for row,tree in column.cell_formulas}
    if not formulas:
        if not any(c.cell_errors for c in sheet.columns):
            return sheet
        return replace(sheet, columns=tuple(replace(c, cell_errors=()) if c.cell_errors else c
                                            for c in sheet.columns))
    if len(formulas)>MAX_FORMULAS:
        raise ValueError(f'Лист поддерживает до {MAX_FORMULAS:,} формул ячеек.')
    columns={c.id:c for c in sheet.columns}
    ids=list(columns)
    indexes={key:i for i,key in enumerate(ids)}
    values={key:column.values for key,column in columns.items()}
    for key in {key for key,_ in formulas}:
        values[key]=values[key].copy()

    def cells(node):
        op,*args=node
        if op=='cell':
            yield tuple(args)
        elif op=='range':
            a,start,b,end=args
            if a not in indexes or b not in indexes:
                raise ValueError('В диапазоне указан отсутствующий столбец.')
            left,right=sorted((indexes[a],indexes[b]))
            first,last=sorted((start,end))
            if (right-left+1)*(last-first+1)>MAX_RANGE:
                raise ValueError(f'Диапазон ограничен {MAX_RANGE:,} ячейками.')
            for key in ids[left:right+1]:
                yield from ((key,row) for row in range(first,last+1))
        elif op not in ('number','missing'):
            for child in args:
                yield from cells(child)

    pending={}
    users={}
    total=0
    for target,tree in formulas.items():
        refs=set(cells(tree))
        total+=len(refs)
        if total>MAX_REFERENCES:
            raise ValueError('Слишком много ссылок в формулах листа.')
        if any(key not in columns or row>=sheet.rows or columns[key].derived for key,row in refs):
            raise ValueError('Формулы ячеек ссылаются на обычные ячейки этого листа.')
        links=refs&formulas.keys()
        pending[target]=len(links)
        for link in links:
            users.setdefault(link,[]).append(target)

    errors = {key: {} for key in columns}

    def evaluate(node):
        op,*args=node
        if op=='missing':return math.nan
        if op=='number':return args[0]
        if op=='cell':return float(values[args[0]][args[1]])
        if op=='range':return [float(values[key][row]) for key,row in cells(node)]
        parts=[evaluate(n) for n in args]
        if op in REDUCE:
            flat=[x for part in parts for x in (part if isinstance(part,list) else [part]) if math.isfinite(x)]
            return REDUCE[op](flat) if flat or op in ('SUM','COUNT') else math.nan
        if any(isinstance(x,list) for x in parts):
            raise ValueError('Используйте диапазоны внутри SUM, AVERAGE, MIN, MAX или COUNT.')
        if not all(math.isfinite(x) for x in parts):return math.nan
        if op=='neg':return -parts[0]
        return (OPS.get(op) or SCALAR[op])(*parts)

    def broken(tree):
        return tree[0] == 'missing' or (tree[0] not in ('cell','range','number') and
                                        any(broken(child) for child in tree[1:]))

    ready=deque(key for key,count in pending.items() if not count)
    done=0
    while ready:
        if cancel is not None and cancel.is_set():raise InterruptedError('Вычисление отменено.')
        key,row=target=ready.popleft()
        try:
            value=evaluate(formulas[target])
            if isinstance(value,list):
                raise ValueError('Используйте диапазоны внутри агрегирующей функции.')
            if not isinstance(value,(float,int)) or not math.isfinite(value):value=math.nan
        except (ArithmeticError,ValueError) as error:
            if str(error).startswith('Используйте диапазоны'):raise
            errors[key][row] = (str(error) if str(error) in ('#REF!', '#DIV/0!', '#NUM!') else
                                '#DIV/0!' if isinstance(error, ZeroDivisionError) else '#NUM!')
            value=math.nan
        if math.isnan(value) and broken(formulas[target]):
            errors[key][row] = '#REF!'
        if verify and not np.isclose(columns[key].values[row],value,rtol=1e-12,atol=0,equal_nan=True):
            raise ValueError('Сохранённое значение формулы ячейки не совпадает с расчётом.')
        values[key][row]=value
        done+=1
        for dest in users.get(target,()):
            pending[dest]-=1
            if not pending[dest]:ready.append(dest)
    if done!=len(formulas):
        raise ValueError('Циклическая зависимость формул ячеек.')
    return replace(sheet,columns=tuple(c if (np.array_equal(c.values,values[c.id],equal_nan=True) and
                                           c.cell_errors == tuple(sorted(errors[c.id].items())))
                                     else replace(c,values=values[c.id],cell_errors=tuple(sorted(errors[c.id].items())))
                                     for c in sheet.columns))
