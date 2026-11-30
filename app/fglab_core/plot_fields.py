"""Shared existing Plot Studio property schema; no GUI imports."""
DASHES={'Длинный штрих':(9,3),'Короткий штрих':(2,2),'Две точки':(6,2,1,2,1,2)}
DASH_STYLES=['-','--','-.',':',*DASHES,'None']
MARKERS=['Исходный','None','o','s','^','v','<','>','D','d','p','h','+','P','x','X','*','.','|','_']
STROKE_NAMES={'None':'Без обозначения','-':'Сплошная','--':'Штриховая','-.':'Штрихпунктир',':':'Точечная',
              'o':'Круг','s':'Квадрат','^':'Треугольник вверх','v':'Треугольник вниз','<':'Влево','>':'Вправо',
              'D':'Ромб','d':'Узкий ромб','p':'Пятиугольник','h':'Шестиугольник','+':'Плюс','P':'Плотный плюс',
              'x':'Крест','X':'Плотный крест','*':'Звезда','.':'Точка','|':'Вертикальная','_':'Горизонтальная'}
LINE=[('Цвет','color','color'),('Толщина','linewidth','width'),('Линия','linestyle',DASH_STYLES),('Прозрачность','alpha','float'),('Маркер','marker',MARKERS),('Размер маркера','markersize','float'),('Прозрачность маркера','marker_alpha','float'),('Заливка маркера','markerfacecolor','color'),('Контур маркера','markeredgecolor','color'),('Толщина контура','markeredgewidth','width'),('Заливка под кривой','fill','bool'),('Прозрачность заливки','fill_alpha','float'),('Основание заливки','fill_baseline','float'),('Порядок','zorder','float')]
MAP=[('Палитра','cmap',['viridis','plasma','inferno','magma','cividis','coolwarm','RdBu_r','Spectral_r','Blues','Greys','turbo']),('Автоцвет','color_auto','bool'),('Минимум','vmin','float'),('Максимум','vmax','float'),('Нормирование','normalization',['Исходное','linear','log','symlog','centered'])]
SCHEMA={
 'page':[('Ширина, дюймы','width','float'),('Высота, дюймы','height','float'),('DPI','dpi','float'),('Фон','background','color')],
 'layer':[('Заголовок','title','str'),('Размер заголовка','titlesize','float'),('Фон','background','color'),('Положение x y w h','position','vector')],
 'line':LINE,
 'errorbar':LINE+[('Цвет погрешности','error_color','color'),('Толщина погрешности','error_width','width'),('Размер шапки','capsize','float')],
 'scatter':[('Заливка','color','color'),('Контур','edgecolor','color'),('Толщина контура','linewidth','width'),('Размер','markersize','float'),('Маркер','marker',[m for m in MARKERS if m!='None']),('Прозрачность','alpha','float'),('Порядок','zorder','float')],
 'bar':[('Заливка','color','color'),('Контур','edgecolor','color'),('Толщина контура','linewidth','width'),('Прозрачность','alpha','float'),('Штриховка','hatch',['','/','\\','|','-','+','x','.','o']),('Порядок','zorder','float')],
 'map':MAP+[('Прозрачность','alpha','float'),('Порядок','zorder','float')],
 'contour':MAP+[('Прозрачность','alpha','float'),('Порядок','zorder','float')],
 'collection':[('Прозрачность','alpha','float'),('Порядок','zorder','float')],
 'axis':[('Название','label','str'),('Минимум','minimum','float'),('Максимум','maximum','float'),('Автоматические пределы','auto','bool'),('Шкала','scale',['linear','log','symlog','logit']),('Обратить ось','inverted','bool'),('Исходные деления','original_ticks','bool'),('Основной шаг (0 авто)','step','float'),('Промежуточных','minor','int'),('Формат чисел','format',['Исходный','g','.0f','.1f','.2f','.3f','.4f','.2e']),('Цвет оси','color','color'),('Толщина','linewidth','width'),('Положение оси','spine_position',['исходное','край','центр','ноль']),('Противоположная рамка','opposite','bool'),('Длина делений','ticklength','float'),('Направление','direction',['in','out','inout']),('Размер названия','labelsize','float'),('Семейство','fontfamily',['DejaVu Sans','Arial','Times New Roman','Segoe UI','sans-serif','serif']),('Начертание','fontweight',['normal','bold']),('Стиль','fontstyle',['normal','italic','oblique']),('Размер чисел','ticksize','float'),('Шрифт чисел','tickfamily',['DejaVu Sans','Arial','Times New Roman','serif']),('Начертание чисел','tickweight',['normal','bold']),('Стиль чисел','tickstyle',['normal','italic']),('Поворот чисел','rotation','float'),('Отступ','pad','float'),('Основная сетка','grid','bool'),('Промежуточная сетка','minor_grid','bool'),('Цвет сетки','grid_color','color'),('Толщина сетки','grid_width','width'),('Стиль сетки','grid_style',['-','--','-.',':'])],
 'legend':[('Размер текста','fontsize','float'),('Семейство','fontfamily',['DejaVu Sans','Arial','Times New Roman','serif']),('Начертание','fontweight',['normal','bold']),('Положение','location',['best','upper right','upper left','lower left','lower right','center left','center right','lower center','upper center','center']),('Столбцов','columns','int'),('Рамка','frame','bool'),('Фон','facecolor','color'),('Цвет рамки','edgecolor','color'),('Прозрачность фона','alpha','float'),('Отступы','borderpad','float'),('Якорь x y','anchor','str')],
 'colorbar':MAP+[('Название','label','str'),('Размер названия','labelsize','float'),('Размер чисел','ticksize','float'),('Шрифт чисел','tickfamily',['DejaVu Sans','Arial','Times New Roman','serif']),('Начертание чисел','tickweight',['normal','bold']),('Стиль чисел','tickstyle',['normal','italic']),('Ориентация','orientation',['vertical','horizontal']),('Положение x y w h','position','vector'),('Шаг (0 авто)','step','float'),('Отметки через пробел','ticks','str'),('Формат чисел','format',['Исходный','g','.0f','.2f','.4f','.2e'])],
 'text':[('Текст','text','str'),('X','x','float'),('Y','y','float'),('Размер','fontsize','float'),('Семейство','fontfamily',['DejaVu Sans','Arial','Times New Roman','serif']),('Начертание','fontweight',['normal','bold']),('Цвет','color','color'),('Поворот','rotation','float')],
 'shape':[('X','x','float'),('Y','y','float'),('Размер по X','width','float'),('Размер по Y','height','float'),
          ('Наконечник, пт','headsize','float'),('Контур','color','color'),('Заливка','fill_color','color'),('Толщина','linewidth','width'),
          ('Прозрачность','alpha','float'),('Порядок','zorder','float')],
 'picture':[('Сохранить пропорции','lock_aspect','bool'),('X','x','float'),('Y','y','float'),('Ширина','width','float'),('Высота','height','float'),
            ('Прозрачность','alpha','float'),('Порядок','zorder','float')],
 'unsupported':[('Порядок','zorder','float')]
}
KIND={'page':'Page','layer':'Layer','axis':'Ось','line':'Линия','scatter':'Точки','bar':'Столбцы','errorbar':'Погрешности','map':'Карта','contour':'Изолинии','collection':'Коллекция','legend':'Легенда','colorbar':'Colorbar','group':'Группа','text':'Подпись','unsupported':'Сохранённый объект'}

KIND.update(shape='Фигура',picture='Изображение')
