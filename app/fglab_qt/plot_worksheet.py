"""Worksheet Model/View controls and the delimited-text import preview."""
from dataclasses import asdict, replace
from pathlib import Path
import json
import csv
import io

import numpy as np
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QItemSelection, QItemSelectionModel, Qt, QTimer, QSettings
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QFileDialog, QComboBox, QDialog, QDialogButtonBox,
    QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton,
    QInputDialog, QSpinBox, QTableView, QToolButton, QVBoxLayout, QWidget)

from fglab_core.plot_table_import import ImportOptions, LinkedSource, fingerprint, read_input, refresh_source
from fglab_core.plot_workbook import Column, Worksheet, ROLES, check_size, letters, numeric
from fglab_core.plot_cells import cell_expression, parse_cell
from fglab_core.plot_formula import expression, parse, topology
from fglab_core.plot_worksheet_session import MAX_GRAPHS, STYLES
from .plot_keyboard import CanvasShortcuts
from .workers import LatestWorker

ROLE_LABELS = {'': 'Без назначения', 'X': 'X', 'Y': 'Y'}
DISPLAY, EDIT, TOOLTIP = (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole, Qt.ItemDataRole.ToolTipRole)


def style_data_table(view,theme=None):
    view.setAlternatingRowColors(False)
    view.setShowGrid(True)
    view.setGridStyle(Qt.PenStyle.SolidLine)
    p=theme or dict(raised='#ffffff',ink='#182638',outline='#d2dae4',panel='#f0f3f7',selected='#d8e8ff',accent='#175b9a')
    view.setProperty('gridAccent',p['accent'])
    view.setStyleSheet(f"""
        QTableView {{background:{p['raised']};color:{p['ink']};gridline-color:{p['outline']};
                    border:1px solid {p['outline']};selection-background-color:{p['selected']};selection-color:{p['ink']};}}
        QTableView::item {{border-radius:0;}}
        QHeaderView::section,QTableCornerButton::section {{background:{p['panel']};color:{p['ink']};border:0;
                                      border-right:1px solid {p['outline']};border-bottom:1px solid {p['outline']};padding:3px;}}
        QTableView QLineEdit {{background:{p['raised']};color:{p['ink']};border:1px solid {p['accent']};}}
    """)

def value_text(value):
    return '' if np.isnan(value) else str(float(value)).removesuffix('.0')


def input_number(text):
    return numeric(str(text), ',' if ',' in str(text) else '.')


class WorksheetView(QTableView):
    def paintEvent(self,event):
        super().paintEvent(event)
        painter=QPainter(self.viewport())
        painter.setPen(QPen(QColor(self.property('gridAccent') or '#175b9a'),2))
        h,v=self.horizontalHeader(),self.verticalHeader()
        for span in self.selectionModel().selection() if self.selectionModel() else ():
            x,y=h.sectionViewportPosition(span.left()),v.sectionViewportPosition(span.top())
            right=h.sectionViewportPosition(span.right())+h.sectionSize(span.right())
            bottom=v.sectionViewportPosition(span.bottom())+v.sectionSize(span.bottom())
            painter.drawRect(x+1,y+1,max(0,right-x-3),max(0,bottom-y-3))


class WorksheetModel(QAbstractTableModel):
    def __init__(self, pane):
        super().__init__(pane)
        self.pane = pane
        self.sheet = None
        self.cell_errors={}
        self.cell_formulas={}

    def set_sheet(self, sheet):
        old = self.sheet
        self.masks = dict(sheet.masks) if sheet else {}
        if old is sheet:
            return
        self.cell_errors={c.id:dict(c.cell_errors) for c in sheet.columns} if sheet else {}
        self.cell_formulas={c.id:dict(c.cell_formulas) for c in sheet.columns} if sheet else {}
        if (old is None or sheet is None or old.id != sheet.id or old.rows != sheet.rows or
                [c.id for c in old.columns] != [c.id for c in sheet.columns]):
            self.beginResetModel()
            self.sheet = sheet
            self.endResetModel()
            return
        self.sheet = sheet
        if sheet.rows and (sheet.samples!=old.samples or sheet.sample_name!=old.sample_name):self.headerDataChanged.emit(Qt.Orientation.Vertical,0,sheet.rows-1)
        for index, (before, after) in enumerate(zip(old.columns, sheet.columns)):
            if (before.values is not after.values or before.cell_formulas!=after.cell_formulas or
                    before.cell_errors!=after.cell_errors or old.masks!=sheet.masks or old.source!=sheet.source) and sheet.rows:
                self.dataChanged.emit(self.index(0, index), self.index(sheet.rows - 1, index), [DISPLAY, EDIT, TOOLTIP, Qt.ItemDataRole.BackgroundRole])
            if (before.name, before.role, before.units, before.formula, before.analysis_id, before.gaps) != (after.name, after.role, after.units, after.formula, after.analysis_id, after.gaps):
                self.headerDataChanged.emit(Qt.Orientation.Horizontal, index, index)

    def rowCount(self, parent=QModelIndex()):
        return self.sheet.rows if self.sheet is not None and not parent.isValid() else 0

    def columnCount(self, parent=QModelIndex()):
        return len(self.sheet.columns) if self.sheet is not None and not parent.isValid() else 0

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid() and self.sheet is not None and not self.sheet.columns[index.column()].derived and not (self.sheet.source and
                self.sheet.columns[index.column()].id in self.sheet.source.columns):
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def data(self, index, role=DISPLAY):
        if not index.isValid() or self.sheet is None:
            return None
        column = self.sheet.columns[index.column()]
        value = column.values[index.row()]
        if role in (DISPLAY, TOOLTIP) and column.cell_errors:
            code = self.cell_errors[column.id].get(index.row())
            if code:
                return code if role == DISPLAY else f'{code} · Ошибка вычисления формулы'
        if role==Qt.ItemDataRole.ForegroundRole and self.masks.get(index.row()):return QBrush(QColor('#272015'))
        if role in (TOOLTIP, Qt.ItemDataRole.BackgroundRole) and self.sheet.masks:
            reason = self.masks.get(index.row())
            if reason:
                return f'Исключено из графиков и анализа: {reason}' if role == TOOLTIP else QBrush(QColor('#ffe1ae'))
        if role == DISPLAY and not np.isnan(value):
            return format(value, '.10g')
        if role in (EDIT,TOOLTIP) and column.cell_formulas:
            tree=self.cell_formulas[column.id].get(index.row())
            if tree is not None:
                return cell_expression(tree,self.sheet)
        if role in (DISPLAY, EDIT, TOOLTIP):
            return value_text(value)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def headerData(self, section, orientation, role=DISPLAY):
        if orientation == Qt.Orientation.Vertical:
            if self.sheet and self.sheet.sample_name and 0<=section<self.sheet.rows:
                if role==DISPLAY:return self.sheet.samples[section] or str(section+1)
                if role==TOOLTIP:return f'{self.sheet.sample_name}: {self.sheet.samples[section]} · строка {section+1}'
            return str(section + 1) if role == DISPLAY else None
        if self.sheet is None or not 0 <= section < len(self.sheet.columns):
            return None
        column = self.sheet.columns[section]
        if role == DISPLAY:
            designation = f' [{column.role}]' if column.role else ''
            prefix = '∿ ' if column.analysis_id else 'ƒ ' if column.formula else ''
            return f'{letters(section)}{designation}  {prefix}{column.name}'+(f'\n[{column.units}]' if column.units else '')
        if role == TOOLTIP:
            result = f'{column.name} · {ROLE_LABELS[column.role]}'
            if column.units:
                result += f' · {column.units}'
            if column.source_file:
                result += f'\n{column.source_file} · столбец {column.source_column}'
            if column.formula:
                aliases = {c.id: f'{letters(i)} ({c.name})' for i, c in enumerate(self.sheet.columns)}
                result += f'\n{expression(column.formula, aliases)}'
                if column.gaps:
                    result += f'\nПропуски в результате: {column.gaps} (исходные пропуски или область определения).'

            if column.analysis_id:
                from fglab_core.plot_analysis import METHODS
                op = self.pane.studio.session.analysis(column.analysis_id)
                result += f'\nАнализ: {METHODS[op.method]} · пропусков: {column.gaps}'
            return result
        return None

    def setData(self, index, value, role=EDIT):
        if role != EDIT or not self.flags(index) & Qt.ItemFlag.ItemIsEditable or self.pane.studio.busy:
            return False
        try:
            sheet, row, column = self.sheet, index.row(), index.column()
            if sheet.columns[column].derived:
                raise ValueError('Измените формулу или параметры анализа.')
            if str(value).lstrip().startswith('='):
                tree=parse_cell(value,sheet)
                update=lambda:sheet.update_cell_formula(row,column,tree)
            else:
                number=input_number(value)
                update=lambda:sheet.update_block(row,column,[[number]])
            self.pane.studio.change_sheet(update,
                                           'Правка ячейки', work=sheet.rows * len(sheet.columns))
        except (ValueError, MemoryError) as exc:
            self.pane.studio.status.setText(f'{letters(index.column())}{index.row() + 1}: {exc}')
            return False
        return True


