"""Qt host of the original geometry / harmonic-mode comparison worker."""
import copy
import numpy as np
from PySide6.QtWidgets import QVBoxLayout,QHBoxLayout,QComboBox,QPushButton,QTabWidget,QWidget,QSplitter
from matplotlib.figure import Figure
from .photo_tools import PhotoToolDialog
from .workers import LatestWorker
from .molecular_viewport import MolecularViewport
from .plots import ScientificCanvas
from .original_photo_analysis import compare_geometries
class CompareDialog(PhotoToolDialog):
    def __init__(self,owner):
        super().__init__(owner,'Сравнение геометрий и мод',(1080,760));self.snapshot=copy.deepcopy(self.study());self.geos=list(self.snapshot['geometries']);row=QHBoxLayout();self.choices=[]
        for default in (0,min(1,len(self.geos)-1)):
            field=QComboBox()
            for key in self.geos:field.addItem(self.snapshot['geometries'][key]['label']+' · '+key[-6:],key)
            field.setCurrentIndex(default);self.choices.append(field);row.addWidget(field,1)
        button=QPushButton('Сравнить');button.clicked.connect(lambda:self.safe(self.compare));row.addWidget(button);self.root.addLayout(row);book=QTabWidget();self.root.addWidget(book,1);geometry=QSplitter();self.previews=[]
        for i in range(2):preview=MolecularViewport(preferences=owner.preferences);geometry.addWidget(preview);self.previews.append(preview)
        book.addTab(geometry,'Геометрии');self.figure=Figure(figsize=(7,4));self.canvas=ScientificCanvas(self.figure,self);book.addTab(self.canvas,'Гармонические моды');self.root.addWidget(self.message);self.worker=LatestWorker(self);self.worker.ready.connect(self.ready);self.worker.failed.connect(lambda error:self.message.setText(str(error)));self.safe(self.compare)
    def compare(self):
        from geometry_editor.model import Molecule
        g1,g2=[self.snapshot['geometries'][w.currentData()] for w in self.choices]
        if g1['elements']!=g2['elements']:raise ValueError('Нужны одинаковые атомы и их порядок.')
        for preview,g in zip(self.previews,(g1,g2)):
            m=Molecule()
            for e,p in zip(g['elements'],g['xyz_a']):m.add_atom(e,p)
            m.perceive_connectivity();preview.bind(m,True)
        study=copy.deepcopy(self.snapshot);a,b=copy.deepcopy(g1),copy.deepcopy(g2);self.worker.submit(lambda cancel:compare_geometries(study,a,b,cancel))
    def ready(self,out):
        self.figure.clear();axis=self.figure.add_subplot(111)
        if 'overlap' in out:image=axis.imshow(abs(out['overlap']),vmin=0,vmax=1,origin='lower',aspect='auto');self.figure.colorbar(image,ax=axis,label='|overlap|');axis.set_xlabel('Моды геометрии 1');axis.set_ylabel('Моды геометрии 2');axis.set_title('Массово-взвешенные гармонические базы после Kabsch')
        else:axis.text(.5,.5,'Для сравнения мод нужны два рассчитанных Hessian',ha='center',transform=axis.transAxes)
        self.figure.tight_layout();self.canvas.draw_idle();self.message.setText(f"RMSD = {out['rmsd_a']:.5f} Å. Изменений связей/углов/торсионов: {len(out['coordinate_changes'])}. "+('λ по GS harmonic projection = '+str(out['huang_rhys_1']['lambda_ev'])+' eV' if 'huang_rhys_1' in out else ''))
    def idle(self):return self.worker.idle() and all(p.idle() for p in self.previews)
    def shutdown(self):
        self.worker.close()
        for p in self.previews:p.worker.close()
        self.close()
    def closeEvent(self,event):
        self.worker.cancel()
        for p in self.previews:p.worker.cancel();p.release_renderer()
        super().closeEvent(event)
