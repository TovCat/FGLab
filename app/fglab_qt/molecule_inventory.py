"""Original geometry/variant/result tree and per-result capability inspector."""
import hashlib
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QWidget, QSplitter, QTreeWidget, QTreeWidgetItem, QLabel, QPushButton, QAbstractItemView, QApplication, QStyledItemDelegate
from fglab_qt.message_boxes import MessageBox as QMessageBox
from .atom_table import ClearableTable
from .table import SnapshotTable
from . import molecule_result_studio as studio

class ClearableTree(QTreeWidget):
    def mousePressEvent(self,event):
        self._position=event.position();item=self.itemAt(event.position().toPoint());self._selected=item is not None and item.isSelected()
        if item is None:self.clearSelection();self.setCurrentItem(None);return
        super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        if getattr(self,'_selected',False) and not event.modifiers() and (event.position()-self._position).manhattanLength()<QApplication.startDragDistance():
            self.clearSelection();self.setCurrentItem(None);return
        super().mouseReleaseEvent(event)

class StatusDelegate(QStyledItemDelegate):
    def initStyleOption(self,option,index):
        super().initStyleOption(option,index)
        state=option.text.strip().casefold()
        groups={
            'сохранено':('ok','#1a665d'),'complete':('ok','#1a665d'),
            'без scf':('accent','#176e79'),'новый расчёт':('warn','#735228'),
            'недоступно':('dim','#708387'),
        }
        if state not in groups:return
        key,fallback=groups[state]
        c=self.parent().window()._molecule_result_colors
        tone=QColor(c.get(key,fallback))
        option.palette.setColor(QPalette.ColorRole.Text,tone)
        option.palette.setColor(QPalette.ColorRole.HighlightedText,tone)


