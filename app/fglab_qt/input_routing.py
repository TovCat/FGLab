"""Explicit native multi-destination import; project formats and mode routing are unchanged."""
from pathlib import Path
from .auxiliary_dialog import present
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QCheckBox,QPushButton,QScrollArea,QWidget
from .message_boxes import MessageBox
from shiboken6 import isValid

def chooser(main,path):
    path=Path(path)
    if path.suffix.lower() in ('.fplot','.fplotproj'):return main.load_project_input(path)
    from .studio_components import ElidedLabel
    root=main.molecule.store.root
    cif=path.suffix.lower()=='.cif';cube=path.suffix.lower() in ('.cube','.cub');win=QDialog(main);win.setWindowTitle('Открыть геометрию');win.setWindowModality(Qt.WindowModality.WindowModal);win.resize(550,490);col=QVBoxLayout(win);title=ElidedLabel(path.name);title.setTextFormat(Qt.TextFormat.PlainText);title.setAccessibleName(path.name);title.setToolTip(str(path));title.setStyleSheet('font-weight:600');col.addWidget(title);col.addWidget(QLabel('Выберите один или несколько режимов:'));choices=[('Одна молекула','single'),('Поверхность и гость: гость','guest'),('Межмол → Независимый димер: A','dimer_a'),('Межмол → Независимый димер: B','dimer_b')]
    if cif:choices += [('Межмол → Димер','dimer'),('Межмол → Хиршфельд','hirshfeld'),('Потенциал поверхности: кристалл','potential'),('Поверхность и гость: кристалл','substrate'),('Подвижность: кристалл','transport'),('Кристалл: морфология и шероховатость','crystal-analysis'),('Экситоны: спектры и диффузия','exciton')]
    if not cube:choices.insert(0,('Редактор геометрий','editor'))
    if path.suffix.lower() in ('.mol','.sdf','.f2d'):choices.insert(0,('2D-структура','structure2d'))
    if path.suffix.lower()=='.f2d':choices=[('2D-структура','structure2d')]
    if cube:choices=[('Орбитали / объёмные данные','cube')]
    scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QScrollArea.Shape.NoFrame);body=QWidget();rows=QVBoxLayout(body);values={}
    for title,key in choices:box=QCheckBox(title);rows.addWidget(box);values[key]=box
    rows.addStretch();scroll.setWidget(body);col.addWidget(scroll,1)
    def apply():
        selected=[key for _,key in choices if values[key].isChecked()]
        if not selected:MessageBox.information(win,'Открыть','Выберите хотя бы один режим.');return
        try:
            if main.molecule.store.root!=root or main._project_switching:raise ValueError('Проект изменился; откройте файл заново.')
            if not open_in_modes(main,str(path),selected):return
            main.schedule_autosave();win.accept();main.raise_();catalog=getattr(main,'contents_window',None)
            if catalog is not None and isValid(catalog):catalog.hide()
        except Exception as error:MessageBox.warning(win,'Открыть',str(error))
    button=QPushButton('Открыть выбранные режимы');button.clicked.connect(apply);col.addWidget(button);present(win,(455,min(485,155+29*len(choices))),primary=button);win.show();return win

def open_in_modes(main,path,modes):
    from geometry_editor.io import load_file
    from fglab_core.project_geometry import file_link
    path=str(path)
    opened=False
    for mode in modes:
        if mode=='structure2d':main.drawing.open(path);main.select_route('structure')
        elif mode=='editor':main.geometry.open(path);main.select_route('geometry')
        elif mode=='single':
            from PySide6.QtWidgets import QInputDialog
            molecules,_=load_file(path);index=0
            if len(molecules)>1:
                captions=[f'{i+1} · {m.name}' for i,m in enumerate(molecules)];caption,ok=QInputDialog.getItem(main,'Выбор молекулы','Молекула',captions,0,False)
                if not ok:continue
                index=captions.index(caption);molecule=molecules[index]
            else:molecule=molecules[0]
            main.molecule.bind_project_geometry(molecule.data(),file_link(main.molecule.store,path,'Геометрия'),index=index);main.select_route('molecule')
        elif mode in ('dimer_a','dimer_b','dimer','hirshfeld'):
            host=main.intermol;host.ensure_ui();panel=host.panel
            if mode in ('dimer_a','dimer_b'):panel.load_molecule_path(mode[-1].upper(),path);main.select_route('intermol.dimer')
            else:panel.load_crystal_path(path,mode);main.select_route('intermol.'+mode)
        elif mode in ('guest','substrate','potential'):
            if mode=='guest':main.surface.load_guest(path);main.select_route('surface.position')
            else:main.surface.values['cif']=path;main.surface.load_surface();main.select_route('surface.potential' if mode=='potential' else 'surface.surface')
        elif mode in ('transport','exciton','crystal-analysis'):
            if mode=='crystal-analysis':main.crystal.controls['cif']=path;main.crystal.inspect();main.select_route('crystal')
            else:
                host=main.native_modes[mode];host.ensure_ui();host.panel.cif.set(path);host.panel.inspect();main.select_route(mode)
        elif mode=='cube':
            # The saved Cube goes through the existing volume-data reader; it
            # does not manufacture an ORCA single-molecule result.
            from fglab_qt.volume_import import open_cube
            open_cube(main,path)
        else:raise ValueError('Неизвестное назначение файла: '+mode)
        opened=True
    if opened:main.refresh_project_catalogs();main.schedule_autosave()
    return opened
