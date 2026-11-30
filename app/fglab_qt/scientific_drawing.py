"""Native Qt drawing options for scientific scenes; one renderer, no UI adapter."""
import numpy as np
from copy import deepcopy
from PySide6.QtCore import Qt,QTimer
from .color_picker import ColorPicker as QColorDialog
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QWidget,QTabWidget,QLabel,QCheckBox,QComboBox,QDoubleSpinBox,QSpinBox,QPushButton,QSlider,QScrollArea,QLineEdit,QAbstractSpinBox)
from PySide6.QtGui import QColor
from shiboken6 import isValid
from fglab_core.molecular_style import MODES
from fglab_core.scalar_colors import rgba
from fglab_core.surface_colors import COLORS as ISOSURFACE_COLORS
from fglab_core.surface_diffusion import smooth
from .message_boxes import MessageBox
from . import compact_dialog as compact

def apply_style(owner):
    scene=getattr(owner,'scene',None)
    if scene is not None:
        scene.molecule_style=owner.molecule_style;scene.atom_scale=owner.atom_scale;scene.hide_hydrogens=owner.hide_hydrogens
    owner.refresh_appearance()

def apply_surface(owner):
    from matplotlib.colors import to_rgba
    style = 'wireframe' if owner.surface_display == 'wireframe' else 'solid'
    alpha = owner.surface_alpha if owner.surface_display == 'transparent' else 1.0
    import weakref
    source = owner.iso[:2] if owner.iso is not None else owner.colored_surface
    if source is None:
        return
    scene = getattr(owner, 'scene', None)
    token = (style, float(alpha), tuple(sorted(ISOSURFACE_COLORS.items())), id(scene))
    arrays = (*source, getattr(owner, 'surface_normals', None))
    cached = getattr(owner, '_surface_style_cache', None)
    if cached and cached[0] == token and all((ref is None and a is None or (ref is not None and ref() is a) for ref, a in zip(cached[1], arrays))):
        return
    if owner.iso is not None:
        pos, neg, _ = owner.iso
        tri = np.concatenate([pos, neg])
        colors = np.array([to_rgba(ISOSURFACE_COLORS['positive'], alpha)] * len(pos) + [to_rgba(ISOSURFACE_COLORS['negative'], alpha)] * len(neg)).reshape(-1, 4)
        colors = np.repeat(colors[:, None, :], 3, axis=1)
    elif owner.colored_surface is not None:
        tri, colors = owner.colored_surface
        colors = colors.copy()
        colors[..., 3] = alpha
        owner.colored_surface = (tri, colors)
    else:
        return
    owner.surface_style = style
    owner.scene.set_colored_surface(tri,colors,getattr(owner,'surface_normals',None),style)

    def reference(a):
        try:
            return weakref.ref(a)
        except TypeError:
            return None
    current = owner.iso[:2] if owner.iso is not None else owner.colored_surface
    owner._surface_style_cache = (token, tuple((reference(a) if a is not None else None for a in (*current, getattr(owner, 'surface_normals', None)))))
    owner.redraw()

def page(book,title,grouped=True):
    widget=compact.group(title) if grouped else QWidget()
    if not grouped:widget.setObjectName('compactPage');layout=QVBoxLayout(widget);layout.setContentsMargins(0,0,0,0);layout.setSpacing(10)
    book.addTab(widget,title);widget._drawing_dialog=book.window();return widget

def number(low,high,value,decimals=3):
    w=QDoubleSpinBox();w.setDecimals(decimals);w.setRange(low,high);w.setValue(float(value));return w

