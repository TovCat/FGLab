"""Interactive QPainter component using the existing chemical graph/history.

This is the canvas port, not the entire Studio Rail or inspector workspace.
"""
from types import SimpleNamespace
from functools import lru_cache
import numpy as np
import math,time
from PySide6.QtCore import Qt, QPointF, Signal, QRectF,QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPolygonF, QPicture
from PySide6.QtWidgets import QWidget,QLabel,QLineEdit
from structure_editor.model import History
from structure_editor.labels import layout, font_size
from structure_editor.retained import bond_shape
from structure_editor.render import COLORS, INK
from .ui_metrics import measured


class _PaintedCanvas(QWidget):
    changed = Signal()
    selectionChanged = Signal(object)
    error = Signal(str)
    labelRequested = Signal(int)

    def __init__(self, parent=None, history=None):
        super().__init__(parent)
        self.history = history or History()
        self.selection = set()
        self.scale = 28.
        self.offset = np.array([120., 120.])
        self.tool, self.element, self.order = 'select', 'C', 1.
        self._press = None
        self._drag = False
        self._before = None
        self._pictures = {}
        self.picture_builds = 0
        self.group = 'CF3'
        self.join_source = None
        self.flip_join = False
        self.details = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(100, 100)
        self.setMouseTracking(True)

    @property
    def structure(self):
        return self.history.structure

    def position(self, ident):
        return self.structure.pos(ident) * [self.scale, -self.scale] + self.offset

    def world(self, point):
        return (np.array([point.x(), point.y()]) - self.offset) / [self.scale, -self.scale]

    def hit(self, point):
        xy = np.array([point.x(), point.y()])
        ids = self.structure.visible_ids
        near = [(float(np.linalg.norm(self.position(i) - xy)), i) for i in ids]
        distance, ident = min(near, default=(float('inf'), None))
        return ident if distance <= 12 else None

    def select(self, ids):
        self.selection = set(ids) & set(self.structure.ids)
        self.selectionChanged.emit(frozenset(self.selection))
        self.update()

    def fit(self):
        xy=np.array([self.structure.pos(i) for i in self.structure.visible_ids]).reshape(-1,2)
        if not len(xy):self.scale=28.;self.offset=np.array([self.width(),self.height()])/2
        else:
            span=np.maximum(np.ptp(xy,axis=0),2.)
            self.scale=float(np.clip(min((max(160,self.width())-140)/span[0],(max(150,self.height())-140)/span[1]),8,52))
            self.offset=np.array([self.width()/2,self.height()/2])-((xy.min(0)+xy.max(0))/2)*[self.scale,-self.scale]
        self._pictures.clear()
        if hasattr(self,'zoom_label'):
            self.zoom_label.setText(f'{self.scale/28*100:.0f}%');self.zoom_label.adjustSize()
        self.update()

    def hit_bond(self, point):
        p = np.array([point.x(),point.y()]);best = (8.,None)
        for bond in self.structure.bonds:
            if bond.a not in self.structure.visible_ids or bond.b not in self.structure.visible_ids:continue
            a,b = self.position(bond.a),self.position(bond.b);d=b-a
            t = np.clip((p-a)@d/max(d@d,1e-12),0,1)
            distance = np.linalg.norm(p-(a+t*d))
            if distance<best[0]:best=(distance,(bond.a,bond.b))
        return best[1]

    def _edited(self):
        self.details = None
        self._pictures.clear()
        self.changed.emit()
        self.update()

    def undo(self):
        self.history.undo()
        self.select(set())
        self._edited()

    def redo(self):
        self.history.redo()
        self.select(set())
        self._edited()







    @staticmethod
    @lru_cache(maxsize=2048)
    def measure(text, size):
        font = QFont('Segoe UI')
        font.setPixelSize(round(size))
        return QFontMetricsF(font).horizontalAdvance(text)

    @measured('qt_picture_prepare')
    def prepare_picture(self):
        gestures=getattr(self,'gestures',None)
        s = self.structure
        # Pictures are vector instructions, not screenshots of the viewport.
        key = (id(s),gestures._revision if gestures is not None else s.signature(),self.scale)
        if key not in self._pictures:
            self.picture_builds += 1
            picture = QPicture()
            p = QPainter(picture)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if gestures is not None:
                retained=gestures.drawing();s=retained.index
                labels={i:retained.labels.get(i) for i in s.visible_ids}
            else:labels={i:layout(s,i,self.scale,self.details,measure=self.measure) for i in s.visible_ids}
            prepared = SimpleNamespace(labels={i: v for i, v in labels.items() if v})
            p.setPen(QPen(QColor('#263d47'), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for bond in s.bonds:
                if bond.a not in labels or bond.b not in labels:
                    continue
                commands, origin = bond_shape(s, bond, self.scale, prepared)
                for kind, points in commands:
                    polygon = QPolygonF([QPointF(*(point + origin)) for point in points])
                    if kind == 'polygon':
                        p.save();p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor('#263d47'))
                        p.drawPolygon(polygon);p.restore()
                    else:
                        p.drawPolyline(polygon)
            for i, label in labels.items():
                atom = s.atom(i)
                point = s.pos(i) * [self.scale, -self.scale]
                p.save()
                p.translate(*point)
                if label is not None:
                    lo, top, hi, bottom = label.bounds
                    p.fillRect(int(lo + 1), int(top), int(hi - lo - 2), int(bottom - top), QColor('white'))
                p.setPen(QColor(INK if atom.label else COLORS.get(atom.element, INK)))
                for text, x, y, size in label.runs if label else []:
                    font = QFont('Segoe UI')
                    font.setPixelSize(round(size))
                    p.setFont(font)
                    p.drawText(QPointF(x, max(13, min(24, self.scale * .5)) * .34 + y), text)
                if atom.radicals:
                    p.setBrush(p.pen().color())
                    from structure_editor.labels import radical_points,font_size
                    for x,y in radical_points(atom,label,font_size(self.scale)):p.drawEllipse(QPointF(x,y),2.1,2.1)
                p.restore()
            p.end()
            self._pictures = {key: picture}
        return self._pictures[key]

    def paintEvent(self, event):
        picture = self.prepare_picture()
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('white'))
        gestures=getattr(self,'gestures',None)
        bounds=gestures.bounds() if gestures is not None else None
        if bounds and not(gestures.gesture and gestures.gesture['op']=='rotate'):
            lo,hi,handle=bounds;painter.fillRect(QRectF(QPointF(*lo),QPointF(*hi)),QColor('#f2f8f9'))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(*self.offset)
        painter.drawPicture(0, 0, picture)
        painter.resetTransform()
        if gestures and gestures.hover_ids:
            alpha=round(170+35*math.sin(time.monotonic()*2*math.pi/1.2))
            painter.setPen(QPen(QColor(220,86,94,alpha),1.4));painter.setBrush(QColor(241,116,123,alpha//3))
            visible=gestures.drawing().index.visible_set
            for ident in gestures.hover_ids:
                if ident in visible:painter.drawEllipse(QPointF(*self.position(ident)),14,14)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor('#118b80'), 2))
        painter.resetTransform()
        painter.setPen(QPen(QColor('#118b80'),1,Qt.PenStyle.DashLine))
        if self._press is not None and self._drag and self.tool=='lasso':
            painter.drawPolyline(QPolygonF(self._lasso))
        if self._press is not None and self.tool=='chain':
            painter.drawPolyline(QPolygonF([QPointF(*(p*[self.scale,-self.scale]+self.offset)) for p in self._chain]))