class WorksheetPane(QWidget):
    def __init__(self, studio):
        super().__init__(studio)
        self.studio = studio
        self.active_sheet = None
        self.previous_book = None
        self.sheet_selections = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        top = QHBoxLayout()
        layout.addLayout(top)
        self.sheets = QComboBox()
        self.sheets.setMinimumWidth(145)
        self.sheets.currentIndexChanged.connect(self.select_sheet)
        top.addWidget(self.sheets, 1)
        menu_button = QToolButton()
        menu_button.setText('Лист')
        menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.sheet_menu=menu = QMenu(menu_button)
        menu.addAction('Новый лист…', lambda: studio.safe(self.new_sheet))
        menu.addAction('Удалить текущий лист…', lambda: studio.safe(self.remove_sheet))
        menu.addSeparator()
        menu.addAction('Вставить строку', lambda: studio.safe(self.add_row))
        menu.addAction('Удалить строки', lambda: studio.safe(self.remove_rows))
        menu.addAction('Добавить столбец', lambda: studio.safe(self.add_column))
        menu.addAction('Новый вычисляемый столбец…', lambda: studio.safe(self.formula_column))
        menu.addSeparator()
        menu.addAction('Обновить подключённый файл', lambda: studio.safe(self.reload_source))
        menu.addAction('Указать новое расположение файла…', lambda: studio.safe(lambda: self.reload_source(True)))
        menu.addAction('Отсоединить файл', lambda: studio.safe(self.detach_source))
        menu.addSeparator()
        menu.addAction('Исключить выделенные строки…', lambda: studio.safe(self.mask_selection))
        menu.addAction('Вернуть выделенные строки', lambda: studio.safe(lambda: self.mask_selection(False)))
        menu.addAction('Сводка выделения…', lambda: studio.safe(self.selection_summary))
        menu.addAction('Проверить X…', lambda: studio.safe(self.check_x))
        menu.addAction('Заполнить формулу вниз', lambda: studio.safe(self.fill_formula_down))
        menu.addAction('Копировать только значения', lambda: studio.safe(lambda: self.copy_cells(values_only=True)))
        menu.addAction('Подогнать ширину столбцов', self.fit_columns)
        menu_button.setMenu(menu)
        top.addWidget(menu_button)
        if studio.embedded:menu_button.hide();self.sheets.hide()
        actions=QHBoxLayout()
        layout.addLayout(actions)
        self.build = QPushButton('Построить…')
        self.build.clicked.connect(lambda: studio.safe(self.build_curve))
        actions.addWidget(self.build)
        self.analyze = QPushButton('Анализ…')
        self.analyze.clicked.connect(lambda:studio.safe(lambda:studio.open_analysis(from_table=True)))
        actions.addWidget(self.analyze)
        self.import_button=QPushButton('Импорт…')
        self.import_button.clicked.connect(studio.import_data)
        actions.addWidget(self.import_button)
        self.export_button=QPushButton('Экспорт…')
        self.export_button.clicked.connect(lambda:self.export_data())
        actions.addWidget(self.export_button)
        if studio.embedded:
            for item in (self.import_button,self.export_button):item.hide()
        find=QPushButton('Найти…')
        find.clicked.connect(lambda:studio.safe(self.find_value))
        actions.addWidget(find)
        if studio.embedded:
            self.build.setText('Построить');self.analyze.setText('Анализ');find.setText('Найти')
            col=QPushButton('+ Столбец');col.setToolTip('Добавить числовой столбец в текущий лист.');col.clicked.connect(lambda:studio.safe(self.add_column));actions.addWidget(col)
            for key,title in (('undo','Отменить'),('redo','Повторить')):
                cmd=studio.commands[key];b=QToolButton();b.setDefaultAction(cmd);b.setToolTip(title);b.setText('↶' if key=='undo' else '↷');actions.addWidget(b)
        actions.addStretch()
        bar=QHBoxLayout()
        self.address=QLabel('—')
        self.address.setMinimumWidth(38)
        bar.addWidget(self.address)
        self.formula_entry=QLineEdit()
        self.formula_entry.setAccessibleName('Формула или значение ячейки')
        self.formula_entry.setPlaceholderText('=A1*2 или =AVERAGE(A1:A10)')
        self.formula_entry.setToolTip('Формулы этого листа: + − × ÷ ^, SUM, AVERAGE, MIN, MAX, COUNT, SQRT, ABS, LOG, LOG10, EXP, SIN, COS.')
        self.formula_entry.returnPressed.connect(self.write_formula_bar)
        bar.addWidget(self.formula_entry,1)
        layout.addLayout(bar)
        self.view = WorksheetView()
        self.view.setObjectName('worksheetTable')
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        style_data_table(self.view,getattr(studio,'_grid_theme',None))
        self.view.setTabKeyNavigation(True)
        self.view.setToolTip('Пустая ячейка означает пропуск. Ctrl+C / Ctrl+V · Delete · Ctrl+Z / Ctrl+Y')
        self.model = WorksheetModel(self)
        self.view.setModel(self.model)
        self.view.selectionModel().currentChanged.connect(self.sync_formula_bar)
        self.model.dataChanged.connect(lambda *_:self.sync_formula_bar())
        self.model.modelReset.connect(self.sync_formula_bar)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self.cell_menu)
        self.sync_formula_bar()
        horizontal = self.view.horizontalHeader()
        horizontal.setDefaultSectionSize(140)
        horizontal.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        horizontal.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        horizontal.customContextMenuRequested.connect(self.column_menu)
        horizontal.setSectionsClickable(True)
        horizontal.sectionDoubleClicked.connect(self.edit_header)
        self.view.verticalHeader().setSectionsClickable(True)
        self.selection_timer=QTimer(self)
        self.selection_timer.setSingleShot(True)
        self.selection_timer.setInterval(150)
        self.selection_timer.timeout.connect(self.describe_selection)
        self.view.selectionModel().selectionChanged.connect(lambda *_:self.selection_timer.start())
        self.selection_info=QLabel()
        self.selection_info.setWordWrap(True)
        self.selection_info.setAccessibleName('Сводка выделенных ячеек')
        layout.addWidget(self.selection_info)
        self.view.installEventFilter(self)
        self.view.viewport().installEventFilter(self)
        self.shortcut = CanvasShortcuts(self.view, {'C': lambda: studio.safe(self.copy_cells),
            'V': lambda: studio.safe(self.paste_cells),'G':lambda:studio.safe(self.go_to),
            'F':lambda:studio.safe(self.find_value)}, scope=self.view)
        layout.addWidget(self.view, 1)
        self.detail = QLabel()
        layout.addWidget(self.detail)
        self.refresh()

    def sync_formula_bar(self,*args):
        index=self.view.currentIndex()
        self.address.setText(f'{letters(index.column())}{index.row()+1}' if index.isValid() else '—')
        self.formula_entry.setEnabled(bool(index.flags()&Qt.ItemFlag.ItemIsEditable))
        self.formula_entry.setText(self.model.data(index,EDIT) or '')

    def write_formula_bar(self):
        if self.model.setData(self.view.currentIndex(),self.formula_entry.text()):
            self.view.setFocus()

    def edit_header(self,index):
        sheet=self.model.sheet
        if sheet is None or not 0<=index<len(sheet.columns) or self.studio.busy:
            return
        header=self.view.horizontalHeader()
        entry=QLineEdit(sheet.columns[index].name,header.viewport())
        entry.setGeometry(header.sectionViewportPosition(index),0,header.sectionSize(index),header.height())
        entry.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        def commit():
            if self.model.sheet is sheet:
                self.studio.safe(lambda:self.put(sheet.update_column(index,name=entry.text().strip()),'Название столбца'))
            entry.close()
        entry.returnPressed.connect(commit)
        entry.editingFinished.connect(entry.close)
        entry.show()
        entry.selectAll()
        entry.setFocus()

    def eventFilter(self, target, event):
        from PySide6.QtCore import QEvent
        if (target in (self.view, self.view.viewport()) and
                event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and
                event.key() == Qt.Key.Key_Delete and not event.modifiers()):
            event.accept()
            if event.type() == QEvent.Type.KeyPress:
                self.studio.safe(self.clear_cells)
            return True
        return super().eventFilter(target, event)

    def refresh(self):
        book = self.studio.session.workbook
        if self.previous_book is book:
            return
        previous = self.previous_book
        self.previous_book = book
        if self.active_sheet not in {s.id for s in book.worksheets}:
            self.active_sheet = book.worksheets[0].id if book.worksheets else None
        self.sheets.blockSignals(True)
        if previous is None or ([(s.id, s.name) for s in previous.worksheets] !=
                                [(s.id, s.name) for s in book.worksheets]):
            self.sheets.clear()
            for sheet in book.worksheets:
                self.sheets.addItem(sheet.name, sheet.id)
                self.sheets.setItemData(self.sheets.count()-1,sheet.name,TOOLTIP)
        self.sheets.setCurrentIndex(self.sheets.findData(self.active_sheet))
        self.sheets.blockSignals(False)
        self.select_sheet(self.sheets.currentIndex())

    def select_sheet(self, index):
        self.active_sheet = self.sheets.itemData(index) if index >= 0 else None
        self.studio.session.sheet = self.active_sheet
        sheet = self.studio.session.workbook.sheet(self.active_sheet) if self.active_sheet else None
        old=self.model.sheet
        if old is not None:
            spans=self.view.selectionModel().selection()
            selected=tuple((old.columns[col].id,span.top(),span.bottom()) for span in spans
                           for col in range(span.left(),span.right()+1))
            current=self.view.currentIndex()
            cursor=(old.columns[current.column()].id,current.row()) if current.isValid() else None
            self.sheet_selections[old.id]=(selected,cursor)
        self.model.set_sheet(sheet)
        if sheet is not None and (old is not sheet and (old is None or
                old.id!=sheet.id or [c.id for c in old.columns]!=[c.id for c in sheet.columns] or old.rows!=sheet.rows)):
            selected,cursor=self.sheet_selections.get(sheet.id,((),None))
            columns={c.id:i for i,c in enumerate(sheet.columns)}
            spans=QItemSelection()
            for key,top,bottom in selected:
                if key in columns and top<sheet.rows:
                    spans.select(self.model.index(top,columns[key]),self.model.index(min(bottom,sheet.rows-1),columns[key]))
            self.view.selectionModel().select(spans,QItemSelectionModel.SelectionFlag.ClearAndSelect)
            if cursor and cursor[0] in columns and cursor[1]<sheet.rows:
                self.view.setCurrentIndex(self.model.index(cursor[1],columns[cursor[0]]))
        ready = bool(sheet and len(sheet.columns) > 1 and sheet.rows)
        self.build.setEnabled(ready)
        self.analyze.setEnabled(ready)
        self.export_button.setEnabled(bool(sheet and sheet.columns))
        self.build.setToolTip('Выберите столбцы X и Y.' if ready else 'Нужен лист с двумя столбцами и данными.')
        self.analyze.setToolTip(self.build.toolTip())
        self.sheets.setToolTip(sheet.name if sheet else 'Листы проекта')
        info = f'{sheet.rows:,} строк · {len(sheet.columns)} столбцов' if sheet else (
            'Импортируйте CSV/TSV или выберите «Лист → Новый лист…».')
        gaps = sum(c.gaps for c in sheet.columns if c.formula) if sheet else 0
        if gaps:
            info += f' · ƒ Пропусков после вычислений: {gaps:,}'
        if sheet and sheet.source:
            available=Path(sheet.source.path).is_file()
            info += f' · Файл: {Path(sheet.source.path).name}'+('' if available else ' · источник недоступен')
        if sheet and sheet.masks:
            info += f' · Исключено: {len(sheet.masks)}'
        self.detail.setText(info)
        self.detail.setToolTip(f'{sheet.source.path}\nSHA-256: {sheet.source.sha256}' if sheet and sheet.source else info)
        if hasattr(self.studio,'worksheet'):
            self.studio.pages.refresh()
            self.studio.refresh_navigator()

    def cell_menu(self,point):
        index=self.view.indexAt(point)
        if index.isValid() and not self.view.selectionModel().isSelected(index):
            self.view.setCurrentIndex(index)
        menu=QMenu(self)
        for label,handler in (('Копировать',self.copy_cells),('Копировать значения',lambda:self.copy_cells(values_only=True)),
                              ('Вставить',self.paste_cells),('Очистить',self.clear_cells)):
            action=menu.addAction(label,lambda checked=False,f=handler:self.studio.safe(f))
            action.setEnabled(index.isValid())
        menu.addSeparator()
        menu.addAction('Перейти к ячейке…',lambda:self.studio.safe(self.go_to))
        menu.addAction('Найти значение…',lambda:self.studio.safe(self.find_value))
        menu.addAction('Сводка выделения…',lambda:self.studio.safe(self.selection_summary))
        menu.addAction('Построить…',lambda:self.studio.safe(self.build_curve))
        menu.addAction('Анализ…',lambda:self.studio.safe(lambda:self.studio.open_analysis(from_table=True)))
        menu.addAction('Источники и зависимости…',lambda:self.studio.workbench('relations'))
        menu.exec(self.view.viewport().mapToGlobal(point))

    def go_to(self):
        from PySide6.QtWidgets import QInputDialog
        address,ok=QInputDialog.getText(self,'Перейти к ячейке','Адрес или диапазон',text=self.address.text())
        if ok:
            self.select_address(address)

    def select_address(self,address):
        import re
        match=re.fullmatch(r'([A-Za-z]+)([1-9][0-9]*)(?::([A-Za-z]+)([1-9][0-9]*))?',address.strip())
        sheet=self.model.sheet
        if match is None or sheet is None:
            raise ValueError('Введите адрес, например A1 или A1:C20.')
        def column(word):
            result=0
            for letter in word.upper():
                result=result*26+ord(letter)-64
            return result-1
        a,b,c,d=match.groups()
        col1,row1=column(a),int(b)-1
        col2,row2=column(c or a),int(d or b)-1
        if max(row1,row2)>=sheet.rows or max(col1,col2)>=len(sheet.columns):
            raise ValueError('Диапазон выходит за границы листа.')
        top,bottom=sorted((row1,row2))
        left,right=sorted((col1,col2))
        first,last=self.model.index(top,left),self.model.index(bottom,right)
        selection=self.view.selectionModel()
        selection.setCurrentIndex(first,QItemSelectionModel.SelectionFlag.NoUpdate)
        selection.select(QItemSelection(first,last),QItemSelectionModel.SelectionFlag.ClearAndSelect)
        self.view.scrollTo(first)
        self.view.setFocus()

    def find_value(self):
        from PySide6.QtWidgets import QInputDialog
        text,ok=QInputDialog.getText(self,'Найти следующее значение','Число или NaN')
        if not ok:
            return
        self.find_next(input_number(text))

    def find_next(self,number):
        sheet=self.model.sheet
        if sheet is None:
            return
        current=self.view.currentIndex()
        start=(current.row(),current.column()) if current.isValid() else (-1,-1)
        following=[]
        first=[]
        for col,column in enumerate(sheet.columns):
            rows=np.flatnonzero(np.isnan(column.values) if np.isnan(number) else column.values==number)
            if not len(rows):
                continue
            first.append((int(rows[0]),col))
            position=np.searchsorted(rows,start[0],side='right' if col<=start[1] else 'left')
            if position<len(rows):
                following.append((int(rows[position]),col))
        candidates=following or first
        if not candidates:
            raise ValueError('Значение не найдено.')
        row,col=min(candidates)
        self.select_address(f'{letters(col)}{row+1}')

    def describe_selection(self):
        spans=self.view.selectionModel().selection()
        count=sum(span.width()*span.height() for span in spans)
        if not count:
            self.selection_info.clear()
            return
        if count>100_000:
            self.selection_info.setText(f'Выбрано ячеек · {count:,}')
            return
        values=[]
        sheet=self.model.sheet
        if sheet is None:
            return
        masked=0
        excluded=sheet.excluded_rows()
        for span in spans:
            keep=np.ones(span.height(),dtype=bool)
            local=excluded-span.top()
            keep[local[(local>=0)&(local<span.height())]]=False
            masked+=int((~keep).sum())*span.width()
            for col in range(span.left(),span.right()+1):
                values.append(sheet.columns[col].values[span.top():span.bottom()+1][keep])
        vector=np.concatenate(values)
        finite=vector[np.isfinite(vector)]
        label=f'Ячеек {count:,} · чисел {len(finite):,} · пропусков {count-masked-len(finite):,} · исключено {masked:,}'
        if len(finite):
            label+=f' · среднее {finite.mean():.7g} · Σ {finite.sum():.7g}'
        self.selection_info.setText(label)

    def selected_rows(self):
        return tuple(sorted({row for span in self.view.selectionModel().selection()
                             for row in range(span.top(), span.bottom()+1)}))

    def row_bounds(self):
        spans = self.view.selectionModel().selection()
        if not spans:
            return None, None
        intervals = sorted((s.top(), s.bottom()+1) for s in spans)
        first, end = intervals[0]
        for start, stop in intervals[1:]:
            if start > end:
                raise ValueError('Выберите непрерывный диапазон строк или снимите выделение.')
            end = max(end, stop)
        return first, end

    def reload_source(self, relocate=False):
        sheet = self.model.sheet
        if sheet is None or sheet.source is None:
            raise ValueError('Сначала импортируйте лист с подключением к файлу.')
        path = None
        if relocate:
            name, _ = QFileDialog.getOpenFileName(self, 'Найти исходный файл', '', 'Данные (*.csv *.tsv *.txt *.xlsx)')
            if not name:
                return
            path = Path(name)
            if path.suffix.lower() != Path(sheet.source.path).suffix.lower():
                raise ValueError('Выберите файл того же формата.')
        session = self.studio.session
        self.studio.background(lambda cancel: ('worksheet', session,
            session.prepare_sheet(refresh_source(sheet, cancel, path), cancel), 'Обновление источника'),
            'Обновление подключённого файла…')

    def detach_source(self):
        sheet = self.model.sheet
        if sheet and sheet.source:
            self.put(replace(sheet, source=None), 'Отсоединение файла')

    def mask_selection(self, mask=True):
        sheet, rows = self.model.sheet, self.selected_rows()
        if not sheet or not rows:
            raise ValueError('Выделите строки для изменения маски.')
        reason = None
        if mask:
            reason, ok = QInputDialog.getText(self, 'Исключение строк', 'Причина', text='Исключено вручную')
            if not ok:
                return
            reason = reason.strip()
        self.change_mask(sheet, rows, reason)

    def change_mask(self, sheet, rows, reason):
        self.studio.change_sheet(lambda: sheet.set_mask(rows, reason), 'Изменение маски',
                                 work=sheet.rows * len(sheet.columns))

    def fill_formula_down(self):
        from fglab_core.plot_cells import relocate
        sheet = self.model.sheet
        spans = self.view.selectionModel().selection()
        if sheet is None or len(spans) != 1 or spans[0].width() != 1 or spans[0].height() < 2:
            raise ValueError('Выберите один столбец, начиная с ячейки с формулой.')
        span = spans[0]
        col, top = span.left(), span.top()
        tree = dict(sheet.columns[col].cell_formulas).get(top)
        if tree is None:
            raise ValueError('Верхняя ячейка выделения должна содержать формулу A1.')
        def update():
            return sheet.update_cell_formulas(
                (row, col, relocate(tree, lambda index: index+row-top if index+row-top<sheet.rows else None))
                for row in range(top+1, span.bottom()+1))
        self.studio.change_sheet(update, 'Заполнение формулы вниз', work=sheet.rows * len(sheet.columns))

    def fit_columns(self):
        self.view.horizontalHeader().setResizeContentsPrecision(200)
        self.view.resizeColumnsToContents()

    def selection_summary(self):
        block = self.selected_block()
        if block is None:
            raise ValueError('Выделите ячейки.')
        top, _, selected, values = block
        keep = selected.copy()
        excluded = self.model.sheet.excluded_rows() - top
        keep[excluded[(excluded >= 0) & (excluded < len(keep))]] = False
        valid = values[keep & np.isfinite(values)]
        message = f'Чисел: {len(valid)} · пропусков: {keep.sum()-len(valid)} · исключено: {selected.sum()-keep.sum()}'
        if len(valid):
            message += f'\nМинимум: {valid.min():.10g} · максимум: {valid.max():.10g} · среднее: {valid.mean():.10g}'
        QMessageBox.information(self, 'Сводка выделения', message)

    def check_x(self):
        sheet = self.model.sheet
        if not sheet:
            return
        index = self.view.currentIndex()
        column = sheet.columns[index.column()] if index.isValid() else next(
            (c for c in sheet.columns if c.role == 'X'), sheet.columns[0])
        x = column.values[np.isfinite(column.values)]
        step = np.diff(x)
        monotone = bool(len(step) and (np.all(step > 0) or np.all(step < 0)))
        QMessageBox.information(self, 'Проверка X', f'{column.name} · конечных: {len(x)} · '
            f'пропусков: {sheet.rows-len(x)} · повторов: {len(x)-len(np.unique(x))} · '
            f'X ≤ 0: {np.count_nonzero(x<=0)}\nСтрогая монотонность: {"да" if monotone else "нет"}')

    def export_data(self, operation=None):
        from fglab_core.plot_table_export import export_table, export_xlsx, passport_path

        studio=self.studio
        if studio.busy:
            return
        if operation is not None:
            sheet=studio.session.workbook.sheet(operation.sheet_id)
            selected=(*dict.fromkeys(operation.inputs),*operation.outputs)
            order=(*dict.fromkeys(selected),*(c.id for c in sheet.columns if c.id not in selected))
        else:
            sheet=self.model.sheet
            if sheet is None or not sheet.columns:
                return
            chosen=self.view.selectionModel().selection()
            indexes={i for span in chosen for i in range(span.left(),span.right()+1)}
            order=tuple(c.id for c in sheet.columns)
            selected=tuple(order[i] for i in sorted(indexes)) or order
        dialog=QDialog(studio)
        dialog.setWindowTitle('Экспорт численных данных')
        dialog.resize(485,335)
        layout=QVBoxLayout(dialog)
        intro=QLabel('Отметьте столбцы. Порядок строк и числовая точность сохраняются.')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        items=QListWidget()
        items.setAccessibleName('Столбцы в порядке экспорта')
        for key in order:
            c=sheet.column(key)
            item=QListWidgetItem(' · '.join(part for part in (c.name,c.role or '—',c.units) if part))
            item.setData(Qt.ItemDataRole.UserRole,key)
            item.setToolTip(item.text())
            item.setCheckState(Qt.CheckState.Checked if key in selected else Qt.CheckState.Unchecked)
            items.addItem(item)
        layout.addWidget(items)
        note=QLabel('UTF-8 · float64 · десятичная точка · пропуски NaN')
        layout.addWidget(note)
        export_rows=QCheckBox('Только выделенные строки')
        rows=self.selected_rows() if operation is None else ()
        export_rows.setEnabled(bool(rows))
        layout.addWidget(export_rows)
        passport=QCheckBox('Метаданные CSV/TSV (.analysis.json)')
        passport.setChecked(operation is not None)
        layout.addWidget(passport)
        buttons=dialog_buttons(dialog)
        layout.addWidget(buttons)
        def chosen_columns():
            return tuple(items.item(i).data(Qt.ItemDataRole.UserRole) for i in range(items.count())
                         if items.item(i).checkState()==Qt.CheckState.Checked)
        items.itemChanged.connect(lambda:buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(chosen_columns())))
        if dialog.exec()!=QDialog.DialogCode.Accepted:
            dialog.deleteLater()
            return
        column_ids=chosen_columns()
        selected_rows=rows if export_rows.isChecked() else None
        with_metadata=passport.isChecked()
        with_passport=operation if with_metadata else None
        dialog.deleteLater()
        path,filter_name=QFileDialog.getSaveFileName(studio,'Экспорт численных данных','Данные.csv',
                                                   'CSV (*.csv);;TSV (*.tsv);;Excel (*.xlsx)')
        ext='.xlsx' if filter_name.startswith('Excel') else '.tsv' if filter_name.startswith('TSV') else '.csv'
        path=studio.confirm_suffix(path,ext)
        if path is None:
            return
        if ext!='.xlsx' and with_metadata and passport_path(path).exists() and QMessageBox.question(
                studio,'Заменить паспорт?',f'Заменить «{passport_path(path).name}»?')!=QMessageBox.StandardButton.Yes:
            return
        delimiter='\t' if ext=='.tsv' else ','
        def write(cancel):
            if ext=='.xlsx':
                export_xlsx(path,sheet,column_ids,selected_rows,cancel,operation)
            else:
                export_table(path,sheet,column_ids,delimiter,cancel,with_passport,
                             rows=selected_rows,include_metadata=with_metadata)
            return 'table-export',str(path)
        studio.background(write,'Экспорт численных данных…')

    def put(self, sheet, label):
        self.studio.change_sheet(lambda: sheet, label, work=sheet.rows * len(sheet.columns))

    def show_sheet(self, ident):
        self.sheets.setCurrentIndex(self.sheets.findData(ident))

    def new_sheet(self):
        from PySide6.QtWidgets import QInputDialog
        book = self.studio.session.workbook
        name, accepted = QInputDialog.getText(self, 'Новый лист', 'Имя листа',
                                            text=f'Лист {len(book.worksheets) + 1}')
        if accepted:
            sheet = Worksheet.blank(name.strip())
            self.put(sheet, 'Добавление листа')
            self.show_sheet(sheet.id)
            self.view.setFocus()

    def remove_sheet(self):
        if self.model.sheet:
            self.remove_source(self.model.sheet)

    def add_row(self):
        sheet = self.model.sheet
        if sheet:
            if sheet.source:
                raise ValueError('Число строк задаётся подключённым файлом.')
            current = self.view.currentIndex()
            position = current.row() + 1 if current.isValid() else sheet.rows
            self.studio.change_sheet(lambda: sheet.insert_row(position), 'Вставка строки',
                                     work=sheet.rows * len(sheet.columns))

    def remove_rows(self):
        sheet = self.model.sheet
        selection = self.view.selectionModel().selection()
        if sheet and selection:
            if sheet.source:
                raise ValueError('Число строк задаётся подключённым файлом.')
            # Delete exactly the selected row numbers, including disjoint ranges.
            ranges = [(span.top(), span.bottom() + 1) for span in selection]
            self.studio.change_sheet(lambda: sheet.remove_rows(ranges), 'Удаление строк',
                                     work=sheet.rows * len(sheet.columns))

    def add_column(self):
        sheet = self.model.sheet
        if sheet:
            self.put(sheet.insert_column(len(sheet.columns)), 'Добавление столбца')

    def remove_source(self, sheet, columns=None):
        session = self.studio.session
        derived = session.dependent_columns(sheet, columns) if columns is not None else set()
        all_ids = (set(columns) | derived) if columns is not None else set()
        bindings = [b for b in session.workbook.bindings if b.worksheet_id == sheet.id and (
                    columns is None or {b.x_id, b.y_id} & all_ids)]
        names = []
        for binding in bindings:
            graph = session.graph(binding.graph_id)
            names.append(f'{graph.name} / {graph.document.objects[binding.curve_id].name}')
        strategy = None
        if derived or names:
            confirm = QMessageBox(self)
            confirm.setWindowTitle('Удаление источника')
            confirm.setTextFormat(Qt.TextFormat.PlainText)
            effects = []
            if derived:
                effects.append('Зависимые столбцы: ' + ', '.join(c.name for c in sheet.columns if c.id in derived))
            if names:
                effects.append('Кривые, использующие эти столбцы: ' + ', '.join(names))
            confirm.setText('\n'.join(effects))
            confirm.setInformativeText('Кривые с удалённым источником сохранят текущие точки и оформление.')
            if derived:
                materialize = confirm.addButton('Сохранить значения зависимых столбцов', QMessageBox.ButtonRole.AcceptRole)
                delete = confirm.addButton('Удалить зависимые столбцы', QMessageBox.ButtonRole.DestructiveRole)
                delete.setEnabled(len(all_ids) < len(sheet.columns))
            else:
                materialize = None
                delete = confirm.addButton('Отвязать и удалить источник', QMessageBox.ButtonRole.DestructiveRole)
            confirm.addButton(QMessageBox.StandardButton.Cancel)
            confirm.exec()
            clicked = confirm.clickedButton()
            if clicked is delete:
                strategy = 'delete'
            elif materialize is not None and clicked is materialize:
                strategy = 'materialize'
            else:
                return
        elif columns is None and QMessageBox.question(self, 'Удалить лист?', sheet.name) != QMessageBox.StandardButton.Yes:
            return
        session.remove_source(sheet, columns, strategy=strategy)

    def column_menu(self, point):
        sheet = self.model.sheet
        header = self.view.horizontalHeader()
        index = header.logicalIndexAt(point)
        if not sheet or index < 0:
            return
        menu = QMenu(self)
        menu.addAction('Свойства столбца…', lambda: self.studio.safe(lambda: self.edit_column(index)))
        if sheet.columns[index].formula:
            menu.addAction('Редактировать формулу…', lambda: self.studio.safe(lambda: self.formula_column(index)))
        if sheet.columns[index].analysis_id:
            op = self.studio.session.analysis(sheet.columns[index].analysis_id)
            menu.addAction('Параметры анализа…', lambda:self.studio.safe(lambda:self.studio.open_analysis(operation=op)))
        for role in ROLES:
            action = menu.addAction(ROLE_LABELS[role], lambda checked=False, r=role: self.studio.safe(
                lambda: self.put(sheet.update_column(index, role=r), 'Назначение столбца')))
            action.setCheckable(True)
            action.setChecked(sheet.columns[index].role == role)
        menu.addSeparator()
        menu.addAction('Вставить столбец слева', lambda: self.studio.safe(
            lambda: self.put(sheet.insert_column(index), 'Вставка столбца')))
        for title, delta in (('Сдвинуть влево', -1), ('Сдвинуть вправо', 1)):
            action = menu.addAction(title, lambda checked=False, step=delta: self.studio.safe(
                lambda: self.move_column(index, step)))
            action.setEnabled(0 <= index + delta < len(sheet.columns))
        delete = menu.addAction('Удалить столбец…', lambda: self.studio.safe(
            lambda: self.remove_source(sheet, {sheet.columns[index].id})))
        delete.setEnabled(len(sheet.columns) > 1)
        menu.exec(header.mapToGlobal(point))
        menu.deleteLater()

    def move_column(self, index, delta):
        sheet = self.model.sheet
        columns = list(sheet.columns)
        columns.insert(index + delta, columns.pop(index))
        self.put(replace(sheet, columns=tuple(columns)), 'Перемещение столбца')

    def edit_column(self, index):
        sheet = self.model.sheet
        column = sheet.columns[index]
        dialog = QDialog(self)
        dialog.setWindowTitle('Свойства столбца')
        form = QFormLayout(dialog)
        name = QLineEdit(column.name)
        units = QLineEdit(column.units)
        role = QComboBox()
        for key, text in ROLE_LABELS.items():
            role.addItem(text, key)
        role.setCurrentIndex(role.findData(column.role))
        form.addRow('Имя', name)
        form.addRow('Роль', role)
        form.addRow('Единицы', units)
        form.addRow(dialog_buttons(dialog))
        if column.analysis_id:
            units.setReadOnly(True)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.put(sheet.update_column(index, name=name.text().strip(), units=units.text().strip(),
                                         role=role.currentData()), 'Свойства столбца')
        dialog.deleteLater()

    def formula_column(self, index=None):
        sheet = self.model.sheet
        if sheet is None:
            raise ValueError('Сначала создайте или импортируйте лист.')
        if index is None:
            check_size(sheet.rows, len(sheet.columns) + 1)
        column = sheet.columns[index] if index is not None else None
        aliases = {c.id: f'c{i+1}' for i, c in enumerate(sheet.columns)}
        dialog = QDialog(self)
        dialog.setWindowTitle('Вычисляемый столбец')
        dialog.resize(500, 300)
        form = QFormLayout(dialog)
        name = QLineEdit(column.name if column else f'Расчёт {len(sheet.columns) + 1}')
        name.setObjectName('formulaColumnName')
        text = QLineEdit(expression(column.formula, aliases) if column else '')
        text.setObjectName('formulaExpression')
        text.setPlaceholderText('Например, c2 / max(abs(c2))')
        choices = QComboBox()
        for c in sheet.columns:
            choices.addItem(f'{aliases[c.id]} · {c.name}', aliases[c.id])
        insert = QPushButton('Вставить ссылку')
        insert.clicked.connect(lambda: (text.insert(choices.currentData()), text.setFocus()))
        row = QHBoxLayout();row.addWidget(choices, 1);row.addWidget(insert)
        template = QComboBox()
        template.addItem('Выберите преобразование')
        template.addItem('Вычесть смещение', '{0} - 0')
        template.addItem('Нормировать по максимуму модуля', '{0} / max(abs({0}))')
        template.addItem('Умножить на коэффициент', '{0} * 1')

        def use_template(index):
            pattern = template.itemData(index)
            if pattern:
                text.setText(pattern.format(choices.currentData()))
                text.setFocus()
                if index in (1, 3):
                    text.setSelection(len(text.text()) - 1, 1)
                template.setCurrentIndex(0)

        template.activated.connect(use_template)
        hint = QLabel('+ − * / ** · abs, sqrt, log, log10, exp, sin, cos, max')
        hint.setWordWrap(True)
        form.addRow('Имя', name)
        form.addRow('Формула', text)
        form.addRow('Столбцы листа', row)
        form.addRow('Преобразование', template)
        form.addRow(hint)
        error = QLabel()
        error.setTextFormat(Qt.TextFormat.PlainText)
        error.setWordWrap(True)
        form.addRow(error)
        buttons = dialog_buttons(dialog, connect=False)
        form.addRow(buttons)

        def apply():
            try:
                formula = parse(text.text(), {alias: key for key, alias in aliases.items()})
                if column is None:
                    changed = replace(sheet, columns=(*sheet.columns, Column(
                        name.text().strip(), np.full(sheet.rows, np.nan), role='Y', formula=formula)))
                else:
                    changed = sheet.update_column(index, name=name.text().strip(), formula=formula)
                topology(changed, self.studio.session.workbook.operations)
                self.put(changed, 'Формула столбца')
            except (ValueError, MemoryError) as exc:
                error.setText(str(exc))
                return
            dialog.accept()

        buttons.accepted.connect(apply)
        dialog.exec()
        dialog.deleteLater()

    def highlight_source(self, binding):
        self.highlight_columns(binding.worksheet_id, (binding.x_id, binding.y_id), binding.start, binding.stop)

    def highlight_columns(self, sheet_id, columns, start=None, stop=None):
        self.studio.pages.setCurrentIndex(1)
        self.show_sheet(sheet_id)
        sheet = self.model.sheet
        indices = [i for i, c in enumerate(sheet.columns) if c.id in columns] or ([0] if not columns else [])
        start = start or 0
        stop = min(stop if stop is not None else sheet.rows, sheet.rows)
        if start < stop and indices:
            selected = QItemSelection()
            for col in indices:
                selected.select(self.model.index(start, col), self.model.index(stop - 1, col))
            selection = self.view.selectionModel()
            current = self.model.index(start, indices[0])
            selection.setCurrentIndex(current, QItemSelectionModel.SelectionFlag.NoUpdate)
            selection.select(selected, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            self.view.scrollTo(current)
        self.view.setFocus()

    def selected_block(self):
        ranges = self.view.selectionModel().selection()
        if not ranges:
            return None
        top, bottom = min(r.top() for r in ranges), max(r.bottom() for r in ranges)
        left, right = min(r.left() for r in ranges), max(r.right() for r in ranges)
        check_size(bottom - top + 1, right - left + 1)
        selected = np.zeros((bottom - top + 1, right - left + 1), dtype=bool)
        for span in ranges:
            selected[span.top() - top:span.bottom() - top + 1, span.left() - left:span.right() - left + 1] = True
        values = np.column_stack([c.values[top:bottom + 1] for c in self.model.sheet.columns[left:right + 1]])
        return top, left, selected, values

    def copy_cells(self, *, values_only=False):
        block = self.selected_block()
        if block is None:
            return
        top, left, selected, values = block
        if values.size > 250_000:
            raise ValueError('Выберите не более 250 000 ячеек для копирования.')
        values[~selected] = np.nan
        sheet=self.model.sheet
        formulas=[dict(c.cell_formulas) for c in sheet.columns[left:left+values.shape[1]]]
        clipboard='\n'.join('\t'.join(
            cell_expression(formulas[j][top+i],sheet) if not values_only and selected[i,j] and top+i in formulas[j] else value_text(cell)
            for j,cell in enumerate(row)) for i,row in enumerate(values))
        QApplication.clipboard().setText(clipboard)

    def clear_cells(self):
        block = self.selected_block()
        if block is not None:
            top, left, selected, values = block
            values[selected] = np.nan
            sheet = self.model.sheet
            self.studio.change_sheet(lambda: sheet.update_block(top, left, values, mask=selected),
                                     'Очистка ячеек', work=sheet.rows * len(sheet.columns))

    def paste_cells(self):
        sheet = self.model.sheet
        if sheet is None:
            raise ValueError('Сначала создайте или импортируйте лист.')
        text = QApplication.clipboard().text()
        if not text:
            return
        if len(text) > 8 * 1024**2:
            raise ValueError('Большие таблицы загружайте через «Импорт данных…».')
        try:
            rows = list(csv.reader(io.StringIO(text, newline=''), delimiter='\t', strict=True))
        except csv.Error as exc:
            raise ValueError('Некорректный табличный текст в буфере.') from exc
        width = max(map(len, rows), default=0)
        if not width:
            return
        index = self.view.currentIndex()
        top, left = (index.row(), index.column()) if index.isValid() else (0, 0)
        check_size(max(sheet.rows, top + len(rows)), max(len(sheet.columns), left + width))
        if len(rows) * width > 250_000:
            raise ValueError('Большие таблицы загружайте через «Импорт данных…».')
        values = np.full((len(rows), width), np.nan)
        formulas=[]
        for row, fields in enumerate(rows):
            for column, field in enumerate(fields):
                try:
                    if field.lstrip().startswith('='):
                        formulas.append((top+row,left+column,field))
                    else:
                        values[row, column] = input_number(field)
                except ValueError as exc:
                    raise ValueError(f'{letters(left + column)}{top + row + 1}: {exc} Вставка отменена.') from exc
        def update():
            result=sheet.update_block(top,left,values)
            return result.update_cell_formulas((row,column,parse_cell(source,result))
                                                for row,column,source in formulas) if formulas else result
        self.studio.change_sheet(update, 'Вставка диапазона',
                                 work=max(sheet.rows, top + len(rows)) * max(len(sheet.columns), left + width))

    def choose_curve_source(self, curve_id):
        studio = self.studio
        book = studio.session.workbook
        binding = studio.session.binding(curve_id)
        dialog = QDialog(self)
        dialog.setWindowTitle('Источник кривой')
        form = QFormLayout(dialog)
        source, x, y = (QComboBox() for _ in range(3))
        first, last = QSpinBox(), QSpinBox()
        for sheet in book.worksheets:
            if sheet.rows and len(sheet.columns) >= 2:
                source.addItem(sheet.name, sheet.id)
        form.addRow('Лист', source)
        form.addRow('Столбец X', x)
        form.addRow('Столбец Y', y)
        form.addRow('Первая строка', first)
        form.addRow('Последняя строка', last)
        error = QLabel()
        error.setWordWrap(True)
        form.addRow(error)
        buttons = dialog_buttons(dialog, connect=False)
        form.addRow(buttons)

        def populate():
            x.clear()
            y.clear()
            if source.currentIndex() < 0:
                return
            sheet = book.sheet(source.currentData())
            for i, column in enumerate(sheet.columns):
                caption = f'{letters(i)} · {column.name}'
                x.addItem(caption, column.id)
                y.addItem(caption, column.id)
            same_sheet = sheet.id == binding.worksheet_id
            x.setCurrentIndex(x.findData(binding.x_id) if same_sheet else 0)
            y.setCurrentIndex(y.findData(binding.y_id) if same_sheet else 1)
            for widget in (first, last):
                widget.setRange(1, sheet.rows)
            first.setValue((binding.start or 0) + 1 if same_sheet else 1)
            last.setValue((binding.stop or sheet.rows) if same_sheet else sheet.rows)

        def commit():
            try:
                if first.value() > last.value():
                    raise ValueError('Первая строка должна предшествовать последней.')
                sheet = book.sheet(source.currentData())
                studio.session.change_source(curve_id, sheet, x.currentData(), y.currentData(),
                    first.value() - 1 or None, last.value() if last.value() != sheet.rows else None)
            except (ValueError, MemoryError) as exc:
                error.setText(str(exc))
                return
            dialog.accept()

        source.setCurrentIndex(max(0, source.findData(binding.worksheet_id)))
        source.currentIndexChanged.connect(populate)
        populate()
        buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(source.count() > 0)
        buttons.accepted.connect(commit)
        dialog.exec()
        dialog.deleteLater()

    def build_curve(self):
        sheet = self.model.sheet
        if not sheet or len(sheet.columns) < 2 or not sheet.rows:
            return
        studio = self.studio
        session = studio.session
        dialog = QDialog(self)
        dialog.setWindowTitle('Построить XY')
        dialog.resize(490, 460)
        form = QFormLayout(dialog)
        x, target, layer, style = (QComboBox() for _ in range(4))
        x.setObjectName('buildX');target.setObjectName('buildGraph')
        layer.setObjectName('buildLayer');style.setObjectName('buildStyle')
        y = QListWidget()
        y.setObjectName('buildY');y.setMaximumHeight(142)
        selected = sorted({column for span in self.view.selectionModel().selection()
                           for column in range(span.left(), span.right() + 1)})
        preferred_x = next((i for i in selected if sheet.columns[i].role == 'X'),
                           next((i for i, c in enumerate(sheet.columns) if c.role == 'X'), selected[0] if selected else 0))
        default_y = next((i for i, c in enumerate(sheet.columns) if i != preferred_x and c.role == 'Y'),
                         1 if preferred_x == 0 else 0)
        chosen_y = {i for i in selected if i != preferred_x} or {default_y}
        for i, column in enumerate(sheet.columns):
            caption = f'{letters(i)} · {column.name}' + (f' [{column.role}]' if column.role else '')
            x.addItem(caption, column.id)
            item = QListWidgetItem(caption, y)
            item.setData(Qt.ItemDataRole.UserRole, column.id)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if i in chosen_y else Qt.CheckState.Unchecked)
        x.setCurrentIndex(preferred_x)
        for graph in session.graphs:
            target.addItem(graph.name, graph.id)
        if len(session.graphs) < MAX_GRAPHS:
            target.addItem(f'Новый график · {session.unique_name()}', None)
        target.setCurrentIndex(target.findData(session.active_id))
        style.addItems(STYLES)
        first, last = QSpinBox(), QSpinBox()
        for field in (first, last):
            field.setRange(1, sheet.rows)
        lo, hi = self.row_bounds()
        first.setValue((lo or 0)+1)
        last.setValue(hi or sheet.rows)
        form.addRow('График', target)
        form.addRow('Слой', layer)
        form.addRow('Столбец X', x)
        form.addRow('Столбцы Y', y)
        form.addRow('Тип', style)
        form.addRow('Первая строка', first)
        form.addRow('Последняя строка', last)
        summary, error = QLabel(), QLabel()
        for label in (summary, error):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            form.addRow(label)
        buttons = dialog_buttons(dialog, connect=False)
        form.addRow(buttons)

        def chosen():
            return tuple(y.item(i).data(Qt.ItemDataRole.UserRole) for i in range(y.count())
                         if i != x.currentIndex() and y.item(i).checkState() == Qt.CheckState.Checked)

        def refresh():
            y.blockSignals(True)
            for i in range(y.count()):
                flags = Qt.ItemFlag.ItemIsUserCheckable
                if i != x.currentIndex():
                    flags |= Qt.ItemFlag.ItemIsEnabled
                else:
                    y.item(i).setCheckState(Qt.CheckState.Unchecked)
                y.item(i).setFlags(flags)
            y.blockSignals(False)
            ids = chosen()
            names = ', '.join(sheet.column(key).name for key in ids[:4])
            if len(ids) > 4:
                names += f' и ещё {len(ids)-4}'
            summary.setText(f'{sheet.name} · {style.currentText()} · {names} · строк: {max(0,last.value()-first.value()+1)}' if names else 'Выберите хотя бы один Y.')
            error.setText('Выберите график с декартовым слоем или создайте новый.' if not layer.count() else '')
            buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(ids and layer.count()))

        def axes():
            layer.clear()
            if target.currentData() is None:
                layer.addItem('Layer 1')
            else:
                graph = session.graph(target.currentData())
                for obj in graph.document.objects.values():
                    if obj.kind == 'layer' and obj.properties.get('projection') == 'rectilinear':
                        layer.addItem(obj.name, obj.id)
                if graph.id == session.active_id:
                    current=studio.layer_picker.currentData()
                    if studio.selected():
                        candidate=graph.document.parent_layer(graph.document.objects[studio.selected()[0]])
                        if layer.findData(candidate)>=0:current=candidate
                    if layer.findData(current) >= 0:
                        layer.setCurrentIndex(layer.findData(current))
            refresh()

        def build():
            try:
                if first.value() > last.value():
                    raise ValueError('Первая строка должна предшествовать последней.')
                studio.build_from_sheet(sheet, x.currentData(), chosen(), layer.currentData(), style.currentText(),
                    first.value() - 1 or None, last.value() if last.value() != sheet.rows else None,
                    target.currentData())
            except (ValueError, MemoryError) as exc:
                error.setText(str(exc))
                return
            dialog.accept()

        target.currentIndexChanged.connect(axes)
        x.currentIndexChanged.connect(refresh)
        y.itemChanged.connect(refresh)
        style.currentIndexChanged.connect(refresh)
        first.valueChanged.connect(refresh)
        last.valueChanged.connect(refresh)
        buttons.accepted.connect(build)
        axes()
        dialog.exec()
        dialog.deleteLater()


