"""Ctrl shortcuts for Latin and Russian layouts, with Windows scan fallback."""
import sys
KEYS={'z':'undo','я':'undo','Cyrillic_ya':'undo','y':'redo','н':'redo','Cyrillic_en':'redo','c':'copy','с':'copy','Cyrillic_es':'copy','v':'paste','м':'paste','Cyrillic_em':'paste','x':'cut','ч':'cut','Cyrillic_che':'cut','a':'all','ф':'all','Cyrillic_ef':'all'}
KEYS={key.casefold():value for key,value in KEYS.items()}
def control_action(event):
    # Windows Tk uses Mod1 (0x8) for NumLock; X11 uses it for Alt.
    alt_mask=(0x20000|16) if sys.platform=='win32' else 8
    if not event.state&4 or event.state&alt_mask:return None
    symbol=str(getattr(event,'keysym',''))
    action=KEYS.get(symbol.casefold())
    if action:return action
    # On Windows keycode is a layout-independent virtual key for these keys.
    if sys.platform=='win32':return {90:'undo',89:'redo',67:'copy',86:'paste',88:'cut',65:'all'}.get(getattr(event,'keycode',None))
    return None

# The physical Latin keys retain their atom meaning under every layout on Windows.
# X11 Tk keycodes are physical X keycodes, unlike Windows virtual-key codes.
ATOM_LETTERS=('C','N','O','S','P','F','H','B','I')
_RUSSIAN={'C':'Cyrillic_es','N':'Cyrillic_te','O':'Cyrillic_shcha','S':'Cyrillic_yeru','P':'Cyrillic_ze','F':'Cyrillic_ef','H':'Cyrillic_er','B':'Cyrillic_i','I':'Cyrillic_sha'}
ATOM_KEYSYMS={k:v for v in ATOM_LETTERS for k in (v,v.lower(),_RUSSIAN[v],_RUSSIAN[v].upper().replace('CYRILLIC_','Cyrillic_'))}
_X11_ATOMS=dict(zip((54,57,32,39,33,41,43,56,31),ATOM_LETTERS))
def atom_symbol(event):
    state=getattr(event,'state',0)
    alt_mask=(0x20000|16) if sys.platform=='win32' else (8|128)
    if state&(4|alt_mask):return None
    code=getattr(event,'keycode',None)
    if sys.platform=='win32':return {ord(x):x for x in ATOM_LETTERS}.get(code) or ATOM_KEYSYMS.get(str(getattr(event,'keysym','')))
    if sys.platform.startswith('linux') and code in _X11_ATOMS:return _X11_ATOMS[code]
    return ATOM_KEYSYMS.get(str(getattr(event,'keysym','')))
