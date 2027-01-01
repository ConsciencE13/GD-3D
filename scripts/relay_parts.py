"""Semantic triangle groups of the bundled Relay GLB in its original indexing."""
from hashlib import sha256

import numpy as np


SOURCE_SHA256 = "f896c0565d84d98cc0b62fe1d713e5a5af8a70b3df1bcee9af570814b3090ea7"
TRIANGLE_SHA256 = "a529623bf90733972846f018efec6e6f04669b51bc8e231e1bf3bb8e78860389"

titles = {
    "face": "Лицо и череп",
    "ears": "Уши",
    "neck": "Шея и подподбородочная область",
    "necktattoo": "Татуировка на шее",
    "chest": "Открытая кожа груди",
    "arms": "Открытая кожа рук",
    "hands": "Кисти и пальцы",
    "haircap": "Основа причёски",
    "hair": "Пряди волос",
    "headsetband": "Дужка гарнитуры",
    "headsetcups": "Чашки гарнитуры",
    "headsetmounts": "Крепления чашек",
    "headsetboom": "Держатель микрофона",
    "headsetmic": "Капсюль микрофона",
    "shirt": "Корпус поло",
    "sleeves": "Рукава поло",
    "collarstand": "Стойка воротника",
    "collar": "Отложной воротник",
    "placket": "Планка поло",
    "buttons": "Пуговицы поло",
    "buttonthread": "Нити пуговиц",
    "pants": "Верх брюк",
    "rightleg": "Правая брючина",
    "leftleg": "Левая брючина",
    "socks": "Носки у щиколоток",
    "shoes": "Кроссовки с подошвами",
    "shoepanels": "Боковые вставки кроссовок",
    "shoewelt": "Окантовка кроссовок",
    "shoeeyelets": "Люверсы кроссовок",
    "shoelaces": "Шнурки кроссовок",
}

# Half-open ranges of rows in indices reshaped as [triangle, corner].
# Boundaries were checked against connected islands after positional welding.
# A garment piece may include several separate islands.
_ranges = {
    "face": ((1488, 16848),),
    "ears": ((16848, 17616),),
    "neck": ((0, 1488),),
    "necktattoo": ((24328, 24680),),
    "chest": ((24680, 25016),),
    "arms": ((39876, 40092), (41382, 41598)),
    "hands": ((40092, 40914), (41598, 42420)),
    "haircap": ((17616, 18008),),
    "hair": ((18008, 20888),),
    "headsetband": ((20888, 21128),),
    "headsetcups": ((21128, 21352), (21408, 21660), (21716, 21744)),
    "headsetmounts": ((21352, 21408), (21660, 21716)),
    "headsetboom": ((21744, 21824),),
    "headsetmic": ((21824, 21896),),
    "shirt": ((21896, 24328),),
    "sleeves": ((39408, 39876), (40914, 41382)),
    "collarstand": ((25016, 25400),),
    "collar": ((25400, 27104),),
    "placket": ((27104, 27160),),
    "buttons": ((27160, 27304), (27464, 27608)),
    "buttonthread": ((27304, 27464), (27608, 27768)),
    "pants": ((27768, 29304),),
    "rightleg": ((29304, 30840),),
    "leftleg": ((34356, 35892),),
    "socks": ((30840, 30952), (35892, 36004)),
    "shoes": ((30952, 31512), (36004, 36564)),
    "shoepanels": ((31512, 31518), (32934, 32940), (36564, 36570), (37986, 37992)),
    "shoewelt": ((31518, 31674), (32940, 33096), (36570, 36726), (37992, 38148)),
}

# Each shoe has a medial and lateral row of five eyelets; the paired
# lace ends running across the vamp follow each eyelet in the source.
_eyelets = tuple(start + step*252 for start in (31674, 33096, 36726, 38148)
                 for step in range(5))
_ranges["shoeeyelets"] = tuple((start, start + 112) for start in _eyelets)
_ranges["shoelaces"] = tuple((start + 112, start + 252) for start in _eyelets)

sections = {
    "skin": ("face", "ears", "neck", "necktattoo", "chest", "arms", "hands"),
    "hair": ("haircap", "hair"),
    "headset": ("headsetband", "headsetcups", "headsetmounts", "headsetboom", "headsetmic"),
    "shirt": ("shirt", "sleeves", "collarstand", "collar", "placket", "buttons", "buttonthread"),
    "pants": ("pants", "rightleg", "leftleg"),
    "footwear": ("socks", "shoes", "shoepanels", "shoewelt", "shoeeyelets", "shoelaces"),
}


def groups(arrays):
    """Return independent triangle row indices for the original Relay mesh."""
    positions, _, _, _, _, _, triangles = arrays
    if (np.shape(positions) != (24511, 3) or np.shape(triangles) != (42420, 3)
            or sha256(np.asarray(triangles, dtype="<i4").tobytes()).hexdigest() != TRIANGLE_SHA256):
        raise ValueError("Relay groups require the bundled mesh with its original triangle order")

    result = {name: np.concatenate([np.arange(a, b, dtype=np.int32)
                                    for a, b in intervals])
              for name, intervals in _ranges.items()}
    assigned = np.sort(np.concatenate(tuple(result.values())))
    if not np.array_equal(assigned, np.arange(len(triangles))):
        raise ValueError("Relay triangle groups must cover the mesh exactly once")
    return result
