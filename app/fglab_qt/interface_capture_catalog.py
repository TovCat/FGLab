"""Explicit safe UI entry points; never click calculation, save or delete actions."""
from pathlib import Path
from PySide6.QtCore import Qt
from .interface_capture import Scene,Unavailable

# Workspace APIs include hidden navigation aliases retained by approved redesigns.
ROUTES=(
 ('structure','Редактор · 2D'),('geometry','Редактор · 3D'),('molecule','Молекула'),('polymer','Полимер'),
 ('photophysics.diagram','Фотофизика · Диаграмма'),('photophysics.spectra','Фотофизика · Спектры'),
 ('photophysics.kinetics','Фотофизика · Кинетика'),('photophysics.results','Фотофизика · Результаты'),('photophysics.tasks','Фотофизика · Задачи'),
 ('crystal.morphology','Кристалл · Морфология'),('crystal.surface','Кристалл · Шероховатость'),('crystal.comparison','Кристалл · Сравнение'),
 ('intermol.dimer','NCI · Димер'),('intermol.hirshfeld','NCI · Хиршфельд'),('intermol.nfhsa','NCI · NF-HSA'),
 ('surface.surface','Поверхность'),('surface.potential','Потенциал'),('surface.position','Положение гостя'),('surface.energy','Энергия взаимодействия'),
 ('transport','Подвижность зарядов'),('exciton.model','Экситоны · Модель'),('exciton.spectra','Экситоны · Спектры'),('exciton.transport','Экситоны · Транспорт'),
 ('postprocessing.geometry','Постпроцессинг · 3D'),('postprocessing.plot','Постпроцессинг · График'),('postprocessing.table','Постпроцессинг · Таблица'))

def temporary(window):
    # Only factories which create exclusively for this capture may transfer ownership.
    window._fglab_capture_owned=True
    return window


def construct(module,name,*args):
    import importlib
    return temporary(getattr(importlib.import_module('fglab_qt.'+module),name)(*args))

def need(test,reason):return lambda:None if test() else reason

def workspace(w,route):
    # A disabled result page deliberately keeps the previous canvas. Do not
    # label that previous canvas as evidence of the unavailable result page.
    if route.startswith('postprocessing.'):
        panel=w.postprocessing.panel;key=route.partition('.')[2]
        target={'plot':panel.plot_page,'geometry':panel.geometry_page,'table':panel.population_result_page}[key]
        if not panel.views.isTabEnabled(panel.views.indexOf(target)):raise Unavailable('Для этой страницы нужны результаты постпроцессинга.')
    if getattr(w,'_demo_session',None):
        owner=w.pages.get(route.partition('.')[0])
        for preview in getattr(owner,'previews',lambda:[])():
            if preview.isVisibleTo(owner) and preview.molecule is not None and not getattr(preview,'_demo_fitted',False):
                preview.fit_view();preview._demo_fitted=True
    return w

