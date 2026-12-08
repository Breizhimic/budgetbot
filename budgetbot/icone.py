"""Icone de BudgetBot, dessinee a la volee (aucun fichier binaire dans le projet).

Carre bleu, trois barres blanches croissantes : la meme image que la favicon,
le raccourci Windows et l'icone de l'ecran d'accueil de l'iPhone.
Pillow est deja installe avec matplotlib.
"""

from __future__ import annotations

import io
from functools import lru_cache

BLEU = (42, 120, 214, 255)
BLANC = (255, 255, 255, 255)


def _image(taille: int, pleine: bool):
    """pleine=True : fond sur toute la surface, sans coins transparents.

    Obligatoire pour iOS (qui remplit la transparence en noir et applique son
    propre arrondi) et pour les icones "maskable" d'Android.
    """
    from PIL import Image, ImageDraw

    cote = 512
    image = Image.new("RGBA", (cote, cote), (0, 0, 0, 0))
    dessin = ImageDraw.Draw(image)
    if pleine:
        dessin.rectangle([0, 0, cote, cote], fill=BLEU)
        # Motif ramene dans la zone sure centrale (80 %) : rien n'est rogne par
        # le masque du systeme.
        echelle, decalage = 0.72, cote * 0.14
    else:
        dessin.rounded_rectangle([0, 0, cote - 1, cote - 1], radius=112, fill=BLEU)
        echelle, decalage = 1.0, 0.0

    largeur = 76 * echelle
    bas = decalage + (cote - 112) * echelle
    for x, hauteur in ((112, 128), (218, 208), (324, 288)):
        gauche = decalage + x * echelle
        dessin.rounded_rectangle(
            [gauche, bas - hauteur * echelle, gauche + largeur, bas],
            radius=20 * echelle, fill=BLANC)

    return image.resize((taille, taille), Image.LANCZOS)


@lru_cache(maxsize=16)
def png(taille: int, pleine: bool = False) -> bytes:
    tampon = io.BytesIO()
    _image(taille, pleine).save(tampon, format="PNG", optimize=True)
    return tampon.getvalue()


def ico(chemin, tailles=(16, 24, 32, 48, 64, 128, 256)) -> None:
    """Fichier .ico multi-tailles pour le raccourci Windows."""
    _image(256, pleine=False).save(chemin, format="ICO",
                                   sizes=[(t, t) for t in tailles])


def icns(chemin) -> None:
    """Fichier .icns pour l'application macOS (16 a 1024 pixels)."""
    _image(1024, pleine=False).save(chemin, format="ICNS")


def fichier_png(chemin, taille: int = 256) -> None:
    """Icone .png des raccourcis Linux."""
    with open(chemin, "wb") as f:
        f.write(png(taille))
