# Generated native numerical bodies; see audit-stage/extract_energy.py.
import os, numpy as np
ENGINES = {'occ': 'OCC · полное взаимодействие', 'charges': 'Атомные заряды · электростатика'}
LABELS = {'total': 'Полная энергия', 'electrostatic': 'Электростатика', 'polarization': 'Поляризация', 'dispersion': 'Дисперсия', 'exchange_repulsion': 'Обменное отталкивание'}
DEFAULTS = {'mode': 'point', 'model': 'CE-B3LYP', 'functional': 'B3LYP', 'basis': '6-31G(d,p)', 'engine': 'occ', 'memory_gb': '2', 'charge_method': 'chelpg', 'fft_size': '64', 'max_fft': '512', 'density_grid': 'fine', 'chelpg_step_a': '.3', 'chelpg_overage_a': '2.8', 'cores': str(min(4, os.cpu_count() or 1)), 'boundary_mode': 'fixed', 'boundary_cells': '1', 'nx': '10', 'ny': '10', 'tolerance_kjmol': '.5', 'max_shell': '8', 'guest_charge': '0', 'guest_multiplicity': '1'}

class OriginalEnergyPlot:

    def copies(self):
        from fglab_core.models import integer_value
        return tuple((integer_value(self.display_vars[k].get(), 'Число копий') for k in ('m', 'n')))

    def values(self):
        from fglab_core.interaction import COMPONENTS
        key = self.selected_key()
        return self.data['total_kjmol'] if key == 'total' else self.data['scaled_kjmol'][:, list(COMPONENTS).index(key)]

    def draw(self):
        if self.data is None or self.display_field is None:
            return
        from matplotlib.tri import Triangulation
        from matplotlib.collections import LineCollection
        from scipy.spatial import cKDTree
        from fglab_core.interaction_display import cell_segments
        from fglab_qt.original_energy import LABELS
        from .surface_colors import energy_palette
        self.ensure_plot()
        m, n = self.copies()
        key = (id(self.data), self.selected_key(), m, n)
        if key != self._plot_key:
            previous = self._plot_key
            limits = (self.axis.get_xlim(), self.axis.get_ylim())
            if self._mesh is not None:
                self._mesh.remove()
                self._mesh = None
            if self.marker is not None:
                self.marker.remove()
                self.marker = None
            if self._cell_lines is not None:
                self._cell_lines.remove()
                self._cell_lines = None
            xy, faces, source = self.display_field.geometry(m, n)
            samples = self.values()[source]
            good = np.isfinite(samples)
            valid = samples[good]
            lo, hi = (float(valid.min()), float(valid.max())) if len(valid) else (0.0, 1.0)
            if lo == hi:
                lo -= 1e-09
                hi += 1e-09
            # A square of colour represents a measured sample on the actual oblique
            # lattice. Legacy nonuniform coordinates retain their native triangulation.
            field=self.display_field;nx,ny=field.nx,field.ny
            u,v=np.meshgrid(np.arange(nx)/nx,np.arange(ny)/ny)
            regular=np.allclose(field.points[:,2:4],np.stack((u,v),axis=-1).reshape(-1,2)@field.lattice,rtol=1e-9,atol=1e-7)
            self._sample_cells=regular
            if regular:
                from fglab_core.geometry_memory import require_memory
                require_memory((nx*m+1)*(ny*n+1)*96,'Ячейки карты энергии')
                U,V=np.meshgrid(np.arange(nx*m+1)/nx,np.arange(ny*n+1)/ny)
                corners=np.stack((U,V),axis=-1)@field.lattice
                grid=np.tile(self.values().reshape(ny,nx),(n,m))
                self._mesh=self.axis.pcolormesh(corners[:,:,0],corners[:,:,1],np.ma.masked_invalid(grid),
                                                shading='flat',cmap=energy_palette(),vmin=lo,vmax=hi,antialiased=False)
            elif not len(valid):
                self._mesh = self.axis.scatter(xy[:, 0], xy[:, 1], color='#d6d6d6', marker='x', s=20)
            elif len(faces):
                triang = Triangulation(xy[:, 0], xy[:, 1], faces)
                triang.set_mask(~np.isfinite(samples[faces]).all(axis=1))
                self._mesh = self.axis.tripcolor(triang, np.where(good, samples, 0), shading='gouraud', cmap=energy_palette(), vmin=lo, vmax=hi)
            else:
                self._mesh = self.axis.scatter(xy[good, 0], xy[good, 1], c=samples[good], cmap=energy_palette(), vmin=lo, vmax=hi, marker='s', s=80)
            previous_failed=getattr(self,'_failed_artist',None)
            if previous_failed is not None and previous_failed in self.axis.collections:previous_failed.remove()
            self._failed_artist=self.axis.scatter(*xy[~good].T,c='#596460',marker='x',s=20,zorder=3) if good.any() and not good.all() else None
            self.display_xy = xy
            self.display_sources = source
            self.point_tree = cKDTree(xy)
            self._cell_lines = LineCollection(cell_segments(self.display_field.lattice, m, n)[:, :, :2], colors='black', linewidths=1.15, zorder=3)
            self._cell_lines.set_visible(self.cells.get())
            self.axis.add_collection(self._cell_lines)
            self.color_axis.set_visible(bool(len(valid)))
            if len(valid):
                if self._colorbar is None:
                    self._colorbar = self.figure.colorbar(self._mesh, cax=self.color_axis)
                else:
                    self._colorbar.update_normal(self._mesh)
                self._colorbar.set_label('кДж/моль')
            self.axis.set_aspect('equal')
            self.axis.set(xlabel='X / Å', ylabel='Y / Å', title=LABELS.get(self.selected_key(), self.total_label()))
            if previous is not None and previous[0] == key[0] and (previous[2:] == key[2:]):
                self.axis.set_xlim(*limits[0])
                self.axis.set_ylim(*limits[1])
            else:
                a, b = self.display_field.lattice * np.array([m, n])[:, None]
                corners = np.vstack([[0, 0], a, b, a + b, xy])
                self.axis.set_xlim(corners[:, 0].min(), corners[:, 0].max())
                self.axis.set_ylim(corners[:, 1].min(), corners[:, 1].max())
                if self.marker_xy is not None:
                    candidates=xy[source==self.index]
                    if not np.any(np.all(np.isclose(candidates,self.marker_xy,rtol=0,atol=1e-7),axis=1)):self.marker_xy=None
            self.marker = self.axis.scatter([], [], facecolors='none', edgecolors='#111111', s=90, zorder=4)
            self._plot_key = key
        self.show_point()
        self._canvas.draw_idle()
        self.surface_view.schedule()

    def pick_point(self, event):
        if event.inaxes != getattr(self, 'axis', None) or event.xdata is None or self.point_tree is None:
            return
        _, which = self.point_tree.query([event.xdata, event.ydata])
        self.index = int(self.display_sources[which])
        self.marker_xy = self.display_xy[which]
        self.show_point()

    def total_label(self):
        return 'Электростатическая энергия' if self.summary.get('engine_type') == 'charges' else 'Полная энергия' if len(self.summary.get('selected_components', list(LABELS)[1:])) == 4 else 'Сумма выбранных компонент'

    def selected_key(self):
        return 'total' if self.component.get() in (LABELS['total'], 'Сумма выбранных компонент', 'Электростатическая энергия') else next((key for key, value in LABELS.items() if value == self.component.get()))
