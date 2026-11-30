"""Redaction for a local, shareable copy of the environment diagnostic."""
import re

_SECRET_LINE=re.compile(r'(?im)^.*(?:authorization|password|passwd|secret|api[_-]?key|(?:^|[^a-z])(?:access[_-]?|refresh[_-]?|api[_-]?)?token(?:[^a-z]|$)|bearer|endpoint\.json|(?:process[_ ]*)?environ(?:ment)?\s*[=:{]).*$')
_WIN_PATH=re.compile(r'''(?i)(?:[a-z]:[\\/]|\\\\)[^\r\n"'<>|;,]*''')
_POSIX_PATH=re.compile(r'''(?<![\w/])/(?!/)[^\r\n"'<>|;,]+''')
_URL=re.compile(r'https?://[^\s\]"<>]+',re.I)

def sanitize(report,roots=()):
    report=_SECRET_LINE.sub('<скрыто>',report)
    for root,mark in sorted(roots,key=lambda r:len(str(r[0])),reverse=True):
        if not root:continue
        for variant in {str(root),str(root).replace('\\','/'),str(root).replace('/','\\')}:
            if len(variant)>2:
                report=re.sub(re.escape(variant)+r'(?=[\\/\s"\']|$)',lambda m:mark,report,flags=re.I)
    report=_URL.sub('<адрес>',report)
    report=_WIN_PATH.sub('<путь>',report)
    report=_POSIX_PATH.sub('<путь>',report)
    # A sanitized root may still expose a file or subfolder name.
    return re.sub(r'(<(?:проект|папка проектов|домашняя папка)>)[\\/][^\r\n"\'<>|;,]+',r'\1/…',report)
