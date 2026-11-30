"""The existing semantic SVG paths, rendered by Qt at the final DPR."""
from functools import lru_cache
from PySide6.QtCore import Qt,QByteArray,QRectF,QSize
from PySide6.QtGui import QIcon,QPixmap,QPainter
from PySide6.QtSvg import QSvgRenderer
from structure_editor.icons import svg
_toggle_cleanup_bound=False

@lru_cache(maxsize=256)
def icon(key,color,size=20,dpr=1.):
    if key.startswith('photo_ui:'):
        from .photo_icons import svg as photo_svg
        source=photo_svg(key.split(':',1)[1],size,color)
    elif key.startswith('work:'):
        from .workbench_icons import svg as work_svg
        source=work_svg(key[5:],size,color)
    else:source=svg(key,size,color)
    data=QByteArray(source.encode())
    renderer=QSvgRenderer(data)
    if not renderer.isValid():raise ValueError('Invalid SVG icon: '+key)
    pix=QPixmap(round(size*dpr),round(size*dpr));pix.fill(Qt.GlobalColor.transparent);pix.setDevicePixelRatio(dpr)
    painter=QPainter(pix);renderer.render(painter,QRectF(0,0,size,size));painter.end()
    return QIcon(pix)

@lru_cache(maxsize=256)
def toggle_icon(key,normal,active,size=20,dpr=1.):
    global _toggle_cleanup_bound
    if not _toggle_cleanup_bound:
        from PySide6.QtWidgets import QApplication
        QApplication.instance().aboutToQuit.connect(toggle_icon.cache_clear);_toggle_cleanup_bound=True
    result=QIcon(icon(key,normal,size,dpr));pix=icon(key,active,size,dpr).pixmap(QSize(size,size),dpr)
    for mode in (QIcon.Mode.Normal,QIcon.Mode.Active,QIcon.Mode.Selected):result.addPixmap(pix,mode,QIcon.State.On)
    return result
