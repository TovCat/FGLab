"""Qt vector canvas for the unchanged original Jablonski layout routine."""
import math
from PySide6.QtCore import Qt, QPointF, QRectF, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetricsF, QPen, QColor, QPolygonF, QPainter, QPainterPath, QPainterPathStroker
from PySide6.QtWidgets import QGraphicsView, QGraphicsScene, QGraphicsTextItem, QLabel, QGraphicsPathItem

def font_value(value):
    font = QFont(value[0])
    font.setPixelSize(round(value[1] * 96 / 72))
    if len(value) > 2:
        font.setBold(value[2] == 'bold')
    return font

class EntityPath(QGraphicsPathItem):

    def boundingRect(self):
        return self.path().boundingRect().adjusted(-7, -7, 7, 7)

    def shape(self):
        stroke = QPainterPathStroker()
        stroke.setWidth(14)
        return stroke.createStroke(self.path())

class PhotoDiagram(QGraphicsView):
    prepared = Signal()

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.zoom = 1.0
        self.pan = None
        self._press = None
        self.hit = {}
        self.hover = None
        self._pending = None
        self.level_segments = []
        self.arrow_segments = {}
        self.group_hover = {}
        self.scene_size = (1, 1)
        self.layout_builds = 0
        self._layout_key = None
        self.entity_items = {}
        self.selection_items = []
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(Qt.GlobalColor.white)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.redraw)
        self.tooltip = QLabel(self.viewport())
        self.tooltip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.tooltip.setWordWrap(True)
        self.tooltip.setMaximumWidth(330)
        self.tooltip.setStyleSheet('background:#fff9dc;color:#183743;border:1px solid #d5cda8;padding:5px;font-size:12px;')
        self.tooltip.hide()

    def add_stroke(self, *coords, **options):
        points = list(zip(coords[::2], coords[1::2]))
        width = float(options.get('width', 1))
        pen = QPen(QColor(options.get('fill', '#000')), width)
        if options.get('dash'):
            pen.setDashPattern([float(v) / width for v in options['dash']])
        item = None
        for a, b in zip(points, points[1:]):
            item = self.scene().addLine(*a, *b, pen)
        if options.get('arrow') == 'last' and len(points) > 1:
            a, b = points[-2:]
            dx, dy = (b[0] - a[0], b[1] - a[1])
            length = math.hypot(dx, dy)
            if length:
                x, y = (dx / length, dy / length)
                polygon = QPolygonF([QPointF(*b), QPointF(b[0] - 10 * x + 3 * y, b[1] - 10 * y - 3 * x), QPointF(b[0] - 8 * x, b[1] - 8 * y), QPointF(b[0] - 10 * x - 3 * y, b[1] - 10 * y + 3 * x)])
                arrow = self.scene().addPolygon(polygon, QPen(Qt.PenStyle.NoPen), QColor(options.get('fill', '#000')))
                arrow.setData(1, item)
        return item

    def add_polygon(self, *coords, **options):
        return self.scene().addPolygon(QPolygonF([QPointF(x, y) for x, y in zip(coords[::2], coords[1::2])]), QPen(QColor(options.get('outline', '#000'))), QColor(options.get('fill', 'transparent') or 'transparent'))

    def add_label(self, x, y, **options):
        item = QGraphicsTextItem(str(options.get('text', '')))
        item.document().setDocumentMargin(0)
        item.setFont(font_value(options.get('font', ('Segoe UI', 10))))
        item.setDefaultTextColor(QColor(options.get('fill', '#000')))
        if options.get('width'):
            item.setTextWidth(float(options['width']))
        box = item.boundingRect()
        anchor = options.get('anchor', 'center')
        if anchor in ('e', 'ne', 'se'):
            dx = box.width()
        elif anchor in ('w', 'nw', 'sw'):
            dx = 0
        else:
            dx = box.width() / 2
        dy = 0 if anchor in ('n', 'ne', 'nw') else box.height() if anchor in ('s', 'se', 'sw') else box.height() / 2
        angle = options.get('angle', 0)
        item.setTransformOriginPoint(dx, dy)
        item.setRotation(-angle)
        item.setPos(x - dx, y - dy)
        self.scene().addItem(item)
        return item

    def redraw(self):
        from fglab_core.photophysics_model import signature
        study = self.owner.study
        fingerprint = signature({k: study.get(k) for k in ('states', 'transitions', 'models', 'crossings', 'binding')}) if study else None
        key = (fingerprint, self.owner.model_id(), self.viewport().width(), self.viewport().height(), self.zoom, self.owner.unit.get(), self.owner.show_singlets.get(), self.owner.show_triplets.get(), self.owner.transition_filter.get())
        self.timer.stop()
        if key != self._layout_key:
            self._layout_key = key
            self.draw()
        self.select_items()
        self.prepared.emit()
        self.viewport().update()

    def draw(self):
        from .photo_layout import build_layout
        from .photo_annotations import COLORS
        from fglab_core.photophysics_model import compatible_channel, energy
        from fglab_core.photophysics_geometry import optimized
        self.scene().clear()
        self.hit = {}
        self.group_hover = {}
        self.hover = None
        self.entity_items = {}
        self.selection_items = []
        self.level_segments = []
        self.arrow_segments = {}
        self.positions = {}
        self.tooltip.hide()
        s = self.owner.study
        w, h = (self.viewport().width(), self.viewport().height())
        self.setSceneRect(0, 0, max(1, w), max(1, h))
        if not s or w < 150 or h < 120:
            return
        if not optimized(s):
            self.add_label(w / 2, h / 2, text='Оптимизируйте S₀, чтобы открыть Фотофизику', fill='#79919b', font=('Segoe UI', 10))
            return
        plan = build_layout(s, self.owner.model_id(), (w, h), self.zoom)
        self.plan = plan
        self.layout_builds += 1
        self.scene_size = plan.size
        self.setSceneRect(0, 0, *plan.size)
        self.columns = plan.columns
        self.energy_y = plan.y
        self.owner.update_diagram_scrollbars()
        unit = self.owner.unit.get()
        z = self.zoom
        self.add_stroke(60 * z, plan.y(0) + 5 * z, 60 * z, 140 * z, fill='#506871', width=1.3, arrow='last')
        self.add_label(15 * z, (plan.top + plan.bottom) / 2, text='Энергия / ' + unit, angle=90, fill='#506871', font=('Segoe UI', 9))
        step = 10 ** math.floor(math.log10(max(0.1, plan.high) / 4))
        step *= 2 if plan.high / step > 9 else 1
        tick = 0.0
        while tick <= plan.high:
            yy = plan.y(tick)
            self.add_stroke(67 * z, yy, plan.size[0] - 70 * z, yy, fill='#e7eeee', width=1)
            self.add_label(70 * z, yy - 9 * z, text=f"{energy(tick, 'eV', unit):.3g} " + ('эВ' if unit == 'eV' else unit), anchor='w', fill='#8199a2', font=('Segoe UI', 8))
            tick += step
        for spin, title in [('singlet', 'Синглеты'), ('triplet', 'Триплеты')]:
            a, b = plan.columns[spin]
            self.add_label((a + b) / 2, 83 * z, text=title, fill='#405e6b', font=('Segoe UI', 10, 'bold'))
        shown = lambda spin: self.owner.show_singlets.get() if spin == 'singlet' else self.owner.show_triplets.get()
        for key, link in plan.arrows.items():
            row = s['transitions'][key]
            source = s['states'][row['source']]
            target = s['states'][row['target']]
            if not shown(source['spin']) or not shown(target['spin']):
                continue
            filt = self.owner.transition_filter.get()
            if filt not in ('Все', row['process']) and (not (filt == 'Излучательные' and row['process'] in ('absorption', 'fluorescence', 'phosphorescence'))) and (not (filt == 'Безызлучательные' and row['process'] not in ('absorption', 'fluorescence', 'phosphorescence'))):
                continue
            xa, ya, xb, yb = (link[k] for k in ('xa', 'ya', 'xb', 'yb'))
            dx, dy = (xb - xa, yb - ya)
            length = math.hypot(dx, dy)
            if length < 22 * z:
                continue
            ux, uy = (dx / length, dy / length)
            a = (xa + ux * 8 * z, ya + uy * 8 * z)
            b = (xb - ux * 10 * z, yb - uy * 10 * z)
            color = COLORS.get(row['process'], '#667785')
            origin = row.get('provenance', {}).get('kind', '')
            manual = origin in ('manual', 'assumption', 'custom')
            known = row.get('oscillator_strength') is not None if row['process'] == 'absorption' else row.get('rate_s1') is not None
            usable, why = compatible_channel(s, row)
            stale = row.get('rate_s1') is not None and (not usable) and ('геометрии' in why or 'сопоставление' in why)
            if stale:
                color = '#a0a9ae'
            dash = not (known and (not manual) and row.get('identity_confirmed', False) and (not stale))
            path = QPainterPath(QPointF(*a))
            path.lineTo(*b)
            item = EntityPath(path)
            pen = QPen(QColor(color), 1.8)
            if dash:
                pen.setDashPattern([4 / 1.8, 3 / 1.8])
            item.setPen(pen)
            self.scene().addItem(item)
            self.register(item, ('transition', key))
            item.setZValue(1)
            polygon = QPolygonF([QPointF(*b), QPointF(b[0] - ux * 8.5 * z + uy * 3.5 * z, b[1] - uy * 8.5 * z - ux * 3.5 * z), QPointF(b[0] - ux * 8.5 * z - uy * 3.5 * z, b[1] - uy * 8.5 * z + ux * 3.5 * z)])
            tip = self.scene().addPolygon(polygon, QPen(Qt.PenStyle.NoPen), QColor(color))
            tip.setZValue(2)
            self.register(tip, ('transition', key))
            self.arrow_segments[key] = (xa, ya, xb, yb)
        for row in plan.levels:
            if not shown(row['spin']):
                continue
            entity = ('state', row['state']) if row['primary'] else ('geometry', row['geometry'])
            item = self.add_stroke(row['x1'], row['y'], row['x2'], row['y'], fill='#355766', width=2.5 if row['primary'] else 1.6, dash=() if row['primary'] else (4, 4))
            item.setZValue(4)
            self.register(item, entity)
            path = QPainterPath(QPointF(row['x1'], row['y']))
            path.lineTo(row['x2'], row['y'])
            hit = EntityPath(path)
            hit.setPen(QPen(Qt.PenStyle.NoPen))
            hit.setZValue(5)
            self.scene().addItem(hit)
            self.register(hit, entity)
            halo_path = QPainterPath()
            halo_path.addRoundedRect(QRectF(row['x1'] - 6, row['y'] - 9, row['x2'] - row['x1'] + 12, 18), 5, 5)
            halo = self.scene().addPath(halo_path, QPen(QColor('#3b9ba3'), 1), QColor('#bde2e1'))
            halo.setZValue(0)
            halo.setVisible(False)
            self.register(halo, entity)
            self.selection_items.append((entity, halo))
            self.level_segments.append(row)
            if row['primary']:
                self.positions[row['state']] = ((row['x1'] + row['x2']) / 2, row['y'])
        self.draw_labels(plan.levels, shown, z)
        self.draw_crossings(s, plan, z)

    def draw_labels(self, rows, shown, z):
        from .photo_layout import state_text
        for spin in ('singlet', 'triplet'):
            groups = []
            for row in sorted((r for r in rows if r['spin'] == spin and shown(spin)), key=lambda r: (r['y'], r['state'], r['geometry'])):
                if groups and row['y'] - groups[-1][0]['y'] < 14 * z:
                    groups[-1].append(row)
                else:
                    groups.append([row])
            for group in groups:
                labels = list(dict.fromkeys((r['label'] for r in group)))
                symbols = list(dict.fromkeys((self.owner.study['states'][r['state']]['label'] for r in group)))
                row = group[0]
                title = labels[0] if len(labels) == 1 else ' / '.join(symbols) + (' · v/min' if len(symbols) == 1 else '') if len(labels) <= 2 else symbols[0] + '…' + symbols[-1] + f' ({len(group)})'
                title = state_text(title)
                x = min((r['x1'] for r in group)) - 9 * z if spin == 'singlet' else max((r['x2'] for r in group)) + 9 * z
                y = sum((r['y'] for r in group)) / len(group)
                item = self.add_label(x, y, text=title, anchor='e' if spin == 'singlet' else 'w', fill='#315664', font=('Segoe UI', 8, 'bold' if row['primary'] else 'normal'))
                self.register(item, ('state', row['state']) if row['primary'] else ('geometry', row['geometry']))
                item.setZValue(6)
                if len(group) > 1:
                    self.group_hover[item] = '\n'.join((r['label'] + f" · {r['energy']:.6f} eV" for r in group[:8])) + ('\nВсего: ' + str(len(group)) if len(group) > 8 else '')

    def draw_crossings(self, s, plan, z):
        from fglab_core.photophysics_model import level
        model = self.owner.model_id()
        m = s['models'][model]
        gs = s['states'].get(m.get('ground_state'), {})
        reference = gs.get('energies', {}).get(m.get('reference_geometry'), {}).get('hartree')
        for n, (key, row) in enumerate(((k, v) for k, v in s['crossings'].items() if v['model'] == model)):
            separate = row.get('energy_model_separate', False)
            xx = (plan.columns['singlet'][1] + plan.columns['triplet'][0]) / 2
            yy = plan.bottom - n * 24 * z
            if not separate and row.get('absolute_energies_hartree') and (reference is not None):
                yy = plan.y((sum(row['absolute_energies_hartree']) / 2 - reference) * 27.211386245988)
            item = self.add_polygon(xx, yy - 7 * z, xx + 7 * z, yy, xx, yy + 7 * z, xx - 7 * z, yy, fill='#c6833e' if row.get('gap_validated') else '', outline='#85532b')
            self.register(item, ('crossing', key))
            item = self.add_label(xx, yy + 12 * z, text=row['kind'] + (' · отд. шкала' if separate else ''), anchor='n', fill='#85532b', font=('Segoe UI', 8))
            self.register(item, ('crossing', key))

    def register(self, item, entity):
        self.hit[item] = entity
        self.entity_items.setdefault(entity, []).append(item)

    def select_items(self):
        for entity, item in self.selection_items:
            item.setVisible(entity == self.owner.selected)
        for entity, items in self.entity_items.items():
            if entity[0] != 'transition':
                continue
            selected = entity == self.owner.selected
            for item in items:
                if isinstance(item, EntityPath):
                    pen = item.pen()
                    width = 2.8 if selected else 1.8
                    pen.setWidthF(width)
                    if pen.style() != Qt.PenStyle.SolidLine:
                        pen.setDashPattern([4 / width, 3 / width])
                    item.setPen(pen)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.timer.start()

    def entity_at(self, point):
        p = self.mapToScene(point)
        for item in self.scene().items(QRectF(p.x() - 5, p.y() - 5, 10, 10)):
            if item in self.hit:
                return self.hit[item]
            if item.data(1) in self.hit:
                return self.hit[item.data(1)]
        return None

    def wheelEvent(self, event):
        old = self.zoom
        self.zoom = max(1.0, min(5.0, old * (1.12 if event.angleDelta().y() > 0 else 1 / 1.12)))
        if self.zoom == old:
            return
        point = event.position()
        world = self.mapToScene(point.toPoint())
        self.redraw()
        if self.zoom == 1:
            self.horizontalScrollBar().setValue(0)
            self.verticalScrollBar().setValue(0)
        else:
            self.horizontalScrollBar().setValue(round(world.x() * self.zoom / old - point.x()))
            self.verticalScrollBar().setValue(round(world.y() * self.zoom / old - point.y()))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            self.pan = event.position()
            return
        self._press = event.position()
        self._dragging_left = False
        self._press_entity = self.entity_at(event.position().toPoint())
        if event.button() == Qt.MouseButton.RightButton and self._press_entity:
            self.owner.select_entity(*self._press_entity)
            self.owner.context_menu(self._press_entity, event.globalPosition().toPoint())

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton and self._press is not None and (not self._dragging_left):
            if (event.position() - self._press).manhattanLength() > 5:
                self.pan = self._press
                self._dragging_left = True
        if self.pan is not None:
            delta = event.position() - self.pan
            self.pan = event.position()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - round(delta.x()))
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - round(delta.y()))
            self.tooltip.hide()
            return
        entity = self.entity_at(event.position().toPoint())
        point = self.mapToScene(event.position().toPoint())
        grouped = next((self.group_hover[item] for item in self.scene().items(QRectF(point.x() - 5, point.y() - 5, 10, 10)) if item in self.group_hover), '')
        marker = (entity, grouped)
        if entity and marker != self.hover:
            self.hover = marker
            self.tooltip.setText(grouped or self.owner.entity_caption(*entity))
            self.tooltip.adjustSize()
            p = event.position()
            self.tooltip.move(round(max(4, min(p.x() + 12, self.viewport().width() - self.tooltip.width() - 4))), round(max(4, min(p.y() + 16, self.viewport().height() - self.tooltip.height() - 4))))
            self.tooltip.show()
            self.tooltip.raise_()
        elif not entity:
            self.hover = None
            self.tooltip.hide()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and (not getattr(self, '_dragging_left', False)):
            entity = getattr(self, '_press_entity', None)
            self.owner.select_entity(*(entity if entity and entity != self.owner.selected else (None, None)))
        self.pan = None
        self._press = None

    def mouseDoubleClickEvent(self, event):
        entity = self.entity_at(event.position().toPoint())
        if entity:
            self.owner.select_entity(*entity)
            self.owner.inspect_selected()

    def leaveEvent(self, event):
        self.hover = None
        self.tooltip.hide()
        super().leaveEvent(event)
