"""Searchable commands and explicit links between project objects."""
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import (QDialog,QDialogButtonBox,QLabel,
    QLineEdit,QListWidget,QListWidgetItem,QPushButton,QTextBrowser,QTreeWidget,QTreeWidgetItem,QVBoxLayout)


class CommandPalette(QDialog):
    def __init__(self,studio):
        super().__init__(studio)
        self.setWindowTitle('Поиск команд · Ctrl+K')
        self.resize(640,430)
        layout=QVBoxLayout(self)
        self.search=QLineEdit()
        self.search.setPlaceholderText('Импорт, производная, публикация, имя графика…')
        self.search.setAccessibleName('Поиск команды или документа')
        layout.addWidget(self.search)
        self.items=QListWidget()
        layout.addWidget(self.items,1)
        self.commands=[]

        def collect(menu,path):
            for action in menu.actions():
                title=action.text().split('\t')[0].replace('&','')
                if action.menu():
                    collect(action.menu(),path+[title])
                elif not action.isSeparator() and action.isVisible():
                    self.commands.append((' · '.join((*path,title)),action.trigger,action.isEnabled()))
        for action in studio.menuBar().actions():
            if action.menu():
                collect(action.menu(),[action.text()])
        for kind,objects in (('График',studio.session.graphs),('Таблица',studio.session.workbook.worksheets)):
            for obj in objects:
                if kind=='График':
                    callback=lambda key=obj.id:studio.session.select_graph(key)
                else:
                    callback=lambda key=obj.id:studio.worksheet.highlight_columns(key,())
                self.commands.append((kind+' · '+obj.name,callback,not studio.busy))
        self.search.textChanged.connect(self.refresh)
        self.search.returnPressed.connect(self.run)
        self.items.itemActivated.connect(self.run)
        self.refresh()

    def refresh(self):
        words=self.search.text().casefold().split()
        self.items.clear()
        for index,(title,_,enabled) in enumerate(self.commands):
            if all(word in title.casefold() for word in words):
                item=QListWidgetItem(title)
                item.setData(Qt.ItemDataRole.UserRole,index)
                if not enabled:
                    item.setFlags(item.flags()&~Qt.ItemFlag.ItemIsEnabled)
                self.items.addItem(item)
        first=next((i for i in range(self.items.count()) if self.items.item(i).flags()&Qt.ItemFlag.ItemIsEnabled),-1)
        self.items.setCurrentRow(first)

    def run(self,*args):
        item=self.items.currentItem()
        if item and item.flags()&Qt.ItemFlag.ItemIsEnabled:
            callback=self.commands[item.data(Qt.ItemDataRole.UserRole)][1]
            self.accept()
            QTimer.singleShot(0,callback)


class RelationsDialog(QDialog):
    def __init__(self,studio):
        super().__init__(studio)
        self.studio=studio
        self.session=studio.session
        self.setWindowTitle('Источники и зависимости')
        self.resize(780,500)
        layout=QVBoxLayout(self)
        label=QLabel('Выберите столбец, результат анализа или кривую, чтобы перейти к нему.')
        label.setWordWrap(True)
        layout.addWidget(label)
        self.tree=QTreeWidget()
        self.tree.setHeaderLabels(('Объект','Источник / результат'))
        self.tree.setColumnWidth(0,300)
        layout.addWidget(self.tree,1)
        from fglab_core.plot_formula import references
        from fglab_core.plot_analysis import METHODS
        book=studio.session.workbook
        operations={op.id:op for op in book.operations}
        for sheet in book.worksheets:
            root=QTreeWidgetItem(self.tree,(sheet.name,f'{sheet.rows} строк · {len(sheet.columns)} столбцов'))
            root.setData(0,Qt.ItemDataRole.UserRole,('sheet',sheet.id,()))
            for column in sheet.columns:
                source='Исходные значения'
                if column.formula:
                    source='Формула ← '+', '.join(sheet.column(key).name for key in references(column.formula))
                elif column.analysis_id:
                    op=operations[column.analysis_id]
                    source=METHODS[op.method]+' ← '+', '.join(sheet.column(k).name for k in dict.fromkeys(op.inputs))
                elif sheet.source and column.id in sheet.source.columns:
                    source=sheet.source.path
                node=QTreeWidgetItem(root,(column.name,source))
                node.setToolTip(1,source)
                node.setData(0,Qt.ItemDataRole.UserRole,('sheet',sheet.id,(column.id,)))
                for binding in book.bindings:
                    if binding.worksheet_id==sheet.id and column.id in (binding.x_id,binding.y_id):
                        graph=studio.session.graph(binding.graph_id)
                        name=graph.document.objects[binding.curve_id].name
                        child=QTreeWidgetItem(node,(graph.name+' · '+name,'X' if binding.x_id==column.id else 'Y'))
                        child.setData(0,Qt.ItemDataRole.UserRole,('graph',graph.id,(binding.curve_id,)))
        self.tree.expandToDepth(0)
        self.tree.itemActivated.connect(self.open_selected)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        go=buttons.addButton('Перейти',QDialogButtonBox.ButtonRole.ActionRole)
        go.clicked.connect(self.open_selected)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def open_selected(self,*args):
        item=self.tree.currentItem()
        if item is None or self.studio.busy or self.studio.session is not self.session:
            return
        kind,key,selected=item.data(0,Qt.ItemDataRole.UserRole)
        if kind=='graph':
            self.session.select_graph(key)
            self.studio.pages.setCurrentIndex(0)
            self.studio.select(selected)
        else:
            self.studio.worksheet.highlight_columns(key,selected)
        self.accept()


