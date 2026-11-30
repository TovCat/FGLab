"""Redraw only selection markers; regular full draws and export retain all artists."""
class MarkerLayer:
    def __init__(self,canvas,artists):
        self.canvas=canvas;self.artists=tuple(artists);self.backgrounds=None
        for artist in self.artists:artist.set_animated(True)
        self.connection=canvas.mpl_connect('draw_event',self.full_draw)
    def disconnect(self):
        self.canvas.mpl_disconnect(self.connection);self.backgrounds=None
        for artist in self.artists:artist.set_animated(False)
    def full_draw(self,event):
        canvas=self.canvas;self.backgrounds=None
        if event.canvas is not canvas or canvas.is_saving():return
        axes=tuple(dict.fromkeys(a.axes for a in self.artists))
        if sum(ax.bbox.width*ax.bbox.height*4 for ax in axes)<=32*1024**2:
            self.backgrounds=[(ax,canvas.copy_from_bbox(ax.bbox)) for ax in axes]
            self.pixel_size=canvas.get_width_height(physical=True)
            self.renderer=event.renderer
        for a in self.artists:a.axes.draw_artist(a)
    def update(self):
        c=self.canvas
        if (not self.backgrounds or c.figure.stale or c._draw_pending or c.is_saving()
                or self.renderer is not getattr(c,'renderer',None)
                or self.pixel_size!=c.get_width_height(physical=True)):
            c.draw_idle();return
        for ax,background in self.backgrounds:c.restore_region(background)
        for a in self.artists:a.axes.draw_artist(a)
        for ax,_ in self.backgrounds:c.blit(ax.bbox)
