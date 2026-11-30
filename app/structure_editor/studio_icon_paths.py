"""Vector glyphs from the approved Studio Viewport reference."""
SHAPES = {'studio_angle': '<path d="M4 19 12 4l8 15z"/><path d="M8 16a5 5 0 0 1 7-4"/>',
 'studio_arrow': '<path d="M4 12h15M13 5l7 7-7 7"/>',
 'studio_axis': '<path d="M4 20V5M4 20h15M4 20l8-8"/><path d="m4 5-2 3m2-3 2 3m13 12-3-2m3 2-3 2"/>',
 'studio_bond1': '<path d="M4 17 20 7"/>',
 'studio_bond2': '<path d="M4 14 20 4M4 20 20 10"/>',
 'studio_bond3': '<path d="M4 11 20 1M4 17 20 7M4 23 20 13"/>',
 'studio_box': '<rect x="4" y="4" width="16" height="16" rx="1" stroke-dasharray="3 2"/>',
 'studio_calc': '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 7h8M8 12h2m4 0h2M8 16h2m4 0h2"/>',
 'studio_check': '<path d="M12 3 19 6v5c0 4.5-3 7.8-7 10-4-2.2-7-5.5-7-10V6z"/><path d="m8.5 12 2.2 2.2 4.8-5"/>',
 'studio_close': '<path d="m6 6 12 12M18 6 6 18"/>',
 'studio_dihedral': '<path d="m3 17 6-10 6 10 6-10"/><circle cx="9" cy="7" r="1"/><circle cx="15" cy="17" r="1"/>',
 'studio_eraser': '<path d="m4 14 8-10 8 6-8 10H7z"/><path d="m9 20 11 0"/>',
 'studio_expand': '<path d="M8 3H3v5M3 3l6 6M16 3h5v5M21 3l-6 6M8 21H3v-5M3 21l6-6M16 21h5v-5M21 21l-6-6"/>',
 'studio_eye': '<path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12z"/><circle cx="12" cy="12" r="2.5"/>',
 'studio_file': '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 '
                '13h8M8 17h8"/>',
 'studio_fit': '<path d="M8 3H3v5M3 3l6 6M16 3h5v5M21 3l-6 6M8 21H3v-5M3 21l6-6M16 21h5v-5M21 21l-6-6"/>',
 'studio_gear': '<circle cx="12" cy="12" r="3"/><path d="m19 13 2 1-2 4-2-1-2 2v2H9v-2l-2-2-2 1-2-4 2-1v-2l-2-1 '
                '2-4 2 1 2-2V3h6v2l2 2 2-1 2 4-2 1z"/>',
 'studio_hydrogen': '<circle cx="12" cy="12" r="8"/><path d="M12 7v10M7 12h10"/>',
 'studio_lasso': '<path d="M18 7c-2-3-9-2-12 2s-2 7 2 7 9-4 9-7-5-4-8-1-2 5 1 5 5-2 5-4"/><path d="M10 16c-2 3-1 '
                 '5 2 5"/>',
 'studio_list': '<path d="M9 5h12M9 12h12M9 19h12"/><circle cx="4" cy="5" r="1"/><circle cx="4" cy="12" '
                'r="1"/><circle cx="4" cy="19" r="1"/>',
 'studio_lock': '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
 'studio_move': '<path d="M12 2v20M2 12h20M12 2l-3 3m3-3 3 3M22 12l-3-3m3 3-3 3M12 22l-3-3m3 3 3-3M2 12l3-3m-3 3 '
                '3 3"/>',
 'studio_nodes': '<circle cx="5" cy="6" r="2"/><circle cx="18" cy="5" r="2"/><circle cx="12" cy="18" r="2"/><path '
                 'd="m7 7 9-1M6 8l5 8m6-9-4 9"/>',
 'studio_open': '<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2l-2 9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path '
                'd="M3 10h18"/>',
 'studio_optimize': '<path d="m12 3 1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7z"/><path d="m19 16 .8 '
                    '2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z"/>',
 'studio_orbit': '<circle cx="12" cy="12" r="3"/><ellipse cx="12" cy="12" rx="10" ry="5" transform="rotate(-35 12 '
                 '12)"/><path d="m19 4 2 1-1 2"/>',
 'studio_periodic': '<rect x="3" y="3" width="5" height="5" rx="1"/><rect x="10" y="3" width="5" height="5" '
                    'rx="1"/><rect x="17" y="3" width="4" height="5" rx="1"/><rect x="3" y="10" width="5" '
                    'height="5" rx="1"/><rect x="10" y="10" width="5" height="5" rx="1"/><rect x="17" y="10" '
                    'width="4" height="5" rx="1"/><rect x="3" y="17" width="5" height="4" rx="1"/><rect x="10" '
                    'y="17" width="5" height="4" rx="1"/><rect x="17" y="17" width="4" height="4" rx="1"/>',
 'studio_pin': '<path d="M12 22s7-6.2 7-12a7 7 0 1 0-14 0c0 5.8 7 12 7 12z"/><circle cx="12" cy="10" r="2"/>',
 'studio_plus': '<path d="M12 5v14M5 12h14"/>',
 'studio_pointer': '<path d="m5 3 14 10-7 1-3 7z"/>',
 'studio_project': '<path d="M3 6h7l2 2h9v11H3z"/><path d="M3 10h18"/>',
 'studio_help': '<circle cx="12" cy="12" r="9"/><path d="M9.4 9a2.7 2.7 0 1 1 4 2.4c-1 .7-1.4 1.1-1.4 2.2m0 3h.01"/>',
 'studio_redo': '<path d="m15 14 5-5-5-5"/><path d="M20 9h-9a6 6 0 0 0 0 12h2"/>',
 'studio_ruler': '<path d="M4 20 20 4M7 17l-2-2m6-1-2-2m6-1-2-2m6-1-2-2"/><path d="M4 20h5M20 4v5"/>',
 'studio_save': '<path d="M5 3h12l4 4v14H3V3z"/><path d="M7 3v6h10V3M7 21v-8h10v8"/>',
 'studio_smiles': '<path d="M4 5h16v14H4z"/><path d="M7 9h.01M17 9h.01M8 14c2 3 6 3 8 0"/>',
 'studio_undo': '<path d="M9 14 4 9l5-5"/><path d="M4 9h9a6 6 0 0 1 0 12h-2"/>'}
