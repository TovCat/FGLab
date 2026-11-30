"""Compact, asynchronous analysis controls within Plot Studio."""
from dataclasses import replace
import json

import numpy as np
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton, QSpinBox, QPlainTextEdit, QVBoxLayout, QWidget, QFileDialog, QMessageBox, QScrollArea,
    QDialogButtonBox, QTableWidget, QTableWidgetItem, QHeaderView)

from fglab_core.plot_analysis import (AnalysisOperation, METHODS, SMOOTHING, POLYNOMIAL, REGRESSION,
    MAX_SG_DEGREE, MAX_WINDOW, NONLINEAR, GENERATED_AXES, calculate, output_labels, method_version)
from fglab_core.plot_experiments import OPTIONS, CHOICES
from fglab_core.plot_fit_advanced import names, normalize_parameters
from fglab_core.plot_workbook import letters, new_id, numeric
from .workers import LatestWorker


def result_text(operation):
    result = operation.summary
    if result is None:
        return ''
    output_unit = operation.output_units()
    lines = [f'Использовано точек: {result.n}']
    if result.area is not None:
        lines.append(f'Знаковая площадь: {result.area:.12g} {output_unit}'.rstrip())
    if operation.method in REGRESSION:
        xunit, yunit = operation.units
        lines.extend([f'R² = {result.r2:.12g}' if result.r2 is not None else 'R² не определён',
                      f'RMSE = {result.rmse:.12g} {yunit}'.rstrip(),
                      f'Число обусловленности = {result.condition:.6g}'])
        if result.coefficients:
            lines.append('Y_fit = c₀ + c₁·X + … (степени по возрастанию)')
            for index, value in enumerate(result.coefficients):
                unit = (yunit if index == 0 else f'{yunit}/{xunit}' + (f'^{index}' if index > 1 else '')) if xunit and yunit else ''
                lines.append(f'c{index} = {value:.12g} {unit}'.rstrip())
        lines.append(f't = (X − {result.center:.12g}) / {result.scale:.12g}')
        lines.append('Коэффициенты по степеням t: ' + ', '.join(f'{v:.12g}' for v in result.scaled))
    lines.extend(result.warnings)
    if operation.method in NONLINEAR:
        lines.append(f'RMSE: {result.rmse:.12g}')
        if result.condition is not None:
            lines.append(f'Обусловленность: {result.condition:.6g}')
    lines.extend(f'{key}: {value:.12g}' for key,value in result.metrics)
    return '\n'.join(lines)


def preview_series(x, y, buckets=350):
    """Bound paint cost and preserve extrema and breaks in row order."""
    valid = np.isfinite(x) & np.isfinite(y)
    if not np.any(valid):
        return ()
    if len(x) <= buckets * 4:
        return tuple(zip(x.tolist(), np.where(valid,y,np.nan).tolist()))
    counts = np.cumsum(~valid)
    chosen = []
    for start, stop in zip(edges := np.linspace(0,len(x),buckets+1,dtype=int),edges[1:]):
        points = np.flatnonzero(valid[start:stop]) + start
        if points.size:
            chosen.extend(sorted({points[0],points[-1],points[y[points].argmin()],points[y[points].argmax()],
                                  points[x[points].argmin()],points[x[points].argmax()]}))
    result = []
    previous = None
    for i in chosen:
        if previous is not None and counts[i] != counts[previous]:
            result.append((float(x[i]),float('nan')))
        result.append((float(x[i]),float(y[i])))
        previous = i
    return tuple(result)


