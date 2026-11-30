"""Native Qt 1D/2D plotting; numerical normalization is unchanged."""
import numpy as np
from matplotlib.figure import Figure
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog,QVBoxLayout,QFormLayout,QHBoxLayout,QLabel,QComboBox,QLineEdit,QCheckBox,QPushButton
from shiboken6 import isValid
from .plots import ScientificCanvas
from .qt_state import fields
from .selection_controls import bind_options
from fglab_core.density_properties import FIELDS
from fglab_core.density_plot_scale import DEFAULT,limits,number
def style(owner):
    if not hasattr(owner, 'plot_options'):
        owner.plot_options = DEFAULT.copy()
    owner.plot_options = {**DEFAULT, **owner.plot_options}
    return owner.plot_options

def draw(owner):
    from matplotlib.colors import Normalize, LogNorm, SymLogNorm, TwoSlopeNorm, LinearSegmentedColormap
    if not owner.summary or owner.summary['mode'] not in ('line', 'plane'):
        return
    if not hasattr(owner, 'figure'):
        owner.figure = Figure(figsize=(6, 5), facecolor='white', layout='constrained')
        owner.canvas = ScientificCanvas(owner.figure, owner.plot_page)
        owner.plot_page.layout().addWidget(owner.canvas)
    o = style(owner)
    owner.figure._fglab_result_folder=getattr(owner,'folder',None)
    owner.figure.clear()
    ax = owner.figure.add_subplot(111)
    p = owner.packet
    s = owner.summary
    field = s['field']
    overlay = s.get('overlay')
    label = FIELDS[field][0] + ' [' + FIELDS[field][1] + ']'
    if s['mode'] == 'line':
        ax.plot(p['distance_a'], p['values'], color='#176e79')
        ax.set_xlabel('Расстояние от A, Å')
        ax.set_ylabel(label)
        if overlay:
            second = ax.twinx()
            second.plot(p['distance_a'], p['mapped'], color='#b65c24')
            second.set_ylabel(FIELDS[overlay][0] + ' [' + FIELDS[overlay][1] + ']')
    else:
        x = p['axis_a']
        value = p['mapped'] if overlay else p['values']
        key = overlay or field
        valid = np.asarray(value)[np.isfinite(value)]
        lo, hi = limits(value, p, s) if o['auto_peaks'] else (float(valid.min()), float(valid.max())) if len(valid) else (0.0, 1.0)
        signed = key in ('signed', 'esp', 'spin', 'laplacian', 'lagrangian', 'kinetic_k', 'orbital', 'deformation') or key.startswith('fukui_')
        if signed:
            hi = max(abs(lo), abs(hi), 1e-12)
            lo = -hi
        elif key in ('elf', 'lol', 'dori'):
            lo, hi = (0.0, 1.0)
        lo = number(o, 'vmin', lo)
        hi = number(o, 'vmax', hi)
        if hi <= lo:
            hi = lo + max(abs(lo) * 0.01, 1e-12)
        cmap = LinearSegmentedColormap.from_list('NCI', ['#124acb', '#31c559', '#dc2929']) if key == 'signed' else 'coolwarm' if signed else 'viridis'
        if o['color_scale'] == 'log':
            positive = valid[valid > 0]
            lo = max(lo, float(np.percentile(positive, 1)) if len(positive) else 1e-12)
            hi = max(hi, lo * 1.01)
            norm = LogNorm(lo, hi)
        elif o['color_scale'] == 'symlog':
            norm = SymLogNorm(max(abs(lo), abs(hi)) * 0.001, vmin=lo, vmax=hi)
        elif signed and lo < 0 < hi:
            norm = TwoSlopeNorm(0, lo, hi)
        else:
            norm = Normalize(lo, hi)
        data = np.ma.masked_invalid(value.T)
        if o['kind'] in ('Изолинии', 'Залитые изолинии'):
            count = max(2, min(100, int(number(o, 'levels', 16))))
            levels = np.geomspace(lo, hi, count) if o['color_scale'] == 'log' else np.linspace(lo, hi, count)
            image = ax.contour(x, x, data, levels=levels, cmap=cmap, norm=norm, linewidths=0.85)
            ax.clabel(image, inline=True, fontsize=8)
            if o['kind'] == 'Залитые изолинии':
                image = ax.contourf(x, x, data, levels=levels, cmap=cmap, norm=norm, extend='both')
        else:
            image = ax.pcolormesh(x, x, data, shading='auto', cmap=cmap, norm=norm)
        owner.figure.colorbar(image, ax=ax, label=FIELDS[key][0] + ' [' + FIELDS[key][1] + ']', pad=0.035)
        if overlay and np.isfinite(p['values']).any() and (np.nanmax(p['values']) > np.nanmin(p['values'])):
            ax.contour(x, x, np.ma.masked_invalid(p['values'].T), colors='#29414a', linewidths=0.6)
        if o.get('gradient', 'Нет') != 'Нет':
            if 'density_gradient' not in p:
                ax.text(0.02, 0.98, 'Для градиента ρ пересчитайте 2D с сохранением градиента.', transform=ax.transAxes, va='top', fontsize=9, bbox={'facecolor': 'white', 'alpha': 0.85, 'edgecolor': 'none'})
            else:
                grad = np.asarray(p['density_gradient'])
                gx = grad[:, :, 0].T
                gy = grad[:, :, 1].T
                if o['gradient'] == 'Линии градиента':
                    ax.streamplot(x, x, np.ma.masked_invalid(gx), np.ma.masked_invalid(gy), color='#25313f', density=1.15, linewidth=0.65, arrowsize=0.7)
                else:
                    step = max(1, int(number(o, 'vector_step', 7)))
                    xx, yy = np.meshgrid(x, x)
                    magnitude = np.hypot(gx, gy)
                    ux = np.divide(gx, magnitude, out=np.zeros_like(gx), where=magnitude > 1e-30)
                    uy = np.divide(gy, magnitude, out=np.zeros_like(gy), where=magnitude > 1e-30)
                    ax.quiver(xx[::step, ::step], yy[::step, ::step], ux[::step, ::step], uy[::step, ::step], color='#25313f', pivot='mid', width=0.0025, scale=max(12, len(x) / step * 1.5))
        if o.get('atoms', True):
            atoms = np.asarray(s['geometry_a']) - p['origin_a']
            normal = np.cross(p['u'], p['v'])
            uv = np.column_stack((atoms @ p['u'], atoms @ p['v']))
            for i, ((u0, v0), z, e) in enumerate(zip(uv, atoms @ normal, s['elements'])):
                if abs(z) < 0.35 and x[0] <= u0 <= x[-1] and (x[0] <= v0 <= x[-1]):
                    ax.plot(u0, v0, 'o', ms=3, mfc='white', mec='#25313f')
                    ax.annotate(e + str(i + 1), (u0, v0), xytext=(4, 4), textcoords='offset points', fontsize=8, color='#25313f')
        ax.set_aspect('equal', adjustable='box', anchor='C')
        ax.set_xlim(x[0], x[-1])
        ax.set_ylim(x[0], x[-1])
        ax.set_xlabel('u, Å')
        ax.set_ylabel('v, Å')
    ax.set_xscale(o['xscale'])
    ax.set_yscale(o['yscale'])
    for axis in ('x', 'y'):
        old = getattr(ax, 'get_' + axis + 'lim')()
        low = number(o, axis + 'min', old[0])
        high = number(o, axis + 'max', old[1])
        if low < high and (o[axis + 'scale'] != 'log' or low > 0):
            getattr(ax, 'set_' + axis + 'lim')(low, high)
    owner.plot_axis = ax
    owner.canvas.draw_idle()

