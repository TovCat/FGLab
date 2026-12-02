"""Label sizing for the two stacked optimization plots."""
from matplotlib.ticker import LogLocator,MaxNLocator,ScalarFormatter
from .plots import ScientificCanvas


class EnergyFormatter(ScalarFormatter):
    def get_offset(self):
        # The scale is part of the axis title instead of free-standing text.
        return ''


class OptimizationCanvas(ScientificCanvas):
    def __init__(self,figure,energy,ratio):
        super().__init__(figure)
        self.energy=energy
        self.ratio=ratio

    def draw(self):
        if not self._is_drawing:self.fit_labels()
        return super().draw()

    def fit_labels(self):
        w,h=self.figure.get_size_inches()*72
        font=min(10.,max(6.,min(w/40.,h/30.)))
        # Count fewer ticks when reduced type alone cannot prevent overlap.
        x_count=max(2,min(9,int(w/46)))
        y_count=max(2,min(7,int(h/34)))
        if getattr(self,'_tick_counts',None)!=(x_count,y_count):
            self._tick_counts=(x_count,y_count)
            self.ratio.xaxis.set_major_locator(MaxNLocator(nbins=x_count,integer=True))
            self.energy.yaxis.set_major_locator(MaxNLocator(nbins=y_count))
        if not isinstance(self.energy.yaxis.get_major_formatter(),EnergyFormatter):
            formatter=EnergyFormatter(useOffset=False,useMathText=True)
            formatter.set_powerlimits((0,0))
            self.energy.yaxis.set_major_formatter(formatter)
        else:formatter=self.energy.yaxis.get_major_formatter()
        formatter.set_locs(self.energy.yaxis.get_majorticklocs())
        exponent=formatter.orderOfMagnitude
        energy_label=(rf'E / ($10^{{{exponent}}}$ Eh)' if exponent else 'E / Eh')
        self.energy.set_ylabel(energy_label,fontsize=font)
        locator=self.ratio.yaxis.get_major_locator()
        if isinstance(locator,LogLocator):locator.numticks=y_count
        self.ratio.yaxis.label.set_fontsize(font)
        self.ratio.xaxis.label.set_fontsize(font)
        for axis in (self.energy,self.ratio):axis.tick_params(axis='both',labelsize=font)
