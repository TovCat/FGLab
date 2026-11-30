"""Native Qt numerical tables, clipboard and typed OOXML workbook export."""
from .auxiliary_dialog import present
from PySide6.QtCore import Qt
from PySide6.QtGui import QShortcut,QKeySequence,QColor
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QFileDialog,QApplication,QAbstractItemView
from .record_table import RecordTable
from .message_boxes import MessageBox
from fglab_core.energy_exports import COMPONENTS,tsv,save_xlsx

def window(parent,title,headers,rows,colors=None,caption='Энергии, кДж/моль',compact_table=False):
    win=QDialog(parent);win.setWindowTitle(title);win.resize(1160,480);win.setMinimumSize(700,330);col=QVBoxLayout(win);lab=QLabel(caption);lab.setWordWrap(True);col.addWidget(lab);table=RecordTable(win,list(zip(map(str,range(len(headers))),headers)));table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection);col.addWidget(table,1)
    for i,row in enumerate(rows):table.add_record(str(i),['—' if v is None else f'{v:.6f}' if isinstance(v,float) else v for v in row])
    for i,color in enumerate(colors or []):
        if color:
            rgb=QColor(color);tint=QColor(*[round(c*.2+255*.8) for c in (rgb.red(),rgb.green(),rgb.blue())]);item=table.records[str(i)]
            for column in range(item.columnCount()):item.setBackground(column,tint)
    footer=QHBoxLayout();col.addLayout(footer)
    def copy(selected=False):QApplication.clipboard().setText(tsv(headers,[rows[int(i)] for i in table.selected_keys()] if selected and table.selected_keys() else rows))
    def save():
        path=QFileDialog.getSaveFileName(win,'Сохранить в Excel','FGLab-energies.xlsx','Excel (*.xlsx)')[0]
        if path:
            try:save_xlsx(path,headers,rows,colors)
            except OSError as error:MessageBox.warning(win,'Excel',str(error))
    for text,callback in [('Копировать таблицу',lambda:copy()),('Сохранить в Excel',save),('Закрыть',win.close)]:button=QPushButton(text);button.clicked.connect(lambda checked=False,fn=callback:fn());footer.addWidget(button)
    if compact_table:
        win.setMinimumSize(390,210)
        present(win,(min(1040,max(530,135*len(headers))),min(480,170+26*min(len(rows),12))))
        if colors is not None and any(colors):
            # QSS item backgrounds can mask Qt.BackgroundRole. Preserve the pair hue
            # explicitly, leaving selection, clipboard and the underlying records intact.
            from .atom_table import RowFocusDelegate
            from PySide6.QtWidgets import QStyle
            from PySide6.QtGui import QPalette
            class PairTint(RowFocusDelegate):
                def paint(self,painter,opt,index):
                    brush=index.data(Qt.ItemDataRole.BackgroundRole)
                    if not brush or opt.state & QStyle.StateFlag.State_Selected:
                        return super().paint(painter,opt,index)
                    base=opt.palette.color(QPalette.ColorRole.Base);tint=brush.color()
                    mixed=QColor.fromRgbF(*[.72*a+.28*b for a,b in zip(base.getRgbF()[:3],tint.getRgbF()[:3])])
                    painter.save();painter.fillRect(opt.rect,mixed)
                    painter.setFont(opt.font);painter.setPen(opt.palette.color(QPalette.ColorRole.Text))
                    rect=opt.rect.adjusted(6,0,-4,0);value=str(index.data() or '')
                    painter.drawText(rect,Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,
                                     opt.fontMetrics.elidedText(value,opt.textElideMode,max(0,rect.width())))
                    painter.restore()
            table.setItemDelegate(PairTint(table))
    shortcut=QShortcut(QKeySequence.StandardKey.Copy,table);shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut);shortcut.activated.connect(lambda:copy(True));win.table=table;win.copy_table=copy;win.save_excel=save;win.energy_rows=rows;win.show();return win

def dimer(parent,summary,folder=None):
    s=summary.get('settings',{});return window(parent,'Энергия димера',['Компонента','Энергия, кДж/моль'],[[name,summary['result'].get(key)] for name,key in [*list(COMPONENTS.items())[1:],list(COMPONENTS.items())[0]]],caption='Сохранённый расчёт · '+str(s.get('model',''))+' · '+str(s.get('functional',''))+'/'+str(s.get('basis',''))+' · '+str(folder or ''))