class AnalysisPreview(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(140)
        self.setAccessibleName('Предпросмотр анализа · исходные данные, результат и остатки')
        self.clear()

    def clear(self):
        self.set_curves((),(),(None,None))

    def set_curves(self, main, residual, bounds, *, unit='', generated=False):
        self.axis_unit,self.generated=unit,generated
        self.main, self.residual, self.bounds = main,residual,bounds
        self.update()

    def paintEvent(self,event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        background = self.palette().color(self.backgroundRole())
        painter.fillRect(self.rect(), background)
        ink = self.palette().color(self.foregroundRole())
        painter.setPen(ink)
        if not self.main:
            painter.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,'Нажмите «Предпросмотр».')
            return
        area = QRectF(43,18,max(1,self.width()-55),max(1,self.height()-37))
        xlo,xhi = self.range_of(self.main,0)
        def paint_curves(rect, curves, residual=False):
            ylo,yhi=self.range_of(curves,1)
            if residual:yhi=max(abs(ylo),abs(yhi),1e-15);ylo=-yhi
            def fraction(value,low,high):
                if not np.isfinite(high-low):
                    value,low,high=value*.5,low*.5,high*.5
                return (value-low)/(high-low)
            tx=lambda value:rect.left()+rect.width()*fraction(value,xlo,xhi)
            ty=lambda value:rect.bottom()-rect.height()*fraction(value,ylo,yhi)
            lo,hi=self.bounds
            first=max(xlo,lo) if lo is not None else xlo
            last=min(xhi,hi) if hi is not None else xhi
            if first < last and (lo is not None or hi is not None):
                painter.fillRect(QRectF(tx(first),rect.top(),tx(last)-tx(first),rect.height()),QColor(66,145,205,45))
            painter.setPen(ink)
            painter.drawRect(rect)
            if residual and rect.height()<24:
                painter.drawText(QPointF(3,rect.center().y()+4),'ΔY')
            else:
                painter.drawText(QPointF(3,rect.top()+9),f'{yhi:.3g}')
                painter.drawText(QPointF(3,rect.bottom()),f'{ylo:.3g}')
            painter.save()
            painter.setClipRect(rect.adjusted(-1,-1,1,1))
            if residual:
                pen=QPen(ink,.7,Qt.PenStyle.DashLine);painter.setPen(pen)
                painter.drawLine(QPointF(rect.left(),ty(0.)),QPointF(rect.right(),ty(0.)))
            for points,color in curves:
                path=QPainterPath()
                started=False
                painter.setPen(QPen(QColor(color),1.45))
                for x,y in points:
                    if not np.isfinite(y):
                        started=False
                    elif started:
                        path.lineTo(tx(x),ty(y))
                    else:
                        path.moveTo(tx(x),ty(y))
                        painter.drawPoint(QPointF(tx(x),ty(y)))
                        started=True
                painter.drawPath(path)
            painter.restore()
        if self.residual:
            height=area.height()
            area.setHeight(height*.66)
            paint_curves(area,self.main)
            area.translate(0,height*.72)
            area.setHeight(height*.28)
            paint_curves(area,self.residual,residual=True)
        else:
            paint_curves(area,self.main)
        painter.setPen(ink)
        painter.drawText(QPointF(area.left(),area.bottom()+14),f'{xlo:.5g}')
        painter.drawText(QPointF(max(area.left()+35,area.right()-55),area.bottom()+14),f'{xhi:.5g}')
        if self.axis_unit:painter.drawText(QPointF(area.center().x()-12,area.bottom()+14),self.axis_unit)
        painter.drawText(QPointF(area.left(),12),('Результат (оранжевый)' if self.generated else 'Исходные (голубой) · результат (оранжевый)') +
                         (' · остатки (внизу)' if self.residual else ''))

    @staticmethod
    def range_of(curves, axis):
        values=[point[axis] for points,_ in curves for point in points if np.isfinite(point[axis])]
        if not values:
            return 0,1
        lo,hi=min(values),max(values)
        if lo==hi:
            delta=max(1,abs(lo))*.01
            return lo-delta,hi+delta
        return lo,hi


class AnalysisDialog(QDialog):
    def __init__(self, studio, binding=None, operation=None):
        super().__init__(studio)
        self.studio, self.session, self.operation = studio, studio.session, operation
        self.graph_id = self.session.active_id
        self.binding=binding
        self.layer=None
        self._revision=(self.session.state,self.session.active_id)
        self._finished = False
        self.method_options={}
        self.previous_method=None
        self.fit_options_cache={}
        self.fit_tag=None
        self.worker = LatestWorker(self)
        self.worker.ready.connect(self.ready)
        self.worker.failed.connect(self.failed)
        self.setWindowTitle('Анализ XY')
        self.setObjectName('analysisDialog')
        self.resize(720, 760)
        layout = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        settings = QWidget()
        self.form = QFormLayout(settings)
        scroll.setWidget(settings)
        layout.addWidget(scroll,1)
        self.sheet, self.x, self.y, self.method = (QComboBox() for _ in range(4))
        for item in self.session.workbook.worksheets:
            if len(item.columns) >= 2:
                self.sheet.addItem(item.name, item.id)
        for key, caption in METHODS.items():
            self.method.addItem(caption, key)
        self.form.addRow('Лист', self.sheet)
        self.form.addRow('Столбец X', self.x)
        self.form.addRow('Столбец Y', self.y)
        method_row=QHBoxLayout()
        self.method_search=QLineEdit()
        self.method_search.setPlaceholderText('Поиск метода')
        self.method_search.setMaximumWidth(160)
        self.method_search.setAccessibleName('Поиск метода анализа')
        self.method_search.textChanged.connect(self.filter_methods)
        method_row.addWidget(self.method,1)
        method_row.addWidget(self.method_search)
        if studio.embedded and operation is None:
            quick=QHBoxLayout()
            for label,key in [('Сгладить','savgol'),('Убрать фон','anchor_background'),('Перевести ось','spectral_axis'),('Подогнать','fit')]:
                b=QPushButton(label);b.setToolTip(METHODS[key]);b.clicked.connect(lambda checked=False,k=key:(self.method_search.clear(),self.method.setCurrentIndex(self.method.findData(k))));quick.addWidget(b)
            self.form.addRow('Частые задачи',quick)
        self.form.addRow('Метод',method_row)
        self.fit_parameters = QPushButton('Старт, границы и фиксация…')
        self.fit_parameters.clicked.connect(self.edit_fit_parameters)
        self.form.addRow('Параметры подгонки', self.fit_parameters)
        self.low, self.high = QLineEdit(), QLineEdit()
        self.low.setObjectName('roiLow');self.high.setObjectName('roiHigh')
        self.low.setPlaceholderText('От начала');self.high.setPlaceholderText('До конца')
        self.pick = QPushButton('Выбрать на графике')
        self.pick.clicked.connect(self.pick_range)
        self.layer_choice=QComboBox()
        self.layer_choice.setAccessibleName('Слой для диапазона X и результата')
        self.form.addRow('Слой графика',self.layer_choice)
        self.layer_choice.currentIndexChanged.connect(self.layer_changed)
        row = QHBoxLayout()
        for widget in (self.low, self.high, self.pick):
            row.addWidget(widget)
        self.form.addRow('Диапазон X', row)
        self.row_limits = (operation.start, operation.stop) if operation else (
            (binding.start, binding.stop) if binding else (None, None))
        if not operation and binding is None and self.sheet.currentData() == studio.worksheet.active_sheet:
            self.row_limits = studio.worksheet.row_bounds()
        self.limit_sheet = self.sheet.currentData()
        self.use_rows = QCheckBox()
        if self.row_limits != (None, None):
            lo, hi = self.row_limits
            self.use_rows.setText(f'Только строки {(lo or 0)+1}–{hi if hi is not None else "конец"}')
            self.use_rows.setChecked(True)
            self.form.addRow(self.use_rows)
        if binding and binding.roi and not operation:
            self.low.setText(str(binding.roi[0]))
            self.high.setText(str(binding.roi[1]))
        if binding and not operation:
            save_roi = QPushButton('Запомнить диапазон X для кривой')
            save_roi.clicked.connect(self.save_roi)
            self.form.addRow(save_roi)
        self.window_size = QSpinBox();self.window_size.setRange(3, MAX_WINDOW);self.window_size.setSingleStep(2);self.window_size.setValue(5)
        self.degree = QSpinBox();self.degree.setValue(2)
        self.form.addRow('Окно, точек', self.window_size)
        self.form.addRow('Степень', self.degree)
        self.extra_box = QWidget()
        self.extra_form = QFormLayout(self.extra_box)
        self.extra_form.setContentsMargins(0,0,0,0)
        self.extra_controls = {}
        self.form.addRow(self.extra_box)
        self.hint = QLabel();self.hint.setWordWrap(True)
        self.form.addRow(self.hint)
        self.plot = QCheckBox('Добавить результат на текущий график')

        self.plot.setToolTip('При снятом флажке результаты появятся только в таблице.')
        self.form.addRow(self.plot)
        self.destination=QComboBox()
        self.destination.addItem('Текущий график','current')
        self.destination.addItem('Новый график','new')
        self.destination.setAccessibleName('Назначение результатов анализа')
        self.destination.currentIndexChanged.connect(self.destination_changed)
        self.form.addRow('Результат на графике',self.destination)
        self.compatibility=QLabel()
        self.compatibility.setWordWrap(True)
        self.form.addRow(self.compatibility)
        self.other_graph=QPushButton('Перейти к совместимому графику')
        self.other_graph_menu=QMenu(self.other_graph)
        self.other_graph.setMenu(self.other_graph_menu)
        self.form.addRow(self.other_graph)
        self.chart=AnalysisPreview()
        layout.addWidget(self.chart)
        self.details = QPlainTextEdit();self.details.setReadOnly(True)
        self.details.setAccessibleName('Точки, диапазон и метрики расчёта')
        self.details.setMinimumHeight(90)
        from .plot_results import AnalysisResults
        self.results=AnalysisResults(self.details)
        layout.addWidget(self.results)
        self.message = QLabel();self.message.setWordWrap(True);self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.message)
        self.preview = QPushButton('Предпросмотр')
        self.create = QPushButton('Создать результаты' if operation is None else 'Применить параметры')
        self.dismiss = QPushButton('Закрыть')
        self.stop = QPushButton('Отменить расчёт')
        self.stop.setEnabled(False)
        self.stop.clicked.connect(lambda:self.invalidate())
        self.preview.clicked.connect(lambda:self.submit(False))
        self.create.clicked.connect(lambda:self.submit(True))
        self.dismiss.clicked.connect(self.reject)
        actions = QHBoxLayout()
        for button in (self.preview, self.create, self.stop, self.dismiss):
            actions.addWidget(button)
        layout.addLayout(actions)
        preferred = operation.sheet_id if operation else binding.worksheet_id if binding else studio.worksheet.active_sheet
        index = self.sheet.findData(preferred)
        self.sheet.setCurrentIndex(max(0, index))
        self.populate()
        sheet = self.session.workbook.sheet(self.sheet.currentData()) if self.sheet.count() else None
        if sheet and operation is None and binding is None:
            selection = studio.worksheet.view.selectionModel().selection() if sheet.id == studio.worksheet.active_sheet else ()
            indices = sorted({i for span in selection for i in range(span.left(), span.right() + 1)})
            if len(indices) >= 2:
                xpos = next((i for i in indices if sheet.columns[i].role == 'X'), indices[0])
                self.x.setCurrentIndex(xpos)
                self.y.setCurrentIndex(next(i for i in indices if i != xpos))
        source = operation or binding
        if source is not None:
            self.x.setCurrentIndex(self.x.findData(source.x_id))
            self.y.setCurrentIndex(self.y.findData(source.y_id))
        if operation is not None:
            self.method.setCurrentIndex(self.method.findData(operation.method))
            self.low.setText('' if operation.low is None else str(operation.low))
            self.high.setText('' if operation.high is None else str(operation.high))
            self.window_size.setValue(operation.window or 5)
        self.update_method()
        if operation is not None:
            if operation.degree is not None:self.degree.setValue(operation.degree)
            for field in (self.sheet, self.x, self.y, self.method):field.setEnabled(False)
            self.details.setPlainText(result_text(operation))
        self.sheet.currentIndexChanged.connect(self.populate)
        self.sheet.currentIndexChanged.connect(self.update_method)
        self.method.currentIndexChanged.connect(self.update_method)
        for control in (self.sheet, self.x, self.y, self.method, self.window_size, self.degree, self.low, self.high, self.plot, self.use_rows):
            signal = (control.currentIndexChanged if isinstance(control, QComboBox) else
                      control.valueChanged if isinstance(control, QSpinBox) else
                      control.textChanged if isinstance(control, QLineEdit) else control.toggled)
            signal.connect(self.invalidate)
        for field in (self.sheet,self.x):
            field.currentIndexChanged.connect(self.refresh_layers)
        for field,name in ((self.low,'Нижняя граница X'),(self.high,'Верхняя граница X')):
            field.setAccessibleName(name)
        self.refresh_layers()

    def filter_methods(self,text):
        words=text.casefold().split()
        first=-1
        for index in range(self.method.count()):
            shown=all(word in self.method.itemText(index).casefold() for word in words)
            self.method.view().setRowHidden(index,not shown)
            if shown and first<0:
                first=index
        if first>=0 and self.method.view().isRowHidden(self.method.currentIndex()):
            self.method.setCurrentIndex(first)

    def destination_changed(self):
        self.layer_changed()

    def populate(self):
        self.x.clear();self.y.clear()
        if self.sheet.currentIndex() < 0:
            self.preview.setEnabled(False);self.create.setEnabled(False)
            return
        sheet = self.session.workbook.sheet(self.sheet.currentData())
        for i, c in enumerate(sheet.columns):
            label = f'{letters(i)} · {c.name}'
            for field in (self.x,self.y):
                field.addItem(label,c.id)
                field.setItemData(field.count()-1,label,Qt.ItemDataRole.ToolTipRole)
        x = next((i for i,c in enumerate(sheet.columns) if c.role == 'X'), 0)
        y = next((i for i,c in enumerate(sheet.columns) if c.role == 'Y' and i != x), 1 if x == 0 else 0)
        self.x.setCurrentIndex(x);self.y.setCurrentIndex(y)

    def update_method(self):
        method = self.method.currentData()
        self.form.setRowVisible(self.window_size, method in SMOOTHING)
        self.form.setRowVisible(self.degree, method in (*POLYNOMIAL, 'savgol'))
        self.degree.setRange(1 if method in POLYNOMIAL else 0, 3 if method in POLYNOMIAL else MAX_SG_DEGREE)
        if self.previous_method is not None:
            try:
                self.method_options[self.previous_method]=self.option_values()
            except ValueError:
                pass
        self.previous_method=method
        self.fit_tag=None
        while self.extra_form.rowCount():
            self.extra_form.removeRow(0)
        self.extra_controls.clear()
        self.form.setRowVisible(self.fit_parameters,method in NONLINEAR)
        saved = dict(self.operation.options) if self.operation else self.method_options.get(method,{})
        sheet = self.session.workbook.sheet(self.sheet.currentData()) if self.sheet.currentData() else None
        for key,label,default,kind in OPTIONS.get(method,()):
            value = saved.get(key,default)
            if kind == 'fit_parameters':
                self.fit_parameters.setProperty('parameters',value)
                self.extra_controls[key] = self.fit_parameters
                continue
            elif kind == 'integer':
                widget = QSpinBox()
                widget.setRange(1,{'starts':6,'components':4,'order':10}.get(key,10000))
                if key=='components' and self.operation:
                    widget.setEnabled(False)
                widget.setValue(value)
                widget.valueChanged.connect(self.invalidate)
            elif kind=='intervals':
                widget=QLineEdit(value);widget.setPlaceholderText('410..430; 610..640')
                widget.textChanged.connect(self.invalidate)
            elif kind == 'number':
                widget = QLineEdit('' if value is None else str(value))
                widget.setPlaceholderText('Не задано')
                widget.textChanged.connect(self.invalidate)
            else:
                widget = QComboBox()
                if kind == 'column':
                    widget.addItem('Не выбран',None)
                    for i,c in enumerate(sheet.columns if sheet else ()):
                        if not self.operation or c.id not in self.operation.outputs:
                            widget.addItem(f'{letters(i)} · {c.name}',c.id)
                else:
                    for choice in kind:
                        caption = ('Линейный фон' if key=='baseline' and choice=='line' else
                                   'Линейный тренд' if key=='detrend' and choice=='line' else CHOICES[choice])
                        widget.addItem(caption,choice)
                if method=='spectral_axis' and key=='source_unit' and key not in saved and sheet:
                    from fglab_core.plot_spectroscopy import unit_key
                    if self.x.currentData():value=unit_key(sheet.column(self.x.currentData()).units) or value
                widget.setCurrentIndex(max(0,widget.findData(value)))
                widget.currentIndexChanged.connect(self.invalidate)
                if method=='joint' and key=='third_id' and self.operation:
                    widget.setEnabled(False)
                if method=='interp' and key=='aux_id':
                    widget.setEnabled(self.operation is None)
                    widget.currentIndexChanged.connect(self.refresh_layers)
            if method in NONLINEAR and key in ('model','baseline','components','sharing','third_id'):
                signal=widget.currentIndexChanged if isinstance(widget,QComboBox) else widget.valueChanged
                signal.connect(self.fit_shape_changed)
            widget.setAccessibleName(label)
            self.extra_form.addRow(label,widget)
            self.extra_controls[key] = widget
        self.form.setRowVisible(self.extra_box,self.extra_form.rowCount()>0)
        if method in NONLINEAR:
            self.fit_shape_changed()
        hints = {
            'moving_average': 'Отражение на краях каждого непрерывного сегмента.',
            'savgol': 'Равномерный шаг X. На краях используется локальный полином.',
            'derivative': 'Разности на фактических X, отдельно для каждого сегмента.',
            'integral': 'Столбец накопления и знаковая сумма площадей. Каждый сегмент начинается с нуля.',
            'fit': 'Степень 1 — прямая, 2–3 — полином. Выходы Y_fit и остатки.',
        }
        hints.update(
            wfit='ДИ среднего и ПИ наблюдения. Известные σ задают масштаб шума. Прогноз калибровки отмечает выход за диапазон.',
            area='Знаковая, абсолютная и положительная площади. Маски и пропуски разделяют сегменты.',
            interp='Ресэмплинг на другой X того же листа. Без экстраполяции и без заполнения разрывов.',
            median='Медиана в окне по индексу измерения, отдельно для каждого сегмента.',
            gaussian='σ и окно в точках. Для физически равномерного сглаживания подготовьте равномерную сетку.',
            derivative2='Трёхточечная формула на фактическом X. На краях используется ближайшая внутренняя оценка.',
            anchor_background='Полином по выбранным участкам X, отдельно в каждом непрерывном сегменте; без экстраполяции.',
            spectral_axis='Для отдельных отсчётов и дискретных линий Y сохраняется. Для плотности применяется |dX/dX′|; строки остаются в исходном порядке.',
            baseline='Фон и скорректированные значения сохраняются отдельно. Для полинома используются точки с краёв.',
            peaks='Пики внутри непрерывных сегментов. Ширина и площадь измеряются на полууровне выраженности.',
            replicates='Среднее, SD, SEM и ДИ по двум или трём репликам одного X. Пропуски пропускаются построчно.',
            nonlinear='Пустые оценки выбираются автоматически. Модель, фон и остатки сохраняются отдельно.',
            bands='До четырёх полос одного профиля. Сохраняются сумма, фон, компоненты и остатки.',
            joint='Две или три серии на общем X. Форма может быть общей, амплитуда и фон индивидуальны.',
            spectrum='Равномерный возрастающий X без разрывов. Частота записывается отдельным столбцом.',
            filter_signal='Прямой и обратный проход с дополнением краёв. Частота среза задаётся в 1 / X.',
            correlation='Центрирование, нормировка глобальными нормами и центральные N лагов.',
            convolution='Центральные N точек дискретной свёртки с нулевым дополнением.',
            stats='Квантили, выборочные SD и SEM, t-интервал среднего для независимых измерений.')
        self.hint.setText(hints.get(method,''))
        if hasattr(self,'preview'):
            self.invalidate()
            self.refresh_layers()

    def fit_shape_changed(self):
        if self.method.currentData() not in NONLINEAR:
            return
        try:
            options=self.option_values()
        except ValueError:
            return
        tag=(self.method.currentData(),*(options.get(key) for key in ('model','baseline','components','sharing')),
             bool(options.get('third_id')))
        parameters=self.fit_parameters.property('parameters') or ''
        if self.fit_tag is not None and tag!=self.fit_tag:
            self.fit_options_cache[self.fit_tag]=parameters
            self.fit_parameters.setProperty('parameters',self.fit_options_cache.get(tag,''))
            self.message.setText('Параметры подгонки соответствуют выбранной модели.')
        self.fit_tag=tag

    def option_values(self):
        result = {}
        for key,widget in self.extra_controls.items():
            if isinstance(widget,QComboBox):
                value = widget.currentData()
            elif isinstance(widget,QSpinBox):
                value = widget.value()
            elif isinstance(widget,QPushButton):
                value = widget.property('parameters') or ''
            elif key=='regions':value=widget.text().strip()
            else:
                text = widget.text().strip()
                value = numeric(text,',' if ',' in text else '.') if text else None
            result[key] = value
        return result

    def edit_fit_parameters(self):
        try:
            opts = self.option_values()
        except ValueError as error:
            self.failed(error)
            return
        method = self.method.currentData()
        keys = names(method,opts)
        values = json.loads(opts['parameters'] or '{}')
        dialog = QDialog(self)
        dialog.setWindowTitle('Параметры подгонки')
        dialog.resize(630,425)
        layout = QVBoxLayout(dialog)
        info = QLabel('Пустые ячейки используют автоматические оценки. Для фиксации укажите старт. '
                      'width — σ (Гаусс/Фойгт) или полуширина (Лоренц). gamma — полуширина Фойгта.')
        info.setWordWrap(True)
        layout.addWidget(info)
        table = QTableWidget(len(keys),4)
        table.setHorizontalHeaderLabels(('Старт','Минимум','Максимум','Фиксировать'))
        table.setVerticalHeaderLabels(keys)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for i,key in enumerate(keys):
            *numbers,fixed = values.get(key,(None,None,None,False))
            for j,v in enumerate(numbers):
                table.setItem(i,j,QTableWidgetItem('' if v is None else str(v)))
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsUserCheckable)
            check.setCheckState(Qt.CheckState.Checked if fixed else Qt.CheckState.Unchecked)
            table.setItem(i,3,check)
        layout.addWidget(table)
        note = QLabel()
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        def commit():
            try:
                options = {}
                for i,key in enumerate(keys):
                    row = [table.item(i,j).text().strip() for j in range(3)]
                    options[key] = [numeric(t,',' if ',' in t else '.') if t else None for t in row]+[
                        table.item(i,3).checkState()==Qt.CheckState.Checked]
                raw = normalize_parameters(method,{**opts,'parameters':json.dumps(options)})
            except ValueError as error:
                note.setText(str(error))
                return
            button = self.extra_controls['parameters']
            button.setProperty('parameters',raw)
            button.setText(f'Таблица параметров… ({len(json.loads(raw))})' if raw else 'Таблица параметров…')
            self.invalidate()
            dialog.accept()
        buttons.accepted.connect(commit)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def active_x(self):
        grid = self.extra_controls.get('aux_id') if self.method.currentData()=='interp' else None
        return grid.currentData() if grid is not None else self.x.currentData()

    def refresh_layers(self):
        previous=self.layer_choice.currentData()
        self.graph_id=self.session.active_id
        layers=self.studio.analysis_layers(self.sheet.currentData(),self.active_x())
        self.layer_choice.blockSignals(True)
        self.layer_choice.clear()
        if len(layers)!=1:
            self.layer_choice.addItem('Выберите слой' if layers else 'Нет совместимого слоя',None)
        for key,(name,xlabel) in layers.items():
            label=f'{name} · {xlabel}' if xlabel else name
            self.layer_choice.addItem(label,key)
            self.layer_choice.setItemData(self.layer_choice.count()-1,label,Qt.ItemDataRole.ToolTipRole)
        preferred=previous
        if preferred is None and self.binding and self.binding.graph_id==self.graph_id:
            curve=self.studio.document.objects.get(self.binding.curve_id)
            if curve:
                preferred=self.studio.document.parent_layer(curve)
        self.layer_choice.setCurrentIndex(max(0,self.layer_choice.findData(preferred)))
        self.layer_choice.blockSignals(False)
        self.layer_changed()

    def layer_changed(self):
        self.layer=self.layer_choice.currentData()
        compatible=self.layer is not None
        self.pick.setEnabled(compatible)
        generated = self.method.currentData() in GENERATED_AXES
        is_new=self.destination.currentData()=='new'
        self.destination.setEnabled(self.operation is None)
        self.plot.setEnabled((compatible or is_new) and self.operation is None)
        if generated and not is_new:
            self.plot.setChecked(False)
        self.plot.setToolTip('Для результата используется собственный столбец X.' if generated else
                             'При снятом флажке результат появится в таблице.')
        if not compatible and not is_new:
            self.plot.setChecked(False)
        reason='Перетащите указатель между границами X. Esc отменяет выбор.'
        self.other_graph_menu.clear()
        if not compatible:
            if self.layer_choice.count()>1:
                reason='Выберите слой, связанный с этим столбцом X.'
            else:
                reason='На активном графике нет связи с этим столбцом X. Укажите диапазон числами.'
                for graph in self.session.graphs:
                    if graph.id!=self.graph_id and self.studio.analysis_layers(
                            self.sheet.currentData(),self.x.currentData(),graph.id):
                        self.other_graph_menu.addAction(graph.name,lambda checked=False,key=graph.id:
                                                        self.studio.graph_picker.setCurrentIndex(
                                                            self.studio.graph_picker.findData(key)))
                if self.other_graph_menu.isEmpty():
                    reason+=' Чтобы связать X с графиком, выберите «Таблица → Построить…».'
        self.other_graph.setVisible(not self.other_graph_menu.isEmpty())
        self.pick.setToolTip(reason);self.plot.setToolTip(reason)
        self.compatibility.setText('' if compatible else reason)
        self.compatibility.setVisible(not compatible)
        self.low.setToolTip('Оставьте пустым для начала диапазона.')
        self.high.setToolTip('Оставьте пустым для конца диапазона.')

    def project_changed(self):
        self.refresh_layers()
        revision=(self.session.state,self.session.active_id)
        if self._revision!=revision:
            self._revision=revision
            self.invalidate()

    def invalidate(self):
        self.worker.cancel()
        self.chart.clear()
        self.details.clear()
        self.results.reset_result()
        self.message.setText('Нужен новый предпросмотр.')
        self.stop.setEnabled(False)
        self.preview.setEnabled(self.sheet.count() > 0)
        self.create.setEnabled(self.sheet.count() > 0)

    def pick_range(self):
        if self.layer not in self.studio.analysis_layers(self.sheet.currentData(),self.active_x()):
            return
        self.invalidate()
        self.hide()
        self.studio.start_analysis_roi(self, self.graph_id, self.layer)

    def receive_range(self, limits):
        if limits is not None:
            self.low.setText(repr(limits[0]));self.high.setText(repr(limits[1]))
        self.open()
        self.low.setFocus()

    def save_roi(self):
        try:
            operation = self.draft()
            if (self.binding.worksheet_id, self.binding.x_id, self.binding.y_id) != (
                    operation.sheet_id, operation.x_id, operation.y_id):
                raise ValueError('Выберите исходные столбцы связанной кривой.')
            if operation.low is None or operation.high is None:
                raise ValueError('Укажите обе границы X.')
            self.session.set_roi(self.binding, (operation.low, operation.high))
            self.message.setText('Диапазон сохранён для этой кривой.')
        except ValueError as error:
            self.failed(error)

    def draft(self):
        if self.sheet.currentData() is None:
            raise ValueError('Выберите лист с числовыми данными.')
        if self.x.currentData() == self.y.currentData():
            raise ValueError('Выберите разные столбцы X и Y.')
        def bound(field):
            text = field.text().strip()
            return None if not text else numeric(text, ',' if ',' in text else '.')
        method = self.method.currentData()
        fields = dict(low=bound(self.low), high=bound(self.high),
                      window=self.window_size.value() if method in SMOOTHING else None,
                      degree=self.degree.value() if method in (*POLYNOMIAL,'savgol') else None)
        fields['options'] = self.option_values()
        if self.use_rows.isChecked() and self.sheet.currentData() == self.limit_sheet:
            fields.update(start=self.row_limits[0], stop=self.row_limits[1])
        else:
            fields.update(start=None, stop=None)
        if self.operation is not None:
            return replace(self.operation,version=method_version(self.operation.method),**fields)
        return AnalysisOperation(method, self.sheet.currentData(), self.x.currentData(), self.y.currentData(),
                                 tuple(new_id() for _ in output_labels(method,fields['options'])), version=method_version(method), **fields)

    def submit(self, commit):
        try:
            operation = self.draft()
            session = self.session
            sheet = session.workbook.sheet(operation.sheet_id)
            operation.validate_units({c.id:c for c in sheet.columns})
            x, y = (sheet.column(k) for k in (operation.x_id, operation.y_id))
            new_graph=commit and self.plot.isChecked() and self.destination.currentData()=='new'
            target = ((new_id(),None) if new_graph else (self.graph_id,self.layer)) if commit and self.plot.isChecked() else None
            if target and not new_graph and self.layer not in self.studio.analysis_layers(operation.sheet_id,operation.output_x):
                raise ValueError('Выберите слой с тем же источником X.')
        except ValueError as error:
            self.failed(error)
            return
        state = session.state
        self.create.setEnabled(False)
        self.preview.setEnabled(False)
        self.stop.setEnabled(True)
        self.message.setText('Вычисление…')

        def run(cancel):
            if commit:
                return True, state, (*session.prepare_analysis(operation, cancel, target=target), operation.id)
            from fglab_core.geometry_memory import require_memory
            require_memory(sheet.rows * 128, 'Предпросмотр анализа')
            extra = {'auxiliary': {k:sheet.column(k).values for k in operation.inputs[2:]}} if operation.inputs[2:] else {}
            arrays, summary = calculate(operation, x.values, y.values, cancel, excluded=sheet.excluded_rows(), **extra)
            display = replace(operation, summary=summary, units=operation.source_units({c.id:c for c in sheet.columns}))
            generated = operation.method in GENERATED_AXES
            grid = arrays[1] if generated else sheet.column(operation.output_x).values
            main = ((preview_series(grid,arrays[0]),'#e58339'),)
            if not generated:
                main = ((preview_series(x.values,y.values),'#55b5e9'),)+main
            residual = ((preview_series(x.values,arrays[1]),'#b78ad9'),) if operation.method in (*REGRESSION,*NONLINEAR) else ()
            if operation.method in ('nonlinear','bands'):
                colors = ('#b78ad9','#86c7a6','#d995b8','#e7c672','#7799ff')
                main += tuple((preview_series(x.values,v),color) for v,color in zip(arrays[2:],colors))
            if operation.method=='joint':
                options = dict(operation.options)
                for i,key in enumerate(k for k in (options['ref_id'],options['third_id']) if k):
                    color = ('#86c7a6','#d995b8')[i]
                    main += ((preview_series(x.values,extra['auxiliary'][key]),color),
                             (preview_series(x.values,arrays[2*i+2]),'#e7c672'))
                    residual += ((preview_series(x.values,arrays[2*i+3]),color),)
            if operation.method in ('baseline','anchor_background'):
                main += ((preview_series(x.values,arrays[1]),'#b78ad9'),)
            if operation.method in ('wfit','replicates'):
                bands = arrays[2:4] if operation.method=='wfit' else arrays[3:5]
                main += tuple((preview_series(x.values,v),'#86c7a6') for v in bands)
            return False, state, (display, main, residual)

        self.worker.submit(run)

    def ready(self, payload):
        self.stop.setEnabled(False)
        self.preview.setEnabled(True)
        commit, state, result = payload
        if self.studio.closed or self.session is not self.studio.session or state != self.session.state:
            self.failed(ValueError('Проект изменился. Повторите расчёт.'))
            return
        if commit:
            prepared, add, ident = result
            try:
                self.session.apply_sheet(prepared, 'Анализ XY', add=add)
            except (ValueError, RuntimeError, MemoryError) as error:
                self.failed(error)
                return
            if add is not None:
                self.studio.pages.setCurrentIndex(0)
            elif self.operation is None:
                operation = self.session.analysis(ident)
                self.studio.worksheet.highlight_columns(operation.sheet_id, operation.outputs)
            self.studio.status.setText('Анализ завершён. Метрики доступны в списке операций.')
            self.accept()
        else:
            operation,main,residual=result
            lo=operation.low if operation.low is not None else 'начало'
            hi=operation.high if operation.high is not None else 'конец'
            generated=operation.method in GENERATED_AXES
            self.chart.set_curves(main,residual,(None,None) if generated else (operation.low,operation.high),
                                  generated=generated,unit=operation.output_units(1) if generated else operation.units[0])
            self.details.setPlainText(f'Диапазон X: {lo} … {hi} {operation.units[0]}\n'+result_text(operation))
            self.results.set_operation(operation)
            self.message.setText('Предпросмотр готов.')
            self.create.setEnabled(True)

    def failed(self, error):
        self.stop.setEnabled(False)
        self.preview.setEnabled(self.sheet.count() > 0)
        self.create.setEnabled(self.sheet.count() > 0)
        self.message.setText(str(error))

    def done(self, result):
        if self._finished:
            return
        self._finished = True
        self.worker.close()
        super().done(result)
        self.dispose()

    def dispose(self):
        if self.worker.idle():
            self.studio.analysis_dialogs.discard(self)
            self.deleteLater()
        else:
            QTimer.singleShot(25, self.dispose)


