"""Universal illustration entry: complete scenes, shared Qt renderer, native UI.

Form declarations, numeric preparation and export algorithms remain the original
ones. This replaces only the window, viewport and lifetime boundary.
"""
from copy import deepcopy
from types import SimpleNamespace
from PySide6.QtCore import Qt,QEvent,QTimer
from PySide6.QtWidgets import QVBoxLayout,QMenu,QApplication,QWidget
from shiboken6 import isValid
from .export_wizard import ExportWizard
from .illustration_viewport import ExportViewport
from .scene_viewport import SceneViewport

def main_window(widget):
    node=widget
    while node is not None:
        if hasattr(node,'native_modes') and hasattr(node,'open_plot'):return node
        node=node.parentWidget()

def open_scene(viewport):
    main=main_window(viewport)
    if main is None:raise ValueError('Нет рабочего окна для этой сцены.')
    if hasattr(viewport,'complete_scene') and viewport.document is not None:document=deepcopy(viewport.complete_scene())
    else:document=deepcopy(viewport.frame_document())
    if isinstance(document,tuple):document=document[0]
    if document is None:
        from .scene_viewport import empty_document
        from fglab_core.scene_snapshot import prepare
        document=prepare(empty_document(),detached=True)
    document['camera']=viewport.camera.snapshot();document['size']=(viewport.width(),viewport.height())
    return open_document(viewport,document)

def open_document(owner,document):
    main=main_window(owner)
    if main is None:raise ValueError('Нет рабочего окна для этой сцены.')
    window=ExportWizard(owner,scene=document,services=main.transport.app)
    main.transport.track_auxiliary(window);window.show();return window

def scene_menu(viewport,point):
    menu=QMenu(viewport);menu.addAction('Импортировать',lambda:open_scene(viewport))
    if viewport.actions():
        menu.addSeparator()
        for action in viewport.actions():menu.addAction(action)
    viewport._illustration_menu=menu;menu.popup(viewport.mapToGlobal(point))

def default_scene_menu(viewport,point):
    if not viewport.property('ownSceneMenu'):scene_menu(viewport,point)

def attach_plot(canvas):
    """A true right click opens Plot Studio; a drag remains a plotting gesture."""
    if getattr(canvas,'_qt_illustration_attached',False):return
    canvas._qt_illustration_attached=True;start=[None];dragged=[False]
    def press(event):
        if event.button==3:start[0]=(event.x,event.y);dragged[0]=False
    def motion(event):
        if start[0] is not None and event.x is not None and event.y is not None:dragged[0]|=abs(event.x-start[0][0])+abs(event.y-start[0][1])>=4
    def release(event):
        point=start[0];start[0]=None
        if point is None or event.button!=3 or dragged[0] or getattr(canvas,'_fglab_export_disabled',False):return
        main=main_window(canvas)
        if main is None:return
        menu=QMenu(canvas);menu.addAction('Открыть в Plot Studio',lambda:main.open_plot(canvas.figure));canvas._illustration_menu=menu
        from PySide6.QtCore import QPoint
        menu.popup(canvas.mapToGlobal(QPoint(round(event.x),round(canvas.height()-event.y))))
    canvas.mpl_connect('button_press_event',press);canvas.mpl_connect('motion_notify_event',motion);canvas.mpl_connect('button_release_event',release)

def open_canvas(canvas):
    main=main_window(canvas)
    if main is None:raise ValueError('Нет рабочего окна для этого графика.')
    return main.open_plot(canvas.figure)
