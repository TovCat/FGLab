"""Qt RDG scatter, keeping the scientific field sampling unchanged."""
import numpy as np
from .auxiliary_dialog import present
from PySide6.QtWidgets import QDialog,QVBoxLayout
from matplotlib.figure import Figure
from .plots import ScientificCanvas
from .workers import LatestWorker

def show(panel):
    pair=panel.selected_pair()
    if not panel.folder or not pair:return
    folder=panel.folder/'pairs'/pair;lo=float(panel.values['nf_rho_min'].get());hi=float(panel.values['nf_rho_max'].get());dialog=QDialog(panel);dialog.setWindowTitle('NF-HSA · RDG '+pair);dialog.resize(800,580);col=QVBoxLayout(dialog);fig=Figure(figsize=(7,5),layout='constrained');canvas=ScientificCanvas(fig,dialog);col.addWidget(canvas);worker=LatestWorker(dialog);dialog.reader=worker
    def read(cancel):
        from fglab_core.memory_budget import load_npz_array
        rho=load_npz_array(folder/'fields.npz','rho').ravel();rdg=load_npz_array(folder/'fields.npz','rdg').ravel();signed=load_npz_array(folder/'fields.npz','signed').ravel();retained=load_npz_array(folder/'volumes.npz','retained').ravel();ids=np.arange(0,len(rho),max(1,int(np.ceil(len(rho)/100000))));ids=ids[(rho[ids]>=lo)&(rho[ids]<=hi)&(rdg[ids]<=2)];return signed[ids],rdg[ids],retained[ids]
    def apply(packet):
        x,y,keep=packet;ax=fig.add_subplot();ax.scatter(x,y,s=1,c='#bbbbbb',label='До фильтрации');ax.scatter(x[keep],y[keep],s=2,c='#258d62',label='После фильтрации');ax.set(xlabel='sign(λ₂)ρ / e bohr⁻³',ylabel='RDG',ylim=(0,2));ax.legend();ax.set_title('Отображение до 100 000 точек; поля сохранены целиком');canvas.draw_idle()
    worker.ready.connect(apply);worker.failed.connect(panel.error);dialog.finished.connect(worker.cancel);present(dialog,(680,470));worker.submit(read);dialog.show();return dialog
