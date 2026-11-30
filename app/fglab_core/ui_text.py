"""Cached grayscale antialiasing for small UI text, independent of Tk/GDI quality.

Only interface captions/statuses use these bitmaps. Molecular labels and plot
text remain in their existing scientific renderers. No OS font setting changes.
"""
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
import math,os
from PIL import Image,ImageDraw,ImageFont

SUPERSAMPLE=4
MAX_BYTES=8*1024*1024
MAX_ITEMS=256
_cache=OrderedDict();_bytes=0

@lru_cache(maxsize=32)
def _font(family,size,weight):
    bold=weight in ('bold','semibold');candidates=[]
    if os.name=='nt':
        folder=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'
        if 'segoe' in family.casefold():
            if 'variable' in family.casefold():candidates.append(folder/'SegUIVar.ttf')
            candidates.extend([folder/('segoeuib.ttf' if bold else 'segoeui.ttf')])
        candidates.extend([folder/('arialbd.ttf' if bold else 'arial.ttf')])
    else:candidates.append(Path('/usr/share/fonts/truetype/dejavu')/('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'))
    # Matplotlib already belongs to the runtime; its DejaVu is a final readable
    # Cyrillic fallback, without installing or downloading a replacement font.
    import importlib.util
    spec=importlib.util.find_spec('matplotlib')
    if spec and spec.origin:candidates.append(Path(spec.origin).parent/'mpl-data/fonts/ttf'/('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'))
    for path in candidates:
        try:
            face=ImageFont.truetype(str(path),size*SUPERSAMPLE)
            try:
                axes=face.get_variation_axes();values=[]
                for axis in axes:
                    name=axis['name'];name=name.decode(errors='replace') if isinstance(name,bytes) else str(name)
                    value=(700 if bold else 400) if 'weight' in name.casefold() else axis['default']
                    values.append(max(axis['minimum'],min(axis['maximum'],value)))
                face.set_variation_by_axes(values)
            except (OSError,ValueError,AttributeError):pass
            return face
        except (OSError,ValueError):continue
    return None

def bitmap(text,family,size,weight,color,width,height,ascent,advances=None):
    """Return a reused RGBA line, rendered at 4× then downsampled once."""
    global _bytes
    width=max(1,int(width));height=max(1,int(height));size=max(1,int(size))
    key=(text,family,size,weight,color,width,height,ascent,advances)
    if key in _cache:_cache.move_to_end(key);return _cache[key]
    face=_font(family,size,weight)
    if face is None:return None
    k=SUPERSAMPLE;image=Image.new('RGBA',(width*k,height*k));d=ImageDraw.Draw(image)
    if advances is None:d.text((0,ascent*k),text,font=face,fill=color,anchor='ls')
    else:
        for char,x in zip(text,advances):d.text((x*k,ascent*k),char,font=face,fill=color,anchor='ls')
    image=image.resize((width,height),Image.Resampling.LANCZOS);cost=width*height*4
    if cost<=MAX_BYTES:
        while _cache and (_bytes+cost>MAX_BYTES or len(_cache)>=MAX_ITEMS):
            _,old=_cache.popitem(last=False);_bytes-=old.width*old.height*4
        _cache[key]=image;_bytes+=cost
    return image

def cache_info():return dict(items=len(_cache),bytes=_bytes,limit_bytes=MAX_BYTES)

def measure(text,family,size,weight='normal',tracking=0):
    face=_font(family,size,weight)
    return None if face is None else face.getlength(text)/SUPERSAMPLE+tracking*max(0,len(text)-1)

def positions(text,family,size,weight='normal',tracking=0):
    face=_font(family,size,weight)
    if face is None:return None
    result=[];x=0;previous='';previous_width=0
    for index,char in enumerate(text):
        width=face.getlength(char)
        if previous:x+=(face.getlength(previous+char)-previous_width-width)/SUPERSAMPLE
        result.append(x+tracking*index);x+=width/SUPERSAMPLE;previous=char;previous_width=width
    return tuple(result)
