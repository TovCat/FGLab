"""Native Qt result tools; numerical bodies retain the established scientific model."""
from pathlib import Path
import copy,csv,json,hashlib,numpy as np
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QFontMetrics,QCursor
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QLineEdit,QComboBox,QCheckBox,QPushButton,QTabWidget,QMenu,QHeaderView
from matplotlib.figure import Figure
from .qt_state import field
from .qt_scheduler import Scheduler
from .record_table import RecordTable
from .message_boxes import MessageBox
from .analysis_widgets import entry,choice,check,button,label,save_file,open_file
from .spectral_tasks import SpectralTask
from .spectral_import import export_figure,import_spectrum
from fglab_core.project_store import atomic_json

from . import molecule_result_studio as studio

class EPRView:
    def __init__(self,owner,win):
        self.owner=owner;self.win=win;win.controller=self;self.data=copy.deepcopy(owner.summary['epr']);self.closed=False;self.overlays=[];self.curve=None;self.original=None;self.initial_saved=False;self.disabled=set();self.overrides={};self.pending=None;self.axes_active=False;self.spin_active=False;self._initial_ready=False
        self.fingerprint=hashlib.sha256(json.dumps({k:self.data.get(k) for k in ('elements','geometry_a','charge','multiplicity','g','hfc','zfs','method_identity','hfc_method_identity')},sort_keys=True).encode()).hexdigest();self.old_pick=owner.preview.on_pick;self.old_picking=owner.preview.picking;self.old_selection=list(owner.preview.selected);self.old_lines=owner.preview.extra_world_lines;self.old_labels=owner.preview.extra_world_labels;owner.preview.on_pick=self.atom_pick;owner.preview.set_picking(True);win.resize(1000,720);win.setMinimumSize(700,500)
        from fglab_core.epr_simulation import IsotropicSimulator
        self.simulator=IsotropicSimulator(self.data);self.task=SpectralTask(win);self.mesh_task=SpectralTask(win);self.vars={};self.traces=[];self.status=field('',win);self.show_original=field(False,win);self.show_lines=field(False,win);bar=QHBoxLayout()
        for title,cmd in [('Эксперимент CSV…',lambda:import_spectrum(win,'epr',self.add_overlay)),('Сохранённый вариант…',self.load_variant),('Сохранить вариант',self.save_variant),('Исходный QC',self.reset),('Экспорт…',self.export)]:bar.addWidget(button(title,cmd))
        bar.addStretch();bar.addWidget(check('Исходный',self.show_original,self.draw));bar.addWidget(check('Линии',self.show_lines,self.draw));win.root.addWidget(studio.wrap(bar));book=QTabWidget();win.root.addWidget(book,1);pages=[]
        for title in ['Спектр','Магнитные параметры','Спиновая плотность','Симуляция']:page=QWidget();QVBoxLayout(page);book.addTab(page,title);pages.append(page)
        spectrum,magnetic,spin,settings=pages;self.figure=Figure(figsize=(7,4));self.axes=self.figure.add_subplot();self.canvas=owner.plot_canvas(spectrum,self.figure);win.root.addWidget(label(self.status));self.g=field(str(self.data.get('g',{}).get('isotropic','')),win);self.hfc=field('',win);self.axis_choice=field('g',win);self.axis_scale=field('2',win)
        row=QHBoxLayout()
        for title,var in [('giso = Tr(g)/3',self.g),('Aiso, MHz',self.hfc)]:row.addWidget(QLabel(title));edit=entry(var);edit.setMaximumWidth(120);row.addWidget(edit)
        for title,call in [('Применить g',self.changed),('Изменить выбранное A',self.edit_hfc),('Вкл./выкл. ядро',self.toggle_hfc)]:row.addWidget(button(title,call))
        magnetic.layout().addWidget(studio.wrap(row))
        gdata=self.data.get('g',{});magnetic.layout().addWidget(QLabel(('g principal: '+', '.join(f'{v:.9g}' for v in gdata.get('principal_values',[]))+' · Δgiso='+str(gdata.get('delta_g_iso','—'))+' · '+str(gdata.get('unit',''))) if gdata else 'g-тензор не запрашивался'));self.table=RecordTable(magnetic,list(zip(['atom','isotope','I','iso','a1','a2','a3','active'],['Атом','Изотоп','I','Aiso / MHz','A₁','A₂','A₃','CW'])));magnetic.layout().addWidget(self.table,1);self.table.itemSelectionChanged.connect(self.pick_table)
        row=QHBoxLayout();row.addWidget(QLabel('Тензор'));row.addWidget(choice(self.axis_choice,['g','A выбранного ядра','D']));row.addWidget(QLabel('Масштаб'));axis_scale=entry(self.axis_scale);axis_scale.setMaximumWidth(72);row.addWidget(axis_scale)
        for title,call in [('Оси на 3D-холсте',self.tensor_axes),('Убрать оси',self.clear_axes),('Полные тензоры…',self.tensor_table)]:row.addWidget(button(title,call))
        magnetic.layout().addWidget(studio.wrap(row))
        magnetic.layout().addWidget(QLabel(' · '.join(f'{k}: {self.data.get(k,"нет данных")}' for k in ('energy_hartree','spin_s2','spin_s2_deviation'))));self.spin_level=field('.005',win);row=QHBoxLayout();spin.layout().addLayout(row);row.addWidget(QLabel('Изозначение спиновой плотности, e/bohr³'));row.addWidget(entry(self.spin_level));b=button('Показать на основном холсте',self.show_spin);b.setEnabled(bool(self.data.get('spin_density_cube')));row.addWidget(b);row.addWidget(button('Убрать',self.clear_spin));spin.layout().addStretch()
        row=QHBoxLayout();settings.layout().addLayout(row);left=QWidget();QFormLayout(left);right=QWidget();QFormLayout(right);row.addWidget(left);row.addWidget(right)
        fields=[('Частота, GHz','epr_frequency_ghz',None),('Центр, mT (0 — авто)','epr_field_center_mt',None),('Диапазон, mT','epr_field_width_mt',None),('Точек','epr_points',None),('FWHM, mT','epr_linewidth_mt',None),('Линия','epr_line_shape',['lorentzian','gaussian']),('Первая производная','epr_derivative',None),('Нормировать','epr_normalize',None),('Масштаб','epr_vertical_scale',None),('Образец','epr_sample',['major','natural','custom']),('Обогащение, JSON','epr_enrichment',None),('Эквивалентность','epr_equivalence',['auto','manual','none']),('Группы: 2 3 4; 7 8','epr_equiv_groups',None),('Слияние линий, MHz','epr_line_merge_mhz',None),('Предел линий CW','epr_max_lines',None)]
        for i,(title,key,options) in enumerate(fields):self.field(left if i<8 else right,title,key,self.data['experiment'][key],options)
        row=QHBoxLayout();settings.layout().addLayout(row)
        for text,freq in [('X',9.5),('Q',34.),('W',94.)]:row.addWidget(button(text,lambda f=freq:self.vars['epr_frequency_ghz'].set(str(f))))
        settings.layout().addStretch();self.fill_table();self.compute()
    def field(self,parent,title,key,value,options):
        var=field(value if isinstance(value,bool) else str(value),self.win);self.vars[key]=var;widget=check('',var) if isinstance(value,bool) else choice(var,options) if options else entry(var);parent.layout().addRow(title,widget);var.changed.connect(self.changed)
    def export(self):
        menu=QMenu(self.win)
        for title,call in [('PNG / SVG',lambda:export_figure(self.win,self.figure)),('Спектр и линии CSV',self.export_csv),('QC + эксперимент JSON',self.export_json)]:menu.addAction(title,call)
        menu.exec(QCursor.pos())
    def tensor_table(self):
        from .analysis_widgets import ResultToolDialog
        win=ResultToolDialog(self.win,'Нативные магнитные тензоры');tree=RecordTable(win,list(zip(['tensor','row','x','y','z','unit'],['Тензор','Строка','X','Y','Z','Единица'])));win.root.addWidget(tree);records=[('g',self.data.get('g')),('D',self.data.get('zfs'))]+[(f'A {r["atom_index"]+1}',r) for r in self.data['hfc']];values=[]
        for name,t in records:
            if not t:continue
            values.extend((name,'XYZ'[i],*[f'{v:.9g}' for v in row],t['unit']) for i,row in enumerate(t['matrix']));values.extend((name,k,*[f'{v:.9g}' for v in row],t['unit']) for k,row in t.get('components',{}).items());values.append((name,'principal',*[f'{v:.9g}' for v in t['principal_values']],t['unit']));values.extend((name,'axis '+str(i+1),*[f'{v:.9g}' for v in row],'unit vector') for i,row in enumerate(np.array(t['principal_axes']).T));values.append((name,'isotropic',t['isotropic'],'','',t['unit']))
            for key in ('D','E'):
                if key in t:values.append((name,key,t[key],'','',t[key+'_unit']))
        for i,row in enumerate(values):tree.add_record(str(i),values=row)
        studio.root_layout(win,win.root);studio.apply(win);win.show();self.owner._auxiliary.append(win)

    def parameters(self):
        from fglab_core.spectroscopy_parameters import DEFAULTS
        p = dict(self.data['experiment'])
        for k, v in self.vars.items():
            d = DEFAULTS[k]
            value = v.get()
            p[k] = value if isinstance(d, (str, bool)) else type(d)(value)
        p['g_override'] = float(self.g.get())
        p['disabled_atoms'] = sorted(self.disabled)
        p['hfc_overrides'] = dict(self.overrides)
        return p

    def changed(self, *a):
        if self.closed:
            return
        if self.pending is not None:
            self.win.scheduler.cancel(self.pending)
        self.pending = self.win.scheduler.call_later(180, self.compute)

    def compute(self):
        self.pending = None
        if self.closed:
            return
        if self.data['multiplicity'] != 2:
            self._initial_ready = True
            self.status.set('Изотропная CW-модель поддерживает только S=1/2. Высокоспиновые тензоры доступны отдельно.')
            return
        try:
            p = self.parameters()
        except (ValueError,):
            self._initial_ready = True
            self.status.set('Введите корректные параметры эксперимента.')
            return
        self.status.set('Локальная симуляция…')
        need_original = self.original is None and 'g' in self.data

        def work(cancel):
            current = self.simulator(p, cancel)
            original = self.simulator(self.data['experiment'], cancel) if need_original else None
            return (current, original)

        def failed(error):
            self._initial_ready = True
            self.status.set(str(error))
        self.task.submit(work, self.apply_curve, failed)

    def apply_curve(self, packet):
        result, original = packet
        if original is not None:
            self.original = original
        self.curve = result
        self.draw()
        self._initial_ready = True
        self.status.set('; '.join(self.data.get('warnings', []) + result['warnings']) or result['model'])
        if not self.initial_saved:
            self.initial_saved = True
            root = Path(self.owner.folder)
            if not (root / 'epr-spectrum.csv').exists():
                result = self.original or result
                np.savetxt(root / 'epr-spectrum.csv', np.column_stack([result['field_mt'], result['intensity']]), delimiter=',', header='field_mT,intensity_arbitrary', comments='')
                np.savetxt(root / 'epr-lines.csv', np.column_stack([result['line_field_mt'], result['line_weight']]), delimiter=',', header='field_mT,statistical_weight', comments='')
                atomic_json(root / 'epr-experiment.json', {'parameters': result['parameters'], 'model': result['model'], 'warnings': result['warnings'], 'qc_sha256': self.fingerprint})
                self.owner.app.autosave_project()

    def draw(self):
        if self.curve is None:
            return
        ax = self.axes
        ax.clear()
        r = self.curve
        ax.plot(r['field_mt'], r['intensity'], label='Текущий вариант', color='#176e79')
        if self.show_original.get() and self.original is not None:
            ax.plot(self.original['field_mt'], self.original['intensity'], '--', label='Исходный QC / исходный образец', alpha=0.7)
        if self.show_lines.get():
            weight = r['line_weight']
            ax.vlines(r['line_field_mt'], 0, weight / max(float(weight.max()), 1e-30) * 0.6, color='#c58a36', alpha=0.5, label='Резонансные линии')
        for o in self.overlays:
            ax.plot(o['x'], o['y'], label=o['label'], alpha=0.65)
        ax.set(xlabel='Магнитное поле / mT', ylabel='dI/dB, отн. ед.' if r['parameters']['epr_derivative'] else 'Поглощение, отн. ед.')
        ax.legend(fontsize=8)
        self.figure.tight_layout()
        self.canvas.draw_idle()

    def add_overlay(self, overlay):
        self.overlays.append(overlay)
        self.draw()

    def fill_table(self):
        self.table.clear()
        for r in self.data['hfc']:
            i = r['atom_index']
            iso = self.overrides.get(str(i + 1), r['isotropic'])
            self.table.add_record(key=str(i), values=(f"{i + 1} {r['element']}", r['isotope'], r['spin'], f'{iso:.6g}', *[f'{v:.6g}' for v in r['principal_values']], 'нет' if i in self.disabled else 'да'))

    def selected(self):
        rows = self.table.selected_keys()
        return int(rows[0]) if rows else None

    def pick_table(self, event=None):
        i = self.selected()
        if i is not None:
            self.owner.preview.set_selection([int(v) for v in self.table.selected_keys()])
            r = next((r for r in self.data['hfc'] if r['atom_index'] == i))
            self.hfc.set(str(self.overrides.get(str(i + 1), r['isotropic'])))

    def atom_pick(self, index):
        if str(index) in self.table.records:
            self.table.select_keys(str(index))
            self.table.scrollToItem(self.table.records[str(index)])
            self.pick_table()

    def edit_hfc(self):
        i = self.selected()
        if i is None:
            return
        try:
            value = float(self.hfc.get())
            if not np.isfinite(value):
                raise ValueError('Aiso должен быть конечным.')
            self.overrides[str(i + 1)] = value
            self.fill_table()
            self.table.select_keys(str(i))
            self.changed()
        except ValueError as e:
            MessageBox.warning(self.win, 'HFC', str(e))

    def toggle_hfc(self):
        selected = [int(v) for v in self.table.selected_keys()]
        if not selected:
            return
        disable = any((i not in self.disabled for i in selected))
        for i in selected:
            if disable:
                self.disabled.add(i)
            else:
                self.disabled.discard(i)
        self.fill_table()
        self.table.select_keys([str(i) for i in selected])
        self.changed()

    def reset(self):
        if self.curve is not None:
            self.overlays.append({'x': self.curve['field_mt'].copy(), 'y': self.curve['intensity'].copy(), 'label': 'До сброса'})
        for k, v in self.vars.items():
            v.set(self.data['experiment'][k])
        self.g.set(str(self.data.get('g', {}).get('isotropic', '')))
        self.overrides = {}
        self.disabled = set()
        self.fill_table()
        self.changed()

    def save_variant(self):
        try:
            p = self.parameters()
            root = Path(self.owner.folder) / 'epr-variants'
            root.mkdir(exist_ok=True)
            n = len(list(root.glob('*.json'))) + 1
            file = root / f'variant-{n:03d}.json'
            while file.exists():
                n += 1
                file = root / f'variant-{n:03d}.json'
            atomic_json(file, {'format': 'FGLab-EPR-variant', 'schema': 1, 'qc_sha256': self.fingerprint, 'parameters': p})
            if self.curve is not None:
                np.savetxt(file.with_suffix('.csv'), np.column_stack([self.curve['field_mt'], self.curve['intensity']]), delimiter=',', header='field_mT,intensity_arbitrary', comments='')
            self.owner.app.autosave_project()
            self.status.set('Сохранён ' + file.name)
        except (ValueError, OSError) as e:
            MessageBox.warning(self.win, 'Вариант', str(e))

    def load_variant(self):
        file = open_file(parent=self.win, initialdir=str(Path(self.owner.folder) / 'epr-variants'), filetypes=[('Вариант ЭПР', '*.json')])
        if not file:
            return
        try:
            data = json.loads(Path(file).read_text())
            if data.get('format') != 'FGLab-EPR-variant' or data.get('qc_sha256') != self.fingerprint:
                raise ValueError('Вариант относится к другому квантовому результату.')
            if self.curve is not None:
                self.add_overlay({'x': self.curve['field_mt'].copy(), 'y': self.curve['intensity'].copy(), 'label': 'Предыдущий вариант'})
            p = data['parameters']
            for k, v in self.vars.items():
                v.set(p[k])
            self.g.set(str(p['g_override']))
            self.disabled = set(p.get('disabled_atoms', []))
            self.overrides = dict(p.get('hfc_overrides', {}))
            self.fill_table()
            self.changed()
        except (ValueError, KeyError, OSError) as e:
            MessageBox.warning(self.win, 'Вариант', str(e))

    def export_csv(self):
        if self.curve is None:
            return
        file = save_file(parent=self.win, defaultextension='.csv', initialfile='epr-spectrum.csv')
        if file:
            r = self.curve
            np.savetxt(file, np.column_stack([r['field_mt'], r['intensity']]), delimiter=',', header='field_mT,intensity_arbitrary', comments='')
            np.savetxt(Path(file).with_name(Path(file).stem + '-lines.csv'), np.column_stack([r['line_field_mt'], r['line_weight']]), delimiter=',', header='field_mT,statistical_weight', comments='')

    def export_json(self):
        file = save_file(parent=self.win, defaultextension='.json', initialfile='epr.json')
        if file:
            atomic_json(file, {'quantum': self.data, 'experiment': self.parameters(), 'qc_sha256': self.fingerprint})

    def tensor_axes(self):
        try:
            kind = self.axis_choice.get()
            r = self.data.get('g') if kind == 'g' else self.data.get('zfs') if kind == 'D' else next((r for r in self.data['hfc'] if r['atom_index'] == self.selected()), None)
            if not r:
                raise ValueError('Выбранный тензор не рассчитан.')
            scale = float(self.axis_scale.get())
            if not np.isfinite(scale) or scale <= 0:
                raise ValueError('Длина осей должна быть положительной.')
            from fglab_core.research_scene import lines
            xyz = np.asarray(self.data['geometry_a'])
            center = xyz[r['atom_index']] if 'atom_index' in r else xyz.mean(axis=0)
            axes = np.asarray(r['principal_axes'])
            segments = np.array([[center, center + scale * axes[:, i]] for i in range(3)])
            lines(self.owner.preview, segments, ['#df544b', '#45a56c', '#4c7bcd'], [2, 2, 2])
            self.axes_active = True
        except ValueError as e:
            MessageBox.warning(self.win, 'Оси тензора', str(e))

    def clear_axes(self):
        if not self.axes_active:
            return
        self.owner.preview.extra_world_lines = self.old_lines
        self.owner.preview.extra_world_labels = self.old_labels
        from fglab_core.view_layers import sync_layers
        sync_layers(self.owner.preview)
        self.axes_active = False

    def show_spin(self):
        if not self.data.get('spin_density_cube'):
            return
        try:
            level = float(self.spin_level.get())
            if not np.isfinite(level) or level <= 0:
                raise ValueError('Изозначение должно быть положительным.')
            from fglab_core.analysis_fields import orbital_packet
            file = Path(self.owner.folder) / self.data['spin_density_cube']
            self.status.set('Подготовка спиновой поверхности…')
            self.mesh_task.submit(lambda cancel: orbital_packet(file, level), self.apply_spin, lambda e: self.status.set(str(e)))
        except ValueError as e:
            MessageBox.warning(self.win, 'Спиновая плотность', str(e))

    def apply_spin(self, packet):
        elements, xyz, pos, neg, normals, boundary = packet
        self.owner.preview.set_isosurfaces(pos, neg, 0.45, normals=normals)
        self.spin_active = True
        self.status.set(f'Спиновая плотность; максимум на границе CUBE {boundary:.4g}.')

    def clear_spin(self):
        if self.spin_active:
            self.owner.preview.clear_surface()
            self.spin_active = False

    def resume(self):
        self.closed = False
        self.old_pick = self.owner.preview.on_pick
        self.old_picking = self.owner.preview.picking
        self.old_selection = list(self.owner.preview.selected)
        self.owner.preview.on_pick = self.atom_pick
        self.owner.preview.set_picking(True)
        self.win.show()
        if self.curve is None:
            self.compute()

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.pending is not None:
            self.win.scheduler.cancel(self.pending)
        self.task.cancel()
        self.mesh_task.cancel()
        if self.owner.preview.on_pick == self.atom_pick:
            self.owner.preview.on_pick = self.old_pick
            self.owner.preview.set_picking(self.old_picking)
        self.clear_axes()
        self.clear_spin()
        self.owner.preview.set_selection(self.old_selection)
        self.win.hide()
