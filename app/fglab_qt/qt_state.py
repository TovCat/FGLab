"""Observable, serializable application values backed by native Qt signals.

Widgets do not own scientific parameter values. Multiple forms may bind the
same field while project snapshots remain ordinary Python dictionaries.
"""
from PySide6.QtCore import QObject,Signal,Property

class FieldValue(QObject):
    changed=Signal(object)
    def __init__(self,data,key,parent=None):
        super().__init__(parent);self.data=data;self.key=key
    def get(self):return self.data[self.key]
    def set(self,value):
        if self.data.get(self.key)==value:return
        self.data[self.key]=value;self.changed.emit(value)
    value=Property(object,get,set,notify=changed)

def field(value,parent=None):return FieldValue({'value':value},'value',parent)
def fields(data,parent=None):return {key:FieldValue(data,key,parent) for key in data}

class FormFields:
    """Create observable QObjects only for fields read by this property form."""
    def __init__(self,data,owner):
        self.data=data;self.owner=owner;self.bound={}
    def __contains__(self,key):return key in self.data
    def __getitem__(self,key):
        if key not in self.data:raise KeyError(key)
        if key not in self.bound:
            field=FieldValue(self.data,key,self.owner)
            field.changed.connect(self.owner.refresh)
            self.bound[key]=field
        return self.bound[key]