class AnalysisManager(QDialog):
    def __init__(self, studio):
        super().__init__(studio)
        self.studio = studio
        self.setWindowTitle('Операции анализа')
        self.resize(760, 650)
        layout = QVBoxLayout(self)
        self.items = QListWidget()
        layout.addWidget(self.items)
        self.details = QPlainTextEdit();self.details.setReadOnly(True)
        from .plot_results import AnalysisResults
        self.results=AnalysisResults(self.details)
        layout.addWidget(self.results,1)
        self.buttons = []
        for entries in (
                (('Изменить параметры…', self.edit), ('Показать источник', self.source),
                 ('Показать результат', self.output),('Экспорт…', self.export)),
                (('Рецепт операции…', lambda:self.save_recipe(False)), ('Рецепт листа…', lambda:self.save_recipe(True))),
                (('Пересчитать', self.recompute), ('Сделать независимым', self.detach), ('Удалить…', self.remove))):
            row = QHBoxLayout()
            layout.addLayout(row)
            for title, action in entries:
                button = QPushButton(title);button.clicked.connect(action)
                row.addWidget(button);self.buttons.append(button)
        close = QPushButton('Закрыть');close.clicked.connect(self.reject);layout.addWidget(close)
        self.items.currentItemChanged.connect(self.describe)
        self.refresh()

    def operation(self):
        current = self.items.currentItem()
        return self.studio.session.analysis(current.data(Qt.ItemDataRole.UserRole)) if current else None

    def refresh(self):
        selected = self.items.currentItem()
        ident = selected.data(Qt.ItemDataRole.UserRole) if selected else None
        self.items.blockSignals(True);self.items.clear()
        current = 0
        book = self.studio.session.workbook
        for i, operation in enumerate(book.operations):
            sheet = book.sheet(operation.sheet_id)
            marker='⚠ ' if operation.summary.warnings else ''
            item = QListWidgetItem(f'{marker}{METHODS[operation.method]} · {sheet.column(operation.y_id).name}')
            item.setData(Qt.ItemDataRole.UserRole, operation.id)
            self.items.addItem(item)
            if ident == operation.id:current = i
        self.items.setMaximumHeight(min(180,max(60,self.items.count()*29+12)))
        self.items.setCurrentRow(current)
        self.items.blockSignals(False)
        self.describe()

    def describe(self):
        op = self.operation()
        for button in self.buttons:
            button.setEnabled(op is not None)
        if op is None:
            self.results.reset_result()
            self.details.setPlainText('В проекте пока нет операций анализа.')
            return
        sheet = self.studio.session.workbook.sheet(op.sheet_id)
        range_text = f'{op.low if op.low is not None else "начало"} … {op.high if op.high is not None else "конец"}'
        owners = {key:other for other in self.studio.session.workbook.operations for key in other.outputs}
        params = [f'Лист: {sheet.name}', f'Диапазон: {range_text}',
                  'Состояние: '+('актуально с предупреждениями' if op.summary.warnings else 'актуально')]
        for key in dict.fromkeys(op.inputs):
            col = sheet.column(key)
            prior = owners.get(key)
            suffix = f' ← {METHODS[prior.method]}' if prior else ' ← формула' if col.formula else ''
            params.append(f'Вход: {col.name}{suffix}')
        params.append('Выходы: '+', '.join(sheet.column(key).name for key in op.outputs))
        if op.window is not None:params.append(f'Окно: {op.window} точек')
        if op.degree is not None:params.append(f'Степень: {op.degree}')
        score = self.comparable_models(op)
        if score:
            params.append('Сопоставимые модели · AIC / BIC')
            for item in score:
                metrics = dict(item.summary.metrics)
                options = dict(item.options)
                model = options['model']
                params.append(f"{item.id[:8]} · {model} · {options.get('components',1)} комп. · "
                              f"{metrics['AIC']:.6g} / {metrics['BIC']:.6g}")
        self.details.setPlainText('\n'.join(params) + '\n\n' + result_text(op))
        self.results.set_operation(op)

    def comparable_models(self,op):
        def signature(item):
            options = dict(item.options)
            return (item.sheet_id,item.x_id,item.y_id,item.start,item.stop,item.low,item.high,
                    options.get('ref_id'),options.get('third_id'),options.get('aux_id'),
                    options.get('weight') if options.get('aux_id') else None,item.summary.n)

        if op.method not in ('nonlinear','bands','joint') or 'AIC' not in dict(op.summary.metrics):
            return ()
        candidates = [item for item in self.studio.session.workbook.operations
                      if item.method in ('nonlinear','bands','joint') and 'AIC' in dict(item.summary.metrics)
                      and signature(item)==signature(op)]
        return sorted(candidates,key=lambda item:dict(item.summary.metrics)['AIC']) if len(candidates)>1 else ()


    def edit(self):
        self.studio.safe(lambda:self.studio.open_analysis(operation=self.operation()))

    def source(self):
        op = self.operation()
        self.studio.worksheet.highlight_columns(op.sheet_id, tuple(dict.fromkeys(op.inputs)))
        self.close()

    def output(self):
        op = self.operation()
        self.studio.worksheet.highlight_columns(op.sheet_id, op.outputs)
        self.close()

    def export(self):
        op=self.operation()
        if op:
            self.studio.worksheet.export_data(op)

    def save_recipe(self, whole_sheet):
        from fglab_core.plot_recipes import make_recipe, write_json
        op = self.operation()
        book = self.studio.session.workbook
        try:
            recipe = make_recipe(book.sheet(op.sheet_id),book.operations,None if whole_sheet else op.id)
            path,_ = QFileDialog.getSaveFileName(self,'Сохранить рецепт','Анализ.fglabrecipe.json','Рецепт (*.json)')
            if path:
                write_json(path,recipe)
                self.studio.status.setText(f'Сохранён рецепт · шагов: {len(recipe["steps"])}')
        except (OSError,ValueError) as exc:
            QMessageBox.warning(self,'Рецепт анализа',str(exc))

    def recompute(self):
        if self.studio.busy:
            self.studio.status.setText('Дождитесь завершения текущей операции.')
            return
        op = self.operation()
        session = self.studio.session
        self.close()
        self.studio.background(lambda cancel: ('analysis', session, session.prepare_analysis(op, cancel, force=True)),
                               'Пересчёт операции анализа…')

    def detach(self):
        op = self.operation()
        self.studio.safe(lambda:self.studio.session.materialize_analysis(op.id))

    def remove(self):
        op = self.operation()
        from PySide6.QtWidgets import QMessageBox
        if QMessageBox.question(self, 'Удалить анализ?', 'Удалить операцию и её выходные столбцы?') != QMessageBox.StandardButton.Yes:
            return
        sheet = self.studio.session.workbook.sheet(op.sheet_id)
        self.studio.safe(lambda:self.studio.worksheet.remove_source(sheet, set(op.outputs)))
