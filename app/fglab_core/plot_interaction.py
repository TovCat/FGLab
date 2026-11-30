"""Matplotlib hit testing and transactional canvas gestures."""
import numpy as np


def has_control(event):
    return ('ctrl' in (getattr(event, 'modifiers', None) or ()) or
            any(key in ('ctrl', 'control') for key in (event.key or '').split('+')))


class PlotInteraction:
    def hit_target(self, event):
        """Return a document ID and the component beneath the pointer."""
        if event.x is None or event.y is None:
            return None, None
        candidates = []
        point = event.x, event.y
        renderer = self.adapter.figure.canvas.get_renderer()

        def add(priority, key, part, artist):
            if artist is not None and artist.get_visible() and artist.contains(event)[0]:
                candidates.append((priority, key, part))

        for key, obj in self.document.objects.items():
            layer = self.document.objects.get(self.document.parent_layer(obj))
            if not obj.properties.get('visible', True) or (layer and not layer.properties.get('visible', True)):
                continue
            artist = self.adapter.artists.get(key)
            if artist is None:
                continue
            add(5, key, 'series', self.adapter.markers.get(key))
            if obj.kind in ('shape','picture') and key in self.selected():
                axes=self.adapter.artists[self.document.parent_layer(obj)]
                p=obj.properties
                endpoint=axes.transAxes.transform((p['x']+p['width'],p['y']+p['height']))
                if np.hypot(*(endpoint-np.asarray(point)))<=8:
                    candidates.append((12,key,'resize'))
            kind = obj.kind
            if kind == 'axis' and not obj.data.get('render_only'):
                axes, coord = artist
                axis = getattr(axes, coord + 'axis')
                if not axis.get_visible():
                    continue
                for tick in (*axis.get_major_ticks(), *axis.get_minor_ticks()):
                    for label in (tick.label1, tick.label2):
                        if label.get_visible() and label.get_text() and label.get_window_extent(renderer).contains(*point):
                            candidates.append((8, key, 'ticks'))
                add(1, key, 'ticks', axis)
            elif kind == 'layer':
                if artist.title.get_text():
                    add(9, key, 'title', artist.title)
                box = artist.bbox
                if (box.padded(5).contains(*point) and
                        min(abs(event.x-box.x0), abs(event.x-box.x1),
                            abs(event.y-box.y0), abs(event.y-box.y1)) <= 5):
                    candidates.append((2, key, 'layout'))
            elif kind == 'colorbar':
                if artist.ax.get_visible() and artist.ax.get_window_extent(renderer).contains(*point):
                    candidates.append((7, key, 'layout'))
            elif kind == 'bar':
                for patch in artist.patches:
                    add(5, key, 'series', patch)
            elif kind == 'errorbar':
                add(5, key, 'series', artist.lines[0])
            elif kind not in ('page', 'group', 'axis'):
                try:
                    part=kind
                    if kind=='text':
                        if not artist.get_text():
                            continue
                        if obj.data.get('transform')=='axis-label':
                            if not self.document.objects[obj.parent].properties['visible']:
                                continue
                            part='axis-label'
                    add({'legend': 10, 'text': 9, 'line': 5, 'scatter': 5}.get(kind, 3),
                        key, part, artist)
                except (ValueError, AttributeError, TypeError):
                    pass
        return max(candidates, key=lambda item: item[0])[1:] if candidates else (None, None)

    def hit(self, event):
        return self.hit_target(event)[0]

    def view_axes(self, axes, coordinate=None):
        """Find the editable primary axes that own the viewport."""
        if axes is None or axes.name != 'rectilinear':
            return {}
        nodes = self.document.objects
        if any(o.kind == 'axis' and o.data.get('render_only') and
               self.adapter.artists.get(self.document.parent_layer(o)) is axes for o in nodes.values()):
            return {}
        return {o.data['coordinate']: o.id for o in nodes.values()
                if o.kind == 'axis' and not o.data.get('linked') and
                self.adapter.artists[o.id][0] is axes and
                (coordinate is None or o.data['coordinate'] == coordinate)}

    def viewport(self, axes, coordinate=None):
        result = {}
        for c, key in self.view_axes(axes, coordinate).items():
            axis = getattr(axes, c + 'axis')
            limits = getattr(axes, 'get_' + c + 'lim')()
            transform = axis.get_transform().frozen()
            transformed = np.asarray(transform.transform(limits), float)
            if not np.isfinite(transformed).all() or transformed[0] == transformed[1]:
                continue
            i = 0 if c == 'x' else 1
            result[c] = (key, limits, getattr(axes, 'get_autoscale' + c + '_on')(),
                         transform, transformed, axes.bbox.min[i], axes.bbox.size[i])
        return result

    def view_patches(self, view, proposed):
        patches = {}
        for c, limits in proposed.items():
            if tuple(limits) == tuple(view[c][1]):
                continue
            patches[view[c][0]] = {'properties': {
                'minimum': float(min(limits)), 'maximum': float(max(limits)), 'auto': False}}
        return patches

    def press(self, event):
        if self.busy or event.button != 1:
            return
        self.cancel_canvas_drag()
        previous = self.selected()
        key, part = self.hit_target(event)
        control = has_control(event)
        drag = self.drag = {'kind': 'click', 'pixels': (event.x, event.y), 'key': key,
                            'control': control, 'previous': previous}
        axes = event.inaxes
        if control:
            view = self.viewport(axes)
            if view:
                drag.update(kind='pan', axes=axes, view=view)
            return
        if self.interaction_mode() == 'Масштаб' and axes is not None:
            view = self.viewport(axes)
            if view and event.xdata is not None and event.ydata is not None:
                self.select([])
                drag.update(kind='zoom', axes=axes, view=view, start=(event.xdata, event.ydata))
                return
        if not previous:
            self.select([key] if key else [])
        if key is None:
            return
        obj = self.document.objects[key]
        artist = self.adapter.artists[key]
        if part == 'ticks' and not obj.data.get('linked'):
            axes, coord = artist
            view = self.viewport(axes, coord)
            if view:
                drag.update(kind='scale', axes=axes, view=view)
        elif part in ('axis-label', 'title', 'text', 'legend', 'layout','shape','picture','resize'):
            self.prepare_layout_drag(drag, obj, artist, part)

    def prepare_layout_drag(self, drag, obj, artist, part):
        if part in ('shape','picture','resize'):
            axes=self.adapter.artists[self.document.parent_layer(obj)]
            p=dict(obj.properties)
            origin=(p['x']+p['width'],p['y']+p['height']) if part=='resize' else (p['x'],p['y'])
            drag.update(kind='resize' if part=='resize' else 'decoration',artist=artist,
                        transform=axes.transAxes.frozen(),origin=axes.transAxes.transform(origin),original=p)
            return
        if part == 'legend':
            owner = self.adapter.artists[self.document.parent_layer(obj)]
            transform = owner.transAxes if hasattr(owner, 'transAxes') else owner.transFigure
            bbox = artist.get_window_extent(self.adapter.figure.canvas.get_renderer())
            drag.update(kind=part, artist=artist, transform=transform.frozen(),
                        origin=np.asarray((bbox.x0, bbox.y0)),
                        original=(artist._bbox_to_anchor, artist._loc))
            return
        if part == 'layout':
            axes = artist.ax if obj.kind == 'colorbar' else artist
            position = tuple(obj.properties['position'])
            transform = self.adapter.figure.transFigure.frozen()
            drag.update(kind=part, artist=axes, transform=transform,
                        origin=transform.transform(position[:2]), original=position)
            return
        if part == 'axis-label':
            owner, coord = self.adapter.artists[obj.parent]
            artist = owner, coord
            axis = getattr(owner, coord + 'axis')
            text, transform = axis.label, owner.transAxes
            automatic = axis._autolabelpos
        elif part == 'title':
            text, transform = artist.title, artist.transAxes
            automatic = artist._autotitlepos
        else:
            if obj.data.get('transform') == 'limited':
                return
            text, transform = artist, artist.get_transform()
            automatic = None
        original = (text.get_transform(), text.get_position(), automatic)
        drag.update(kind=part, artist=text, owner=artist, transform=transform.frozen(),
                    live_transform=transform, origin=original[0].transform(original[1]), original=original)

    def motion(self, event):
        drag = self.drag
        if not drag or drag['kind'] == 'click' or event.x is None or event.y is None:
            return
        delta = np.asarray((event.x, event.y)) - drag['pixels']
        if not drag.get('active'):
            if np.hypot(*delta) < 4 * getattr(self.adapter.figure.canvas, 'device_pixel_ratio', 1):
                return
            drag['active'] = True
            if drag['kind'] not in ('pan', 'zoom') and self.selected() != [drag['key']]:
                self.select([drag['key']])
            drag['highlights'] = [(a, a.get_visible()) for a in self.adapter.selection_artists]
            for artist, _ in drag['highlights']:
                if getattr(artist,'target',None) is not drag.get('artist') or 'artist' not in drag:
                    artist.set_visible(False)
        kind = drag['kind']
        if kind == 'zoom':
            from matplotlib.patches import Rectangle
            self.clear_zoom_box()
            axes = drag['axes']
            start, end = axes.transAxes.inverted().transform((drag['pixels'], (event.x, event.y)))
            self.zoom_box = Rectangle(np.minimum(start, end), *abs(end-start), transform=axes.transAxes,
                                      facecolor='#12a6ab', alpha=.15, edgecolor='#118B80')
            self.zoom_box._studio_overlay = True
            axes.add_artist(self.zoom_box)
        elif kind in ('pan', 'scale'):
            proposed = {}
            for c, (_, old, _, transform, bounds, low_pixel, size) in drag['view'].items():
                i = 0 if c == 'x' else 1
                if not delta[i]:
                    proposed[c] = old
                    continue
                if kind == 'pan':
                    value = bounds - delta[i] / size * np.diff(bounds)[0]
                else:
                    fixed = int(drag['pixels'][i] < low_pixel + size / 2)
                    moving = 1 - fixed
                    distance = drag['pixels'][i] - (low_pixel+fixed*size)
                    length = (distance+delta[i])/distance
                    value = bounds.copy()
                    value[moving] = bounds[fixed] + (bounds[moving]-bounds[fixed]) / max(length, .05)
                limits = self.inverse_limits(transform, value)
                proposed[c] = limits if limits is not None else drag.get('preview',{}).get(c,old)
            if proposed:
                self.preview_limits(drag['axes'], proposed)
                drag['preview'] = proposed
                drag['patches'] = self.view_patches(drag['view'], proposed)
        else:
            drag['keep_aspect']=('shift' in (getattr(event,'modifiers',None) or ()) or 'shift' in (event.key or ''))
            self.preview_layout(drag, delta)
        if not self.paint_drag(drag):
            self.schedule_draw()

    def paint_drag(self, drag):
        return False

    @staticmethod
    def inverse_limits(transform, value):
        with np.errstate(all='ignore'):
            limits = np.asarray(transform.inverted().transform(value), float)
        if np.isfinite(limits).all() and limits[0] != limits[1] and np.isfinite(limits[1]-limits[0]):
            if np.allclose(transform.transform(limits), value, rtol=1e-9, atol=1e-10):
                return tuple(limits)
        return None

    @staticmethod
    def preview_limits(axes, values, automatic=None):
        for c, limits in values.items():
            getattr(axes, 'set_' + c + 'lim')(*limits, auto=False if automatic is None else automatic[c])

    def preview_layout(self, drag, delta):
        kind, artist, key = drag['kind'], drag['artist'], drag['key']
        point = drag['transform'].inverted().transform(drag['origin']+delta)
        if not np.isfinite(point).all():
            return
        x, y = map(float, point)
        if kind in ('decoration','resize'):
            from dataclasses import replace
            from .plot_objects import style_decoration
            original=drag['original']
            properties={'x':x,'y':y}
            if kind=='resize':
                w,h=x-original['x'],y-original['y']
                obj=self.document.objects[key]
                if obj.kind=='picture' or obj.data.get('primitive')!='line':
                    w,h=max(.005,w),max(.005,h)
                if original.get('lock_aspect',False) or drag.get('keep_aspect'):
                    h=w*original['height']/original['width'] if original['width'] else h
                properties={'width':w,'height':h}
            obj=self.document.objects[key]
            style_decoration(artist,replace(obj,properties={**original,**properties}))
            patch={'properties':properties}
        elif kind == 'legend':
            artist.set_bbox_to_anchor(None)
            artist.set_loc((x, y))
            patch = {'properties': {'location': [x,y], 'anchor': ''}}
        elif kind == 'layout':
            position = [x, y, *drag['original'][2:]]
            artist.set_position(position)
            patch = {'properties': {'position': position}}
        elif kind == 'text':
            artist.set_position((x,y))
            patch = {'properties': {'x': x, 'y': y}}
        else:
            if kind == 'axis-label':
                axes, coordinate = drag['owner']
                getattr(axes, coordinate + 'axis').set_label_coords(x,y,transform=drag['live_transform'])
            else:
                drag['owner']._autotitlepos = False
                artist.set_transform(drag['live_transform'])
                artist.set_position((x,y))
            data=self.document.objects[key].data
            if kind == 'axis-label':
                patch={'properties':{'x':x,'y':y},'data':{**data,'automatic':False}}
            else:
                patch={'data':{**data,'title_xy':[x,y]}}
        drag['patches'] = {key: patch}

    def clear_zoom_box(self):
        if getattr(self, 'zoom_box', None) is not None:
            self.zoom_box.remove()
            self.zoom_box = None

    def restore_canvas_drag(self, drag):
        if not drag.get('active'):
            return
        kind = drag['kind']
        if kind == 'zoom':
            self.clear_zoom_box()
        elif kind in ('pan','scale'):
            view = drag['view']
            self.preview_limits(drag['axes'], {c: v[1] for c,v in view.items()},
                                {c: v[2] for c,v in view.items()})
        else:
            artist, original = drag['artist'], drag['original']
            if kind in ('decoration','resize'):
                from dataclasses import replace
                from .plot_objects import style_decoration
                style_decoration(artist,replace(self.document.objects[drag['key']],properties=original))
            elif kind == 'legend':
                artist._bbox_to_anchor = original[0]
                artist.set_loc(original[1])
            elif kind == 'layout':
                artist.set_position(original)
            else:
                artist.set_transform(original[0])
                artist.set_position(original[1])
                if kind == 'axis-label':
                    axes, coordinate = drag['owner']
                    getattr(axes, coordinate + 'axis')._autolabelpos = original[2]
                elif kind == 'title':
                    drag['owner']._autotitlepos = original[2]
        for artist, visible in drag.get('highlights', ()):
            artist.set_visible(visible)
        self.schedule_draw()

    def cancel_canvas_drag(self):
        drag = self.drag
        self.drag = None
        if drag:
            self.restore_canvas_drag(drag)

    def release(self, event):
        drag = self.drag
        if not drag or event.button != 1:
            return
        if drag['kind'] != 'click':
            self.motion(event)
        self.drag = None
        self.restore_canvas_drag(drag)
        if not drag.get('active'):
            key, previous = drag['key'], drag['previous']
            if drag['control'] and key:
                self.select([k for k in previous if k!=key] if key in previous else previous+[key])
            elif not drag['control'] and previous:
                direct=getattr(self,'direct_selection',None)
                self.select([key] if direct is not None and direct.isChecked() and key and key not in previous else [])
            return
        kind = drag['kind']
        patches = drag.get('patches', {})
        if kind == 'zoom' and event.inaxes is drag['axes'] and event.xdata is not None and event.ydata is not None:
            end = event.xdata, event.ydata
            pairs = {c: (drag['start'][i],end[i]) for i,c in enumerate(('x','y')) if c in drag['view']}
            if pairs and all(low != high for low,high in pairs.values()):
                patches = self.view_patches(drag['view'], pairs)
        if patches:
            label = {'pan': 'Сдвиг области просмотра', 'scale': 'Пределы шкалы',
                     'zoom': 'Масштабирование'}.get(kind, 'Перемещение объекта')
            self.safe(lambda: self.document.changes(patches, label))

    def scroll(self, event):
        if self.busy or self.drag or not has_control(event) or not event.step:
            return
        view = self.viewport(event.inaxes)
        proposed = {}
        for c, (_, _, _, transform, bounds, low_pixel, size) in view.items():
            pixel = event.x if c == 'x' else event.y
            center = bounds[0] + (pixel-low_pixel)/size * np.diff(bounds)[0]
            limits = self.inverse_limits(transform, center+(bounds-center)*1.2**(-np.clip(event.step,-12,12)))
            if limits is not None:
                proposed[c] = limits
        patches = self.view_patches(view, proposed)
        if patches:
            self.safe(lambda: self.document.changes(patches,'Масштабирование',merge=('wheel',tuple(patches))))

    def fit(self):
        self.safe(lambda: self.document.changes(self.adapter.fit_limits(), 'Уместить'))