from .sketch_host import SketchHost

class StructureCanvas(_PaintedCanvas):
    """Persistent Qt painter, with the complete original graph gesture rules."""
    instructionChanged=Signal(str)
    toolChanged=Signal(str)
    contextRequested=Signal(object)
    analysisReady=Signal()
    def __init__(self,parent=None,history=None):
        super().__init__(parent,history)
        self.gestures=SketchHost(self);self._label_editor=None;self.last_label=None
        from .workers import LatestWorker
        self.analysis_worker=LatestWorker(self);self.analysis_worker.ready.connect(self.accept_analysis)
        self.zoom_label=QLabel('100%',self);self.zoom_label.setStyleSheet('color:#94a1a7;background:transparent;font-size:11px;')
        for widget in (self.zoom_label,):widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents);widget.adjustSize()

        from .canvas_feedback import GestureHelp,SKETCH_HELP
        self.gesture_help=GestureHelp(self,SKETCH_HELP)
        self.gesture_help.setToolTip("")
        self.pulse=QTimer(self);self.pulse.setInterval(33);self.pulse.timeout.connect(self.animate_hover)
        self.changed.connect(self.gestures.invalidate)
    def animate_hover(self):
        if self.isVisible() and self.gestures.hover_ids:self.update()
        else:self.pulse.stop()
    def showEvent(self,event):
        if self.gestures.hover_ids:self.pulse.start()
        super().showEvent(event)
    def hideEvent(self,event):self.pulse.stop();super().hideEvent(event)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.zoom_label.move(max(0,self.width()-21-self.zoom_label.width()),max(0,self.height()-15-self.zoom_label.height()))

    def _edited(self):
        # Publish the graph and its first frame immediately; RDKit is not an
        # input handler. The detached snapshot also prevents stale diagnostics.
        self.details=None;self.gestures.panel.issues={};snapshot=self.structure.copy()
        signature=snapshot.signature()
        self._pictures.clear();self.changed.emit();self.update()
        def analyze(cancel):
            from structure_editor import chemistry
            from structure_editor.diagnostics import diagnose
            from rdkit import rdBase
            if cancel.is_set():return None
            issues=diagnose(snapshot)
            try:
                with rdBase.BlockLogs():details=chemistry.details(snapshot) if snapshot.atoms else None
            except ValueError:details=None
            return signature,issues,details
        self.analysis_worker.submit(analyze)
    def accept_analysis(self,value):
        if value is None or value[0]!=self.structure.signature():return
        _,issues,self.details=value;self.gestures.panel.issues=issues
        self.gestures.invalidate();self.analysisReady.emit();self.update()

    def mousePressEvent(self,event):
        button={Qt.MouseButton.LeftButton:1,Qt.MouseButton.MiddleButton:2,Qt.MouseButton.RightButton:3}.get(event.button())
        if button is None:return
        self._click_selection=set(self.selection)
        e=self.gestures.event(event);self.gestures.press(e,button)
        g=self.gestures.gesture
        self._before=g['before'] if g else None
    def mouseMoveEvent(self,event):
        e=self.gestures.event(event)
        if self.gestures.delete_before is not None:self.gestures.delete_motion(e);return
        if self.gestures.gesture:self.gestures._motion(e)
        else:self.gestures.hover(e)
        ident=self.gestures.hit_atom(e.x,e.y);self.setToolTip('; '.join(self.gestures.panel.issues.get(ident,[])))
    def mouseReleaseEvent(self,event):
        button={Qt.MouseButton.LeftButton:1,Qt.MouseButton.MiddleButton:2,Qt.MouseButton.RightButton:3}.get(event.button())
        if button is None:return
        e=self.gestures.event(event);g=self.gestures.gesture
        clicked=g and np.linalg.norm(np.array([e.x,e.y])-g['start'])<=5
        ident=self.gestures.hit_atom(e.x,e.y)
        bond=self.gestures.hit_bond(e.x,e.y) if ident is None else None
        empty_click=ident is None and bond is None
        if clicked and g['op']=='move' and not e.state&(1|4) and (empty_click or ident is not None and getattr(self,'_click_selection',set())=={ident} or bond is not None and getattr(self,'_click_selection',set())=={bond.a,bond.b}):
            self.gestures.gesture=None;self.select([])
        else:self.gestures.release(e,button)
        self._before=None
    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Escape:
            self.gestures.cancel();self._before=None;self.select([]);return
        if event.key()==Qt.Key.Key_Tab and self.tool=='join':
            self.gestures.flip_join();return
        if event.key() in (Qt.Key.Key_Delete,Qt.Key.Key_Backspace):
            self.gestures.delete_press();return
        if not event.modifiers()&(Qt.KeyboardModifier.ControlModifier|Qt.KeyboardModifier.AltModifier):
            digit={'1':'single','2':'double','3':'triple','5':'ring5','6':'benzene'}.get(event.text())
            if digit:
                old=self.tool;self.gestures.cancel();self.tool=digit;self.toolChanged.emit(digit)
                point=self.gestures.pointer
                if old in ('single','double','triple','wedge','hash') and digit in ('single','double','triple') and point and self.gestures.hit_atom(*point) is None:
                    bond=self.gestures.hit_bond(*point)
                    if bond is not None:
                        with self.history.edit():self.structure.set_bond(bond.a,bond.b,{'single':1.,'double':2.,'triple':3.}[digit])
                        self._edited();self.gestures.set_hover([bond.a,bond.b])
                return
            from .keyboard import physical_key
            symbol=physical_key(event)
            if symbol=='T' and not self.gestures.gesture:
                self.gestures.cancel();self.tool='label';self.toolChanged.emit('label')
                self.setCursor(Qt.CursorShape.CrossCursor);return
            if event.key() in (Qt.Key.Key_Enter,Qt.Key.Key_Return) and not self.gestures.gesture:
                if self._label_editor is not None or event.isAutoRepeat():
                    event.accept();return
                point=self.gestures.pointer
                ident=self.gestures.hit_atom(*point) if point else None
                if ident is not None:self.labelRequested.emit(ident);return
            if symbol in ('C','N','O','S','P','F','H','B','I'):
                point=self.gestures.pointer
                hovered=self.gestures.hit_atom(*point) if point and not self.gestures.gesture else None
                ids=[hovered] if hovered is not None else self.selection
                if ids:
                    from structure_editor.editing import replace_elements
                    with self.history.edit():replace_elements(self.structure,ids,symbol)
                    self._edited()
                return
        super().keyPressEvent(event)
    def keyReleaseEvent(self,event):
        if event.key() in (Qt.Key.Key_Delete,Qt.Key.Key_Backspace) and not event.isAutoRepeat():
            self.gestures.finish_delete();return
        super().keyReleaseEvent(event)
    def focusOutEvent(self,event):
        self.gestures.finish_delete();super().focusOutEvent(event)

    def mouseDoubleClickEvent(self,event):
        e=self.gestures.event(event);ident=self.gestures.hit_atom(e.x,e.y)
        bond=self.gestures.hit_bond(e.x,e.y) if ident is None else None
        if self.tool in ('select','lasso') and (ident is not None or bond is not None):
            self.gestures.cancel();ident=ident if ident is not None else bond.a
            self.select(next(c for c in self.structure.components() if ident in c));self._before=None
        else:self.mousePressEvent(event)
    def wheelEvent(self,event):
        self.gestures.cancel();before=self.world(event.position())
        self.scale=min(140.,max(8.,self.scale*1.12**(event.angleDelta().y()/120)))
        self.offset=np.array([event.position().x(),event.position().y()])-before*[self.scale,-self.scale]
        self._pictures.clear();self.gestures._prepared_key=None;self.zoom_label.setText(f'{self.scale/28*100:.0f}%');self.zoom_label.adjustSize();self.update()

    def leaveEvent(self,event):self.gestures.pointer=None;self.gestures.set_hover([]);super().leaveEvent(event)
    def undo(self):self.gestures.cancel();super().undo()
    def redo(self):self.gestures.cancel();super().redo()
    def edit_inline_label(self,ident):
        from PySide6.QtWidgets import QLineEdit
        self.close_inline_label()
        a=self.structure.atom(ident);entry=QLineEdit(a.label or a.element,self);self._label_editor=entry;entry.installEventFilter(self)
        font=QFont('Segoe UI');font.setPixelSize(round(font_size(self.scale)));entry.setFont(font)
        entry.setAlignment(Qt.AlignmentFlag.AlignCenter)
        entry.setStyleSheet('QLineEdit {background:white;color:#263d47;border:1px solid #3e98a1;border-radius:4px;padding:1px 4px;}')
        p=self.position(ident);metrics=QFontMetricsF(font)
        def resize_label():
            width=min(max(30,round(metrics.horizontalAdvance(entry.text() or ' ')+17)),max(30,self.width()-4))
            height=math.ceil(metrics.height())+8
            x=round(max(2,min(p[0]-width/2,self.width()-width-2)))
            y=round(max(2,min(p[1]-height/2,self.height()-height-2)))
            entry.setGeometry(x,y,width,height)
        entry.textChanged.connect(resize_label);resize_label()
        entry.setToolTip('Введите элемент или сокращённую группу и нажмите Enter.');entry.selectAll();entry.show();entry.setFocus()
        def commit():
            from structure_editor.groups import set_label
            try:
                with self.history.edit():set_label(self.structure,ident,entry.text())
                self.last_label=entry.text()
                self.close_inline_label();self._edited();self.setFocus()
            except (ValueError,TypeError) as error:self.error.emit(str(error))
        entry.commit_label=commit
        entry.returnPressed.connect(commit)
    def close_inline_label(self):
        entry=self._label_editor;self._label_editor=None
        if entry is not None:entry.hide();entry.deleteLater()
    def eventFilter(self,watched,event):
        from PySide6.QtCore import QEvent
        if watched is self._label_editor and event.type() in (QEvent.Type.ShortcutOverride,QEvent.Type.KeyPress):
            key=event.key()
            if key in (Qt.Key.Key_Escape,Qt.Key.Key_Enter,Qt.Key.Key_Return):
                event.accept()
                if event.type()==QEvent.Type.KeyPress:
                    if key==Qt.Key.Key_Escape:self.close_inline_label();self.setFocus()
                    elif not event.isAutoRepeat():watched.commit_label()
                return True
        return super().eventFilter(watched,event)

    def event(self,event):
        from PySide6.QtCore import QEvent
        if event.type()==QEvent.Type.KeyPress and event.key()==Qt.Key.Key_Tab and self.tool=='join':
            self.gestures.flip_join();event.accept();return True
        return super().event(event)

    def paintEvent(self,event):
        super().paintEvent(event)
        g=self.gestures;p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen=QPen(QColor('#3e98a1'),1);pen.setDashPattern([3,2]);p.setPen(pen);p.setBrush(QColor('#f2f8f9'))
        bounds=g.bounds()
        if bounds:
            lo,hi,handle=bounds
            p.setBrush(Qt.BrushStyle.NoBrush);p.drawRect(QRectF(QPointF(*lo),QPointF(*hi)))
            p.drawLine(QPointF((lo[0]+hi[0])/2,lo[1]),QPointF(*handle));p.setBrush(QColor('white'));p.drawEllipse(QPointF(*handle),8,8);p.drawText(QPointF(handle[0]-5,handle[1]+4),'↻')
        p.setPen(QPen(QColor('#16838b'),2.2,Qt.PenStyle.DashLine));p.setBrush(Qt.BrushStyle.NoBrush)
        for a,b in g.preview or []:p.drawLine(QPointF(*g.screen(a)),QPointF(*g.screen(b)))
        gesture=g.gesture
        if gesture and gesture['op']=='marker' and gesture.get('angle') is not None:
            from structure_editor.labels import marker_position,font_size
            ident=gesture['anchor'];label=g.drawing().labels.get(ident)
            dx,dy=marker_position(gesture['angle'],label.bounds if label else (-7,-7,7,7),font_size(self.scale))
            x,y=self.position(ident);p.setPen(QColor('#168b88'));p.setBrush(QColor('#168b88'))
            if gesture['tool']=='radical':p.drawEllipse(QPointF(x+dx,y+dy),2.4,2.4)
            else:p.drawText(QPointF(x+dx-4,y+dy+4),'+' if gesture['tool']=='plus' else '−')
        if gesture and gesture['op']=='rect':
            from .canvas_feedback import selection_frame
            selection_frame(p,QPointF(*gesture['start']),QPointF(*gesture['last']))
        if gesture and gesture['op']=='lasso':
            from .canvas_feedback import selection_pen
            p.save();p.setPen(selection_pen());p.setBrush(QColor(55,160,168,22))
            p.drawPolygon(QPolygonF([QPointF(*point) for point in gesture['points']]));p.restore()
        if g.preview_label is not None:
            point,value=g.preview_label;xy=g.screen(point);p.setPen(QColor('#176e79'));p.drawText(QPointF(xy[0]+14,xy[1]-12),str(value))
        p.setPen(QPen(QColor('#d82f3f'),1.6));p.setBrush(Qt.BrushStyle.NoBrush)
        for ident in g.panel.issues:
            if ident not in self.structure.visible_ids:continue
            point=self.position(ident);label=g.drawing().labels.get(ident)
            lo,top,hi,bottom=label.bounds if label else (-8,-8,8,8)
            self.error_frame(p,point[0]+lo-4,point[1]+top-4,hi-lo+8,bottom-top+8)
        if g.hover_ids and not self.pulse.isActive():self.pulse.start()
        p.end()

    @staticmethod
    def error_frame(painter,x,y,width,height):
        points=[]
        corners=[(x,y),(x+width,y),(x+width,y+height),(x,y+height),(x,y)]
        for a,b in zip(corners[:-1],corners[1:]):
            delta=np.asarray(b)-a;length=np.linalg.norm(delta);normal=np.array([-delta[1],delta[0]])/max(length,1e-12)
            count=max(2,round(length/3))
            for i in range(count):
                point=np.asarray(a)+delta*i/count+normal*(1.3 if i%2 else -1.3);points.append(QPointF(*point))
        points.append(points[0]);painter.drawPolyline(QPolygonF(points))