def scenes(w,demo=False):
    for route,title in ROUTES:yield Scene('workspace-'+route,title,lambda r=route:workspace(w,r),route,variants=(lambda root,r=route:demo_variants(w,r)) if demo else None)
    yield Scene('post-precision','Постпроцессинг · Точность',lambda:w.postprocessing.panel.parameters(),'postprocessing.geometry')
    yield Scene('project-menu','Меню проекта и приложения',lambda:project_menu(w))
    yield Scene('project-choice','Выбор проекта',lambda:project_choice(w),variants=lambda d:[('Недавние проекты',[lambda:d.select_tab(1)])])
    yield Scene('project-contents','Содержимое проекта',w.show_contents)
    yield Scene('settings','Настройки',lambda:settings_window(w),variants=settings_variants,cleanup=settings_cleanup)
    yield Scene('about','О программе',w.about)
    yield Scene('geometry-atoms','3D · Список атомов',lambda:show(w.geometry.atom_dialog),'geometry')
    yield Scene('periodic-table','3D · Периодическая таблица',lambda:construct('periodic_table','PeriodicTable',w.geometry),'geometry')
    yield Scene('smiles','3D · Ввод SMILES',lambda:construct('smiles_dialog','SmilesDialog',w.geometry),'geometry')
    for size,title in ((2,'Расстояние'),(3,'Угол'),(4,'Торсион')):
        yield Scene('internal-'+str(size),'3D · '+title,lambda n=size:construct('internal_dialog','CoordinateDialog',w.geometry,w.geometry.m.ids[:n]),'geometry',need(lambda n=size:len(w.geometry.m.ids)>=n,f'Нужна геометрия с минимум {size} атомами.'))
    yield Scene('geometry-display','3D · Отрисовка',lambda:construct('view_dialog','MoleculeDrawingDialog',w.geometry.viewport),'geometry')
    yield Scene('illustration','Мастер иллюстрации 3D',lambda:illustration(w),'geometry')
    yield Scene('plot-studio','Редактор графиков',lambda:w.open_plot(w.molecule.plot.figure),'plot')
    yield Scene('molecule-wizard','Молекула · Мастер расчётов',lambda:molecule_dialog(w),'molecule',variants=wizard_variants)
    if demo:
        yield Scene('molecule-wizard-valid','Молекула · Мастер · готовый план',lambda:valid_wizard(w),'molecule')
    from fglab_core.molecule_workflow import PROPERTIES
    for kind,title in PROPERTIES.items():
        yield Scene('molecule-form-'+kind,'Молекула · '+title,lambda k=kind:molecule_form(w,k),'molecule',need(lambda:bool(w.molecule.snapshot) or bool(w.geometry.m.ids),'Выберите геометрию в редакторе или режиме «Молекула».'))
    for key,title,attribute in [('rules_window','Правила звена','repeat'),('mm_window','Геометрическая подготовка','current'),('series_window','Полимерный ряд','repeat')]:
        yield Scene('polymer-'+key,'Полимер · '+title,lambda k=key:getattr(w.polymer.panel,k)(),'polymer',need(lambda a=attribute:bool(w.polymer.panel and getattr(w.polymer.panel,a,None)), 'Импортируйте звено и подготовьте геометрию полимера.'))
    yield Scene('polymer-series-page','Полимер · Серия',lambda:w,'polymer.series')
    yield Scene('polymer-results-page','Полимер · Результаты',lambda:w,'polymer.results')
    if demo:yield Scene('polymer-demo-filled','Полимер · рассчитанный ряд',lambda:polymer_filled(w),'polymer.results')
    yield Scene('surface-esp-prepare','Поверхность · Подготовка ESP',lambda:(w.surface.open_scenario('esp','prepare'),w)[1],'surface')
    yield Scene('polymer-torsions','Полимер · Межзвенные торсионы',lambda:w.polymer.panel.torsion_window(),'polymer',need(lambda:bool(w.polymer.panel and w.polymer.panel.meta and w.polymer.panel.meta.get('links')),'Нужен олигомер минимум из двух звеньев.'))
    yield Scene('molecule-properties','Молекула · Список свойств',lambda:show(w.molecule.properties_dialog),'molecule')
    yield Scene('molecule-numeric','Молекула · Прочие свойства',lambda:numeric(w),'molecule')
    for kind,cls in [('charges','ChargesDialog'),('optimization','OptimizationDialog')]:
        yield Scene('molecule-'+kind,'Молекула · '+('Заряды и диполь' if kind=='charges' else 'История оптимизации'),lambda cls=cls:construct('molecule_analysis',cls,w.molecule,w.molecule.result),'molecule',need(lambda:bool(w.molecule.result),'Нужен открытый результат ORCA.'))
    if demo:
        for key,title in [('ir','ИК-спектр'),('uv','УФ-спектр'),('nmr','ЯМР'),('epr','ЭПР'),('vibronic','Вибронный спектр'),('pes','Скан PES'),('orbitals','Изоповерхности')]:
            yield Scene('molecule-analysis-'+key,'Молекула · '+title,lambda k=key:analysis(w,k),'molecule')
        yield Scene('demo-ir-vectors','ИК · Векторы колебаний',w.molecule.open_vibrations,'molecule')
        yield Scene('demo-hs-fingerprint','Хиршфельд · Fingerprint',lambda:w.intermol.panel.workspace.show_fingerprint(),'intermol.hirshfeld')
        yield Scene('demo-post-line','Постпроцессинг · Линия',lambda:w,'postprocessing.plot',variants=lambda _:post_sampling_variants(w))
        yield Scene('demo-post-topology','Постпроцессинг · Топология',lambda:w,'postprocessing.geometry')
        yield Scene('demo-post-cp','Постпроцессинг · Критические точки',lambda:show(w.postprocessing.panel.cp_window),'postprocessing.geometry')
        for key,title in [('contacts','Контакты'),('convergence','Сходимость'),('scatter','RDG-график')]:
            yield Scene('demo-nfhsa-'+key,'NF-HSA · '+title,lambda k=key:getattr(w.intermol.panel.nfhsa,k)(),'intermol.nfhsa')
        for key in ('Warning','Critical','Information','Question'):
            yield Scene('message-'+key,'Сообщение · '+key,lambda k=key:message(w,k),variants=message_variants)
    for kind in ('bfdh','rugosity','ae'):
        yield Scene('crystal-operation-'+kind,'Кристалл · '+{'bfdh':'BFDH','rugosity':'Rugosity','ae':'Attachment Energy'}[kind],lambda k=kind:w.crystal.open_operation(k),'crystal.morphology',need(lambda:bool(w.crystal.cif.get()) and Path(w.crystal.cif.get()).is_file(),'Выберите CIF проекта.'))
    for kind,title in [('faces','Грани'),('crystal','Сведения о кристалле')]:
        yield Scene('crystal-info-'+kind,'Кристалл · '+title,lambda k=kind:show(w.crystal.info_windows[k]),'crystal.morphology')
    yield Scene('crystal-display','Кристалл · Отрисовка',lambda:construct('crystal_display_dialog','CrystalDisplayDialog',w.crystal),'crystal.morphology',need(lambda:w.crystal._result_crystal is not None,'Нужен загруженный результат анализа кристалла.'))
    yield Scene('nci-dimer-states','Димер · Электронные состояния',lambda:construct('nci_dialogs','DimerStates',w.intermol.panel),'intermol.dimer')
    yield Scene('nci-dimer-method','Димер · Метод расчёта',lambda:construct('nci_dialogs','DimerMethod',w.intermol.panel),'intermol.dimer')
    for mode in ('hirshfeld','esp','framework'):
        yield Scene('nci-hirshfeld-'+mode,'Хиршфельд · '+{'hirshfeld':'Параметры','esp':'ESP','framework':'Сетка взаимодействий'}[mode],lambda m=mode:construct('nci_dialogs','HSParameters',w.intermol.panel.workspace,m),'intermol.hirshfeld')
    yield Scene('nci-hirshfeld-drawing','Хиршфельд · Визуализация',lambda:construct('nci_dialogs','HSDrawing',w.intermol.panel.workspace),'intermol.hirshfeld')
    yield Scene('nci-nfhsa-parameters','NF-HSA · Параметры',lambda:construct('nci_dialogs','NFParameters',w.intermol.panel.nfhsa),'intermol.nfhsa')
    yield Scene('nci-nfhsa-states','NF-HSA · Электронные состояния',lambda:construct('nci_dialogs','StatesDialog',w.intermol.panel.nfhsa),'intermol.nfhsa',need(lambda:bool(getattr(getattr(w.intermol.panel,'nfhsa',None),'crystal',None)),'Выберите кристалл NF-HSA.'))
    for name,cls,route,title in [('precision','PrecisionDialog','potential','Точность'),('rotation','RotationDialog','position','Вращение гостя'),('potential-display','PotentialDisplayDialog','potential','Отрисовка потенциала')]:
        yield Scene('surface-'+name,'Поверхность · '+title,lambda c=cls:construct('surface_dialogs',c,w.surface),'surface.'+route)
    yield Scene('surface-states','Поверхность · Заряд и спин молекул',lambda:construct('surface_dialogs','MolecularStatesDialog',w.surface),'surface.surface',need(lambda:w.surface.crystal is not None,'Выберите кристалл поверхности.'))
    yield Scene('transport-parameters','Подвижность зарядов · Параметры',lambda:w.transport.panel.studio.parameters(),'transport')
    for stage in ('states','spectrum','transport'):
        yield Scene('exciton-parameters-'+stage,'Экситоны · '+{'states':'Состояния ORCA','spectrum':'Агрегат и спектр','transport':'Диффузия KMC'}[stage],lambda s=stage:w.exciton.panel.studio.parameters(s),'exciton.model')
    yield Scene('exciton-states','Экситоны · Независимые молекулы',lambda:w.exciton.panel.studio.states(),'exciton.model',need(lambda:bool(w.exciton.panel and w.exciton.panel.crystal),'Выберите кристалл экситонов.'))
    for kind in ('vertical','gs_opt','opt','freq','soc','abs','fluor','ic','isc','risc','phosp','ci','mecp'):
        yield Scene('photo-operation-'+kind,'Фотофизика · '+kind,lambda k=kind:photo_dialog(w,k),'photophysics.diagram',need(lambda:bool(w.photophysics.study),'Нужна геометрия, привязанная к исследованию фотофизики.'))
    # Separate-process or context-only windows are declared rather than silently omitted.
    for key,title,reason in [('server','FGLab-Server','Окно сервера работает в отдельном процессе. Тест клиента его не запускает.'),('result-details','Дополнительные окна результатов','Уже открытые окна результатов включены в начало отчёта. Откройте нужные результаты перед повторным тестом.'),('system-dialogs','Системные диалоги файлов и цвета','Системные диалоги не относятся к редизайнам рабочих режимов и автоматически не открываются.')]:
        yield Scene(key,title,lambda:None,requires=lambda r=reason:r)

