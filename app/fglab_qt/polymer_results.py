"""Native Qt polymer-series plots, point inspection, diagnostics and UV overlays."""
from pathlib import Path
import copy,json,csv,numpy as np
from .auxiliary_dialog import present
from .detail_rows import DetailRows
from datetime import datetime


def series_label(folder,data):
    from fglab_core.polymer_analysis import PROPERTIES
    opts=data.get('series',{});key=opts.get('property');status=data.get('status','')
    try:date=datetime.fromtimestamp((folder/'polymer-series.json').stat().st_mtime).strftime('%d.%m.%Y %H:%M')
    except OSError:date='—'
    return (f"{PROPERTIES.get(key,key) or 'Ряд'} · n {opts.get('start','?')}–{opts.get('maximum','?')} · "
            f"{STATUS.get(status,status)} · {date} · {folder.name}")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QCheckBox,QPushButton,QLineEdit,QFileDialog,QWidget,QHeaderView,QStackedWidget
from matplotlib.figure import Figure
from .plots import ScientificCanvas
from .record_table import RecordTable
from .selection_controls import bind_options
from .qt_state import field
from .spectral_tasks import SpectralTask
from .polymer_panel import STATUS

def project_series(root):
    # Polymer series are direct result directories. Avoid reindexing all
    # molecular geometries and writing sidecars from this view.
    entries=[]
    for folder in (Path(root)/'results').glob('*'):
        if folder.is_symlink() or folder.name.startswith(('_','.')):continue
        try:
            if (folder/'polymer-series.json').is_file():entries.append((folder.stat().st_mtime,folder))
        except OSError:
            continue  # concurrently moved/removed result
    return [folder for _,folder in sorted(entries,reverse=True)]


