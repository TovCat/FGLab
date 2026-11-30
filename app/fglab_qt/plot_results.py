"""Readable numerical results with copyable parameter and correlation tables."""
import csv
from io import StringIO

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView,QApplication,QHeaderView,
    QPlainTextEdit,QPushButton,QTableWidget,QTableWidgetItem,QTabWidget,QVBoxLayout,QWidget)

from fglab_core.plot_analysis import NONLINEAR,REGRESSION
from fglab_core.plot_fit_advanced import names


class AnalysisResults(QTabWidget):
    def __init__(self,raw):
        super().__init__()
        self.raw=raw
        self.overview=QPlainTextEdit()
        self.overview.setReadOnly(True)
        self.parameters=self.table('Параметры модели')
        self.correlations=self.table('Корреляции параметров')
        self.addTab(self.overview,'Результат')
        for table,title in ((self.parameters,'Параметры'),(self.correlations,'Корреляции')):
            page=QWidget()
            layout=QVBoxLayout(page)
            layout.setContentsMargins(2,2,2,2)
            layout.addWidget(table,1)
            copy=QPushButton('Копировать таблицу')
            copy.clicked.connect(lambda checked=False,t=table:self.copy_table(t))
            layout.addWidget(copy)
            self.addTab(page,title)
        self.addTab(raw,'Подробно')
        self.setAccessibleName('Результаты научного анализа')
        self.setMinimumHeight(150)

    @staticmethod
    def table(name):
        table=QTableWidget()
        table.setAccessibleName(name)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.setAlternatingRowColors(False)
        return table

    def reset_result(self):
        self.overview.clear()
        self.setTabVisible(1,False);self.setTabVisible(2,False)
        for table in (self.parameters,self.correlations):
            table.clear()
            table.setRowCount(0)
            table.setColumnCount(0)

    @staticmethod
    def display(value):
        return '—' if value is None else format(value,'.12g')

    def set_operation(self,operation):
        self.reset_result()
        s=operation.summary
        if s is None:
            return
        metrics=dict(s.metrics)
        message=list(s.warnings)
        message.append(f'Наблюдений · {s.n}')
        if operation.method=='spectral_axis':
            unit=operation.output_units(1)
            if 'x_min' in metrics and 'x_max' in metrics:
                message.append(f"Новая ось · {metrics['x_min']:.6g} … {metrics['x_max']:.6g} {unit}")
            message.append('Y · спектральная плотность пересчитана' if dict(operation.options)['ordinate']=='density' else 'Y · значения в точках сохранены')
        elif operation.method=='anchor_background' and 'anchor_points' in metrics:
            message.append(f"Опорных точек · {int(metrics['anchor_points'])}")
        if s.rmse is not None:
            message.append('RMSE · '+self.display(s.rmse)+' '+operation.units[1])
        for key,title in (('df','Степени свободы'),('reduced_chi2','Приведённый χ²'),('AIC','AIC'),('BIC','BIC'),
                          ('evaluations','Вычислений модели')):
            if key in metrics:
                message.append(title+' · '+self.display(metrics[key]))
        if 'solver_status' in metrics:
            status=int(metrics['solver_status'])
            reason={0:'Параметры фиксированы или достигнут лимит',
                    1:'Достигнута точность градиента',2:'Достигнута точность функции',
                    3:'Достигнута точность параметров',4:'Достигнуты обе точности'}.get(status,'Проверьте журнал')
            message.append(reason)
        if operation.method in NONLINEAR:
            message.append('ДИ — локальная линейная оценка неопределённости.')
        self.overview.setPlainText('\n'.join(message))
        rows=[]
        parameters=()
        if operation.method in NONLINEAR:
            parameters=names(operation.method,dict(operation.options))
            for key in parameters:
                rows.append((key,self.display(metrics.get(key)),self.display(metrics.get(f'SE[{key}]')),
                             self.display(metrics.get(f'CI_low[{key}]')),self.display(metrics.get(f'CI_high[{key}]')),
                             'фиксирован' if f'fixed[{key}]' in metrics else 'свободный'))
        elif operation.method in REGRESSION:
            for index,value in enumerate(s.coefficients):
                rows.append((f'c{index}',self.display(value),'—','—','—','свободный'))
        else:
            rows=[(key,self.display(value),'—','—','—','') for key,value in s.metrics]
        self.parameters.setColumnCount(6)
        self.parameters.setHorizontalHeaderLabels(('Параметр','Значение','SE','ДИ нижний','ДИ верхний','Состояние'))
        self.parameters.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,value in enumerate(row):
                self.parameters.setItem(i,j,QTableWidgetItem(value))
        free=[key for key in parameters if f'fixed[{key}]' not in metrics]
        self.setTabVisible(1,bool(rows));self.setTabVisible(2,len(free)>1)
        self.correlations.setRowCount(len(free))
        self.correlations.setColumnCount(len(free))
        self.correlations.setHorizontalHeaderLabels(free)
        self.correlations.setVerticalHeaderLabels(free)
        for i,key in enumerate(free):
            for j,other in enumerate(free):
                value=1. if i==j and f'SE[{key}]' in metrics else metrics.get(f'corr[{key},{other}]',
                                                    metrics.get(f'corr[{other},{key}]'))
                item=QTableWidgetItem('—' if value is None else f'{value:.3f}')
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if value is not None:
                    alpha=abs(value)*.65
                    base=(87,143,220) if value>=0 else (218,119,105)
                    item.setBackground(QColor(*(round(255*(1-alpha)+v*alpha) for v in base)))
                    item.setForeground(QColor('#111111'))
                self.correlations.setItem(i,j,item)

    @staticmethod
    def copy_table(table):
        buffer=StringIO()
        writer=csv.writer(buffer,delimiter='\t',lineterminator='\n')
        writer.writerow([table.horizontalHeaderItem(i).text() for i in range(table.columnCount())])
        for row in range(table.rowCount()):
            writer.writerow([table.item(row,col).text() if table.item(row,col) else ''
                             for col in range(table.columnCount())])
        QApplication.clipboard().setText(buffer.getvalue())