def show(widget):
    if hasattr(widget,'populate'):widget.populate()
    if hasattr(widget,'bind') and type(widget).__name__=='AtomTable':widget.bind()
    widget.show();return widget

def project_menu(w):w.toggle_project_menu();return w.project_menu

def project_choice(w):
    from .startup_dialogs import show
    return show(w,initial=False)

def illustration(w):
    from .illustration import open_scene
    return open_scene(w.geometry.viewport)

def molecule_dialog(w):
    import copy
    from .molecule_dialog import MoleculeDialog
    d=temporary(MoleculeDialog(w.molecule));d.restore(copy.deepcopy(w.molecule.dialog.document()))
    if w.molecule.snapshot:d.bind(copy.deepcopy(w.molecule.snapshot),w.molecule.store.root)
    return d

def valid_wizard(w):
    d=molecule_dialog(w)
    # Demo water has only three atoms; use its O–H bond for the second
    # capture. Keep the original invalid torsion scene as separate evidence.
    instance=next(k for k in d.model.requested if k.split('__')[0]=='pes')
    d.model.properties[instance].update(pes_coordinate='bond',pes_atoms='1 2',pes_step=.01,pes_steps=4)
    d.navigate(3)
    return d


def polymer_filled(w):
    p=w.polymer.panel;demo=w._demo_session
    if 'polymer-series' not in demo.paths:
        from .interface_demo import save_result
        from fglab_core.project_store import atomic_json
        folder=save_result(demo.store.root/'results/DEMO_polymer_series',{'format':'FGLab-polymer-series','status':'maximum-length'})
        points=[]
        for n in (2,3,4):
            if n==3:points.append({'n':n,'status':'failed','error':'ДЕМО · точка не сошлась'});continue
            points.append({'n':n,'status':'completed','values':{'ks_gap_ev':2+1/n},'geometry_file':p.cache[str(n)]['path']})
        atomic_json(folder/'polymer-series.json',{'ui_demo':True,'series':{'property':'ks_gap_ev','start':2,'maximum':4},'status':'maximum-length','points':points,'template':{'settings':{'functional':'PBE0','basis':'def2-SVP'}}})
        demo.paths['polymer-series']=folder
    result=p.open_series(demo.paths['polymer-series'])
    result.table.select_keys('0')
    return w


