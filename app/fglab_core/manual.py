"""Open the bundled, offline reference with the system's HTML application."""
from pathlib import Path
import os,webbrowser

def open_manual(root):
    path=(Path(root)/'docs/manual.html').resolve()
    if not path.is_file():raise FileNotFoundError('Файл руководства не найден: '+str(path))
    if os.name=='nt':os.startfile(str(path))
    elif not webbrowser.open(path.as_uri()):
        raise RuntimeError('Не удалось открыть браузер. Откройте файл вручную: '+str(path))
    return path