def settings_window(owner):
    existing=getattr(owner,'plot_settings_window',None)
    if existing is not None and isValid(existing):existing.show();existing.raise_();return existing
    win=QDialog(owner);win.setWindowTitle('Отображение 1D / 2D');owner.plot_settings_window=win;col=QVBoxLayout(win);form=QFormLayout();col.addLayout(form);opts=style(owner);variables=fields(dict(opts),win);timer=QTimer(win);timer.setSingleShot(True);timer.setInterval(130);timer.timeout.connect(lambda:draw(owner))
    def update(*unused):opts.update({key:value.get() for key,value in variables.items()});timer.start()
    for title,key,choices in [('Тип 2D','kind',['Карта','Изолинии','Залитые изолинии']),('Градиент ρ SCF','gradient',['Нет','Векторы направления','Линии градиента']),('Ось X','xscale',['linear','log','symlog']),('Ось Y','yscale',['linear','log','symlog']),('Цветовая шкала','color_scale',['linear','log','symlog'])]:form.addRow(title,bind_options(QComboBox(),variables[key],choices))
    for title,keys in [('Границы X',('xmin','xmax')),('Границы Y',('ymin','ymax')),('Цвет: минимум / максимум',('vmin','vmax'))]:
        row=QHBoxLayout()
        for key in keys:edit=QLineEdit(str(variables[key].get()));edit.setFixedWidth(100);edit.textEdited.connect(variables[key].set);variables[key].changed.connect(edit.setText);row.addWidget(edit)
        form.addRow(title,row)
    for title,key in [('Число изолиний','levels'),('Шаг стрелок по сетке','vector_step')]:edit=QLineEdit(str(variables[key].get()));edit.textEdited.connect(variables[key].set);variables[key].changed.connect(edit.setText);form.addRow(title,edit)
    for title,key in [('Автомасштаб без ядерных пиков','auto_peaks'),('Атомы вблизи плоскости','atoms')]:check=QCheckBox(title);check.setChecked(bool(variables[key].get()));check.toggled.connect(variables[key].set);variables[key].changed.connect(check.setChecked);col.addWidget(check)
    row=QHBoxLayout();col.addLayout(row);reset=QPushButton('Автомасштаб');close=QPushButton('Закрыть');close.clicked.connect(win.close);row.addWidget(reset);row.addStretch();row.addWidget(close)
    def defaults():
        for key,value in DEFAULT.items():variables[key].set(value)
    reset.clicked.connect(defaults)
    for value in variables.values():value.changed.connect(update)
    win.finished.connect(timer.stop);win.plot_vars=variables;owner.open_dialog(win);return win
