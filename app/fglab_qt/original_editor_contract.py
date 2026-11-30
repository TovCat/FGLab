# Generated from original editor UI; do not hand edit.
from structure_editor import icons
from .sketch_gestures import BONDS as BOND_TOOLS
def instruction(self, tool):
    if tool in BOND_TOOLS:
        message = icons.LABELS[tool] + ': тяните от атома к атому или в пустое место; щелчок по атому продолжает цепь. Shift — свободный угол.'
    elif tool == 'chain':
        message = 'Цепь: ЛКМ — рисовать, Shift — свободный путь с углами 120°. Наведите хвост на атом для соединения или замыкания; затем рисование остановится. Назад — продолжить, Esc — отменить.'
    elif tool == 'atom':
        message = 'Элемент ' + self.element + ': щелчок заменяет атом; протяжка добавляет новый атом.'
    elif tool == 'group':
        message = 'Группа ' + self.group + ': щелчок или протяжка присоединяет полностью отрисованную группу; пустое место — новый фрагмент.'
    elif tool == 'label':
        message = 'Метка: щёлкните по атому и введите элемент или группу. Enter — применить, Esc — отменить. Неизвестная метка отмечается красной рамкой.'
    elif tool.startswith('ring') or tool in ('benzene', 'cyclopentadiene'):
        message = icons.LABELS[tool] + '. Щелчок — общий атом (при одной свободной валентности — через связь); протяжка — цикл на связи; щелчок по связи — конденсация. Shift — свободный угол.'
    elif tool in ('select', 'lasso'):
        message = 'Выбор: двойной щелчок — вся молекула; щелчок / рамка, Shift — добавить. Рамка — перемещение; верхний маркер — вращение (Shift без привязки). Ctrl+C/V — копировать/вставить. ПКМ по связи — выбрать ветвь. В режиме выбора клавиша элемента заменяет все выбранные атомы.'
    elif tool == 'join':
        message = 'Склейка: выберите связь или два её атома, затем связь второго фрагмента. Щелчки по атомам — совмещение; протяните атом к атому — одна новая связь, связь к связи — две новые связи (четырёхчленный цикл). Tab — ориентация, Esc — отмена.'
    elif tool == 'erase':
        message = 'Ластик: щелчок или протяжка с зажатой ЛКМ удаляет атомы и связи; весь жест отменяется одним Ctrl+Z.'
    else:
        message = icons.LABELS[tool] + ': щёлкните по атому' + (' или связи.' if tool == 'erase' else '.')
    if tool == 'join' and self.view.join_source and (self.view.join_source[0] == 'bond'):
        message = 'Связь источника выбрана. Щёлкните по связи второго фрагмента; Tab — ориентация. Протягивание от атома создаёт одинарную связь.'
    return message
PERIODS = [[(1, 1), (2, 18)], [(3, 1), (4, 2), *[(i, i + 8) for i in range(5, 11)]], [(11, 1), (12, 2), *[(i, i) for i in range(13, 19)]], [(i, i - 18) for i in range(19, 37)], [(i, i - 36) for i in range(37, 55)], [(55, 1), (56, 2), (57, 3), *[(i, i - 68) for i in range(72, 87)]], [(87, 1), (88, 2), (89, 3), *[(i, i - 100) for i in range(104, 119)]]]
