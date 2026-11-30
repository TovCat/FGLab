from .workspace_base import ScientificWorkspace
from .nci_panel import IntermolecularPanel
class NCIWorkspace(ScientificWorkspace):
    panel_type=IntermolecularPanel;kind='intermolecular';title='Межмолекулярные взаимодействия'
    def ensure_ui(self):
        super().ensure_ui()
        if getattr(self,'_nci_bound_panel',None) is not self.panel:
            self._nci_bound_panel=self.panel
            self.panel.book.currentChanged.connect(self.page_changed)
    def page_changed(self,index):
        key=('dimer','hirshfeld','nfhsa')[index];self.view=key;self.view_revision+=1;self.routeRequested.emit(key)