class HistoryDialog(QDialog):
    def __init__(self,studio):
        super().__init__(studio)
        self.studio=studio
        self.session=studio.session
        self.setWindowTitle('История проекта')
        self.resize(490,400)
        layout=QVBoxLayout(self)
        self.items=QListWidget()
        self.items.addItem('Начальное доступное состояние')
        for index,command in enumerate(self.session.history,1):
            self.items.addItem(f'{index}. {command.label}')
        self.items.setCurrentRow(self.session.cursor)
        layout.addWidget(self.items)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        button=buttons.addButton('Перейти к состоянию',QDialogButtonBox.ButtonRole.ActionRole)
        button.clicked.connect(self.restore)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def restore(self):
        if self.studio.busy or self.studio.session is not self.session:
            return
        cursor=self.items.currentRow()
        self.studio.cancel_canvas_drag()
        while self.session.cursor>cursor:
            self.session.undo()
        while self.session.cursor<cursor:
            self.session.redo()
        self.accept()


HELP = """<h2>Plot Studio</h2>
<p>Импортируйте CSV, TSV, TXT или XLSX через «Файл → Импортировать данные».
Для постоянной связи с файлом включите её в окне импорта.</p>
<p>В таблице выберите X и несколько Y и нажмите «Построить».
Вычисляемые столбцы используют формулы по столбцам. В отдельных ячейках
доступны формулы вида =A1*2 и =AVERAGE(A1:A10).</p>
<p>«Анализ» открывает диапазоны, сглаживание, подгонку и обработку сигналов.
Результаты сохраняются в столбцах и пересчитываются после изменения источника.
На вкладках результатов доступны параметры, корреляции и подробный журнал.</p>
<p>Для графиков используйте Ctrl+перетаскивание и Ctrl+колесо.
Текст редактируется двойным щелчком. Фигуры и изображения перемещаются мышью.
Shift при изменении размера сохраняет пропорции.</p>
<p>«Источники и зависимости» связывает столбцы, операции и кривые.
Ctrl+K находит команды. Ctrl+G в таблице переходит к ячейке, Ctrl+F ищет значения.</p>
<p>«Многопанельная фигура» сохраняет макеты в проекте. Для публикации задайте
размеры в мм и PDF/SVG. Профиль экспорта переносит размер, DPI, поля и формат.
«Архив проекта» позволяет вложить оригиналы данных, а «Открыть архив проекта»
проверяет контрольные суммы и восстанавливает связи.</p>
<p>Ctrl+S сохраняет проект, Ctrl+Z и Ctrl+Y управляют общей историей.
Окна можно расположить плиткой либо переключаться вкладками в режиме «Документ».</p>"""


def show_help(studio):
    dialog=QDialog(studio)
    dialog.setWindowTitle('Рабочие сценарии и клавиши')
    dialog.resize(700,560)
    layout=QVBoxLayout(dialog)
    browser=QTextBrowser()
    browser.setHtml(HELP)
    layout.addWidget(browser)
    close=QPushButton('Закрыть')
    close.clicked.connect(dialog.accept)
    layout.addWidget(close)
    dialog.exec()
    dialog.deleteLater()