def results_window(self):
    from fglab_core.polymer_results import read_points
    from fglab_core.polymer_analysis import PROPERTIES,extrapolate
    series_paths=project_series(self.app.store.root)
    if self.folder is None:
        if not series_paths:return None
        self.folder=series_paths[0]
    if self.folder not in series_paths:series_paths.insert(0,self.folder)
    from .polymer_studio import StudioColumns,card,caption,theme_result
    from .wrap_layout import WrapLayout
    data=read_points(self.folder)
    win=StudioColumns();col=win.center
    graph,graph_body=card(None);col.addWidget(graph,2)
    toolbar=QWidget();top=WrapLayout(toolbar,gap=6);graph_body.addWidget(toolbar);graph_title=caption('',bold=True);top.addWidget(graph_title);choice=QComboBox()
    for folder in series_paths:
        record=read_points(folder);opts=record.get('series',{});method=record.get('template',{}).get('settings',{}).get('functional','');choice.addItem(series_label(folder,record))
    choice.setCurrentIndex(series_paths.index(self.folder));choice.setFixedWidth(225);choice.setToolTip('Выбрать рассчитанный ряд проекта.');top.addWidget(choice);saved=getattr(self,'_restored_result_selection',{})
    saved=saved if saved.get('folder')==str(self.folder) else {};self._restored_result_selection={}
    key=field(saved.get('property',data['series'].get('property','ks_gap_ev')),win);property_choice=QComboBox()
    for k,title in PROPERTIES.items():property_choice.addItem(title,k)
    property_choice.setCurrentIndex(property_choice.findData(key.get()))
    property_choice.currentIndexChanged.connect(lambda i:key.set(property_choice.itemData(i)));top.addWidget(property_choice)
    inverse=field(False,win);checkbox=QPushButton('1/n');checkbox.setCheckable(True);checkbox.setChecked(bool(saved.get('inverse')))
    inverse.set(checkbox.isChecked());checkbox.toggled.connect(inverse.set);top.addWidget(checkbox)
    summary,summary_box=card(None);summary_row=QHBoxLayout();summary_box.addLayout(summary_row);graph_body.addWidget(summary)
    metric_labels={}
    for title,name in [('Оценка предела','limit'),('Статус вывода','status'),('Успешные точки','count')]:
        host=QWidget();box=QVBoxLayout(host);box.setContentsMargins(4,2,4,2);box.addWidget(caption(title))
        metric_labels[name]=caption('—',bold=True);box.addWidget(metric_labels[name]);summary_row.addWidget(host,1)
    fig=Figure(figsize=(7,4),layout='constrained');canvas=ScientificCanvas(fig,win);plot_stack=QStackedWidget();plot_stack.addWidget(canvas);graph_body.addWidget(plot_stack,1);win.uv_view=None;win.uv_context=None
    convergence,convergence_box=card('Сходимость');win.side.addWidget(convergence)
    fit_rows=DetailRows(('Статус','Оценка','SE','Разброс моделей','Следующее n','Проверочное n','Серия','Причина','Оптический переход'))
    convergence_box.addWidget(fit_rows)
    table=RecordTable(win,[(k,title) for k,title in [('n','n'),('value','Значение'),('method','Уровень теории'),('state','Геометрия / ветвь'),('status','Статус')]])
    table.setColumnHidden(0,True);table.setColumnHidden(3,True);table.setColumnHidden(4,True)
    table.header().setSectionResizeMode(5,QHeaderView.ResizeMode.Stretch)
    for idx in (1,2):table.header().setSectionResizeMode(idx,QHeaderView.ResizeMode.ResizeToContents)
    table.horizontalScrollBar().setSingleStep(20)
    table_card,table_box=card(None);col.addWidget(table_card,1);table_tools=QWidget();table_head=WrapLayout(table_tools,gap=5);table_head.addWidget(caption('Точки ряда',bold=True));table_box.addWidget(table_tools)
    table.setMinimumHeight(112);table_box.addWidget(table,1);point_rows={};fit_task=SpectralTask(win)
    from .molecule_preview import MoleculePreview
    point,side=card('Точка ряда');win.side.addWidget(point)
    preview=MoleculePreview(win,self.app);win.preview=preview;preview.setMinimumHeight(175)
    side.addWidget(preview,1)
    point_fields=DetailRows(('Длина','Свойство','Уровень теории','Электронное состояние','Ветвь','Статус','Источник'))
    side.addWidget(point_fields)
    per_series={}
    if 'n' in saved:per_series[self.folder]=saved['n']
    updating_table=False
    def draw(*args):
        nonlocal data,updating_table
        selected_folder = series_paths[choice.currentIndex()]
        self.folder=selected_folder;data=read_points(selected_folder);self.refresh_geometry_ui()
        selected_n=per_series.get(selected_folder)
        updating_table=True
        table.clear();preview.clear();point_fields.update_values({});win.point_marker=[]
        point_rows.clear()
        fig.clear()
        ax = fig.add_subplot(111)
        good = []
        for i, p in enumerate(data['points']):
            value = p.get('values', {}).get(key.get())
            method = ''
            source = p.get('value_sources', {}).get(key.get())
            if source:
                try:model = json.loads((self.folder / source / 'summary.json').read_text()).get('settings', {})
                except (ValueError,OSError):model={}
                method = (str(model.get('functional', '')) + ' / ' + str(model.get('basis', ''))) if model else '—'
            table.add_record(key=str(i), values=(p['n'], '—' if value is None else f'{value:.7g}', method, p.get('metadata', {}).get('state', '') + ' / ' + {'controlled': 'Фикс. торсионы', 'free': 'Свободная'}.get(p.get('branch'), p.get('branch', '')), p.get('error', ('Нет значения' if value is None and p['status']=='completed' else STATUS.get(p['status'], p['status'])))))
            point_rows[str(i)] = p
            item=table.records[str(i)]
            for column in range(1,item.columnCount()):item.setToolTip(column,item.text(column))
            if value is not None and np.isfinite(value) and p['status'] == 'completed':
                good.append(p)
        n = np.array([p['n'] for p in good], float)
        y = np.array([p['values'][key.get()] for p in good])
        x = 1 / n if inverse.get() else n
        ax.plot(x, y, 'o-', color='#176e79', picker=8,label='Олигомеры')
        property_key = key.get()
        graph_title.setText(PROPERTIES[property_key])
        unit='а. е.' if property_key.startswith('alpha') else 'эВ'
        table.headerItem().setText(2,f'Значение, {unit}');table.headerItem().setToolTip(2,PROPERTIES[property_key])
        retry_button.setEnabled(any(p.get('status')!='completed' or data['series'].get('property','ks_gap_ev') not in p.get('values',{}) for p in data['points']))
        diagnostic_button.setEnabled(False)
        win.series_artist=ax.lines[0];win.series_lengths=n;win.fit_artist=None;win.fit_lengths=None
        points = copy.deepcopy(data['points'])
        options = copy.deepcopy(data['series'])
        from fglab_core.polymer_protocol import confirmation,series_schedule
        confirmed=confirmation(data,property_key)
        candidate=data.get('convergence_candidate') if property_key==options.get('property','ks_gap_ev') else None
        done={p['n'] for p in points}
        next_n=next((v for v in series_schedule(options) if v not in done),None)
        win.axis=ax
        if selected_folder not in per_series and good:selected_n=max(p['n'] for p in good)
        if selected_n is not None:
            index=next((k for k,p in point_rows.items() if selected_n==p['n']),None)
            if index is not None:table.select_keys(index);table.scrollToItem(table.records[index])
        updating_table=False
        if table.selected_keys():select()
        ax.set_xlabel('1/n' if inverse.get() else 'Число звеньев n')
        ax.set_ylabel(PROPERTIES[property_key])
        ax.grid(alpha=0.2)
        metric_labels['count'].setText(f'{len(good)} / {len(points)}');metric_labels['limit'].setText('—');metric_labels['status'].setText('Анализ…')
        fit_rows.update_values({'Статус':'Экстраполяция…'})
        canvas.draw_idle()
        win.good = good
        win.axis = ax
        win.analysis = {'models': []}

        def work(cancel):
            return extrapolate(points, property_key, absolute=float(options.get('absolute', 0.03)), relative=float(options.get('relative', 0.01)), min_points=int(options.get('min_points', 6)), cancel_event=cancel)

        def finish(analysis):
            if analysis['status'] == 'converged' and (not confirmed):
                analysis.update(status='preliminary', reason='Нужна проверка плато на существенно большей длине; предел пока предварительный.')
            if analysis.get('best'):
                model = analysis['best']
                grid = np.linspace(max(1, min(n)), max(n) * 1.5, 250)
                pars = model['parameters']
                z = pars[0] + pars[1] / grid if model['model'] == '1/n' else pars[0] + pars[1] / grid + pars[2] / grid ** 2 if model['model'] == '1/n + 1/n²' else pars[0] + pars[1] * np.exp(-grid / pars[2])
                win.fit_artist,=ax.plot(1 / grid if inverse.get() else grid, z, '--',label='Аппроксимация')
                win.fit_lengths=grid
                ax.axhline(model['limit'], color='#bd6d27', alpha=0.8, label='Предел')
                ax.legend()
            outcome=STATUS.get(data.get('status'),data.get('status','—'))
            diagnostic='\nОптическое правило не подтверждает сохранение характера перехода.' if property_key=='optical_ev' else ''
            unit='а. е.' if property_key.startswith('alpha') else 'эВ'
            metric_labels['limit'].setText(f"{analysis['limit']:.4f} {unit}" if 'limit' in analysis else '—')
            metric_labels['status'].setText(STATUS.get(analysis['status'],analysis['status']))
            fit_rows.update_values({'Статус':STATUS.get(analysis['status'],analysis['status']),
                'Оценка':(f"{analysis['limit']:.7g} {unit} · "+('подтверждена' if analysis['status']=='converged' else 'предварительная')) if 'limit' in analysis else '',
                'SE':f"{analysis['limit_se']:.2g} {unit}" if 'limit_se' in analysis else '',
                'Разброс моделей':f"{analysis['model_spread']:.2g} {unit}" if 'model_spread' in analysis else '',
                'Следующее n':next_n if next_n is not None else '',
                'Проверочное n':f"≥ {candidate['confirm_at']}" if candidate else '',
                'Серия':f"{outcome} · {len(good)} / {len(points)}", 'Причина':analysis['reason'],
                'Оптический переход':diagnostic.strip()})
            canvas.draw_idle()
            win.analysis = analysis;diagnostic_button.setEnabled(bool(analysis.get('models')))
        fit_task.submit(work, finish, lambda error:fit_rows.update_values({'Причина':str(error)}))
        if uv_button.isChecked():show_uv(True)

    def change_axis(*unused):
        inverted=inverse.get()
        def update(artist,lengths):
            if artist is not None:artist.set_xdata(1/lengths if inverted else lengths)
        update(win.series_artist,win.series_lengths)
        update(win.fit_artist,win.fit_lengths)
        selected=table.selected_keys()
        if selected and win.point_marker:
            update(win.point_marker[0],np.array([point_rows[selected[0]]['n']],dtype=float))
        win.axis.set_xlabel('1/n' if inverted else 'Число звеньев n')
        win.axis.set_autoscalex_on(True);win.axis.relim();win.axis.autoscale_view(scaley=False)
        canvas.draw_idle()

    def select(event=None):
        if updating_table:return
        if not table.selected_keys():
            per_series[self.folder]=None
            preview.clear();point_fields.update_values({})
            if hasattr(win,'axis'):
                for artist in getattr(win,'point_marker',[]):artist.remove()
                win.point_marker=[];canvas.draw_idle()
            return
        p = point_rows[table.selected_keys()[0]]
        per_series[self.folder]=p['n']
        file=self.folder / (p.get('geometry_file') or '')
        summary={};preview.clear()
        source=p.get('value_sources',{}).get(key.get())
        if source:
            try:summary=json.loads((self.folder/source/'summary.json').read_text(encoding='utf8'))
            except (ValueError,OSError):pass
        if file.is_file():
            from geometry_editor.io import load_file
            from fglab_core.polymer_geometry import as_calculation
            m=load_file(file)[0][0]
            if source:
                if m.elements==summary.get('elements') and len(summary.get('geometry_a',[]))==len(m.atoms):
                    for a,xyz in zip(m.atoms,summary['geometry_a']):a.xyz=xyz
            index={a.id:i for i,a in enumerate(m.atoms)}
            bonds=np.array([[index[b.a],index[b.b]] for b in m.bonds],int).reshape(-1,2)
            preview.show(as_calculation(m),bonds=bonds)
        info=summary.get('settings') or data.get('template',{}).get('settings',{});method=' / '.join(str(info.get(k,'')) for k in ('functional','basis')).strip(' /')
        value=p.get('values',{}).get(key.get())
        unit='а. е.' if key.get().startswith('alpha') else 'эВ'
        point_fields.update_values({
            'Длина':p['n'],'Свойство':f"{PROPERTIES[key.get()]} · {value:.6g} {unit}" if value is not None else '',
            'Уровень теории':method,'Электронное состояние':p.get('metadata',{}).get('state',''),
            'Ветвь':{'free':'Свободные торсионы','controlled':'Фиксированные торсионы'}.get(p.get('branch'),''),
            'Статус':p.get('error',STATUS.get(p['status'],p['status'])), 'Источник':(str(source or file.name) if file.is_file() or source else '')+(' · переиспользован' if p.get('reused') else '')})
        ax = win.axis
        for artist in list(getattr(win, 'point_marker', [])):
            artist.remove()
        value = p.get('values', {}).get(key.get())
        win.point_marker = ax.plot([1 / p['n'] if inverse.get() else p['n']], [value], 'o', ms=10, mfc='none', mec='#d54845', mew=2) if value is not None else []
        canvas.draw_idle()

    def clear_graph_selection(event):
        if event.button!=1:return
        if event.inaxes is not win.axis or not win.axis.lines or not win.axis.lines[0].contains(event)[0]:table.select_keys(())
    def pick(event):
        if getattr(event.mouseevent,'button',None)!=1:return
        if len(event.ind):
            p = win.good[int(event.ind[0])]
            i = next((k for k, v in point_rows.items() if v is p))
            if table.selected_keys()==(i,):table.select_keys(())
            else:table.select_keys(i);table.scrollToItem(table.records[i])

    def details(event=None):
        if not table.selected_keys():
            return
        p = point_rows[table.selected_keys()[0]]
        if p.get('folders'):
            self.app.open_molecule_result(self.folder / p.get('value_sources', {}).get(key.get(), p['folders'][-1]))
            self.app.select_route('molecule')
    def save_csv():
        file=QFileDialog.getSaveFileName(win,'CSV','','CSV (*.csv)')[0]
        if file:
            with open(file,'w',encoding='utf-8-sig',newline='') as stream:
                writer=csv.writer(stream);writer.writerow(['n',*PROPERTIES,'status','branch','error']);writer.writerows([[p['n'],*[p.get('values',{}).get(k,'') for k in PROPERTIES],p['status'],p.get('branch',''),p.get('error','')] for p in data['points']])
    def illustration():
        from .illustration import open_canvas
        active=win.uv_view.canvas if plot_stack.currentIndex()==1 and win.uv_view is not None else canvas
        open_canvas(active)
    def show_uv(on):
        if on and (win.uv_view is None or win.uv_context!=self.folder):
            if win.uv_view is not None:
                old=win.uv_view;old.task.cancel();plot_stack.removeWidget(old);old.hide()
                def dispose_old():
                    if old.task.idle():old.deleteLater()
                    else:__import__('PySide6.QtCore',fromlist=['QTimer']).QTimer.singleShot(30,win,dispose_old)
                dispose_old()
            win.uv_view=uv_overlay(self,data,embedded=True);win.uv_context=self.folder;plot_stack.addWidget(win.uv_view)
        plot_stack.setCurrentIndex(1 if on else 0);summary.setVisible(not on);property_choice.setVisible(not on);checkbox.setVisible(not on)
        graph_title.setText('УФ-спектры ряда' if on else PROPERTIES[key.get()]);uv_button.setText('Сходимость' if on else 'УФ')
    uv_button=QPushButton('УФ');uv_button.setCheckable(True);top.addWidget(uv_button);uv_button.toggled.connect(show_uv)
    win.local_workers=lambda:(fit_task,)+( (win.uv_view.task,) if win.uv_view is not None else () )
    win.result_commands={'plot':uv_button}
    for text,fn in [('Мастер иллюстрации',illustration),('CSV',save_csv)]:
        button=QPushButton(text);button.clicked.connect(lambda checked=False,fn=fn:self.safe(fn));table_head.addWidget(button);win.result_commands['download' if text=='CSV' else 'settings']=button
    full=QPushButton('Подробнее');full.setCheckable(True);full.setToolTip('Показать уровень теории и конформационную ветвь для каждой точки.')
    full.toggled.connect(lambda on:(table.setColumnHidden(3,not on),table.setColumnHidden(4,not on)));table_head.addWidget(full)
    for label,fn in [('Диагностика',lambda:fit_details(self,win.analysis)),('Продолжить ряд',lambda:self.open_result_series(self.folder)),('Повторить неуспешные',lambda:self.open_result_series(self.folder,retry=True))]:
        button=QPushButton(label);button.clicked.connect(lambda checked=False,fn=fn:self.safe(fn));convergence_box.addWidget(button)
        if label=='Повторить неуспешные':retry_button=button
        if label=='Диагностика':diagnostic_button=button
        if label=='Продолжить ряд':button.setProperty('polyPrimary',True);win.result_commands['arrow']=button
    open_point=QPushButton('Открыть результат');open_point.setEnabled(False);side.addWidget(open_point);open_point.clicked.connect(lambda checked=False:self.safe(details))
    def point_availability(*unused):
        keys=table.selected_keys();point=point_rows.get(keys[0]) if keys else None
        open_point.setEnabled(bool(point and point.get('folders')))
        open_point.setToolTip('Открыть сохранённый дочерний расчёт.' if point and point.get('folders') else 'Дочерний расчёт не выбран или недоступен.')
    table.recordSelected.connect(point_availability)
    def refresh_sources():
        for folder in project_series(self.app.store.root):
            if folder in series_paths:continue
            entry=read_points(folder);opts=entry['series']
            series_paths.append(folder);choice.addItem(series_label(folder,entry))
    def selection_document():
        rows=table.selected_keys()
        return {'folder':str(self.folder),'n':point_rows[rows[0]]['n'] if rows else None,'property':key.get(),'inverse':inverse.get(),'view':'uv' if plot_stack.currentIndex()==1 else 'trend'}
    def choose_series(*unused):
        chosen=read_points(series_paths[choice.currentIndex()]);new=chosen['series'].get('property','ks_gap_ev')
        if new!=key.get():property_choice.setCurrentIndex(property_choice.findData(new))
        else:draw()
        if uv_button.isChecked():show_uv(True)

    win.side.setStretchFactor(point,1);table.recordSelected.connect(lambda *a:self.safe(select));table.recordActivated.connect(details);canvas.mpl_connect('pick_event',pick);canvas.mpl_connect('button_press_event',clear_graph_selection);key.changed.connect(draw);inverse.changed.connect(change_axis);choice.currentIndexChanged.connect(choose_series)
    win.metric_labels=metric_labels;win.table=table;win.figure=fig;win.property_choice=property_choice;win.source_choice=choice;win.fit_task=fit_task;win.refresh_sources=refresh_sources;win.selection_document=selection_document
    from fglab_core.gui_themes import palette
    theme_result(win,palette(self.app.preferences))
    restore_uv=saved.get('view')=='uv'
    draw()
    if restore_uv:uv_button.setChecked(True)
    return win

