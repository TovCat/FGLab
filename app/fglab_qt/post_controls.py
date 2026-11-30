"""Recipe controls and live sampling layers for the native preview."""
import numpy as np
from .auxiliary_dialog import present
from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import (QSizePolicy,QWidget,QVBoxLayout,QLabel,QComboBox,QLineEdit,QCheckBox,
    QStackedWidget,QTabWidget,QDialog,QScrollArea,QGroupBox,QToolButton,QGridLayout)
from .qt_state import field
from .selection_controls import bind_options
from .record_table import RecordTable
from .molecule_preview import MoleculePreview
from .post_state import DOMAINS, DOMAIN_ALIASES, SCALARS, SIGNED, sample_geometry, tool_for
from .post_studio import Stage, section, row, column, button, caption
from fglab_core.density_properties import FIELDS
from fglab_core.population_matrix import LABELS

class FitStack(QStackedWidget):
    """Qt's ordinary stack takes the height of the largest hidden recipe."""
    def sizeHint(self):return self.currentWidget().sizeHint() if self.currentWidget() else super().sizeHint()
    def minimumSizeHint(self):return self.currentWidget().minimumSizeHint() if self.currentWidget() else super().minimumSizeHint()

class PostControls:
    def build_controls(self):
        self.stage=Stage(self);self.root.addWidget(self.stage,1);self.rail=self.stage.rail
        self.center_col=column(self.stage.center,spacing=6)
        recipe=self.stage.recipe;right=column(recipe,spacing=0)
        head=QWidget();head.setObjectName('postRecipeHead');headrow=row(head);headrow.setContentsMargins(10,10,10,8)
        titles=QWidget();title_col=column(titles,spacing=2)
        self.recipe_title=caption('','title');title_col.addWidget(self.recipe_title)
        self.recipe_scope=caption('','subtle');title_col.addWidget(self.recipe_scope)
        headrow.addWidget(titles,1)
        reset=button('↺',self.reset_recipe);reset.setToolTip('Сбросить параметры');reset.setAccessibleName('Сбросить параметры');headrow.addWidget(reset)
        right.addWidget(head)
        self.recipe_scroll=QScrollArea();self.recipe_scroll.setObjectName('postRecipeScroll');self.recipe_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.recipe_scroll.setWidgetResizable(True);self.recipe_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.left=QWidget();self.left.setObjectName('postRecipeBody');self.left_col=column(self.left,(8,0,8,6),7)
        self.recipe_scroll.setWidget(self.left);right.addWidget(self.recipe_scroll,1)
        footer=QWidget();footer.setObjectName('postRecipeFooter');actions=column(footer,(10,7,10,9),5)
        self.gate_label=caption('','subtle');actions.addWidget(self.gate_label)
        self.build_button=button('Рассчитать',self.start);actions.addWidget(self.build_button)
        right.addWidget(footer)

        self.render_mode=field('Линия',self);self.plane_orientation=field('По трём точкам',self)
        self.unit=field('',self);self._sampling_preview=False;self._preview_after=None
        self.choose,choose=section('Свойство');self.left_col.addWidget(self.choose)
        self.field_heading=choose.itemAt(0).widget()
        self.field_choice=QComboBox();self.field_choice.activated.connect(lambda:self.set_property(self.field_choice.currentData()))
        choose.addWidget(self.field_choice)
        self.unit_label=caption('','subtle');self.unit.changed.connect(self.unit_label.setText);choose.addWidget(self.unit_label)
        self.sub_choice=QComboBox();self.sub_choice.activated.connect(lambda:self.submode_changed(self.sub_choice.currentData()))
        choose.addWidget(self.sub_choice)
        self.sub_segments=QWidget();group=row(self.sub_segments,3)
        self.sub_buttons=[]
        for i in range(2):
            b=button('',lambda i=i:self.submode_changed(self.sub_choice.itemData(i)));b.setCheckable(True);group.addWidget(b,1);self.sub_buttons.append(b)
        choose.addWidget(self.sub_segments)
        self.orbital_row=QWidget();orb=row(self.orbital_row);orb.addWidget(caption('МО №'))
        index=QLineEdit(self.values['orbital_index'].get());index.setFixedWidth(64);index.textEdited.connect(self.values['orbital_index'].set)
        self.values['orbital_index'].changed.connect(index.setText);orb.addWidget(index)
        orb.addWidget(bind_options(QComboBox(),self.values['spin'],['alpha','beta']),1);choose.addWidget(self.orbital_row)
        self.domain_card,body=section('Область расчёта');self.left_col.addWidget(self.domain_card)
        self.mode_choice=bind_options(QComboBox(),self.render_mode,list(DOMAINS),self.domain_changed);body.addWidget(self.mode_choice)
        self.domain_segments=QWidget();segments=QGridLayout(self.domain_segments)
        segments.setContentsMargins(0,0,0,0);segments.setSpacing(3);self.domain_buttons={}
        for i,title in enumerate(('Изоповерхность','Плоскость','Линия')):
            b=button(title,lambda t=title:self.set_domain(t));b.setCheckable(True)
            segments.addWidget(b,0,i);self.domain_buttons[title]=b
            b.setProperty('postCompact',True)
        body.addWidget(self.domain_segments)
        self.domain_host=FitStack();self.domain_host.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Maximum);body.addWidget(self.domain_host)
        self.domain_pages={key:QWidget() for key in (*DOMAINS.values(),'topology',*LABELS)}
        for page in self.domain_pages.values():
            column(page,spacing=4);self.domain_host.addWidget(page)
            page.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Maximum)
        self.coord_rows={}
        for domain in ('line','plane'):
            page=self.domain_pages[domain];block=QWidget();coordinates=column(block,spacing=4);self.coord_rows[domain]=block
            if domain=='plane':
                orientation=bind_options(QComboBox(),self.plane_orientation,['По трём точкам','XY','XZ','YZ'])
                page.layout().addWidget(orientation)
            for i in range(2 if domain=='line' else 3):
                line=row();label=caption(chr(65+i)+' · Å');label.setWordWrap(False);line.addWidget(label)
                edit=QLineEdit(self.points[i].get());edit.setAccessibleName('Координаты '+chr(65+i))
                edit.textEdited.connect(self.points[i].set);self.points[i].changed.connect(edit.setText);line.addWidget(edit,1)
                pick=button('◎',lambda i=i:self.point_from_atom(i));pick.setToolTip('Подставить выбранный атом');pick.setAccessibleName(pick.toolTip());pick.setFixedWidth(30)
                line.addWidget(pick);coordinates.addLayout(line)
            coordinates.addWidget(button('Из выбранных атомов',lambda k=domain:self.from_atoms(k)))
            page.layout().addWidget(block);page.layout().addWidget(button('Показать область в 3D',self.schedule_sampling_preview))
        self.entry(self.domain_pages['line'],'Точек на линии','line_points')
        plane=self.domain_pages['plane']
        self.check(plane.layout(),'Сохранить градиент ∇ρ',self.values['sample_gradient'],flags=True)
        for title,key in [('Ширина, Å','plane_width_a'),('Точек по оси','plane_points')]:self.entry(plane,title,key)
        iso=self.domain_pages['isosurface'];self.entry(iso,'Изозначение','isovalue')
        self.sign_check=self.check(iso.layout(),'Оба знака',self.both)
        topology=self.domain_pages['topology']
        self.entry(topology,'Шаг стартовой сетки, Å','seed_spacing_a');self.entry(topology,'Отступ, Å','padding_a')
        self.overlay_box,over=section('Окраска');self.left_col.addWidget(self.overlay_box)
        self.check(over,'Наложить другое свойство',self.decorate)
        self.overlay_choice=bind_options(QComboBox(),self.overlay,[v[0] for v in FIELDS.values()]);over.addWidget(self.overlay_choice)
        self.install_fukui(self.left)
        self.extra,extra=section('Дополнительные параметры');self.left_col.addWidget(self.extra)
        self.extra_toggle=QToolButton();self.extra_toggle.setText('Показать параметры');self.extra_toggle.setCheckable(True)
        self.extra_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon);self.extra_toggle.setArrowType(Qt.ArrowType.RightArrow);extra.addWidget(self.extra_toggle)
        self.extra_body=QWidget();column(self.extra_body,spacing=4);extra.addWidget(self.extra_body);self.extra_body.hide()
        self.extra_toggle.toggled.connect(self.extra_body.setVisible)
        self.extra_toggle.toggled.connect(lambda on:self.extra_toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow))
        self.extra_fields={}
        for title,key in [('Шаг сетки, Å','spacing_a'),('Отступ, Å','padding_a'),('Нижний порог ρ','rho_floor'),
                          ('Верхний порог ρ','rho_max'),('Нижний порог ρ для IRI','iri_rho_floor'),
                          ('Показатель IRI','iri_exponent'),('Регуляризатор ELF / LOL','elf_regularizer'),
                          ('Допуск |∇ρ|','gradient_tolerance'),('Итераций на точку','cp_maxiter'),
                          ('Нижний порог ρ для CP','cp_rho_floor'),('Шаг пути, Å','path_step_a'),('Длина пути, Å','path_length_a')]:
            w=QWidget();column(w,spacing=0);self.entry(w,title,key);self.extra_body.layout().addWidget(w);self.extra_fields[key]=w
        self.precision_button=button('Точность',self.parameters);self.extra_body.layout().addWidget(self.precision_button)
        self.left_col.addStretch()

        self.build_viewer()
        # Keep one real scientific viewer throughout the lifetime of the mode.
        self.views=QTabWidget();self.viewer_layout.addWidget(self.views,1)
        self.geometry_page=QWidget();self.plot_page=QWidget();column(self.geometry_page);column(self.plot_page)
        self.views.setDocumentMode(True);self.views.setUsesScrollButtons(True)
        self.views.addTab(self.geometry_page,'3D');self.views.addTab(self.plot_page,'График / карта')
        self.views.setTabEnabled(1,False)
        self.preview=MoleculePreview(self.geometry_page,self.app);self.geometry_page.layout().addWidget(self.preview)
        self.preview.on_scene_click=self.pick_result
        self.build_cp_controls()
        self.decorate.changed.connect(self.overlay_state);self.overlay.changed.connect(self.overlay_state)
        self.render_mode.changed.connect(self.domain_changed);self.plane_orientation.changed.connect(self.orient_changed)
        for value in self.points+[self.values['plane_width_a']]:
            value.changed.connect(self.point_changed)

    def check(self,layout,title,value,flags=False):
        check=QCheckBox(title);layout.addWidget(check)
        check.setChecked(str(value.get())=='1' if flags else bool(value.get()))
        check.toggled.connect(lambda on:value.set(('1' if on else '0') if flags else on))
        def sync(v):
            with QSignalBlocker(check):check.setChecked(str(v)=='1' if flags else bool(v))
        value.changed.connect(sync);return check

    def build_cp_controls(self):
        self.cp_window=QDialog(self);self.cp_window.setWindowTitle('Топология · Список CP')
        self.cp_window.resize(650,395);cp=column(self.cp_window,(9,9,9,9));line=row();cp.addLayout(line)
        self.cp_visible={k:field(True,self) for k in ('NCP','BCP','RCP','CCP','paths')}
        for k,value in self.cp_visible.items():
            self.check(line,'Связи между CP' if k=='paths' else k,value);value.changed.connect(self.draw_topology)
        self.cp_table=RecordTable(self.cp_window,[('id','№'),('kind','Тип'),('rho','ρ, e/bohr³'),('lap','∇²ρ, e/bohr⁵'),('gradient','|∇ρ|, a.u.')])
        cp.addWidget(self.cp_table,1);self.cp_table.recordSelected.connect(self.select_cp)
        self.topology_note=field('',self);note=caption();self.topology_note.changed.connect(note.setText);cp.addWidget(note)

        present(self.cp_window,(600,335))

    def show_cp_list(self):self.cp_window.show();self.cp_window.raise_()

    def field_key(self, name=None):
        return next((k for k,v in FIELDS.items() if v[0]==(name or self.field.get())), 'density')

    def domain(self):
        value=self.field.get()
        if value in LABELS.values():return next(k for k,v in LABELS.items() if v==value)
        return 'topology' if value=='Топология' else DOMAIN_ALIASES.get(self.render_mode.get(),'line')

    def set_property(self,key):
        if key not in FIELDS:return
        self.field.set(FIELDS[key][0]);self.values['isovalue'].set(str(FIELDS[key][2]))
        self.update_recipe();self.enable_sampling_if_needed();self.queue_draft_changed()

    def field_changed(self,*unused):
        # Legacy API used by scripted captures and existing internal routes.
        key=self.field_key();tool=tool_for(self.domain(),key)
        if tool!=self.tool:self.tool=tool
        self.update_recipe();self.enable_sampling_if_needed()

    def submode_changed(self,key):
        if key in LABELS:self.field.set(LABELS[key])
        elif self.tool=='reactivity':
            self.field.set(FIELDS['alie'][0]);self.values['isovalue'].set(str(FIELDS['alie'][2]))
        self.update_recipe();self.enable_sampling_if_needed();self.queue_draft_changed()

    def update_recipe(self):
        domain=self.domain();tool=self.tool;key=self.field_key()
        scalar=domain in DOMAINS.values()
        self.recipe_title.setText(self.tool_title())
        self.recipe_scope.setText('Следующий расчёт · '+self.render_mode.get() if scalar else 'Следующий расчёт')
        for code,b in self.rail.buttons.items():b.setChecked(code==tool)
        self.field_heading.setText({'interactions':'Индикатор','reactivity':'Дескриптор','topology':'Поиск критических точек'}.get(tool,'Метод' if not scalar else 'Свойство'))
        self.choose.setVisible(tool!='topology' or self.domain()!='topology')
        for combo,entries,selected in ((self.field_choice,[(FIELDS[k][0],k) for k in SCALARS.get(tool,())],key),
          (self.sub_choice,([('Заряды','charges'),('Связи','bond-orders')] if tool=='population' else [('Поле','scalar'),('По атомам','fukui-condensed')] if tool=='reactivity' else []),domain if domain in LABELS else 'scalar')):
            with QSignalBlocker(combo):
                options=tuple(entries)
                if getattr(combo,'_post_options',None)!=options:
                    combo.clear()
                    for title,value in options:combo.addItem(title,value)
                    combo._post_options=options
                combo.setCurrentIndex(combo.findData(selected))
            combo.setToolTip(combo.currentText())
        self.field_choice.setVisible(scalar);self._sub_modes=tool in ('population','reactivity')
        for i,b in enumerate(self.sub_buttons):
            b.setText(self.sub_choice.itemText(i));b.setChecked(self.sub_choice.currentIndex()==i)
        self.unit.set(FIELDS[key][1] if scalar else '');self.unit_label.setVisible(scalar)
        self._domain_scalar=scalar;self.reflow_domains()
        for name,b in self.domain_buttons.items():b.setChecked(DOMAINS[name]==domain)
        self.domain_card.layout().itemAt(0).widget().setText(
            'Область расчёта' if scalar else 'Поиск критических точек' if domain=='topology' else 'Метод и параметры')
        page=self.domain_pages[domain];self.domain_host.setCurrentWidget(page)
        # Force the layout to reconsider only the visible page's geometry.
        self.domain_host.layout().invalidate();self.domain_host.updateGeometry()
        self.scheduler.cancel(getattr(self,'_fit_recipe_timer',None))
        self._fit_recipe_timer=self.scheduler.call_later(0,self.fit_recipe_page)
        self.sign_check.setVisible(key in SIGNED)
        self.coord_rows['plane'].setVisible(self.plane_orientation.get()=='По трём точкам')
        self.overlay_state()
        if hasattr(self,'analysis_vars'):self.population_control_state()
        self.update_gate()

    def reflow_domains(self):
        width=self.stage.recipe.width()
        segments=width>=285
        self.mode_choice.setVisible(self._domain_scalar and not segments)
        self.domain_segments.setVisible(self._domain_scalar and segments)
        self.sub_choice.setVisible(self._sub_modes and width<230)
        self.sub_segments.setVisible(self._sub_modes and width>=230)

    def fit_recipe_page(self):
        page=self.domain_host.currentWidget()
        if page is None:return
        page.layout().invalidate()
        height=page.layout().sizeHint().height()
        if self.domain_host.height()!=height or self.domain_host.minimumHeight()!=height:self.domain_host.setFixedHeight(height)

    def set_domain(self,title):
        if self.render_mode.get()==title:
            self.domain_buttons[title].setChecked(True)
            self.enable_sampling_if_needed()
        else:self.render_mode.set(title)

    def domain_changed(self,*unused):
        if self._binding:return
        self._fit_sampling_once=True
        self.update_recipe()
        if self.domain() in ('line','plane'):self.schedule_sampling_preview()
        elif self._sampling_preview:self.return_to_result()
        self.update_viewer()

    def overlay_state(self,*unused):
        if self._binding:return
        domain=self.domain();over=domain in ('plane','isosurface');mapped=self.field_key(self.overlay.get()) if over and self.decorate.get() else None
        self.overlay_box.setVisible(over);self.overlay_choice.setVisible(mapped is not None)
        k=self.field_key();self.orbital_row.setVisible(domain in DOMAINS.values() and ('orbital' in (k,mapped)))
        keys=set()
        if domain=='isosurface':keys.update(('spacing_a','padding_a'))
        if {'rdg','iri','dori'} & {k,mapped}:keys.update(('rho_floor','rho_max'))
        if 'iri' in (k,mapped):keys.update(('iri_rho_floor','iri_exponent'))
        if {'elf','lol'} & {k,mapped}:keys.add('elf_regularizer')
        if domain=='topology':keys.update(('gradient_tolerance','cp_maxiter','cp_rho_floor','path_step_a','path_length_a'))
        for name,w in self.extra_fields.items():w.setVisible(name in keys)
        self.extra.setVisible(bool(keys));self.precision_button.setVisible(bool(keys))
        self.fukui_control_state();self.update_gate()

    def point_changed(self,*unused):
        if not self._binding and self.domain() in ('line','plane'):self.schedule_sampling_preview()

    def orient_changed(self,*unused):
        if not self._binding:
            self._fit_sampling_once=True
            self.coord_rows['plane'].setVisible(self.plane_orientation.get()=='По трём точкам')
            self.fit_recipe_page();self.point_changed()

    def coordinates(self):
        if self.domain()=='plane' and self.plane_orientation.get() in ('XY','XZ','YZ'):
            a=self.source_molecule.xyz.mean(0);i,j={'XY':(0,1),'XZ':(0,2),'YZ':(1,2)}[self.plane_orientation.get()]
            return [' '.join(map(str,q)) for q in (a,a+np.eye(3)[i],a+np.eye(3)[j])]
        return [v.get() for v in self.points]

    def enable_sampling_if_needed(self):
        if self.domain() in ('line','plane'):self.schedule_sampling_preview()
        elif self._sampling_preview:self.return_to_result()

    def schedule_sampling_preview(self,*unused):
        if self._binding or self.domain() not in ('line','plane') or self.source_molecule is None:return
        if self._preview_after is None:self._preview_after=self.scheduler.call_later(0,self.draw_selection_line)

    def draw_selection_line(self):
        self._preview_after=None
        if self.domain() not in ('line','plane') or self.source_molecule is None:return
        self.begin_sampling_preview()
        self.clear_scientific_layers()
        try:
            p,shape=sample_geometry(self.domain(),self.coordinates(),self.values['plane_width_a'].get())
        except ValueError:
            self.update_gate();return
        from matplotlib.colors import to_rgba
        if self.domain()=='line':
            from fglab_core.render_mesh import cylinder_mesh
            self.preview.vector_mesh=cylinder_mesh([p-self.preview.origin],[.11],[to_rgba('#df6a28')])
            segments=p[None]
        else:
            segments=np.stack((shape,np.roll(shape,-1,axis=0)),axis=1)
            self.preview.set_colored_surface(shape[[[0,1,2],[0,2,3]]],np.tile([.2,.65,.8,.3],(2,1)))
        self.preview.extra_world_lines=(segments,[to_rgba('#df6a28')]*len(segments),[3.]*len(segments))
        self.preview.extra_world_labels=[(point,chr(65+i),'#a64d20') for i,point in enumerate(p)]
        from fglab_core.view_layers import sync_layers
        sync_layers(self.preview)
        self.update_viewer()
        if self._fit_sampling_once:
            self._fit_sampling_once=False;self.preview.fit_view()
        elif self.domain()=='plane':
            w,h=self.preview.viewport()
            pixels,_=self.preview.camera.project(shape-self.preview.origin,w,h)
            if (pixels.min(0)<[-w*.1,-h*.1]).any() or (pixels.max(0)>[w*1.1,h*1.1]).any():
                self.preview.camera.ensure_visible(shape-self.preview.origin,w/h);self.preview.redraw()
        self.update_gate()
