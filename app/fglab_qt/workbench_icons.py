"""Vector artwork from the approved Polymer and Surface workbenches."""
PATHS = {'menu': '<path d="M4 6h16M4 12h16M4 18h16"/>', 'link': '<path d="m10 13 4-4m-7 7 2-2m4-4 2-2"/><path d="M8 14 6 16a3 3 0 1 1-4-4l4-4a3 3 0 0 1 4 0m4 2 2-2a3 3 0 1 0-4-4l-4 4"/><path d="m14 14 4-4"/>', 'list': '<path d="M8 6h12M8 12h12M8 18h12M4 6h.1m-.1 6h.1m-.1 6h.1"/>', 'plot': '<path d="M3 4v16h18M6 15l4-5 4 2 6-6"/>', 'play': '<path d="m8 5 11 7-11 7z"/>', 'arrow': '<path d="m8 5 7 7-7 7"/>', 'plus': '<path d="M12 5v14M5 12h14"/>', 'settings': '<path d="M3 7h5m4 0h9M3 12h10m4 0h4M3 17h3m4 0h11"/><circle cx="10" cy="7" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="8" cy="17" r="2"/>', 'download': '<path d="M12 3v12m-4-4 4 4 4-4M5 17v4h14v-4"/>', 'layers': '<path d="m12 3 9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5"/>', 'x': '<path d="m6 6 12 12M18 6 6 18"/>', 'check': '<path d="m5 12 4 4L19 6"/>', 'more': '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>', 'map': '<path d="m3 7 6-3 6 3 6-3v14l-6 3-6-3-6 3Zm6-3v14m6-11v14"/>', 'guest': '<circle cx="12" cy="7" r="4"/><path d="m3 17 9-4 9 4-9 4Zm9-6v4"/>', 'cube': '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9zM4 8l8 4 8-4m-8 4v9"/>', 'point': '<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2"/>'}

PATHS.update({
 'select-all':'<path stroke-dasharray="2 2" d="M3 3h18v18H3z"/><path d="m8 13 3 3 6-7"/>',
 'fragment':'<path d="m9 10 5 4"/><circle cx="7" cy="8" r="3"/><circle cx="16" cy="16" r="3"/><path stroke-dasharray="2 2" d="M2 3h20v18H2z"/>',
 'cut':'<circle cx="6" cy="7" r="3"/><circle cx="6" cy="17" r="3"/><path d="m8 9 13 11M8 15 21 4"/>',
 'mirror-x':'<path d="M12 3v18M3 17V7l6 5zM21 17V7l-6 5z"/>',
 'mirror-y':'<path d="M3 12h18M7 3h10l-5 6zM7 21h10l-5-6z"/>',
 'invert':'<path stroke-dasharray="2 2" d="M3 3h12v12H3z"/><path d="M9 9h12v12H9z"/>',
 'up-folder':'<path d="M3 20V6h6l2 2h10v12zM12 17v-6m-3 3 3-3 3 3"/>',
 'new-folder':'<path d="M3 20V6h6l2 2h10v12zM12 11v6m-3-3h6"/>',
 'table':'<path d="M4 5h16v14H4zM4 10h16M4 15h16M10 5v14"/>',
})

def svg(key,size,color):
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24"><g fill="none" stroke="{color}" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">{PATHS[key]}</g></svg>'
