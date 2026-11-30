"""Toolkit-independent scientific camera gestures and CPU projection."""
import numpy as np
from .camera import Camera
NAVIGATION_HINT = 'ЛКМ: вращение · Shift+ЛКМ: вращение в плоскости · Ctrl+ЛКМ / СКМ: сдвиг · ПКМ / колесо: масштаб'

class ViewInput:
    """A press/click threshold keeps selection independent of navigation.

    All coordinates use a top-left origin, including the Matplotlib adapter.
    Ctrl+LMB edits geometry when the owner supplies on_drag; otherwise it pans.
    """

    def __init__(self, camera, size, redraw, on_click=None, on_focus=None, on_drag=None, on_rotate=None, on_roll=None):
        self.camera, self.size, self.redraw = (camera, size, redraw)
        self.on_click, self.on_focus, self.on_drag, self.on_rotate = (on_click, on_focus, on_drag, on_rotate)
        self.on_context = None
        self.on_roll = on_roll
        self.cancel()

    def cancel(self):
        self.last = self.start = None
        self.button = None
        self.modifiers = None
        self.dragged = False

    def press(self, x, y, button=1, ctrl=False, shift=False, alt=False, double=False):
        self.cancel()
        if double and button == 1:
            if self.on_focus:
                self.on_focus(x, y)
            return
        self.start = self.last = (x, y)
        self.button, self.modifiers = (button, (ctrl, shift, alt))

    def move(self, x, y, ctrl=False, shift=False, alt=False):
        modifiers = (ctrl, shift, alt)
        if self.last is None or modifiers != self.modifiers:
            self.last, self.modifiers = ((x, y), modifiers)
            if self.start is not None:
                self.start = (x, y)
                self.dragged = True
            return
        previous = self.last
        self.last = (x, y)
        if self.start is not None and (not self.dragged):
            if np.linalg.norm(np.array([x, y]) - self.start) < 4:
                return
            self.dragged = True
            previous = self.start
        dx, dy = (x - previous[0], y - previous[1])
        if not dx and (not dy):
            return
        width, height = self.size()
        if self.button == 1 and alt and self.on_rotate:
            self.on_rotate(dx, dy)
        elif self.button == 1 and ctrl and self.on_drag:
            if self.on_drag(dx, dy) is False:
                self.camera.pan(dx, dy, height)
        elif self.button == 1 and shift and (not ctrl):
            if self.on_roll is None or self.on_roll(dx, dy) is False:
                self.camera.roll(dx, dy, width, height)
        elif self.button == 3:
            self.camera.zoom(-dy / 80.0)
        elif ctrl and self.button == 1 or self.button == 2:
            self.camera.pan(dx, dy, height)
        elif self.button == 1:
            self.camera.arcball(previous, (x, y), width, height)
        else:
            return
        self.redraw()

    def release(self, x, y, button=1):
        click = self.button == button == 1 and (not self.dragged) and (not any(self.modifiers or ())) and (self.start is not None) and (np.linalg.norm(np.array([x, y]) - self.start) < 4)
        context = self.button == button == 3 and (not self.dragged) and (not any(self.modifiers or ())) and (self.start is not None) and (np.linalg.norm(np.array([x, y]) - self.start) < 4)
        self.cancel()
        if context and self.on_context:
            self.on_context(x, y)
        if click and self.on_click:
            self.on_click(x, y)

    def wheel(self, steps):
        self.camera.zoom(steps)
        self.redraw()

def camera_projection(camera, axis):
    """Project into Axes3D's data transform, preserving scale on resize/export.

    The affine x/y transform is derived from the actual axis viewport rather
    than Matplotlib's version-dependent pseudo-perspective camera parameters.
    """
    box = axis.bbox
    inv = axis.transData.inverted()
    middle = inv.transform([(box.x0 + box.x1) * 0.5, (box.y0 + box.y1) * 0.5])
    unit = inv.transform([box.x0 + 1, box.y0 + 1]) - inv.transform([box.x0, box.y0])
    scale = max(box.height, 1) / (2 * camera.half_height)
    r = camera.rotation()
    m = np.eye(4)
    m[0, :3], m[1, :3] = (r[0] * scale * unit[0], r[1] * scale * unit[1])
    m[0, 3], m[1, 3] = middle - m[:2, :3] @ camera.center
    m[2, :3] = -r[2] / max(camera.distance, 1)
    m[2, 3] = -1 + r[2] @ camera.center / max(camera.distance, 1)
    return m
