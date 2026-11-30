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

from fglab_core.models import HARTREE_V
from . import molecule_result_studio as studio

class OrbitalLevels:
    def __init__(self,panel,win):
        self.panel=panel;self.win=win;win.controller=self;win.resize(740,580);win.setMinimumSize(550,420);self.lower=field('3',win);self.upper=field('3',win);self.message=field('',win);self.rows=[];self.pending=None;self.scheduler=win.scheduler
        row=QHBoxLayout()
        for title,var in [('От HOMO −',self.lower),('До LUMO +',self.upper)]:row.addWidget(QLabel(title));edit=entry(var);edit.setMaximumWidth(90);row.addWidget(edit);var.changed.connect(self.schedule)
        row.addStretch();row.addWidget(studio.primary(button('Построить выбранную',self.build_selected)));row.addWidget(button('CSV',self.export));win.root.addWidget(studio.wrap(row));self.plot=QWidget();QVBoxLayout(self.plot).setContentsMargins(0,0,0,0);win.root.addWidget(self.plot,1);self.fig=Figure(figsize=(6,4));self.ax=self.fig.add_subplot();self.canvas=panel.plot_canvas(self.plot,self.fig);self.canvas.mpl_connect('button_press_event',self.click);self.table=RecordTable(win,list(zip(['spin','index','occupation','energy','label'],['Спин','Орбиталь','Заселённость','E, эВ','Граница'])));self.table.setMaximumHeight(180);win.root.addWidget(self.table);self.table.itemSelectionChanged.connect(self.table_changed);win.root.addWidget(label(self.message));self.draw()
    def table_changed(self):
        rows=self.table.selected_keys()
        if rows:self.select(int(rows[0]))
        else:self.marker.set_offsets(np.empty((0,2)));self.canvas.draw_idle()
    def close(self):
        if self.pending:self.win.scheduler.cancel(self.pending);self.pending=None
        self.win.hide()

    def schedule(self, *args):
        if self.pending:
            self.win.scheduler.cancel(self.pending)
        self.pending = self.win.scheduler.call_later(100, self.draw)

    def draw(self):
        self.pending = None
        try:
            lo, hi = (int(self.lower.get()), int(self.upper.get()))
            if min(lo, hi) < 0:
                raise ValueError()
        except ValueError:
            self.message.set('Нужны целые X, Y ≥ 0.')
            return
        self.message.set('')
        self.ax.clear()
        self.table.clear()
        self.rows = []
        o = self.panel.summary.get('orbitals', {})
        opened = o.get('open_shell', not o.get('restricted', True))
        channels = ('alpha', 'beta') if opened and (not o.get('restricted')) else ('alpha',)
        from fglab_core.frontier import somo_orbitals
        somo = {(r['spin'], r['index']) for r in somo_orbitals(o)}
        for x, channel in enumerate(channels):
            d = o.get(channel, {})
            homo = int(d.get('occupied', 0))
            energies = d.get('energies_hartree', [])
            for number in range(max(1, homo - lo), min(len(energies), homo + 1 + hi) + 1):
                energy = energies[number - 1] * HARTREE_V
                tag = 'HOMO' if number == homo else 'LUMO' if number == homo + 1 else ''
                if (channel, number) in somo:
                    tag = ('SOMO / ' + tag).strip(' /')
                occupation = d.get('occupancies', [1.0 if i < homo else 0.0 for i in range(len(energies))])[number - 1]
                row = {'spin': channel, 'index': number, 'energy': energy, 'x': x}
                self.rows.append(row)
                i = len(self.rows) - 1
                self.table.add_record(key=str(i), values=(('α' if channel == 'alpha' else 'β') if opened else '', number, f'{occupation:g}', f'{energy:.5f}', tag))
                self.ax.plot([x - 0.28, x + 0.28], [energy] * 2, color='#176e79' if occupation else '#cb6e3d')
        self.ax.set(xticks=list(range(len(channels))), xticklabels=[('α' if c == 'alpha' else 'β') if opened else '' for c in channels], ylabel='Орбитальная энергия / эВ')
        self.marker = self.ax.scatter([], [], s=80, c='#de4b4b', zorder=8)
        self.fig.tight_layout()
        self.canvas.draw_idle()

    def click(self, event):
        if event.inaxes == self.ax and self.rows and (event.ydata is not None):
            self.select(min(range(len(self.rows)), key=lambda i: abs(self.rows[i]['energy'] - event.ydata) + 100 * abs(self.rows[i]['x'] - event.xdata)))

    def select(self, index):
        if not 0 <= index < len(self.rows):
            return
        row = self.rows[index]
        self.marker.set_offsets([[row['x'], row['energy']]])
        self.canvas.draw_idle()
        if self.table.selected_keys() != (str(index),):
            self.table.select_keys(str(index))
            self.table.scrollToItem(self.table.records[str(index)])
        self.panel.field_mode.set('orbital')
        self.panel.refresh_fields(preferred=f"orb:{row['spin']}:{row['index']}")

    def build_selected(self):
        if self.table.selected_keys():
            self.select(int(self.table.selected_keys()[0]))
            self.panel._build_field()

    def export(self):
        file = save_file(parent=self.win, defaultextension='.csv', initialfile='frontier-orbitals.csv')
        if file:
            with open(file, 'w', encoding='utf-8-sig', newline='') as stream:
                w = csv.writer(stream)
                w.writerow(['spin', 'index', 'occupation', 'energy_eV', 'frontier'])
                w.writerows((self.table.cells(str(i)) for i in range(len(self.rows))))