class DrawingDialog(QDialog):
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.setWindowTitle('Настройки отрисовки');self._commits=[];self._validators=[];self._resetters=[];self._scene_token=self.context();self._sections=[]
        root,column=compact.body(self);self.book=compact.SectionBook();column.addLayout(self.book.choose_row());column.addWidget(self.book);owner.drawing_book=self.book
        body=page(self.book,'Молекула');self.section_start(body);form=compact.form();body.layout().addLayout(form);hydrogens=QCheckBox('Скрыть водороды');hydrogens.setChecked(owner.hide_hydrogens)
        modes=QComboBox()
        for title,key in MODES.items():modes.addItem(compact.MOLECULE_MODES.get(key,title),key)
        modes.setCurrentIndex(modes.findData(owner.molecule_style));form.addRow('Представление',modes);scale=number(.05,5,owner.atom_scale);form.addRow('Радиусы атомов ×',scale);scale.setEnabled(owner.molecule_style=='ball_stick')
        checks=QHBoxLayout();checks.addWidget(hydrogens);numbers=QCheckBox('Номера атомов');numbering=getattr(owner,'numbering',False);numbers.setChecked(bool(numbering.get() if hasattr(numbering,'get') else numbering));checks.addWidget(numbers);body.layout().addLayout(checks)
        def appearance():
            owner.hide_hydrogens=hydrogens.isChecked();owner.molecule_style=modes.currentData();owner.atom_scale=scale.value();scale.setEnabled(owner.molecule_style=='ball_stick');apply_style(owner)
            if hasattr(numbering,'set'):numbering.set(numbers.isChecked())
            else:owner.numbering=numbers.isChecked()
            target=getattr(owner,'view',None)
            if target is not None and hasattr(target,'set_numbering'):target.set_numbering(numbers.isChecked())
            elif hasattr(owner,'redraw'):owner.redraw()
        self._commits.append(appearance);modes.currentIndexChanged.connect(lambda:scale.setEnabled(modes.currentData()=='ball_stick'));owner.hydrogens_control=hydrogens
        if owner.potential_provider:
            body=page(self.book,getattr(owner,'surface_context_label','Потенциал'));self.section_start(body);owner.potential_provider(body)
        elif owner.drawing_extras and owner.hirshfeld_active:
            body=page(self.book,'Хиршфельд');self.section_start(body);owner.drawing_extras(body)
        elif owner.iso is not None or owner.colored_surface is not None:self.surface_page()
        if owner.network_layer is not None:self.network_page()
        if owner.crystal_provider:
            body=page(self.book,'Кристалл');self.section_start(body);owner.crystal_provider(body)
        self.finish_sections()
        self.message=QLabel();self.message.setProperty('compactError',True);self.message.setWordWrap(True);self.message.hide();column.addWidget(self.message)
        self.apply_button,self.cancel_button=compact.footer(self,root,apply=self.apply,reset=self.reset,apply_text='Готово')
        self.cancel_button.hide()
        self.live_timer=QTimer(self);self.live_timer.setSingleShot(True);self.live_timer.setInterval(35);self.live_timer.timeout.connect(self.commit)
        for control in self.findChildren(QWidget):
            if control is self.book.selector:continue
            page_number=next((i for i,(body,*_) in enumerate(self._sections) if body is not None and body.isAncestorOf(control)),None)
            if page_number is not None:
                signal=(control.currentIndexChanged if isinstance(control,QComboBox) else control.toggled if isinstance(control,QCheckBox) else control.valueChanged if isinstance(control,(QDoubleSpinBox,QSpinBox,QSlider)) else control.editingFinished if isinstance(control,QLineEdit) and not isinstance(control.parentWidget(),QAbstractSpinBox) else None)
                if signal is not None:signal.connect(lambda *_,i=page_number:self.schedule(i))
            if isinstance(control,QComboBox):
                value=control.currentIndex();self._resetters.append(lambda c=control,v=value:c.setCurrentIndex(v))
            elif isinstance(control,QCheckBox):
                value=control.isChecked();self._resetters.append(lambda c=control,v=value:c.setChecked(v))
            elif isinstance(control,(QDoubleSpinBox,QSpinBox,QSlider)):
                value=control.value();self._resetters.append(lambda c=control,v=value:c.setValue(v))
            elif isinstance(control,QLineEdit) and not isinstance(control.parentWidget(),QAbstractSpinBox):
                value=control.text();self._resetters.append(lambda c=control,v=value:c.setText(v))
        self.book.currentChanged.connect(lambda:compact.fit(self,460));compact.fit(self,460)

    def section_start(self,body):
        self._sections.append((body,len(self._commits),len(self._validators)))
    def finish_sections(self):
        self._sections.append((None,len(self._commits),len(self._validators)))
        self._dirty=set()
    def schedule(self,i):
        self._dirty.add(i);self.live_timer.start()
    def context(self):
        owner=self.owner
        return (getattr(getattr(getattr(owner,'app',None),'store',None),'identity',None),
                id(getattr(owner,'scene',None)),id(getattr(owner,'molecule',None)),
                id(getattr(owner,'surface_scalar',None)),
                None if getattr(owner,'base_revision',None)==getattr(getattr(owner,'view',None),'scene_revision',None) else getattr(owner.view,'scene_revision',None))

    def reset(self):
        for reset in self._resetters:reset()
        self.message.hide()
        self._dirty.update(range(len(self._sections)-1));self.commit()

    def commit(self):
        try:
            if self.context()!=self._scene_token:raise ValueError('Сцена изменена; откройте настройки заново.')
            self.live_timer.stop()
            dirty=sorted(self._dirty)
            for i in dirty:
                _,_,vs=self._sections[i];_,_,ve=self._sections[i+1]
                for validate in self._validators[vs:ve]:validate()
            for i in dirty:
                _,start,_=self._sections[i];_,stop,_=self._sections[i+1]
                for apply in self._commits[start:stop]:apply()
                self._dirty.discard(i)
                self._scene_token=self.context()
            self._scene_token=self.context();self.message.hide();return True
        except (ValueError,MemoryError) as error:
            self.message.setText(str(error));self.message.show();return False

    def apply(self):
        if self.commit():self.accept()
    def reject(self):
        if self.live_timer.isActive():self.commit()
        super().reject()
    def surface_page(self):
        owner=self.owner;body=page(self.book,'Изоповерхность',False);self.section_start(body);surface_box=compact.group('Поверхность');body.layout().addWidget(surface_box);form=compact.form();surface_box.layout().addLayout(form);display=QComboBox()
        for title,key in [('Непрозрачная','opaque'),('Прозрачная','transparent'),('Сетка','wireframe')]:display.addItem(title,key)
        display.setCurrentIndex(display.findData(owner.surface_display));form.addRow('Представление',display);alpha=QSlider(Qt.Orientation.Horizontal);alpha.setRange(5,100);alpha.setValue(round(owner.surface_alpha*100));alpha.setEnabled(display.currentData()=='transparent');opacity=QHBoxLayout();opacity.addWidget(alpha,1);alpha_label=QLabel(f'{alpha.value()}%');alpha_label.setFixedWidth(32);opacity.addWidget(alpha_label);form.addRow('Непрозрачность',opacity)
        def surface():
            owner.surface_display=display.currentData();owner.surface_alpha=alpha.value()/100;alpha.setEnabled(display.currentData()=='transparent');apply_surface(owner)
        display.currentIndexChanged.connect(lambda:alpha.setEnabled(display.currentData()=='transparent'));alpha.valueChanged.connect(lambda v:alpha_label.setText(f'{v}%'));self._commits.append(surface)
        layer=getattr(owner,'surface_scalar',None)
        if layer:
            draft=deepcopy(layer['style']);opening=deepcopy(draft);self._resetters.append(lambda:(draft.clear(),draft.update(deepcopy(opening))))
            scale_box=compact.group('Цветовая шкала');body.layout().addWidget(scale_box);colors=QHBoxLayout();limits=QHBoxLayout();scale_box.layout().addLayout(colors);scale_box.layout().addLayout(limits);entries={}
            def redraw():
                if owner.surface_scalar is not layer:return
                layer['style'].update(draft);values=smooth(layer['triangles'],layer['values'],layer['style'].get('smoothing_a',0));opacity=owner.surface_alpha if owner.surface_display=='transparent' else 1.
                owner.set_colored_surface(layer['triangles'],rgba(values,layer['style'],opacity),layer['normals'],style='wireframe' if owner.surface_display=='wireframe' else 'solid');owner.surface_scalar=layer
                if layer.get('save_style'):layer['save_style'](layer['style'])
            for key,bound in [('negative','minimum'),('positive','maximum')]:
                button=QPushButton(str(draft[key]).upper());button.setStyleSheet('border-bottom:4px solid '+draft[key]+';');button.setToolTip('Выберите цвет соответствующего края шкалы.');colors.addWidget(button)
                self._resetters.append(lambda b=button,k=key:(b.setText(opening[k].upper()),b.setStyleSheet('border-bottom:4px solid '+opening[k]+';')))
                def choose(checked=False,k=key,b=button):
                    color=QColorDialog.getColor(QColor(draft[k]),self,'Цвет поверхности')
                    if color.isValid():draft[k]=color.name();b.setText(color.name().upper());b.setStyleSheet('border-bottom:4px solid '+color.name()+';');self.schedule(next(i for i,(w,*_) in enumerate(self._sections) if w is body))
                button.clicked.connect(choose);entry=number(-1e12 if bound=='minimum' else 0,0 if bound=='minimum' else 1e12,layer['style'][bound],6);limit_column=QVBoxLayout();limit_column.setSpacing(4);label=QLabel('Минимум, а. е.' if bound=='minimum' else 'Максимум, а. е.');label.setProperty('compactMuted',True);limit_column.addWidget(label);limit_column.addWidget(entry);limits.addLayout(limit_column);entries[bound]=entry
            message=QLabel();message.setProperty('compactError',True);message.hide();scale_box.layout().addWidget(message)
            def limit_changed():
                low,high=(entries[k].value() for k in ('minimum','maximum'))
                message.setText('Минимум должен быть меньше максимума.' if low>=high else '');message.setVisible(low>=high)
            def valid_limits():
                low,high=(entries[k].value() for k in ('minimum','maximum'))
                if low>=high:raise ValueError('Минимум шкалы должен быть меньше максимума.')
            self._validators.append(valid_limits)
            def apply_limits():
                draft.update(minimum=entries['minimum'].value(),maximum=entries['maximum'].value())
            self._commits.append(apply_limits)
            for entry in entries.values():entry.valueChanged.connect(limit_changed)
            owner.surface_scalar_limits=entries
        else:redraw=None
        if layer or owner.colored_surface is not None:
            diffusion=number(0,2,layer['style'].get('smoothing_a',0) if layer else 0,2);diffusion.setSingleStep(.02)
            diffusion_form=compact.form() if layer else form
            if layer:scale_box.layout().addLayout(diffusion_form)
            diffusion_form.addRow('Сглаживание, Å',diffusion)
            initial=None if layer else (owner.colored_surface[0],owner.colored_surface[1],owner.surface_normals)
            def diffuse(value):
                if layer:draft['smoothing_a']=value;redraw()
                elif initial is not None:
                    tri,color,normals=initial;color=np.repeat(color[:,None,:],3,axis=1) if color.ndim==2 else color.copy();color[...,:3]=smooth(tri,color[...,:3],value);owner.set_colored_surface(tri+owner.origin,color,normals,style=owner.surface_style)
            self._commits.append(lambda:diffuse(diffusion.value()));owner.surface_smoothing_control=diffusion
        if owner.iso_provider:
            value,callback=owner.iso_provider;row=QHBoxLayout();entry=number(-1e6,1e6,value.get(),6);button=QPushButton('Перестроить');row.addWidget(entry,1);row.addWidget(button);form.addRow('Изозначение, а. е.',row)
            def rebuild():
                value.set(entry.value());callback()
            def rebuild_changed():
                if entry.value()!=value.get():rebuild()
            self._commits.append(rebuild_changed)
            def explicit_rebuild():
                changed=entry.value()!=value.get()
                if self.commit():
                    if not changed:rebuild()
                    self._scene_token=self.context()
            button.clicked.connect(explicit_rebuild)
    def network_page(self):
        from fglab_core.energy_exports import COMPONENTS
        from fglab_core.view_layers import sync_layers
        owner=self.owner;body=page(self.book,'Сетка взаимодействий');self.section_start(body);form=compact.form();body.layout().addLayout(form);factor=number(.1,25,owner.network_radius_scale,2);factor.setToolTip('Радиус цилиндра равен 0,01 × |E, кДж/моль| × множитель, Å.');component=QComboBox()
        for title,key in {**COMPONENTS,'Все компоненты':'all'}.items():component.addItem(title,key)
        component.setCurrentIndex(component.findData(owner.network_component));form.addRow('Компонента',component);form.addRow('Радиусы цилиндров ×',factor)
        def selected():owner.network_component=component.currentData();owner.network_radius_scale=factor.value();sync_layers(owner)
        self._commits.append(selected)
        for title,callback in [('Таблица энергий…',owner.network_information_provider),('Рассчитать сетку…',owner.network_parameters_provider)]:
            if callback:
                button=QPushButton(title);button.clicked.connect(callback);body.layout().addWidget(button)
        owner.network_radius_control=factor;owner.network_component_choice=component

