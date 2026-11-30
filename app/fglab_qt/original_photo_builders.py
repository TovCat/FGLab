# Generated from original PhotoParameters. Do not hand edit.
class OriginalPhotoBuilders:

    def build_photo_vertical(self):
        for title, key in [('Синглетов', 'singlets'), ('Триплетов', 'triplets'), ('TDA', 'tda')]:
            self.field(self.basic, title, key)
        self.td_advanced()

    def build_photo_opt(self):
        for title, key in [('Корней для отслеживания', 'excited_roots'), ('TDA', 'tda')]:
            self.field(self.basic, title, key)
        g = self.group(self.advanced, 'Отслеживание состояния · FOLLOWIROOT')
        for title, key in [('Сохранять эталонную плотность', 'excited_keep_first'), ('Минимальное перекрывание', 'excited_min_overlap'), ('Энергетическое окно, eV', 'excited_energy_window_ev')]:
            self.field(g, title, key)
        self.td_advanced()

    def build_photo_freq(self):
        if self.owner.state and self.owner.state['label'] != 'S0':
            for title, key in [('Смещение ES, bohr', 'esd_es_increment_bohr'), ('Центральные разности', 'esd_es_central_diff'), ('NumHessTransInvar', 'esd_es_trans_invar')]:
                self.field(self.basic, title, key)
            self.td_advanced()
        else:
            self.field(self.basic, 'Метод частот', 'frequency_method', {'analytic': 'Freq', 'numerical': 'NumFreq'})
            self.frequency(self.advanced)
        self.cp(self.advanced)

    def build_photo_soc(self):
        self.build_photo_vertical()

    def build_photo_esd(self):
        from .original_property_builders import vibronic
        vibronic(self)

    def build_photo_cross(self):
        self.td_advanced()

    def build_photo_ground(self):
        pass
