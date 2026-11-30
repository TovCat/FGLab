"""Compact Qt information window for the selected or all Hirshfeld layers."""
from PySide6.QtWidgets import QDialog,QVBoxLayout,QCheckBox,QLabel
from shiboken6 import isValid
from .record_table import RecordTable
from fglab_core.surface_information_data import rows
HEADERS=['Молекула','Расчёт','Площадь, Å²','Объём, Å³','Шаг, Å','Показана']
def update(workspace):
    dialog=workspace.dialogs.get('information')
    if dialog is None or not isValid(dialog):return
    table=dialog.table;selected=table.selected_keys();data=rows(workspace,not dialog.all.isChecked());table.clear()
    for i,row in enumerate(data):table.add_record(str(i),row)
    table.select_keys([key for key in selected if key in table.records]);dialog.info.setText(f'Выбрана молекула {workspace.calculation_species.get()+1} · поверхностей: {sum(row[1]!="не рассчитана" for row in data)} · показаны: {sum(row[-1]=="да" for row in data)}')
def show(workspace):
    dialog=workspace.dialogs.get('information')
    if dialog is None or not isValid(dialog):
        dialog=QDialog(workspace);dialog.setWindowTitle('Информация · Хиршфельд');dialog.resize(900,360);dialog.setMinimumSize(640,280);col=QVBoxLayout(dialog);dialog.info=QLabel();col.addWidget(dialog.info);dialog.all=QCheckBox('Все независимые поверхности');col.addWidget(dialog.all);dialog.table=RecordTable(dialog,list(zip(map(str,range(len(HEADERS))),HEADERS)));col.addWidget(dialog.table,1);dialog.all.toggled.connect(lambda unused:update(workspace));workspace.dialogs['information']=dialog
        from .auxiliary_dialog import present
        present(dialog,(720,320))
    update(workspace);dialog.show();dialog.raise_();return dialog