def crystal_controls(owner,body):
    from fglab_core.crystal import independent_instances
    crystal,index=owner.crystal_context;representatives=independent_instances(crystal);settings=owner.crystal_scope;form=compact.form();body.layout().addLayout(form);scope=QComboBox()
    for title,key in [('Одна молекула','molecule'),('Элементарные ячейки','cells'),('Молекулы в радиусе','radius')]:scope.addItem(title,key)
    scope.setCurrentIndex(scope.findData(settings['scope']));form.addRow('Область',scope);molecule=QComboBox()
    for i in range(len(representatives)):molecule.addItem(str(i+1),representatives[i])
    molecule.setCurrentIndex(next((i for i,r in enumerate(representatives) if crystal.instances[r].species==crystal.instances[index].species),0));form.addRow('Молекула',molecule);repeats=[];row=QHBoxLayout()
    for title,value in zip('abc',settings['repeats']):
        row.addWidget(QLabel(title));entry=QSpinBox();entry.setRange(1,100000);entry.setValue(value);row.addWidget(entry);repeats.append(entry)
    form.addRow('Повторы ячеек',row);radius=number(.001,1e6,settings['radius']);form.addRow('Радиус, Å',radius);criterion=QComboBox()
    for title,key in [('Центры масс','com'),('Атомы от центра молекулы','atom'),('Минимальный атомный контакт','contact')]:criterion.addItem(title,key)
    criterion.setCurrentIndex(criterion.findData(settings.get('radius_mode','com')));form.addRow('Критерий',criterion)
    def state():
        radius.setEnabled(scope.currentData()=='radius');criterion.setEnabled(scope.currentData()=='radius')
        for entry in repeats:entry.setEnabled(scope.currentData()=='cells')
    scope.currentIndexChanged.connect(state);state();axes=QCheckBox('Кристаллические оси a, b, c');axes.setChecked(owner.show_crystal_axes);form.addRow(axes)
    def apply():
        if owner.crystal_context is None or owner.crystal_context[0] is not crystal:raise ValueError('Кристалл изменился; откройте настройки заново.')
        from fglab_core.view_layers import sync_layers
        owner.show_crystal_axes=axes.isChecked();owner.apply_crystal_scope(molecule.currentData(),scope.currentData(),[v.value() for v in repeats],radius.value(),radius_mode=criterion.currentData());sync_layers(owner)
        if axes.isChecked():owner.fit_view()
    dialog=getattr(body,'_drawing_dialog',None)
    if isinstance(dialog,DrawingDialog):dialog._commits.append(apply)
    else:
        button=QPushButton('Показать');button.clicked.connect(apply);form.addRow(button)
    owner.crystal_controls={'representatives':representatives,'number':molecule,'scope':scope,'radius':radius,'repeats':repeats,'radius_mode':criterion,'axes':axes}

def show_drawing(owner):
    signature=(bool(owner.potential_provider),bool(owner.hirshfeld_active),bool(owner.iso is not None or owner.colored_surface is not None),bool(owner.crystal_provider),owner.network_layer is not None)
    old=getattr(owner,'drawing_window',None)
    if old is not None and isValid(old):
        if getattr(owner,'drawing_signature',None)==signature:old.show();old.raise_();return old
        old.close();old.deleteLater()
    owner.drawing_signature=signature;window=DrawingDialog(owner);owner.drawing_window=window
    def finished(*unused):
        if getattr(owner,'drawing_window',None) is window:owner.drawing_window=None;owner.drawing_book=None
        window.deleteLater()
    window.finished.connect(finished);window.show();return window
