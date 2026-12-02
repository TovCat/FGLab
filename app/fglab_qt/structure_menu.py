"""Context actions share the 2D editor's model, transactions and shortcuts."""
import numpy as np
from PySide6.QtWidgets import QApplication,QMenu
from structure_editor import groups
from .icons import icon
from fglab_core.gui_themes import palette


def themed_menu(editor,p):
    menu=QMenu(editor)
    menu.setStyleSheet(f"""
        QMenu {{background:{p['panel']};color:{p['ink']};border:1px solid {p['outline']};border-radius:7px;padding:4px;}}
        QMenu::item {{padding:6px 21px 6px 29px;margin:0px 2px;border-radius:4px;}}
        QMenu::item:selected {{background:{p['selected']};color:{p['selectionInk']};}}
        QMenu::item:disabled {{color:{p['disabled']};background:transparent;}}
        QMenu::separator {{height:1px;background:{p['outline']};margin:4px 7px;}}
    """)
    return menu

def build(editor,point):
    canvas=editor.canvas;g=canvas.gestures;s=canvas.structure
    x,y=point.x(),point.y()
    atom=g.hit_atom(x,y);bond=g.hit_bond(x,y) if atom is None else None
    selected=set(canvas.selection)
    bounds=g.bounds()
    in_frame=bounds is not None and np.all([x,y]>=bounds[0]) and np.all([x,y]<=bounds[1])
    fragment=len(selected)>1 and (atom in selected if atom is not None else
             {bond.a,bond.b}<=selected if bond is not None else in_frame)
    p=editor.palette_roles or palette({})
    menu=themed_menu(editor,p)
    dpi=editor.devicePixelRatioF()
    def action(parent,title,key,call,shortcut='',enabled=True):
        control=parent.addAction(icon(key,p['ink'],16,dpi),title+('\t'+shortcut if shortcut else ''))
        control.triggered.connect(lambda checked=False:call() if canvas.structure is s else None)
        control.setEnabled(enabled)
        return control
    def submenu(title,key):
        out=menu.addMenu(icon(key,p['ink'],16,dpi),title)
        out.setStyleSheet(menu.styleSheet())
        return out
    def erase(ids=(),edge=None):
        if edge is not None:
            editor.edit(lambda:s.bonds.remove(s.bond(*edge)))
        elif editor.edit(lambda:s.delete(ids)):canvas.select([])

    action(menu,'Отменить','undo',canvas.undo,'Ctrl+Z',bool(canvas.history.undo_stack))
    action(menu,'Повторить','redo',canvas.redo,'Ctrl+Y',bool(canvas.history.redo_stack))
    menu.addSeparator()
    world=canvas.world(point).copy()
    if atom is not None and s.atom(atom).label:
        try:
            expandable=groups.resolve(s.atom(atom).label)[0]=='group'
        except ValueError:
            expandable=False
        if expandable:action(menu,'Раскрыть группу','expand',lambda:editor.expand(atom))
    if fragment:
        action(menu,'Копировать','copy',editor.copy,'Ctrl+C')
        action(menu,'Вырезать','work:cut',editor.cut,'Ctrl+X')
        pivot=g.pivot_for()
        def transform(matrix,reflection=False):
            def apply():
                expanded=set(s.expand_ids(selected))
                for ident in expanded:
                    a=s.atom(ident);a.x,a.y=map(float,pivot+matrix@(s.pos(ident)-pivot))
                if reflection:
                    # Invert wedge depth as well as planar coordinates to
                    # preserve the absolute configuration of a reflected drawing.
                    for b in s.bonds:
                        if b.a in expanded and b.b in expanded and b.style!='plain':
                            b.style='down' if b.style=='up' else 'up'
            editor.edit(apply)
        rotate=submenu('Повернуть','rotate')
        for degrees in [30,60,90,120,150,180,-150,-120,-90,-60,-30]:
            theta=np.deg2rad(degrees);c,t=np.cos(theta),np.sin(theta)
            action(rotate,f'{degrees:+}°','rotate',lambda m=np.array([[c,-t],[t,c]]):transform(m))
        reflect=submenu('Отразить','work:mirror-x')
        action(reflect,'По вертикали','work:mirror-x',lambda:transform(np.diag([-1.,1.]),True))
        action(reflect,'По горизонтали','work:mirror-y',lambda:transform(np.diag([1.,-1.]),True))
        action(menu,'Инвертировать выделение','work:invert',lambda:canvas.select(set(s.visible_ids)-selected))
        action(menu,'Удалить','erase',lambda:erase(selected))
    elif atom is not None:
        a=s.atom(atom)
        action(menu,'Добавить метку','label',lambda:canvas.edit_inline_label(atom),'Enter')
        action(menu,'Повторить метку','redo',lambda:editor.edit(lambda:groups.set_label(s,atom,canvas.last_label)),enabled=bool(canvas.last_label))
        charge=submenu('Изменить заряд/спин','radical')
        action(charge,'Увеличить заряд','plus',lambda:editor.edit(lambda:setattr(a,'charge',a.charge+1)),enabled=a.charge<8)
        action(charge,'Уменьшить заряд','minus',lambda:editor.edit(lambda:setattr(a,'charge',a.charge-1)),enabled=a.charge>-8)
        electron=action(charge,'Неспаренный электрон','radical',lambda:editor.edit(lambda:setattr(a,'radicals',0 if a.radicals else 1)))
        electron.setCheckable(True);electron.setChecked(bool(a.radicals))
        action(menu,'Добавить группу','element',lambda:editor.insert_group(world,atom))
        action(menu,'Удалить','erase',lambda:erase([atom]),'Delete')
    elif bond is not None:
        edge=(bond.a,bond.b)
        order=submenu('Изменить кратность','double')
        for label,kind,value,shortcut in (
            ('Одинарная','single',1.,'1'),('Двойная','double',2.,'2'),('Тройная','triple',3.,'3'),
            ('Ароматическая','aromatic3d',1.5,'')):
            key=shortcut if canvas.tool in ('single','double','triple','wedge','hash') else ''
            action(order,label,kind,lambda n=value:editor.edit(lambda:s.set_bond(*edge,n)),key)
        style=submenu('Изменить вид','wedge')
        for title,kind,direction in [('Обычная','single','plain'),('Клиновидная','wedge','up'),('Штриховая','hash','down')]:
            def change(shape=direction):
                if shape=='plain':s.set_bond(*edge,bond.order,'plain',bond.stereo)
                else:s.set_bond(*edge,1.,shape)
            action(style,title,kind,lambda fn=change:editor.edit(fn),enabled=direction=='plain' or bond.order==1.)
        action(menu,'Удалить связь','erase',lambda:erase(edge=edge),'Delete')
    else:
        from .structure_commands import clipboard_kind
        text=QApplication.clipboard().text();kind=clipboard_kind(text)
        action(menu,'Вставить','paste',lambda:editor.paste(center=world,text=text),'Ctrl+V',kind in ('2d','3d','mol'))
        action(menu,'Вставить фрагмент','element',lambda:editor.insert_group(world))
        action(menu,'Вставить SMILES','smiles',lambda:editor.paste(center=world,text=text),enabled=kind=='smiles')
        action(menu,'Выделить всё','select',editor.select_all,'Ctrl+A',bool(s.visible_ids))
    return menu
