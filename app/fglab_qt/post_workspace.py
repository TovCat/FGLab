from .workspace_base import ScientificWorkspace
from .post_panel import DensityPostprocessingPanel

class PostprocessingWorkspace(ScientificWorkspace):
    panel_type=DensityPostprocessingPanel
    kind='postprocessing'
    title='Постпроцессинг'

    def ensure_ui(self):
        super().ensure_ui()
        if getattr(self,'_post_bound_panel',None) is not self.panel:
            self._post_bound_panel=self.panel
            self.panel.views.currentChanged.connect(self.page_changed)
            self.panel.changed.connect(self.navigation_states)
            self.page_changed(self.panel.views.currentIndex())

    def apply_saved(self):
        # The panel restores both identities and schedules one result read.
        self.panel.restore(self.saved)

    def set_theme(self,palette):
        super().set_theme(palette)
        if self.panel is not None:self.panel.theme(palette)

    def navigation_states(self):
        if self.panel is None:return
        self.routeStatesChanged.emit({})

    def pages(self):
        return {'geometry':self.panel.geometry_page,'plot':self.panel.plot_page,'table':self.panel.population_result_page}

    def page_changed(self,index):
        self.panel.preview.set_render_enabled(self.panel.views.widget(index) is self.panel.geometry_page)
        self.panel.refresh_scatter()
        self.navigation_states()
        key=next((k for k,p in self.pages().items() if p is self.panel.views.widget(index)),None)
        if key and key!=self.view:
            self.view=key;self.view_revision+=1;self.routeRequested.emit(key)
        elif self.panel.views.widget(index) is self.panel.scatter_page:self.changed.emit()

    def show_view(self,key):
        self.ensure_ui();target=self.pages().get(key)
        if target is None or not self.panel.views.isTabEnabled(self.panel.views.indexOf(target)):return
        self.panel.views.setCurrentWidget(target);self.navigation_states()
