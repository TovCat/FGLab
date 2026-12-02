"""Context actions over the same editor history and hit tests as direct gestures."""
from PySide6.QtWidgets import QApplication
from fglab_core.gui_themes import palette
from .geometry_gesture import GeometryGesture
from .icons import icon
from .structure_commands import clipboard_kind
from .structure_menu import themed_menu


def build(editor, point):
    view=editor.viewport;model=editor.m;revision=editor.revision
    visible={a.id for a in model.atoms if a.element!='H'} if view.hide_hydrogens else None
    xy=(point.x(),point.y())
    pick=GeometryGesture(model,view.camera,(view.width(),view.height()),view.selected,'select',xy,visible_ids=visible)
    atom=pick.atom;bond=pick.hit_bond(xy) if atom is None else None
    colors=palette(view.preferences);menu=themed_menu(editor,colors);dpr=editor.devicePixelRatioF()
    def action(parent,title,glyph,callback,enabled=True):
        item=parent.addAction(icon(glyph,colors['ink'],16,dpr),title)
        item.setEnabled(enabled)
        item.triggered.connect(lambda _checked=False:callback()
                               if editor.revision==revision and not getattr(view,'editing_locked',False) else None)
        return item
    def submenu(title,glyph):
        sub=menu.addMenu(icon(glyph,colors['ink'],16,dpr),title);sub.setStyleSheet(menu.styleSheet());return sub
    def select(ids):
        editor.cancel_internal()
        view.selected=list(ids);view.selectionChanged.emit(tuple(view.selected));view.prepare()
    def whole(ident):select(model.component(ident))
    action(menu,'Отменить','undo',editor.undo,bool(editor.history.undo_stack))
    action(menu,'Повторить','redo',editor.redo,bool(editor.history.redo_stack))
    menu.addSeparator()
    for title,glyph,mode in [('Выделение рамкой','studio_box','select'),('Выделение лассо','studio_lasso','lasso'),
                             ('Передвинуть','studio_move','move'),('Ластик','studio_eraser','erase'),('Вращать','studio_orbit','orbit')]:
        action(menu,title,glyph,lambda m=mode:editor.set_mode(m))
    if atom is not None:
        menu.addSeparator()
        action(menu,'Выделить всю молекулу','work:fragment',lambda:whole(atom))
        action(menu,'Выделить атом','studio_pointer',lambda:select([] if view.selected==[atom] else [atom]))
        change=submenu('Поменять тип атома','element')
        change.setEnabled(bool(editor.quick_elements))
        for symbol in editor.quick_elements:
            from geometry_editor.element_names import ELEMENT_NAMES
            action(change,f'{symbol} · {ELEMENT_NAMES[symbol]}','studio_atom_'+symbol,
                   lambda v=symbol:editor.edit('Поменять тип атома',lambda:setattr(model.atom(atom),'element',v)))
        action(menu,'Удалить атом','erase',lambda:editor.edit('Удалить атом',lambda:model.delete([atom])))
    elif bond is not None:
        menu.addSeparator()
        pair=(bond.a,bond.b)
        action(menu,'Выделить всю молекулу','work:fragment',lambda:whole(bond.a))
        action(menu,'Выделить связь','single',lambda:select([] if set(view.selected)==set(pair) else pair))
        change=submenu('Поменять кратность связи','double')
        for n,title,glyph in ((1,'Одинарная','single'),(2,'Двойная','double'),(3,'Тройная','triple')):
            action(change,title,glyph,lambda v=n:editor.edit('Поменять кратность связи',lambda:model.set_bond(*pair,v)))
        action(menu,'Удалить связь','erase',lambda:editor.edit('Удалить связь',lambda:model.bonds.remove(bond)))
    else:
        menu.addSeparator()
        text=QApplication.clipboard().text();kind=clipboard_kind(text);target=pick.world(xy).copy()
        action(menu,'Вставить','paste',lambda:editor.paste_geometry(text,kind,target),kind in ('2d','3d','mol'))
        action(menu,'Вставить SMILES','smiles',lambda:editor.smiles(text,False,center=target),kind=='smiles')
        action(menu,'Выделить всё','work:select-all',editor.select_all,bool(model.atoms))
    menu.addSeparator()
    from .illustration import open_scene
    action(menu,'Быстрый импорт','mol_png',view.save_png)
    action(menu,'Импорт…','export',lambda:open_scene(view))
    return menu
