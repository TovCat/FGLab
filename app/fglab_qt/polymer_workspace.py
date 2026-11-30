"""Complete native Qt polymer workspace."""
from PySide6.QtCore import Signal
from .workspace_base import ScientificWorkspace
from .polymer_panel import PolymerPanel
from .workers import LatestWorker
class PolymerWorkspace(ScientificWorkspace):
    panel_type=PolymerPanel;kind='polymer';title='Полимер'
    editorRequested=Signal(object);calculationRequested=Signal(object)
    def __init__(self,parent=None,preferences=None,main=None):
        super().__init__(main=main,preferences=preferences);self.worker=LatestWorker(self);self.editor_source=None;self.molecule_source=None
    def ensure_ui(self):
        if self.panel is not None:return
        super().ensure_ui()
        self.panel.preview.view.framePrepared.connect(self._preview_ready)
    def _preview_ready(self,*_):
        if self.main:self.main.render_ready('polymer')
    @property
    def viewport(self):self.ensure_ui();return self.panel.preview.view
    def import_repeat(self,snapshot):
        from geometry_editor.model import Molecule
        self.ensure_ui();self.panel.import_repeat(Molecule.from_data(snapshot))
    def accept_preparation(self,file):self.ensure_ui();self.panel.accept_preparation(file)

    def set_theme(self,palette):
        super().set_theme(palette)
        if self.panel is not None:
            from .polymer_studio import theme
            theme(self.panel,palette)

    def finished(self,job):
        if job.get('kind')!='polymer':return super().finished(job)
        if job.get('project_id') not in (None,self.store.identity):return
        if self.panel is not None:
            # Completion publishes to project history. The active tab and draft stay intact.
            preparation=job.get('markers',{}).get('POLYMER_PREP_DONE')
            if preparation:self.panel.offer_preparation(preparation)
            self.panel.refresh_catalog()
        self.statusChanged.emit('Полимер: результат доступен в проекте.' if job.get('state')=='completed' else job.get('error') or job.get('state',''))
        self.changed.emit()
        if self.main:self.main.refresh_project_catalogs()
