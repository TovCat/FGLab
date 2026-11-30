"""QtAgg adapter retaining the supplied scientific Figure and Artists."""
from .ui_metrics import measured
import os
os.environ['QT_API'] = 'pyside6'
from PySide6.QtCore import Signal
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg


class ScientificCanvas(FigureCanvasQTAgg):
    framePrepared = Signal(object)

    def __init__(self, figure, parent=None):
        super().__init__(figure)
        self.setParent(parent)
        self.prepared_key = None
        from .illustration import attach_plot
        attach_plot(self)

    @measured('qt_agg_prepare','ScientificCanvas.prepare_frame')
    def prepare_frame(self, key):
        # Call after a real final allocation and data binding, on GUI thread.
        ratio = self.devicePixelRatioF()
        actual = (round(self.width() * ratio), round(self.height() * ratio))
        if min(actual) <= 0 or actual != key.viewport_px:
            return False
        if self.prepared_key != key:
            self.draw()
        self.prepared_key = key
        self.framePrepared.emit(key)
        return True

    @measured('qt_agg_draw','ScientificCanvas.draw')
    def draw(self):
        # A synchronous preparation already satisfies a pending draw_idle.
        # Otherwise QtAgg repeats the same full Figure render on the next paint.
        if self._is_drawing:return super().draw()
        pending=self._draw_pending
        self._draw_pending=False
        try:return super().draw()
        except BaseException:
            self._draw_pending|=pending
            raise

    def has_current_raster(self):
        renderer = getattr(self, 'renderer', None)
        return (renderer is not None and not self.figure.stale and not self._draw_pending
                and (int(renderer.width), int(renderer.height)) == self.get_width_height(physical=True))

    def invalidate_frame(self):
        """Call after changing Artist values without changing view identity."""
        self.prepared_key = None

    def resizeEvent(self, event):
        self.prepared_key = None
        super().resizeEvent(event)
