# Generated original numerical bodies; see surface-stage/extract_contract.py.
import numpy as np
DOCK_DEFAULTS = {'substrate': '', 'guest': '', 'face': 'ab', 'h': '0', 'k': '0', 'l': '1', 'side': '1', 'layers': '1', 'termination': '0', 'm': '1', 'n': '1', 'move_step': '.25', 'angle_step': '5'}
GEOMETRY = {'substrate': 'cif', 'face': 'surface', 'h': 'h', 'k': 'k', 'l': 'l', 'side': 'side', 'layers': 'layers', 'termination': 'termination'}
GEOMETRY_KEYS = ('source_sha256', 'block', 'bond_scale', 'surface', 'h', 'k', 'l', 'side', 'layers', 'termination_mode', 'termination', 'distance_a')

def compatible_geometry(a, b):
    return all((a['parameters'].get(k) == b['parameters'].get(k) for k in GEOMETRY_KEYS))

class OriginalGuestGestures:

    def rotate_guest_pixels(self, dx, dy):
        if self.app.busy or not self.visible_guest():
            return
        import numpy as np
        from scipy.spatial.transform import Rotation
        from fglab_core.pose_rotation import with_rotation
        delta = Rotation.from_rotvec(self.camera.rotation().T @ np.array([dy, dx, 0.0]) * 0.01).as_matrix()
        self.state.pose = with_rotation(self.state.pose, self.state.molecule, delta @ self.state.pose.rotation())
        self.sync_pose()
        self.schedule_draw()

    def move_guest_pixels(self, dx, dy):
        if self.app.busy or not self.visible_guest():
            return False
        import numpy as np
        shift = self.camera.rotation().T @ np.array([dx, -dy, 0.0]) * 2 * self.camera.half_height / max(self.viewport_size()[1], 1)
        self.state.pose.x_a += float(shift[0])
        self.state.pose.y_a += float(shift[1])
        self.state.pose.gap_a = float(np.clip(self.state.pose.gap_a + shift[2], 0, 100))
        self.sync_pose()
        self.schedule_draw()
        return True

    def roll_guest_pixels(self, dx, dy):
        if self.app.busy or not self.visible_guest():
            return False
        import numpy as np
        from scipy.spatial.transform import Rotation
        from fglab_core.pose_rotation import with_rotation
        w, h = self.viewport_size()
        angle = 2 * np.pi * (dx / max(w, 1) - dy / max(h, 1))
        delta = Rotation.from_rotvec(self.camera.rotation()[2] * angle).as_matrix()
        self.state.pose = with_rotation(self.state.pose, self.state.molecule, delta @ self.state.pose.rotation())
        self.sync_pose()
        self.schedule_draw()
        return True

    def capture_guest_background(self, event):
        self._guest_background = self.dock_canvas.copy_from_bbox(self.dock_axis.bbox)
        self.draw_guest_overlay()

    def draw_guest_overlay(self):
        background = getattr(self, '_guest_background', None)
        if background is None:
            self.dock_canvas.draw_idle()
            return
        self.dock_canvas.restore_region(background)
        for artist in sorted(self._guest_artists + [self.guest_box], key=lambda a: a.get_zorder()):
            if artist.get_visible():
                self.dock_axis.draw_artist(artist)
        self.dock_canvas.blit(self.dock_axis.bbox)

    def fit_view(self):
        if not hasattr(self, 'view3d'):
            return
        import numpy as np
        arrays = [a for a in (self.surface_xyz, getattr(self, 'guest_xyz', np.empty((0, 3)))) if len(a)]
        arrays.extend((np.asarray(border) for border, color in self.outlines))
        if getattr(self, 'world_lines', None) is not None and len(self.world_lines[0]):
            arrays.append(self.world_lines[0].reshape(-1, 3))
        xyz = np.vstack(arrays) if arrays else np.array([[-5, -5, -2], [5, 5, 8]])
        low, high = (xyz.min(axis=0) - 2, xyz.max(axis=0) + 2)
        self._guest_background = None
        self.dock_axis.set_xlim(low[0], high[0])
        self.dock_axis.set_ylim(low[1], high[1])
        w, h = self.viewport_size()
        self.camera.fit(xyz, w / h)
        self.redraw()
        self.dock_canvas.draw_idle()

class OriginalMapPlot:

    def parameters(self):
        from fglab_core.models import integer_value
        return tuple((integer_value(self.vars[key].get(), name) for key, name in zip(('m', 'n', 'nx', 'ny'), ('Повторы 1', 'Повторы 2', 'Точки X', 'Точки Y'))))

    def draw(self):
        import numpy as np
        from fglab_core.models import HARTREE_V
        from matplotlib.collections import LineCollection
        self.ensure_plot()
        x, y, volts = self.current
        units = self.vars['units'].get()
        values = volts if units == 'В' else volts / HARTREE_V
        m, n, _, _ = self.parameters()
        key = (len(x), len(y), float(x[0]), float(x[-1]), float(y[0]), float(y[-1]), m, n)
        limit = max(float(np.max(abs(self.data.field))), float(np.max(abs(self.data.original))), 1e-09) / (1 if units == 'В' else HARTREE_V)
        if key != self._grid_key or self.mesh is None:
            if self.mesh is not None:
                self.mesh.remove()
            self.mesh = self.axis.pcolormesh(x, y, values, shading='auto', cmap='RdBu_r', vmin=-limit, vmax=limit)
            if self._cell_lines is not None:
                self._cell_lines.remove()
            lattice = self.data.lattice
            segments = []
            for count, edge, other in ((m, lattice[0], lattice[1] * n), (n, lattice[1], lattice[0] * m)):
                for i in sorted(set([0, count] + list(range(0, count + 1, max(1, int(np.ceil(count / 100))))))):
                    segments.append([edge * i, edge * i + other])
            self._cell_lines = LineCollection(segments, colors='black', linewidths=1.15, alpha=1.0, zorder=3)
            self.axis.add_collection(self._cell_lines)
            self.axis.set_xlim(x[0], x[-1])
            self.axis.set_ylim(y[0], y[-1])
            self._grid_key = key
        else:
            self.mesh.set_array(values.ravel())
            self.mesh.set_clim(-limit, limit)
        if self.colorbar is None:
            self.colorbar = self.figure.colorbar(self.mesh, ax=self.axis, shrink=0.8, pad=0.03, fraction=0.045)
            self.color_axis = self.colorbar.ax
        else:
            self.colorbar.update_normal(self.mesh)
        name = self.data.summary.get('settings', {}).get('project_name') or self.directory.name
        self.axis.set(xlabel='X (Å)', ylabel='Y (Å)', title=f'{name} · {m}×{n} ячеек')
        self.colorbar.set_label('ESP (' + units + ')')
        self.visibility()

    def visibility(self):
        if self.mesh is None:
            return
        from matplotlib.path import Path as PlotPath
        import numpy as np
        self._cell_lines.set_visible(self.cells.get())
        if self.inside.get():
            m, n, _, _ = self.parameters()
            a, b = self.data.lattice * np.array([m, n])[:, None]
            polygon = PlotPath(np.array([[0, 0], a, a + b, b, [0, 0]]))
            self.mesh.set_clip_path(polygon, self.axis.transData)
        else:
            self.mesh.set_clip_path(None)
        self.canvas.draw_idle()
