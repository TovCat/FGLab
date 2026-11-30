"""Native Qt fingerprint plot and reciprocal surface highlighting."""
from pathlib import Path
from PySide6.QtCore import Qt,QEvent,QSignalBlocker
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QPushButton,QWidget,QSplitter,QFileDialog,QApplication
from matplotlib.figure import Figure
from .plots import ScientificCanvas
from .record_table import RecordTable
from .qt_state import field
from .selection_controls import set_options
CONTACT_MODES={'Оба направления':'combined','Внутренний → внешний':'forward','Внешний → внутренний':'reverse'}
class FingerprintWindow(QDialog):
    def __init__(self,workspace,folder=None):
        super().__init__(workspace);self.workspace=workspace;self.app=workspace.app;self.folder=self.data=None;self.setWindowTitle('Fingerprints · Хиршфельд');self.resize(980,600);self.setMinimumSize(800,470);col=QVBoxLayout(self);bar=QHBoxLayout();col.addLayout(bar);bar.addWidget(QLabel('Поверхность:'));self.surface_name=field('',self);self.surface_choice=QComboBox();bar.addWidget(self.surface_choice,1);self.surface_choice.currentTextChanged.connect(self.surface_name.set);self.surface_choice.activated.connect(self.change_surface);self.png_button=QPushButton('Сохранить PNG');self.png_button.clicked.connect(self.export_png);bar.addWidget(self.png_button);self.caption=QLabel();col.addWidget(self.caption);split=QSplitter(Qt.Orientation.Horizontal);col.addWidget(split,1);self.figure=Figure(figsize=(5,4.7),facecolor='#edf2f4');self.canvas=ScientificCanvas(self.figure,self);split.addWidget(self.canvas);right=QWidget();controls=QVBoxLayout(right);split.addWidget(right);controls.addWidget(QLabel('Режим контактов'));self.mode=field(next(k for k,v in CONTACT_MODES.items() if v==workspace.fingerprint_mode),self);self.mode_choice=QComboBox();self.mode_choice.addItems(list(CONTACT_MODES));self.mode_choice.setCurrentText(self.mode.get());self.mode_choice.currentTextChanged.connect(self.mode.set);self.mode_choice.activated.connect(self.change_mode);controls.addWidget(self.mode_choice);self.table=RecordTable(right,[('area','% площади')],tree=True);controls.addWidget(self.table,1);self.table.recordSelected.connect(self.choose_contact);note=QLabel('Доля площади выбранной поверхности. Оба направления — без удвоения. Выбранный контакт окрашен в 3D, остальные участки серые.');note.setWordWrap(True);controls.addWidget(note);split.setSizes([580,370]);QApplication.instance().installEventFilter(self);self.closed=False;self.set_data(folder);self.show()
        from .auxiliary_dialog import present
        present(self,(865,515))
    def eventFilter(self,widget,event):
        if event.type()==QEvent.Type.MouseButtonPress and self.isVisible():
            if widget is self.png_button:return False
            if widget is self.table.viewport() and self.table.itemAt(event.position().toPoint()) is not None:return False
            if widget is self.surface_choice or widget is self.mode_choice or self.surface_choice.isAncestorOf(widget) or self.mode_choice.isAncestorOf(widget):return False
            self.workspace.select_contact_type(None)
        return False
    def close(self,redraw=True):
        self.cleanup(redraw);return super().close()
    def cleanup(self,redraw=True):
        if self.closed:return
        self.closed=True;QApplication.instance().removeEventFilter(self);self.workspace.fingerprint_window=None;self.workspace.contact_type=None;self.workspace.contact_surface_folder=None
        if redraw and self.workspace.hdata is not None:self.workspace.render_surface()
    def done(self,result):self.cleanup();super().done(result)
    def set_data(self,folder=None):
        w=self.workspace;rows={};crystal=w.panel.crystal
        for species,versions in w.layers.available().items():
            for path,summary in versions:rows[f'{species+1} · {crystal.species[species].formula} · {Path(path).name}']=path
        if not rows and w.folder and w.hdata is not None:rows[Path(w.folder).name]=str(w.folder)
        wanted=str(folder or self.folder or w.folder);self.surface_rows=rows;label=next((label for label,path in rows.items() if path==wanted),next(iter(rows),None));block=QSignalBlocker(self.surface_choice);self.surface_choice.clear();self.surface_choice.addItems(list(rows))
        if label is None:return
        self.surface_choice.setCurrentText(label);self.surface_name.set(label);self.folder=rows[label];pack=w.layers.read(self.folder)
        from fglab_core.fingerprint import FingerprintData
        if 'fingerprint' not in pack:pack['fingerprint']=FingerprintData.from_arrays(pack['data'],pack['summary']['hirshfeld'])
        self.data=pack['fingerprint'];w.contact_type=None;w.contact_surface_folder=None;mode=w.fingerprint_mode;self.names=self.data.types_for(mode);self.percent=self.data.percentages(mode);self.table.clear();self.table.setHeaderLabels(['A ↔ B' if mode=='combined' else 'Внутренний → внешний' if mode=='forward' else 'Внешний → внутренний','% площади'])
        for i,name in enumerate(self.names):self.table.add_record('c'+str(i),(f'{self.percent[name]:.2f}',),label=name)
        self.draw()
    def export_png(self):
        file=QFileDialog.getSaveFileName(self,'Сохранить PNG','fingerprint.png','PNG (*.png)')[0]
        if file:self.figure.savefig(file,dpi=220)

    def change_surface(self, event=None):
        folder = self.surface_rows.get(self.surface_name.get())
        if folder:
            self.workspace.select_contact_type(None)
            self.set_data(folder)

    def change_mode(self, event=None):
        self.workspace.fingerprint_mode = CONTACT_MODES[self.mode.get()]
        self.workspace.select_contact_type(None)
        self.set_data(self.folder)

    def choose_contact(self, event=None):
        rows = self.table.selected_keys()
        self.workspace.select_contact_type(self.names[int(rows[0][1:])] if rows else None, folder=self.folder)

    def draw(self):
        import numpy as np
        data = self.data
        if data is None:
            return
        w = self.workspace
        contact = w.contact_type if str(w.contact_surface_folder) == str(self.folder) else None
        mode = w.fingerprint_mode
        self.figure.clear()
        self.axis = self.figure.add_subplot(111)
        self.axis.pcolormesh(data.x_edges, data.y_edges, np.ma.masked_less_equal(data.hist.T, 0), cmap='viridis' if contact is None else 'Greys', shading='flat', alpha=1 if contact is None else 0.32, rasterized=True)
        self.highlight = None
        if contact is not None:
            self.highlight = data.selected_histogram(contact, mode)
            self.axis.pcolormesh(data.x_edges, data.y_edges, np.ma.masked_less_equal(self.highlight.T, 0), cmap='autumn_r', shading='flat', rasterized=True)
        self.axis.set(xlabel='dᵢ / Å', ylabel='dₑ / Å', xlim=data.limits[0], ylim=data.limits[1], aspect='equal')
        self.caption.setText('Все контакты · 100%' if contact is None else f'{contact} · {self.percent[contact]:.2f}% площади')
        wanted = () if contact is None else ('c' + str(self.names.index(contact)),)
        current = self.table.selected_keys()
        if current != wanted:
            if wanted:
                self.table.select_keys(wanted)
            elif current:
                self.table.clearSelection()
        self.figure.tight_layout()
        self.canvas.draw_idle()
