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

class NMRView:
    def __init__(self,owner,win):
        self.owner=owner;self.win=win;self.data=dict(owner.summary['nmr']);self.closed=False
        from fglab_core.orca_nmr import display_lines
        self.data['lines']=display_lines(self.data,owner.folder);win.resize(880,650);win.setMinimumSize(650,450);self.old_pick=owner.preview.on_pick;self.old_picking=owner.preview.picking;owner.preview.on_pick=self.atom_pick;owner.preview.set_picking(True);win.controller=self
        self.nucleus=field('H' if any(r['element']=='H' for r in self.data['signals']) else 'C',win);self.width=field(str(self.data['settings']['nmr_linewidth_hz']),win);self.sticks=field(True,win);self.labels=field(False,win);self.zoom=None;self._zoom_nucleus=self.nucleus.get();self.zoom_start=None;self.zoom_artists=[];self.marker=None;self.rows=[]
        bar=QHBoxLayout();bar.addWidget(QLabel('Ядро'));bar.addWidget(choice(self.nucleus,[e for e in ('H','C') if any(r['element']==e for r in self.data['signals'])],self.draw));bar.addWidget(QLabel('FWHM, Гц'));edit=entry(self.width);edit.setMaximumWidth(85);edit.editingFinished.connect(self.draw);bar.addWidget(edit);bar.addWidget(check('Линии',self.sticks,self.draw));bar.addWidget(check('Номера',self.labels,self.draw));bar.addWidget(button('Обновить',self.draw));bar.addWidget(button('Сбросить зум',self.reset_zoom));menu=QMenu(win)
        for text,call in [('График PNG / SVG',self.export_plot),('Сигналы CSV',lambda:self.export_csv('signals')),('J-константы CSV',lambda:self.export_csv('couplings')),('Результат JSON',self.export_json)]:menu.addAction(text,call)
        b=QPushButton('Экспорт');b.setMenu(menu);bar.addStretch();bar.addWidget(b);win.root.addWidget(studio.wrap(bar));self.figure=Figure(figsize=(7,3));self.axes=self.figure.add_subplot();plot=QWidget();QVBoxLayout(plot).setContentsMargins(0,0,0,0);self.canvas=owner.plot_canvas(plot,self.figure);win.root.addWidget(plot,1)
        for name,call in [('button_press_event',self.begin_zoom),('motion_notify_event',self.move_zoom),('button_release_event',self.end_zoom)]:self.canvas.mpl_connect(name,call)
        book=QTabWidget();win.root.addWidget(book);self.table=RecordTable(win,list(zip(['atoms','nucleus','shielding','shift','J'],['Атомы','Ядро','σ, ppm','δ TMS, ppm','J, Гц'])));self.jtable=RecordTable(win,list(zip(['i','j','J'],['Атом 1','Атом 2','J, Гц'])));book.addTab(self.table,'Сигналы');book.addTab(self.jtable,'J, Гц');book.setMaximumHeight(205);self.table.itemSelectionChanged.connect(self.table_pick);self.jtable.itemSelectionChanged.connect(self.j_pick)
        for i,r in enumerate(self.data['couplings']):self.jtable.add_record(str(i),values=(r['atom_i']+1,r['atom_j']+1,f"{r['j_hz']:.5f}"))
        warning=QLabel('; '.join(self.data.get('warnings',[])));warning.setWordWrap(True);warning.setProperty('resultWarning',True);warning.setVisible(bool(warning.text()));win.root.addWidget(warning);self.draw()
    def fit_columns(self):
        if self.closed:return
        f=QFontMetrics(self.table.font());used=0
        for i,key in enumerate(('atoms','nucleus','shielding','shift'),1):
            width=min(180,max([f.horizontalAdvance(self.table.headerItem().text(i))+20]+[f.horizontalAdvance(str(self.table.cell(k,key)))+18 for k in self.table.keys()]));self.table.header().setSectionResizeMode(i,QHeaderView.ResizeMode.Interactive);self.table.setColumnWidth(i,width);used+=width
        self.table.header().setSectionResizeMode(5,QHeaderView.ResizeMode.Stretch)

    def draw(self):
        try:
            width = float(self.width.get().replace(',', '.'))
            if not np.isfinite(width) or width <= 0:
                raise ValueError('Уширение должно быть положительным.')
            nucleus = self.nucleus.get()
            if nucleus != self._zoom_nucleus:
                self.zoom = None
                self._zoom_nucleus = nucleus
            records = [r for r in self.data['lines'] if r['element'] == nucleus]
            self.visible_lines = records
            ax = self.axes
            ax.clear()
            self.marker = None
            if records:
                poles = np.array([r['shift_ppm'] for r in records])
                weights = np.array([r['intensity'] for r in records])
                frequency = self.data['settings']['nmr_frequency_mhz'] * (1.0 if nucleus == 'H' else 0.25144953)
                gamma = width / frequency / 2
                x = np.unique(np.r_[np.linspace(float(poles.min() - 0.5), float(poles.max() + 0.5), 5000), *[np.linspace(p - 15 * gamma, p + 15 * gamma, 101) for p in poles]])
                y = np.zeros_like(x)
                for p, w in zip(poles, weights):
                    y += w * gamma / np.pi / ((x - p) ** 2 + gamma ** 2)
                maximum = max(float(y.max()), 1e-12)
                y /= maximum
                ax.plot(x, y, color='#176e79')
                if self.sticks.get():
                    ax.vlines(poles, 0, weights / max(float(weights.max()), 1e-12) * 0.8, color='#c58a36', alpha=0.6)
                if self.labels.get():
                    for p, r in zip(poles, records):
                        ax.annotate(','.join((str(i + 1) for i in r['atom_indices'])), (p, 0.85), rotation=90, fontsize=8)
                ax.set_xlim(float(x.max()), float(x.min()))
                self.curve = (x, y)
            if self.zoom is not None:
                ax.set_xlim(self.zoom[1], self.zoom[0])
            ax.set(xlabel='δ / ppm · TMS', ylabel='Относительная интенсивность', title='¹H' if nucleus == 'H' else '¹³C')
            self.figure.tight_layout()
            self.canvas.draw_idle()
            self.fill_table()
            self.fit_columns()
        except ValueError as e:
            MessageBox.warning(self.win, 'ЯМР', str(e))

    def reset_zoom(self):
        self.zoom = None
        self.draw()

    def begin_zoom(self, event):
        if event.button != 1 or event.inaxes is not self.axes or event.xdata is None:
            return
        self.zoom_start = (event.xdata, event.x)
        self.zoom_artists = [self.axes.axvline(event.xdata, color='#c95f48', linestyle='--'), self.axes.axvline(event.xdata, color='#c95f48', linestyle='--')]

    def move_zoom(self, event):
        if self.zoom_start is None or event.inaxes is not self.axes or event.xdata is None:
            return
        self.zoom_artists[1].set_xdata([event.xdata, event.xdata])
        self.canvas.draw_idle()

    def end_zoom(self, event):
        if self.zoom_start is None:
            return
        start, pixel = self.zoom_start
        self.zoom_start = None
        for artist in self.zoom_artists:
            artist.remove()
        self.zoom_artists = []
        if event.inaxes is self.axes and event.xdata is not None and (abs(event.x - pixel) >= 6):
            self.zoom = tuple(sorted((start, event.xdata)))
            self.axes.set_xlim(self.zoom[1], self.zoom[0])
            self.canvas.draw_idle()
        else:
            self.plot_pick(event)
            self.canvas.draw_idle()

    def fill_table(self):
        self.table.clear()
        self.rows = []
        seen = set()
        signals = self.data['signals']
        for r in signals:
            i = r['atom_index']
            if i in seen or r['element'] != self.nucleus.get():
                continue
            group = next((g for g in self.data['equivalent_groups'] if i in g), [i])
            seen.update(group)
            members = [v for v in signals if v['atom_index'] in group]
            j = [f"{v['atom_i'] + 1}–{v['atom_j'] + 1}: {v['j_hz']:.2f}" for v in self.data['couplings'] if v['atom_i'] in group or v['atom_j'] in group]
            self.rows.append(group)
            self.table.add_record(key=str(len(self.rows) - 1), values=(', '.join((str(k + 1) for k in group)), '¹H' if r['element'] == 'H' else '¹³C', f"{np.mean([v['shielding_ppm'] for v in members]):.5f}", f"{np.mean([v['shift_ppm'] for v in members]):.5f}", '; '.join(j)))

    def select(self, group):
        self.owner.preview.set_selection(group)
        shifts = [r['shift_ppm'] for r in self.data['signals'] if r['atom_index'] in group]
        if shifts:
            x = float(np.mean(shifts))
            if self.marker is not None:
                self.marker.remove()
            self.marker = self.axes.axvline(x, color='#d05e48', alpha=0.6)
            self.canvas.draw_idle()

    def table_pick(self, event=None):
        selected = self.table.selected_keys()
        if selected:
            self.select(self.rows[int(selected[0])])
        else:
            self.owner.preview.set_selection([])
            if self.marker is not None:self.marker.remove();self.marker=None;self.canvas.draw_idle()

    def j_pick(self, event=None):
        selected = self.jtable.selected_keys()
        if selected:
            r = self.data['couplings'][int(selected[0])]
            self.select([r['atom_i'], r['atom_j']])

    def atom_pick(self, index):
        if self.closed:
            return
        signal = next((r for r in self.data['signals'] if r['atom_index'] == index), None)
        if not signal:
            return
        if signal['element'] != self.nucleus.get():
            self.nucleus.set(signal['element'])
            self.draw()
        row = next((i for i, g in enumerate(self.rows) if index in g), None)
        if row is not None:
            self.table.select_keys(str(row))
            self.table.scrollToItem(self.table.records[str(row)])
            self.select(self.rows[row])

    def plot_pick(self, event):
        if event.inaxes is not self.axes or event.xdata is None or (not self.visible_lines):
            return
        line = min(self.visible_lines, key=lambda r: abs(r['shift_ppm'] - event.xdata))
        self.atom_pick(line['atom_index'])

    def export_plot(self):
        file = save_file(parent=self.win, defaultextension='.png', filetypes=[('PNG', '*.png'), ('SVG', '*.svg')])
        if file:
            self.figure.savefig(file, dpi=200, bbox_inches='tight')

    def export_csv(self, key):
        file = save_file(parent=self.win, defaultextension='.csv', initialfile='nmr-' + key + '.csv')
        if file:
            with open(file, 'w', newline='', encoding='utf8') as f:
                rows = self.data[key]
                if rows:
                    w = csv.DictWriter(f, fieldnames=list(rows[0]))
                    w.writeheader()
                    w.writerows(rows)

    def export_json(self):
        file = save_file(parent=self.win, defaultextension='.json', initialfile='nmr.json')
        if file:
            Path(file).write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding='utf8')

    def resume(self):
        self.closed = False
        self.old_pick = self.owner.preview.on_pick
        self.old_picking = self.owner.preview.picking
        self.owner.preview.on_pick = self.atom_pick
        self.owner.preview.set_picking(True)
        self.win.show()

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.owner.preview.set_selection([])
        if self.owner.preview.on_pick == self.atom_pick:
            self.owner.preview.on_pick = self.old_pick
            self.owner.preview.set_picking(self.old_picking)
        self.win.hide()
