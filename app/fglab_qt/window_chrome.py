"""Native Windows caption colours; Windows 10 dark-mode fallback, no custom frame."""
def apply(window,palette):
    import os
    if os.name!='nt' or not window.isWindow():return
    from PySide6.QtCore import Qt
    if window.windowFlags()&Qt.WindowType.FramelessWindowHint:return
    palette=getattr(window,'_fglab_caption_palette',palette);signature=palette['caption'],palette['captionInk']
    import ctypes as c
    try:
        hwnd=int(window.winId());key=(hwnd,signature)
        if getattr(window,'_fglab_caption_colors',None)==key:return
        dwm=c.windll.dwmapi.DwmSetWindowAttribute;dark=int(sum(int(signature[0][i:i+2],16)*weight for i,weight in ((1,.2126),(3,.7152),(5,.0722)))<128);value=c.c_int(dark);results={}
        result=int(dwm(c.c_void_p(hwnd),20,c.byref(value),c.sizeof(value)));results[20]=result
        if result:results[19]=int(dwm(c.c_void_p(hwnd),19,c.byref(value),c.sizeof(value)))
        for attribute,color in ((35,signature[0]),(36,signature[1])):
            value=c.c_uint(int(color[5:7]+color[3:5]+color[1:3],16));results[attribute]=int(dwm(c.c_void_p(hwnd),attribute,c.byref(value),c.sizeof(value)))
        window._fglab_caption_result=results
        if any(v==0 for v in results.values()):window._fglab_caption_colors=key
    except (AttributeError,OSError,ValueError):return