class InventoryDialog(QDialog):
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.rows={};self.current=None;self.rebuilding=False;self.initial_selection=True
        self.setWindowTitle('Список свойств');self.resize(980,650);root=QVBoxLayout(self);studio.root_layout(self,root)
        pane=QSplitter();self.tree=ClearableTree();self.tree.setHeaderLabels(['Геометрия / вариант / расчёт','Состояние']);self.tree.setColumnWidth(0,365);self.tree.setAlternatingRowColors(True);pane.addWidget(self.tree)
        right=QWidget();layout=QVBoxLayout(right);layout.setContentsMargins(0,0,0,0);self.table=ClearableTable();self.model=SnapshotTable(('Свойство / инструмент','Доступность'),self);self.table.setModel(self.model);self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);self.table.setColumnWidth(0,220);self.table.verticalHeader().hide();self.table.setAlternatingRowColors(True);self.table.horizontalHeader().setStretchLastSection(True);layout.addWidget(self.table,1)
        self.tree.setItemDelegateForColumn(1,StatusDelegate(self.tree));self.table.setItemDelegateForColumn(1,StatusDelegate(self.table))
        self.reason=QLabel();self.reason.setWordWrap(True);self.open=studio.primary(QPushButton('Открыть выбранное свойство'));self.open.setEnabled(False);self.open.clicked.connect(self.open_selected);pane.addWidget(right);pane.setSizes([580,380]);root.addWidget(pane,1)
        row=QHBoxLayout();row.addWidget(self.reason,1);row.addWidget(self.open);close=QPushButton('Закрыть');close.clicked.connect(self.close);row.addWidget(close);root.addWidget(studio.wrap(row));studio.apply(self,owner.preferences)
        self.tree.itemSelectionChanged.connect(self.selected);self.table.selectionModel().selectionChanged.connect(self.property_selected);self.table.doubleClicked.connect(lambda index:self.open_selected())
    def populate(self):
        from fglab_core.molecule_context import CATEGORIES,variant_label
        from fglab_core.molecule_variants import geometry_only
        selection=self.tree.selectedItems();current=selection[0].data(0,Qt.ItemDataRole.UserRole) if selection else None
        property_selection=self.table.selectionModel().selectedRows()
        property_key=self.model.ids[property_selection[0].row()] if property_selection else None
        expanded={}
        def remember(item):
            key=item.data(0,Qt.ItemDataRole.UserRole+1)
            if key:expanded[key]=item.isExpanded()
            for index in range(item.childCount()):remember(item.child(index))
        for index in range(self.tree.topLevelItemCount()):remember(self.tree.topLevelItem(index))
        scroll=self.tree.verticalScrollBar().value();self.rebuilding=True;self.tree.clear();self.rows={};nodes={}
        for key,title in CATEGORIES.items():
            item=QTreeWidgetItem(self.tree,[title]);item.setData(0,Qt.ItemDataRole.UserRole+1,key);nodes[key]=item
        for record in self.owner.geometry_records():
            context=record.get('geometry_context',{});category=context.get('category','input');parent=nodes[category]
            if category=='optimized':
                variant=context['variant_id']
                if variant not in nodes:
                    item=QTreeWidgetItem(parent,[variant_label(context)]);item.setData(0,Qt.ItemDataRole.UserRole+1,variant);nodes[variant]=item
                parent=nodes[variant]
                if geometry_only(record):self.rows[variant]=record;parent.setData(0,Qt.ItemDataRole.UserRole,variant);continue
            key='result_'+hashlib.sha256(str(Path(record['folder']).resolve()).encode()).hexdigest()[:24]
            item=QTreeWidgetItem(parent,[record['label']+' · '+record['name'],record['status']]);item.setData(0,Qt.ItemDataRole.UserRole,key);self.rows[key]=record;nodes[key]=item
        if self.initial_selection:
            self.initial_selection=False
            opened=(self.owner.result or {}).get('folder')
            if opened and current is None:
                current=next((key for key,row in self.rows.items() if str(row['folder'])==str(opened)),None)
        if current in nodes:self.tree.setCurrentItem(nodes[current])
        for key,item in nodes.items():
            if item.data(0,Qt.ItemDataRole.UserRole+1):item.setExpanded(expanded.get(key,True))
        self.tree.verticalScrollBar().setValue(scroll);self.rebuilding=False;self.selected()
        if current in nodes and property_key in self.model.ids:
            self.table.selectRow(self.model.ids.index(property_key))
            self.property_selected()
    def selected(self):
        if self.rebuilding:return
        selected=self.tree.selectedItems();row=self.rows.get(selected[0].data(0,Qt.ItemDataRole.UserRole)) if selected else None;self.current=row
        caps=row.get('_capabilities',{}) if row else {};self.model.bind_snapshot(tuple(caps),[(r['title'],r['status']) for r in caps.values()]);self.reason.clear();self.open.setEnabled(False)
        if row and (not self.owner.result or self.owner.result['folder']!=row['folder']):self.owner.open_owned_result(row['folder'],self.owner.source_id)
    def property_selected(self,*args):
        rows=self.table.selectionModel().selectedRows();key=self.model.ids[rows[0].row()] if rows else None
        cap=self.current.get('_capabilities',{}).get(key,{}) if self.current else {};self.reason.setText(cap.get('reason',''));self.open.setEnabled(bool(key) and cap.get('status')!='недоступно')
    def open_selected(self):
        rows=self.table.selectionModel().selectedRows()
        if not rows or not self.current:return
        key=self.model.ids[rows[0].row()];cap=self.current['_capabilities'][key]
        if cap['status']=='новый расчёт':key='new:'+key
        record=self.current
        if self.owner.result and self.owner.result['folder']==record['folder']:self.owner.show_analysis(key,self.owner.result)
        else:
            self.owner._analysis_pending=(key,record);self.owner.variant_id=record['folder'];identity,source=self.owner.store.identity,self.owner.source_id;original=self.owner.snapshot
            from .molecule_data import read_result
            self.owner.worker.submit(lambda cancel:('result',identity,source,record['folder'],read_result(record['folder'],original)))
