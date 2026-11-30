"""Explicit use of the molecular Qt wizard by scientific batch controllers."""
from copy import deepcopy
from .qt_state import field
from .molecule_dialog import MoleculeDialog

class WizardService:
    def __init__(self,services):
        self.app=services;self.source=field('');self.dialog=MoleculeDialog(services.host);self.allow_energy_only=False;self.allow_initial_theory=False;self.request_transform=None;self.request_summary_prefix='';self.submission_handler=None;self.geometry_caption=field('');self.geometry_caption.changed.connect(lambda text:self.dialog.setWindowTitle(text or 'ORCA · Молекула'));self.dialog.runRequested.connect(self.submit)
    def load(self):
        from geometry_editor.io import load_file
        molecules,_=load_file(self.source.get())
        if len(molecules)!=1:raise ValueError('Для полимерного ряда требуется одна геометрия.')
        self.dialog.bind(molecules[0].data(),self.app.store.root,{k:self.app.vars[k].get() for k in ('cores','memory_per_core_mb')});return True
    def render(self):
        model=self.dialog.model;model.allow_energy_only=self.allow_energy_only;model.allow_initial_theory=self.allow_initial_theory;model.request_transform=self.request_transform;model.request_summary_prefix=self.request_summary_prefix;self.dialog.render()
    def submit(self,plan):
        try:
            if self.submission_handler:self.submission_handler(deepcopy(plan['request']))
            else:raise ValueError('Не задан получатель полимерного ряда.')
        except Exception as error:self.dialog.submission_finished(error)
    def show(self):self.dialog.show();self.dialog.raise_();self.dialog.activateWindow()
    def close(self):
        self.dialog.hide();self.dialog.worker.cancel();self.dialog.advisor_worker.cancel();self.dialog.timer.stop();self.dialog.submission_finished();self.submission_handler=None;self.request_transform=None;self.allow_energy_only=False;self.allow_initial_theory=False