def post_sampling_variants(w):
    p=w.postprocessing.panel
    def preview(domain):
        p.set_domain(domain)
        p.schedule_sampling_preview()
    return [('Предпросмотр линии',[lambda:preview('Линия')]),
            ('Предпросмотр плоскости',[lambda:preview('Плоскость')]),
            ('Возврат к результату',[p.return_to_result]),
            ('Раскрытый список инструментов',[lambda:p.rail.expand(True)])]


def wizard_variants(d):
    if d.snapshot:
        return [(title,[lambda i=i:d.navigate(i) if d.step!=i else None]) for i,title in ((1,'Свойства'),(2,'Настройки'),(3,'Подтверждение')) if i!=2 or d.model.requested]
    return []

def analysis(w,key):
    demo=getattr(w,'_demo_session',None);result=demo.analysis_result(key) if demo else w.molecule.result
    w.molecule.show_analysis('uv' if key=='vibronic' else 'fields' if key=='orbitals' else key,result)
    if demo and key=='orbitals':
        from .interface_demo_molecule import surfaces
        panel=w.molecule.analysis_host().panel;surfaces(demo,panel)
        first=next(iter(panel.surface_rows),None)
        if first:panel.surface_list.select_keys(first);panel.draw_saved_surface()
    return None

def message(w,key):
    from .message_boxes import MessageBox
    box=temporary(MessageBox(w));box.setWindowTitle('ДЕМО · '+key);box.setIcon(getattr(MessageBox.Icon,key));box.setText('Демонстрационное сообщение для проверки читаемости.');box.setDetailedText('Подробности сообщения доступны для копирования. Данные условные; расчёт не запускался.');box.setStandardButtons(MessageBox.StandardButton.Yes|MessageBox.StandardButton.No if key=='Question' else MessageBox.StandardButton.Ok);return box