def fit_details(self,analysis):
    win=QDialog(self);win.setWindowTitle('Диагностика экстраполяции');win.resize(850,520);col=QVBoxLayout(win);table=RecordTable(win,[(k,title) for k,title in [('model','Модель'),('cut','Отсечено n'),('limit','Предел'),('rmse','RMSE'),('se','SE предела'),('valid','Идентифицируется')]]);table.setMaximumHeight(220);col.addWidget(table)
    for i,m in enumerate(analysis['models']):table.add_record(str(i),(m['model'],m['cut'],f"{m['limit']:.7g}",f"{m['rmse']:.3g}",f"{m['limit_se']:.3g}",'да' if m['identifiable'] else 'нет'))
    fig=Figure(layout='constrained');canvas=ScientificCanvas(fig,win);col.addWidget(canvas,1)
    def selected(e=None):
        if not table.selected_keys():
            return
        m = analysis['models'][int(table.selected_keys()[0])]
        fig.clear()
        ax = fig.add_subplot()
        ax.axhline(0, color='#87969b')
        ax.plot(m['fit_n'], m['residuals'], 'o-', color='#176e79')
        ax.set(xlabel='n', ylabel='Остаток модели')
        canvas.draw_idle()
    present(win,(770,485));table.recordSelected.connect(selected)
    if analysis['models']:table.select_keys('0');selected()
    self.open_dialog(win);return win

