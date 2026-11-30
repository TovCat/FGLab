"""Plot keymap accepts shifted Ctrl bindings and explicit editor-wide shortcuts."""
from .keyboard import CanvasShortcuts as ScopedShortcuts, physical_key

class CanvasShortcuts(ScopedShortcuts):
    def __init__(self,canvas,control,plain=None,scope=None,global_control=()):
        super().__init__(canvas,control,plain,scope,global_control=global_control)