def message_variants(box):
    details=next((button for button in box.buttons() if box.buttonRole(button)==box.ButtonRole.ActionRole),None)
    return [('Подробности',[details.click])] if details is not None else []

def demo_variants(w,route):
    if route=='geometry':
        def selected(on):
            v=w.geometry.viewport;v.selected=w.geometry.m.ids[:1] if on else [];v.selectionChanged.emit(tuple(v.selected));v.prepare()
        return [('Выбран атом',[lambda:selected(True)]),('Панель 3D',[lambda:w.geometry.viewport.toolbar.reveal(True)]),('Без выделения',[lambda:selected(False)])]
    if route=='crystal.morphology':return [('Выбрана грань',[lambda:w.crystal.select_face('0 0 1')]),('Иллюстрация AE',[lambda:w.crystal.model_choice.setCurrentText('ae')]),('BFDH',[lambda:w.crystal.model_choice.setCurrentText('bfdh')])]
    if route=='transport':return [('Выбран димер',[lambda:w.transport.panel.contacts.select_keys('0')])]
    if route=='exciton.model':return [(title,[lambda k=key:w.exciton.panel.studio.choose_layer(k)]) for key,title in [('J','Связи J'),('weights','Локализация'),('axes','Тензор диффузии')]]
    if route=='intermol.nfhsa':
        def stage(name):
            p=w.intermol.panel.nfhsa;p.stage.set(name);p.render()
        return [(name,[lambda n=name:stage(n)]) for name in ('Сфера контактов','HS окружения','RDG до фильтрации','RDG после фильтрации','Внутренние HS','Проекция димера','HS · local projection')]
    return []

def numeric(w):
    from .molecule_analysis import NumericDialog
    from fglab_core.molecule_property_catalog import numeric_rows
    return temporary(NumericDialog(w.molecule,numeric_rows(w.molecule.active_records())))

def photo_dialog(w,kind):
    from .photo_launch import PhotoOperationDialog
    from fglab_core.photophysics_operations import OPERATIONS,availability
    if kind not in OPERATIONS:raise Unavailable('Операция не зарегистрирована: '+kind)
    state=w.photophysics.selected[1] if w.photophysics.selected and w.photophysics.selected[0]=='state' else None
    ok,reason=availability(w.photophysics.study,w.photophysics.model_id(),state,kind)
    if not ok:raise Unavailable(str(reason))
    return temporary(PhotoOperationDialog(w.photophysics,kind,state))


def settings_variants(d):
    return [(title,[lambda k=key:d.select(k)]) for key,title,_,_ in d.sections]


def molecule_form(w,kind):
    import copy
    from .molecule_dialog import MoleculeDialog
    from .ui_metrics import span
    capture=getattr(w,'_interface_capture',None)
    isolated=bool(capture and capture.profiler and getattr(w,'_demo_session',None))
    snapshot=w.molecule.snapshot or w.geometry.m.data()
    if kind=='epr':
        from fglab_core.molecule_spin import compatible,electron_count
        mult=int(snapshot['multiplicity'])
        if mult<2 or not compatible(electron_count([a['element'] for a in snapshot['atoms']],snapshot['charge']),mult):
            if not getattr(w,'_demo_session',None):raise Unavailable('ЭПР требует молекулу с неспаренными электронами.')
            from geometry_editor.io import load_file
            snapshot=load_file(Path(__file__).with_name('assets')/'demo_data'/'epr-methyl.xyz')[0][0].data()
    if isolated:
        # Synthetic benchmark runs in its own process; exercise the same
        # preloaded wizard as a user. Live/current-project captures use copies.
        d=w.molecule.dialog
        if not getattr(capture,'_bench_wizard',None):
            capture._bench_wizard=(d,copy.deepcopy(d.document()),copy.deepcopy(d.snapshot))
            d.bind(copy.deepcopy(snapshot),w.molecule.store.root)
        elif snapshot!=d.snapshot:d.bind(copy.deepcopy(snapshot),w.molecule.store.root)
    else:
        d=temporary(MoleculeDialog(w.molecule))
        d.bind(copy.deepcopy(snapshot),w.molecule.store.root)
    with span('qt_window_proxy','wizard.property.preloaded' if isolated else 'wizard.property.copy'):
        d.model.requested=[];d.model.add(kind);d.property_index=0;d.navigate(2)
    return d


def settings_window(w):
    d=w.settings();d._capture_original_group=d.groups.currentItem().data(Qt.ItemDataRole.UserRole);return d

def settings_cleanup(d):
    old=getattr(d,'_capture_original_group',None)
    if old is not None:d.select(old)
