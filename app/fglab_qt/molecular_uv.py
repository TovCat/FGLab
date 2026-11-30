"""Full molecular UV/SOC, vibronic and excited-geometry result controls on Qt."""
import numpy as np
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QTabWidget,QFormLayout,QLabel,QComboBox
from shiboken6 import isValid
from .qt_state import field,fields
from .analysis_widgets import ResultToolDialog,entry,choice,check,button,label
from .record_table import RecordTable
from .message_boxes import MessageBox
from . import molecule_result_studio as studio
from fglab_core.uv_spectrum import curve,coordinates
MOLAR='Молярный коэффициент экстинкции'
NORMALIZED='Нормированный спектр'
UNITS={'эВ':'eV','см⁻¹':'cm⁻¹','нм':'nm'}
class MolecularUV:
    def __init__(self,owner,win):
        self.owner=owner;self.win=win;win.controller=self;self.summary=owner.summary;self.folder=owner.folder;self.uv_settings_window=None;self.uv_bound_entries={};self._uv_syncing=False;self._uv_pan=None;self._uv_molar_ylim=None;self.width=field('.15',win);self.axis_unit=field('eV',win);self.uv_y_mode=field(MOLAR,win);self.uv_invert_x=field(False,win);self.uv_invert_y=field(False,win);self.uv_show_sticks=field(False,win);self.spectrum_limits={'uv':fields({key:'' for key in ('xmin','xmax','ymin','ymax')},win)};self.uv_soc_mode=field('Без SOC',win);self.uv_state_info=field('',win);self.uv_book=QTabWidget();win.root.addWidget(self.uv_book,1);self.uv_spectrum_page=QWidget();col=QVBoxLayout(self.uv_spectrum_page);self.uv_book.addTab(self.uv_spectrum_page,'УФ-спектр');row=QHBoxLayout();row.addWidget(button('Настройки',self.show_uv_settings));self.uv_soc_choice=choice(self.uv_soc_mode,['Без SOC','С SOC','Наложение'],lambda:self.draw_uv(auto=True));self.uv_soc_choice.setEnabled(bool(self.summary.get('soc',{}).get('transitions')));row.addWidget(self.uv_soc_choice);self.soc_button=button('Матрица SOC',self.soc_window);self.soc_button.setEnabled(self.uv_soc_choice.isEnabled());row.addWidget(self.soc_button);row.addStretch();row.addWidget(studio.export_commands(win,[('PNG / SVG',lambda:self.export_plot('uv')),('CSV',self.export_uv)]));col.addWidget(studio.wrap(row));self.uv_plot=QWidget();QVBoxLayout(self.uv_plot).setContentsMargins(0,0,0,0);col.addWidget(self.uv_plot,1);self.uv_states=RecordTable(self.uv_spectrum_page,list(zip(['state','spin','energy','wavelength','f'],['Состояние','Спин','E / эВ','λ / нм','f (length)'])));self.uv_states.setMaximumHeight(180);self.uv_states.itemSelectionChanged.connect(self.uv_state_selected);col.addWidget(self.uv_states);col.addWidget(label(self.uv_state_info));self.excited_view=None;self.vibronic_view=None
        if self.summary.get('excited_optimization'):
            from .photo_results import ExcitedOptimizationPanel
            self.excited_view=ExcitedOptimizationPanel(owner,owner.folder,owner.summary,molecule_studio=True);self.uv_book.addTab(self.excited_view,'Оптимизация возбуждённого состояния')
        if self.summary.get('vibronic'):
            from .vibronic_spectrum import VibronicPanel
            self.vibronic_view=VibronicPanel(owner,owner.folder,owner.summary,molecule_studio=True);self.uv_book.addTab(self.vibronic_view,'Вибронный спектр')
        self.uv_book.setTabEnabled(0,bool(self.summary.get('excited_states')))
        if self.summary.get('excited_states'):self.draw_uv(auto=True)
        elif self.vibronic_view is not None:self.uv_book.setCurrentWidget(self.vibronic_view)
        elif self.excited_view is not None:self.uv_book.setCurrentWidget(self.excited_view)
    def select_analysis(self,key):
        if key=='vibronic' and self.vibronic_view is not None:self.uv_book.setCurrentWidget(self.vibronic_view)
        elif key=='optimization' and self.excited_view is not None:self.uv_book.setCurrentWidget(self.excited_view)
    def plot_canvas(self,*args,**kwargs):return self.owner.plot_canvas(*args,**kwargs)
    def export_plot(self,kind):
        from .spectral_import import export_figure
        if hasattr(self,'uv_figure'):export_figure(self.win,self.uv_figure)
    def export_uv(self):
        from .analysis_widgets import save_file
        from pathlib import Path
        if not hasattr(self,'uv_curve'):return
        path=save_file(self.win,initialfile='uv_curve.csv',filetypes=[('CSV','*.csv')])
        if path:
            np.savetxt(path,np.column_stack(self.uv_curve),delimiter=',',header=self.uv_curve_unit+','+self.uv_y_export,comments='')
            if self.uv_overlay_curve is not None:np.savetxt(Path(path).with_name(Path(path).stem+'-spinfree.csv'),np.column_stack(self.uv_overlay_curve),delimiter=',',header=self.uv_curve_unit+','+self.uv_y_export,comments='')
    def soc_window(self):
        from .photo_results import SOCPanel
        win=ResultToolDialog(self.win,'Спин-орбитальное взаимодействие');win.root.addWidget(SOCPanel(self.owner,self.summary,molecule_studio=True));studio.root_layout(win,win.root);studio.apply(win);self.owner._auxiliary.append(win);win.show()
    def uv_viewport(self):pass
    def show_uv_settings(self):
        if not self.summary.get('excited_states'):return
        if self.uv_settings_window is not None and isValid(self.uv_settings_window):self.uv_settings_window.present();return self.uv_settings_window
        win=ResultToolDialog(self.win,'Настройки УФ-спектра');win.resize(500,420);self.uv_settings_window=win;form=QFormLayout();win.root.addWidget(studio.wrap(form));form.addRow('FWHM, эВ',entry(self.width));self.width.changed.connect(lambda *a:self.draw_uv());self.uv_unit_display=field(next(k for k,v in UNITS.items() if v==self.axis_unit.get()),win);form.addRow('Ось X',choice(self.uv_unit_display,list(UNITS),lambda:(self.axis_unit.set(UNITS[self.uv_unit_display.get()]),self.draw_uv())));form.addRow('Ось Y',choice(self.uv_y_mode,[MOLAR,NORMALIZED],self.draw_uv))
        from PySide6.QtWidgets import QGroupBox
        ranges=QHBoxLayout();win.root.addLayout(ranges)
        for axis in ('x','y'):
            group=QGroupBox('Ось '+axis.upper());ranges.addWidget(group);bounds=QFormLayout(group)
            for suffix,title in [('min','От'),('max','До')]:
                key=axis+suffix;edit=entry(self.spectrum_limits['uv'][key]);edit.editingFinished.connect(self.apply_uv_settings)
                bounds.addRow(title,edit);self.uv_bound_entries[key]=edit
        row=QHBoxLayout();win.root.addLayout(row)
        for title,value in [('Инвертировать X',self.uv_invert_x),('Инвертировать Y',self.uv_invert_y)]:row.addWidget(check(title,value,self.draw_uv))
        win.root.addWidget(check('Stick-спектр (сила осциллятора, правая ось)',self.uv_show_sticks,self.draw_uv));row=QHBoxLayout();win.root.addLayout(row);row.addWidget(button('Подобрать границы',lambda:self.draw_uv(auto=True)));row.addStretch();row.addWidget(button('Применить',self.apply_uv_settings));row.addWidget(button('Закрыть',win.close));self.sync_uv_limits();studio.root_layout(win,win.root);studio.apply(win);win.show();return win
    def uv_release(self,event):
        pan=self._uv_pan;self._uv_pan=None
        if pan is not None and event.x is not None and event.y is not None and np.hypot(event.x-pan[0],event.y-pan[1])<4:
            if self.uv_states.selected_keys():self.uv_states.clearSelection();return
            states=self.uv_active_states()
            if states and event.xdata is not None and event.inaxes in (self.uv_axes,getattr(self,'uv_stick_axes',None)):
                x=coordinates([s['energy_ev'] for s in states],'eV',self.axis_unit.get());self.uv_states.select_keys(str(int(np.argmin(abs(x-event.xdata)))))
    def close(self):
        self.win.hide()
        if self.uv_settings_window is not None and isValid(self.uv_settings_window):self.uv_settings_window.close()
    def shutdown(self):
        for panel in (self.vibronic_view,self.excited_view):
            if panel is not None:panel.shutdown()

    def uv_active_states(self):
        data = self.summary or {}
        return data.get('soc', {}).get('transitions', []) if self.uv_soc_mode.get() != 'Без SOC' else data.get('excited_states', [])

    def sync_uv_limits(self, *args):
        if self._uv_syncing or not hasattr(self, 'uv_axes'):
            return
        self._uv_syncing = True
        try:
            normalized = self.uv_y_mode.get() == NORMALIZED
            if hasattr(self, 'uv_unit_display'):
                self.uv_unit_display.set(next((k for k, v in UNITS.items() if v == self.axis_unit.get())))
            locked = (1.0, 0.0) if self.uv_invert_y.get() else (0.0, 1.0)
            if normalized and self.uv_axes.get_ylim() != locked:
                self.uv_axes.set_ylim(locked)
            self.uv_invert_x.set(bool(self.uv_axes.xaxis_inverted()))
            self.uv_invert_y.set(bool(self.uv_axes.yaxis_inverted()))
            for key, value in zip(('xmin', 'xmax', 'ymin', 'ymax'), [*sorted(self.uv_axes.get_xlim()), *sorted(self.uv_axes.get_ylim())]):
                self.spectrum_limits['uv'][key].set(f'{value:.12g}')
            for key, entry in self.uv_bound_entries.items():
                if isValid(entry):
                    entry.setEnabled(('disabled' if key.startswith('y') and normalized else 'normal') != 'disabled')
        finally:
            self._uv_syncing = False

    def apply_uv_settings(self):
        try:
            requested = {k: float(v.get().replace(',', '.')) for k, v in self.spectrum_limits['uv'].items()}
            if not np.isfinite(list(requested.values())).all() or requested['xmin'] >= requested['xmax']:
                raise ValueError('Границы X должны быть конечными и возрастать.')
            if self.uv_y_mode.get() != NORMALIZED and requested['ymin'] >= requested['ymax']:
                raise ValueError('Границы Y должны возрастать.')
            if not self.draw_uv():
                return
            self.uv_axes.set_xlim(*([requested['xmax'], requested['xmin']] if self.uv_invert_x.get() else [requested['xmin'], requested['xmax']]))
            bounds = (0, 1) if self.uv_y_mode.get() == NORMALIZED else (requested['ymin'], requested['ymax'])
            self.uv_axes.set_ylim(bounds[::-1] if self.uv_invert_y.get() else bounds)
            self.sync_uv_limits()
            self.uv_canvas.draw_idle()
        except ValueError as error:
            MessageBox.warning(self.uv_settings_window, 'Настройки УФ', str(error))

    def draw_uv(self, auto=False):
        if not self.summary or not self.summary.get('excited_states'):
            return False
        for item in self.uv_states.keys():
            self.uv_states.remove_records([item])
        for i, state in enumerate(self.uv_active_states()):
            self.uv_states.add_record(key=str(i), values=(state['index'], state['spin'], f"{state['energy_ev']:.6f}", f"{state['wavelength_nm']:.3f}", f"{state['oscillator_strength']:.7f}"))
        try:
            unit = self.axis_unit.get()
            mode = self.uv_y_mode.get()
            normalized = mode == NORMALIZED
            x, y = curve(self.uv_active_states(), float(self.width.get().replace(',', '.')), unit, normalized and self.uv_soc_mode.get() != 'Наложение')
            overlay = None
            if self.uv_soc_mode.get() == 'Наложение':
                ox, oy = curve(self.summary['excited_states'], float(self.width.get().replace(',', '.')), unit, False)
                if normalized:
                    maximum = max(float(y.max()), float(oy.max()), 1e-300)
                    y /= maximum
                    oy /= maximum
                overlay = (ox, oy)
            old = hasattr(self, 'uv_axes')
            xlim = tuple(sorted(self.uv_axes.get_xlim())) if old else None
            ylim = tuple(sorted(self.uv_axes.get_ylim())) if old else None
            if old and self._uv_render_mode == MOLAR:
                self._uv_molar_ylim = ylim
            if not old:
                from matplotlib.figure import Figure
                self.uv_figure = Figure(figsize=(8, 4))
                self.uv_axes = self.uv_figure.add_subplot(111)
                self.uv_line, = self.uv_axes.plot([], [], color='#176e79')
                self.uv_canvas = self.plot_canvas(self.uv_plot, self.uv_figure, toolbar=False, layout='constrained')
                self.uv_axes.callbacks.connect('xlim_changed', self.sync_uv_limits)
                self.uv_axes.callbacks.connect('ylim_changed', self.sync_uv_limits)
                for event, callback in [('scroll_event', self.uv_scroll), ('button_press_event', self.uv_press), ('motion_notify_event', self.uv_motion), ('button_release_event', self.uv_release)]:
                    self.uv_canvas.mpl_connect(event, callback)
            self._uv_syncing = True
            try:
                ax = self.uv_axes
                self.uv_line.set_data(x, y)
                self.uv_line.set_label('SOC' if self.uv_soc_mode.get() != 'Без SOC' else 'Spin-free')
                if not hasattr(self, 'uv_spinfree_line'):
                    self.uv_spinfree_line, = ax.plot([], [], '--', color='#bd8239', label='Spin-free')
                self.uv_spinfree_line.set_visible(overlay is not None)
                if overlay is not None:
                    self.uv_spinfree_line.set_data(*overlay)
                    ax.legend()
                elif ax.get_legend() is not None:
                    ax.get_legend().remove()
                self.uv_overlay_curve = overlay
                ax.set(xlabel=next((k for k, v in UNITS.items() if v == unit)), ylabel='Нормированная интенсивность' if normalized else 'ε, л·моль⁻¹·см⁻¹', title=f"УФ · FWHM {float(self.width.get().replace(',', '.')):g} эВ")
                if auto or not old:
                    ax.set_xlim(min(float(x.min()), float(overlay[0].min()) if overlay else float(x.min())), max(float(x.max()), float(overlay[0].max()) if overlay else float(x.max())))
                elif self._uv_render_unit != unit:
                    try:
                        ax.set_xlim(*sorted(coordinates(xlim, self._uv_render_unit, unit)))
                    except ValueError:
                        ax.set_xlim(float(x.min()), float(x.max()))
                else:
                    ax.set_xlim(xlim)
                if normalized:
                    ax.set_ylim(0, 1)
                elif old and (not auto) and (self._uv_render_mode == MOLAR):
                    ax.set_ylim(ylim)
                elif old and (not auto) and (self._uv_molar_ylim is not None):
                    ax.set_ylim(self._uv_molar_ylim)
                else:
                    ax.set_ylim(0, max(float(y.max()) * 1.05, float(overlay[1].max()) * 1.05 if overlay else 0.0, 1.0))
                ax.set_xlim(tuple(sorted(ax.get_xlim()))[::-1] if self.uv_invert_x.get() else tuple(sorted(ax.get_xlim())))
                ax.set_ylim(tuple(sorted(ax.get_ylim()))[::-1] if self.uv_invert_y.get() else tuple(sorted(ax.get_ylim())))
                self.draw_uv_sticks(unit)
                self.uv_curve = (x, y)
                self.uv_curve_unit = unit
                self.uv_y_export = 'normalized_intensity' if normalized else 'molar_extinction_L_mol-1_cm-1'
                self._uv_render_unit = unit
                self._uv_render_mode = mode
            finally:
                self._uv_syncing = False
            self.sync_uv_limits()
            self.uv_viewport()
            self.uv_canvas.draw_idle()
            return True
        except (ValueError, KeyError) as error:
            MessageBox.warning(self.win, 'УФ-спектр', str(error))
            return False

    def uv_state_selected(self, event=None):
        choice = self.uv_states.selected_keys()
        if not choice or not hasattr(self, 'uv_axes'):
            return
        if int(choice[0]) >= len(self.uv_active_states()):
            return
        state = self.uv_active_states()[int(choice[0])]
        x = float(coordinates([state['energy_ev']], 'eV', self.axis_unit.get())[0])
        marker = getattr(self, 'uv_state_marker', None)
        if marker is None or marker.axes is not self.uv_axes:
            self.uv_state_marker = self.uv_axes.axvline(x, color='#c95f48', alpha=0.7)
        else:
            marker.set_xdata([x, x])
        components = [r for r in self.summary.get('soc', {}).get('state_components', []) if r['state'] == state['index']] if state['spin'] == 'soc' else []
        self.uv_state_info.set(' · '.join((f"{r['weight'] * 100:.2f}% {('S' if r['spin'] == 0 else 'T')}{r['spin_free_root']} (Ms={r['ms']:g})" for r in sorted(components, key=lambda r: r['weight'], reverse=True)[:8])) if components else 'Состав не напечатан ORCA.' if state['spin'] == 'soc' else 'Spin-free ' + state['spin'])
        self.uv_canvas.draw_idle()

    def draw_uv_sticks(self, unit):
        if not self.uv_show_sticks.get():
            if hasattr(self, 'uv_stick_axes'):
                self.uv_stick_axes.remove()
                del self.uv_stick_axes
                del self.uv_stick_lines
            return
        states = [s for s in self.uv_active_states() if s['spin'] in ('singlet', 'soc')]
        x = coordinates([s['energy_ev'] for s in states], 'eV', unit)
        f = np.array([s['oscillator_strength'] for s in states])
        if not hasattr(self, 'uv_stick_axes'):
            self.uv_stick_axes = self.uv_axes.twinx()
            self.uv_stick_lines = self.uv_stick_axes.vlines([], [], [], color='#bc8b27', alpha=0.8, linewidth=1.1)
        self.uv_stick_lines.set_segments([[(xi, 0), (xi, fi)] for xi, fi in zip(x, f)])
        maximum = max(float(f.max()) * 1.1, 1e-06) if len(f) else 1.0
        self.uv_stick_axes.set_ylim((maximum, 0) if self.uv_invert_y.get() else (0, maximum))
        self.uv_stick_axes.set_ylabel('Сила осциллятора f', color='#92670e')
        self.uv_stick_axes.tick_params(axis='y', colors='#92670e')

    def uv_scroll(self, event):
        if event.inaxes not in (self.uv_axes, getattr(self, 'uv_stick_axes', None)) or event.xdata is None or event.ydata is None:
            return
        ax = self.uv_axes
        factor = 0.8 ** float(event.step)
        x, y = ax.transData.inverted().transform((event.x, event.y)) if hasattr(event, 'x') else (event.xdata, event.ydata)
        ax.set_xlim(*[x + (value - x) * factor for value in ax.get_xlim()])
        if self.uv_y_mode.get() != NORMALIZED:
            ax.set_ylim(*[y + (value - y) * factor for value in ax.get_ylim()])
        self.uv_canvas.draw_idle()

    def uv_press(self, event):
        if event.inaxes not in (self.uv_axes, getattr(self, 'uv_stick_axes', None)) or event.button != 1:
            return
        if event.dblclick:
            self.draw_uv(auto=True)
            return
        self._uv_pan = (event.x, event.y, self.uv_axes.get_xlim(), self.uv_axes.get_ylim())

    def uv_motion(self, event):
        if self._uv_pan is None or event.x is None or event.y is None:
            return
        x, y, xlim, ylim = self._uv_pan
        box = self.uv_axes.bbox
        dx = (event.x - x) / max(box.width, 1) * (xlim[1] - xlim[0])
        dy = (event.y - y) / max(box.height, 1) * (ylim[1] - ylim[0])
        self.uv_axes.set_xlim(xlim[0] - dx, xlim[1] - dx)
        if self.uv_y_mode.get() != NORMALIZED:
            self.uv_axes.set_ylim(ylim[0] - dy, ylim[1] - dy)
        self.uv_canvas.draw_idle()
