"""Qt command decoding independent of the active Latin/Cyrillic layout."""
from PySide6.QtCore import Qt

def control_action(event):
    mods=event.modifiers()
    if not mods & Qt.KeyboardModifier.ControlModifier or mods & Qt.KeyboardModifier.AltModifier:return None
    key=event.key();scan=event.nativeScanCode();text=event.text().lower()
    if key in (Qt.Key.Key_Z,0x42f) or text in ('z','я','\x1a') or scan==44:return 'redo' if mods & Qt.KeyboardModifier.ShiftModifier else 'undo'
    if key in (Qt.Key.Key_Y,0x41d) or text in ('y','н','\x19') or scan==21:return 'redo'