def uv_overlay(self,data,*,embedded=False):
    from fglab_core.uv_spectrum import curve
    from concurrent.futures import CancelledError
    win=QWidget(self) if embedded else QDialog(self);win.setWindowTitle('УФ-спектры олигомерного ряда');win.resize(800,550);col=QVBoxLayout(win);row=QHBoxLayout();col.addLayout(row);width=field('.15',win);unit=field('eV',win);normalized=field(True,win);row.addWidget(QLabel('FWHM, эВ'));edit=QLineEdit('.15');edit.setFixedWidth(80);edit.textChanged.connect(width.set);row.addWidget(edit);combo=bind_options(QComboBox(),unit,['eV','nm','cm⁻¹']);row.addWidget(combo);normal=QCheckBox('Нормировать');normal.setChecked(True);normal.toggled.connect(normalized.set);row.addWidget(normal);row.addStretch();fig=Figure(layout='constrained');canvas=ScientificCanvas(fig,win);col.addWidget(canvas,1);root=self.folder;task=SpectralTask(win);win.task=task;win.canvas=canvas;win.figure=fig
    if not embedded:present(win,(700,445));win.finished.connect(lambda *a:task.close())
    def draw(*args):
        try:
            w = float(width.get().replace(',', '.'))
        except ValueError:
            return
        if not 0.001 <= w <= 2:
            return
        axis = unit.get()
        normalize = normalized.get()

        def work(cancel):
            curves = []
            for point in data['points']:
                for value in point.get('folders', []):
                    if cancel.is_set():
                        raise CancelledError()
                    summary = json.loads((root / value / 'summary.json').read_text())
                    if summary.get('excited_states'):
                        x, y = curve(summary['excited_states'], w, axis, normalize)
                        curves.append((x, y, 'n=' + str(point['n'])))
            return curves

        def finish(curves):
            fig.clear()
            ax = fig.add_subplot(111)
            for x, y, label in curves:
                ax.plot(x, y, label=label)
            ax.set_xlabel(axis)
            ax.set_ylabel('Нормированная интенсивность' if normalize else 'ε, л моль⁻¹ см⁻¹')
            if curves:
                ax.legend()
            else:
                ax.text(0.5, 0.5, 'В этом ряду нет рассчитанных УФ-спектров.', ha='center', transform=ax.transAxes)
            canvas.draw_idle()
        task.submit(work, finish, lambda error: self.status.set(str(error)))
    for value in (width,unit,normalized):value.changed.connect(draw)
    draw()
    if not embedded:self.open_dialog(win)
    return win
