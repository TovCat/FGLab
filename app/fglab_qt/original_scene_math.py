"""PIL overlays used for Qt illustration export."""
import numpy as np
def decorate_gl(image, scene, scale):
    from PIL import Image, ImageDraw, ImageFont
    from fglab_core.annotations import label_candidates, visible_labels, label_positions, font_image
    from fglab_core.molecular_style import atom_radii
    width, height = image.size
    draw = ImageDraw.Draw(image)
    for point, name, color in getattr(scene, 'world_labels', []):
        pixels, _ = scene.camera.project(np.array([point]), width, height)
        x, y = pixels[0]
        draw.text((x + 3 * scale, y - 14 * scale), name, fill=color, font=ImageFont.truetype(str(__import__('matplotlib').font_manager.findfont('DejaVu Sans')), max(9, round(12 * scale))))
    xyz = scene.guest_xyz @ scene.pose[:3, :3].T + scene.pose[:3, 3]
    if not len(xyz):
        return
    pixels, depth = scene.camera.project(xyz, width, height)
    ids = list(range(len(xyz))) if scene.numbering else scene.selected if scene.selection_labels else []
    if getattr(scene, 'hide_hydrogens', False):
        ids = [i for i in ids if scene.guest_elements[i] != 'H']
    ids = label_candidates(pixels, ids, width, height, selected=scene.selected)
    radii = np.full(len(xyz), 0.38 * height / (2 * scene.camera.half_height))
    if getattr(scene, 'hide_hydrogens', False):
        radii[np.array(scene.guest_elements) == 'H'] = 0
    ids = visible_labels(pixels, depth, radii, ids)
    labels = {i: Image.fromarray(font_image(str(i + 1), i in scene.selected)[::-1]).resize((round(font_image(str(i + 1), i in scene.selected).shape[1] * scale), round(font_image(str(i + 1), i in scene.selected).shape[0] * scale)), Image.Resampling.LANCZOS) for i in ids}
    positions = label_positions(pixels, ids, {i: label.size for i, label in labels.items()})
    for i, label in labels.items():
        x, y = positions[i]
        image.paste(label, (round(x - label.width / 2), round(y - label.height / 2)), label)
