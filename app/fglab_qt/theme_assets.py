"""Small, bounded vector assets for stylesheet controls in the active palette."""
from collections import OrderedDict
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtGui import QColor


def control_arrows(application,ink,disabled):
    state=getattr(application,'_control_arrow_assets',None)
    if state is None:
        directory=TemporaryDirectory(prefix='fglab-qt-controls-')
        state=(directory,OrderedDict());application._control_arrow_assets=state
        application.aboutToQuit.connect(directory.cleanup)
    directory,cache=state
    colors=(QColor(ink).name(),QColor(disabled).name())
    if colors in cache:cache.move_to_end(colors);return cache[colors]
    result={}
    for suffix,color in zip(('', '_disabled'),colors):
        for direction,angle in [('down',0),('left',90),('up',180),('right',270)]:
            key=direction+suffix;path=Path(directory.name)/(color[1:]+'-'+direction+'.svg')
            path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12"><g transform="rotate({angle} 6 6)"><path d="M3 4.5 L6 7.5 L9 4.5" fill="none" stroke="{color}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></g></svg>',encoding='utf-8');result[key]=path.as_posix()
    cache[colors]=result
    while len(cache)>32:
        _,old=cache.popitem(last=False);retained={p for item in cache.values() for p in item.values()}
        for name in set(old.values())-retained:Path(name).unlink(missing_ok=True)
    return result
