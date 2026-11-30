"""Supersampled viewport-only PNG export, with background trimming."""
import io, math
import numpy as np
from PIL import Image, ImageChops

def trim_background(image, padding=4):
    image = image.convert('RGB')
    background = Image.new('RGB', image.size, image.getpixel((0, 0)))
    delta = np.asarray(ImageChops.difference(image, background))
    mask = np.max(delta, axis=2) > 8
    if not mask.any():
        return image
    y, x = np.where(mask)
    box = (max(0, int(x.min()) - padding), max(0, int(y.min()) - padding), min(image.width, int(x.max()) + padding + 1), min(image.height, int(y.max()) + padding + 1))
    return image.crop(box)

def export_figure(figure, path, scale=2.0):
    scale = float(scale)
    if not np.isfinite(scale) or not 1 <= scale <= 8:
        raise ValueError('Множитель PNG: 1…8.')
    figure.canvas.draw()
    from .geometry_memory import require_memory
    w, h = figure.get_size_inches() * figure.dpi * scale
    require_memory(round(w) * round(h) * 8, 'Экспорт PNG')
    stream = io.BytesIO()
    figure.savefig(stream, format='png', dpi=figure.dpi * scale, facecolor='white')
    stream.seek(0)
    with Image.open(stream) as result:
        trim_background(result, padding=max(2, round(3 * scale))).save(path)
    return path

def decorate_gl(image, scene, scale):
    from PIL import ImageDraw, ImageFont
    from .annotations import label_candidates, visible_labels, label_positions, font_image
    from .molecular_style import atom_radii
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
