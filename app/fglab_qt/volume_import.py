"""Saved CUBE viewer used by the existing multi-destination project import."""
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QDoubleSpinBox,QPushButton
from .workers import LatestWorker
from .molecule_preview import MoleculePreview
class CubeDialog(QDialog):
    def __init__(self,main,file):
        super().__init__(main.postprocessing);self.main=main;self.file=Path(file);self.setWindowTitle('CUBE · '+self.file.name);self.resize(850,650);self._project=main.molecule.store.identity;self._closed=False
        layout=QVBoxLayout(self);self.preview=MoleculePreview(self,main.postprocessing.app);layout.addWidget(self.preview,1);bar=QHBoxLayout();bar.addWidget(QLabel('Изозначение'));self.level=QDoubleSpinBox();self.level.setDecimals(4);self.level.setRange(.0001,2);self.level.setValue(.03);bar.addWidget(self.level);self.status=QLabel();bar.addWidget(self.status,1);button=QPushButton('Построить');button.clicked.connect(self.build);bar.addWidget(button);layout.addLayout(bar)
        self.worker=LatestWorker(self);self.worker.ready.connect(self.loaded);self.worker.failed.connect(lambda error:self.status.setText(str(error)));self.build()
    def build(self):
        from fglab_core.analysis_fields import orbital_packet
        level=self.level.value();file=self.file;self.status.setText('Подготовка изоповерхности…');self.worker.submit(lambda cancel:orbital_packet(file,level))
    def loaded(self,packet):
        if self.main.molecule.store.identity!=self._project:return
        from fglab_core.docking import Molecule
        from .scientific_drawing import apply_surface
        elements,xyz,positive,negative,normals,boundary=packet;self.preview.show(Molecule(elements,xyz,self.file.stem,str(self.file)),preserve_view=False);self.preview.set_isosurfaces(positive,negative,self.preview.surface_alpha,normals);apply_surface(self.preview);self.preview.fit_view();self.status.setText('Изоповерхность достигает границы CUBE.' if boundary>=self.level.value() else '')
    def idle(self):return self.worker.idle() and self.preview.idle()
    def closeEvent(self,event):
        if not self._closed:
            self._closed=True;self.worker.close();self.preview.dispose();self.hide()
            self.release_timer=QTimer(self);self.release_timer.setInterval(20);self.release_timer.timeout.connect(self.release);self.release_timer.start()
        event.accept()
    def release(self):
        if self.idle():self.release_timer.stop();self.deleteLater()

def open_cube(main,path):
    main.postprocessing.ensure_ui();window=CubeDialog(main,path);main.postprocessing.track_auxiliary(window);window.show();return window
