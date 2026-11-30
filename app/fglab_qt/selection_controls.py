"""Signal-safe updates of native Qt option lists."""
from PySide6.QtCore import QSignalBlocker

def set_options(combo,labels):
    current=combo.currentText();block=QSignalBlocker(combo);combo.clear();combo.addItems([str(v) for v in labels]);combo.setCurrentIndex(combo.findText(current))
def options(combo):return [combo.itemText(i) for i in range(combo.count())]
def bind_options(combo,value,labels,callback=None):
    combo.addItems(labels);combo.setCurrentText(str(value.get()));combo.currentTextChanged.connect(value.set)
    def changed(data):
        if combo.currentText()!=str(data):
            block=QSignalBlocker(combo);combo.setCurrentIndex(combo.findText(str(data)))
    value.changed.connect(changed)
    if callback:combo.activated.connect(lambda *unused:callback())
    return combo
