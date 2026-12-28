"""Couleurs, boutons et blocs communs au panneau de Painter et à ses fenêtres (PySide6 seulement)."""
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

# Couleurs lisibles sur le thème sombre de Painter.
COLOR_OK, COLOR_WARNING, COLOR_MUTED = "#5fd3c7", "#ffa033", "#a5a5a5"
COLOR_ICON = "#d6d6d6"

# Styles complets : Painter encadre les boutons et limite parfois leur largeur.
BUTTON_STYLE = """
QPushButton {{ background: {0}; color: {1}; border: 1px solid #222222; border-radius: 3px; padding: 6px 10px;
               max-width: 2000px; text-align: {4}; }}
QPushButton:hover {{ background: {2}; }}
QPushButton:pressed {{ background: {3}; }}
QPushButton:focus {{ border-color: #5fd3c7; }}
QPushButton:disabled {{ background: #3a3a3a; color: #808080; }}
"""
PAINT_BUTTON = BUTTON_STYLE.format("#2f7a72", "white", "#37897f", "#28685f", "center")
GENERATE_BUTTON = BUTTON_STYLE.format("#4a4a4a", "#e0e0e0", "#585858", "#3f3f3f", "left")
SMALL_BUTTON = BUTTON_STYLE.format("#4a4a4a", "#e0e0e0", "#585858", "#3f3f3f", "center") + """
QPushButton { padding: 4px 10px; }
QPushButton:checked { background: #2f7a72; color: white; }
"""


def card(title):
    """Bloc un peu plus clair que le panneau, avec un titre. Renvoie (widget, layout)."""
    box = QWidget()
    box.setObjectName("KritaBridgeCard")
    box.setStyleSheet("#KritaBridgeCard { background: rgba(255, 255, 255, 12); border-radius: 4px; }"
                      "#KritaBridgeCard QLabel { background: transparent; }")
    label = QLabel(title)
    label.setStyleSheet("color: {};".format(COLOR_MUTED))
    layout = QVBoxLayout(box)
    layout.setContentsMargins(10, 8, 10, 10)
    layout.addWidget(label)
    return box, layout
