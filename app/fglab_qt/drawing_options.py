"""Common source drawing dialog for existing Qt scientific scene hosts."""
from copy import deepcopy
from types import SimpleNamespace
import numpy as np
from PySide6.QtWidgets import QWidget,QCheckBox
from shiboken6 import isValid
from fglab_qt.qt_state import field
from fglab_qt.scientific_drawing import show_drawing
from fglab_qt.workers import LatestWorker
from fglab_core.scene_snapshot import prepare

class DrawingOwner(QWidget):
    def __init__(self,view,app):
        super().__init__(view);self.hide();self.view=view;self.app=app;self.origin=np.zeros(3);self.gl_view=None
        self.document=deepcopy(view.document)
        self.molecule_style=self.document['style']['molecule_style'];self.atom_scale=self.document['style']['atom_scale'];self.hide_hydrogens=self.document['style']['hide_hydrogens'];self.iso=None;self.surface_normals=self.document['normals'];self.colored_surface=self.document['mesh'];self.surface_style=self.document['surface_style'];self.surface_display='wireframe' if self.surface_style=='wireframe' else 'transparent';self.surface_alpha=.65;self.surface_blur=0.;self.numbering=field(view.numbering,self)
        iso=self.document['isosurfaces']
        if iso:
            self.iso=(iso[0][0],iso[1][0] if len(iso)>1 else np.empty((0,3,3)),.65);self.surface_normals=self.document['iso_normals']
        colors=[np.asarray(c).reshape(-1,4) for t,c in iso if len(t)]
        if self.colored_surface is not None and len(self.colored_surface[0]):colors.append(np.asarray(self.colored_surface[1]).reshape(-1,4))
        if colors:
            alpha=np.concatenate(colors)[:,3];self.surface_alpha=float(np.median(alpha));self.surface_display='opaque' if self.surface_style!='wireframe' and np.all(alpha>=.999) else self.surface_display
        self.front_surface_only=bool(self.document['style'].get('front_surface_only'));self.surface_scalar=None
        if self.document.get('scalar') and self.document['mesh'] is not None:
            layer=self.document['scalar'];self.surface_scalar={**deepcopy(layer),'triangles':self.document['mesh'][0],'normals':self.document['normals']}
        self.potential_provider=None;self.drawing_extras=None;self.hirshfeld_active=False;self.iso_provider=None;self.crystal_provider=None;self.network_layer=None
        if getattr(view,'crystal_cell',None) is not None:self.crystal_provider=self.crystal_axes_controls
        self.scene=SimpleNamespace(set_colored_surface=self._surface,molecule_style=self.molecule_style,atom_scale=self.atom_scale,hide_hydrogens=self.hide_hydrogens)
        self.worker=LatestWorker(self);self.worker.ready.connect(self._ready);self.worker.failed.connect(lambda e:self.app.log(str(e)));self.base_revision=view.drawing_revision;view.drawingSourceChanged.connect(self.source_changed)
    def _surface(self,tri,colors,normals,style):
        self.document=dict(self.document,isosurfaces=[],iso_normals=None,mesh=(tri,colors),normals=normals,surface_style=style,
            style=dict(self.document['style'],front_surface_only=self.front_surface_only and self.surface_display=='transparent'))
    def set_colored_surface(self,tri,colors,normals=None,style='solid',*,scalar=None):
        self.surface_scalar=scalar;self.iso=None;self.colored_surface=(tri,colors);self.surface_normals=normals;self.surface_style=style;self._surface(tri,colors,normals,style);self.redraw()
    def refresh_appearance(self):
        self.view._display_style_overrides.update(molecule_style=self.molecule_style,atom_scale=self.atom_scale,hide_hydrogens=self.hide_hydrogens)
        self.document=dict(self.document,style=dict(self.document['style'],molecule_style=self.molecule_style,atom_scale=self.atom_scale,hide_hydrogens=self.hide_hydrogens));self.redraw()
    def crystal_axes_controls(self,body):
        axes=QCheckBox('Оси a, b, c');axes.setChecked(self.view.show_crystal_axes);body.layout().addWidget(axes)
        dialog=getattr(body,'_drawing_dialog',None)
        if dialog is not None and hasattr(dialog,'_commits'):dialog._commits.append(lambda:self.view.set_crystal_axes(axes.isChecked()))
        else:axes.toggled.connect(self.view.set_crystal_axes)
    def redraw(self):
        d=dict(self.document)
        if self.surface_scalar:
            d['scalar']={k:deepcopy(v) if k=='style' else v for k,v in self.surface_scalar.items() if k in ('values','style','units','probe_key')}
        self.worker.submit(lambda cancel:prepare(d,cancel=cancel,detached=True))
    def _ready(self,d):
        if self.view.drawing_revision!=self.base_revision:return
        self.document=d;self.view.bind_document(d,drawing_update=True)
    def drawing_context(self):return self.view.drawing_revision
    def source_changed(self):
        self.worker.cancel()
        win=getattr(self,'drawing_window',None)
        if win and isValid(win):win.abandon()
    def close(self):
        if getattr(self,'drawing_window',None) and isValid(self.drawing_window):self.drawing_window.close()
        self.worker.close()

def show(view,app=None):
    if app is None:
        from fglab_qt.illustration import main_window
        main=main_window(view)
        if main is None:return
        app=main.transport.app
    old=getattr(view,'_drawing_owner',None)
    if old and isValid(old):
        if old.base_revision==view.drawing_revision and not old.worker.clock.closed:
            return show_drawing(old)
        old.close();old.deleteLater()
    owner=DrawingOwner(view,app);view._drawing_owner=owner
    return show_drawing(owner)
