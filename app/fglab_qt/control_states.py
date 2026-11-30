"""Unavailable controls on a light Studio panel: secondary fill + broken outline.

Scope the rule to the actual paper surface; a dark rail can share its window.
No opacity on the widget tree, graphics effect, event filter or layout changes.
"""
from PySide6.QtGui import QColor

def paper_disabled(surface,*selectors):
    color=QColor(surface)
    if not color.isValid() or color.lightnessF()<.65:return ''
    return ','.join(s+':disabled' for s in selectors)+' {background-color:#dce3e1;color:#52635f;border:1px dashed #99aaa5;}'