def dialog_buttons(dialog, *, connect=True):
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
    buttons.rejected.connect(dialog.reject)
    if connect:
        buttons.accepted.connect(dialog.accept)
    return buttons


class ImportDialog(QDialog):
    def __init__(self, parent, path):
        super().__init__(parent)
        self.path = path
        self.settings = QSettings('FGLab', 'Plot Studio')
        self.excel = path.suffix.lower() == '.xlsx'
        self.result_sheet = None
        self.worker = LatestWorker(self)
        self.worker.ready.connect(self.ready)
        self.worker.failed.connect(self.failed)
        self.setWindowTitle(f'Импорт данных · {path.name}')
        self.resize(770, 530)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.delimiter, self.decimal, self.header, self.encoding = (QComboBox() for _ in range(4))
        for label, key in (('Авто', ''), ('Запятая (,)', ','), ('Точка с запятой (;)', ';'), ('Табуляция', '\t')):
            self.delimiter.addItem(label, key)
        self.decimal.addItems(['.', ','])
        self.header.addItems(['Заголовки', 'Данные'])
        for caption, key in (('UTF-8 / BOM', 'utf-8-sig'), ('Windows-1251', 'cp1251'),
                             ('Windows-1252', 'cp1252'), ('UTF-16 с BOM', 'utf-16'), ('KOI8-R', 'koi8-r')):
            self.encoding.addItem(caption, key)
        for name, widget in (('Разделитель полей', self.delimiter), ('Десятичный знак', self.decimal),
                             ('Первая строка', self.header), ('Кодировка', self.encoding)):
            form.addRow(name, widget)
            widget.currentIndexChanged.connect(self.preview)
        self.sheet_name = QComboBox()
        self.sheet_name.addItem('Первый лист', '')
        if self.excel:
            for widget in (self.delimiter, self.encoding):
                widget.hide()
                form.labelForField(widget).hide()
            form.addRow('Лист XLSX', self.sheet_name)
        self.header_rows, self.first_row, self.last_row = (QSpinBox() for _ in range(3))
        self.header_rows.setRange(0, 20)
        self.header_rows.setValue(1)
        self.first_row.setRange(1, 1_000_000)
        self.last_row.setRange(0, 1_000_000)
        self.last_row.setSpecialValueText('До конца')
        self.header.hide()
        form.labelForField(self.header).hide()
        self.header.currentIndexChanged.connect(lambda i: self.header_rows.setValue(int(i == 0)))
        for title, widget in (('Строк заголовка', self.header_rows), ('Начальная строка', self.first_row),
                              ('Конечная строка', self.last_row)):
            form.addRow(title, widget)
            widget.valueChanged.connect(self.preview)
        self.comment, self.missing_token = QLineEdit(), QLineEdit()
        for name, widget in (('Префикс комментария', self.comment), ('Маркер пропуска', self.missing_token)):
            widget.setMaxLength(40)
            if not self.excel:
                form.addRow(name, widget)
                widget.editingFinished.connect(self.preview)
        self.sheet_name.currentIndexChanged.connect(self.preview)
        self.sample_ids=QCheckBox('Первый столбец — идентификатор образца');form.addRow(self.sample_ids)
        self.sample_ids.toggled.connect(self.preview)
        self.link = QCheckBox('Подключить файл для последующего обновления')
        form.addRow(self.link)
        controls = QHBoxLayout()
        for name, action in (('Сохранить профиль', self.save_profile), ('Загрузить профиль', self.load_profile)):
            button = QPushButton(name)
            button.clicked.connect(action)
            controls.addWidget(button)
        layout.addLayout(controls)
        self.view = QTableView()
        style_data_table(self.view,getattr(parent,'_grid_theme',None))
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table = QStandardItemModel(self.view)
        self.view.setModel(self.table)
        layout.addWidget(self.view, 1)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.message)
        buttons = dialog_buttons(self, connect=False)
        self.submit = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.submit.setText('Импортировать')
        buttons.accepted.connect(lambda: self.start(False))
        layout.addWidget(buttons)
        self.preview()

    def preview(self):
        self.start(True)

    def options(self):
        return ImportOptions(self.delimiter.currentData(), self.decimal.currentText(),
                             self.header_rows.value() > 0, self.encoding.currentData(),
                             self.header_rows.value(), self.sheet_name.currentData(),
                             self.first_row.value(), self.last_row.value() or None,
                             self.comment.text(), self.missing_token.text(),self.sample_ids.isChecked())

    def save_profile(self):
        try:
            self.settings.setValue('import/xlsx' if self.excel else 'import/text', json.dumps(asdict(self.options())))
            self.message.setText('Профиль сохранён.')
        except ValueError as error:
            self.message.setText(str(error))

    def load_profile(self):
        value = self.settings.value('import/xlsx' if self.excel else 'import/text')
        if not value:
            self.message.setText('Сохранённого профиля пока нет.')
            return
        try:
            o = ImportOptions(**json.loads(value))
        except (TypeError, ValueError) as error:
            self.message.setText(str(error))
            return
        for widget, v in ((self.delimiter, o.delimiter), (self.encoding, o.encoding), (self.sheet_name, o.excel_sheet)):
            index = widget.findData(v)
            if index >= 0:
                widget.setCurrentIndex(index)
        self.decimal.setCurrentText(o.decimal)
        self.header_rows.setValue(o.header_count)
        self.first_row.setValue(o.first_row)
        self.last_row.setValue(o.last_row or 0)
        self.comment.setText(o.comment)
        self.missing_token.setText(o.missing_token);self.sample_ids.setChecked(o.first_is_sample)
        self.preview()

    def inputs(self):
        return (self.sample_ids,self.delimiter, self.decimal, self.header, self.encoding, self.sheet_name,
                self.header_rows, self.first_row, self.last_row, self.comment, self.missing_token, self.link)

    def start(self, preview):
        self.submit.setEnabled(False)
        try:
            options = self.options()
        except ValueError as error:
            self.failed(error)
            return
        path, linked = self.path, self.link.isChecked() and not preview
        if preview:
            self.table.clear()
        self.message.setText('Чтение предпросмотра…' if preview else 'Проверка и импорт данных…')
        for widget in self.inputs():
            widget.setEnabled(preview)
        def run(cancel):
            digest = fingerprint(path, cancel) if linked else ''
            result = read_input(path, options, cancel, preview=preview)
            if result is not None and linked:
                if result.worksheet is None or result.rejected:
                    raise ValueError('Подключённый источник требует корректных строк. Исправьте файл или снимите подключение.')
                if fingerprint(path, cancel) != digest:
                    raise ValueError('Файл изменился при чтении. Повторите импорт.')
                result.worksheet = replace(result.worksheet, source=LinkedSource(str(path.resolve()),
                    options, result.headers[int(options.first_is_sample):], tuple(c.id for c in result.worksheet.columns), digest))
            return preview, result
        self.worker.submit(run)

    def ready(self, payload):
        preview, result = payload
        if result is None:
            return
        if preview:
            if result.excel_sheets and self.sheet_name.count() == 1:
                self.sheet_name.blockSignals(True)
                for name in result.excel_sheets:
                    self.sheet_name.addItem(name, name)
                self.sheet_name.blockSignals(False)
            self.table.setHorizontalHeaderLabels(result.headers)
            for line, cells, issues in result.preview:
                row = []
                for index in range(len(result.headers)):
                    item = QStandardItem(cells[index] if index < len(cells) else '')
                    item.setToolTip(item.text())
                    if index in issues or -1 in issues:
                        item.setBackground(QBrush(QColor('#843b3b')))
                        item.setForeground(QBrush(QColor('#ffffff')))
                        item.setToolTip(issues.get(index, issues.get(-1)))
                    row.append(item)
                self.table.appendRow(row)
                self.table.setHeaderData(self.table.rowCount() - 1, Qt.Orientation.Vertical, str(line))
            sep = 'TAB' if result.delimiter == '\t' else result.delimiter
            issues = ', '.join(f'{line}{letters(col) if col >= 0 else ""}' for line, col, _ in result.issues[:12])
            self.view.resizeColumnsToContents()
            for index in range(len(result.headers)):
                self.view.setColumnWidth(index, min(290, max(100, self.view.columnWidth(index))))
            origin = 'Лист' if self.excel else 'Разделитель'
            self.message.setText(f'{origin}: {sep} · ошибок в предпросмотре: {result.rejected}' +
                                 (f' · строки/столбцы: {issues}' if issues else ''))
            self.submit.setEnabled(bool(result.preview))
            return
        if result.worksheet is None:
            self.failed(ValueError('В файле нет допустимых строк. Проверьте параметры импорта.'))
            return
        if result.rejected:
            warning = QMessageBox(self)
            warning.setWindowTitle('Строки с ошибками')
            warning.setText(f'Ошибочные строки: {result.rejected}. Допустимые строки: {result.worksheet.rows}.')
            warning.setDetailedText('\n'.join(f'Строка {line}, {letters(col) if col >= 0 else "вся запись"}: {message}'
                                              for line, col, message in result.issues))
            proceed = warning.addButton('Импортировать допустимые строки', QMessageBox.ButtonRole.AcceptRole)
            warning.addButton('Изменить параметры', QMessageBox.ButtonRole.RejectRole)
            warning.exec()
            if warning.clickedButton() is not proceed:
                self.preview()
                return
        self.result_sheet = result.worksheet
        self.accept()

    def failed(self, error):
        self.message.setText(str(error))
        for widget in self.inputs():
            widget.setEnabled(True)
        self.submit.setEnabled(self.table.rowCount() > 0)

    def done(self, result):
        if result != QDialog.DialogCode.Accepted:
            self.result_sheet = None
            self.worker.cancel()
        super().done(result)

    def dispose(self):
        self.worker.close()
        self.delete_when_idle()

    def delete_when_idle(self):
        if self.worker.idle():
            self.deleteLater()
        else:
            QTimer.singleShot(50, self.delete_when_idle)
