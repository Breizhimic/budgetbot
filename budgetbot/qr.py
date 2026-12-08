"""QR code sans bibliotheque, pour ouvrir BudgetBot depuis un telephone.

Mode octet (UTF-8), niveau de correction M (15 % du code peut etre abime),
versions 1 a 10 : jusqu'a 213 octets, bien plus qu'une adresse.

Rendu SVG noir sur blanc, avec la marge de 4 modules exigee par la norme
ISO/IEC 18004 : un scanner ne lit ni un code sans marge, ni un code clair sur
fond sombre -- d'ou le fond blanc impose, theme sombre compris.
"""

from __future__ import annotations

from dataclasses import dataclass

VERSION_MAX = 10
# Niveau M, par version (index 0 inutilise) : codes de correction par bloc,
# nombre de blocs. Valeurs de la norme.
_CORRECTION_PAR_BLOC = (0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26)
_NB_BLOCS = (0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5)
_NIVEAU_M = 0b00                  # indicateur du niveau M dans les bits de format

_MASQUES = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)


class ErreurQR(ValueError):
    """Texte trop long pour un QR code de version 10."""


# ---------------------------------------------------------------------------
# Capacites
# ---------------------------------------------------------------------------
def modules_bruts(version: int) -> int:
    """Modules laisses aux donnees et a la correction par les motifs fixes."""
    total = (16 * version + 128) * version + 64
    if version >= 2:
        nb = version // 7 + 2
        total -= (25 * nb - 10) * nb - 55
        if version >= 7:
            total -= 36
    return total


def octets_donnees(version: int) -> int:
    return (modules_bruts(version) // 8
            - _CORRECTION_PAR_BLOC[version] * _NB_BLOCS[version])


def capacite(version: int) -> int:
    """Octets de texte qu'une version peut porter en mode octet."""
    bits_compteur = 8 if version < 10 else 16
    return (octets_donnees(version) * 8 - 4 - bits_compteur) // 8


# ---------------------------------------------------------------------------
# Reed-Solomon sur GF(256), polynome 0x11D
# ---------------------------------------------------------------------------
def _gf_mul(a: int, b: int) -> int:
    resultat = 0
    for i in reversed(range(8)):
        resultat = (resultat << 1) ^ ((resultat >> 7) * 0x11D)
        resultat ^= ((b >> i) & 1) * a
    return resultat


def diviseur_rs(degre: int) -> list[int]:
    """Coefficients du polynome generateur (sans le terme de tete)."""
    coefs = [0] * (degre - 1) + [1]
    racine = 1
    for _ in range(degre):
        for j in range(degre):
            coefs[j] = _gf_mul(coefs[j], racine)
            if j + 1 < degre:
                coefs[j] ^= coefs[j + 1]
        racine = _gf_mul(racine, 0x02)
    return coefs


def reste_rs(donnees: list[int], diviseur: list[int]) -> list[int]:
    reste = [0] * len(diviseur)
    for octet in donnees:
        facteur = octet ^ reste.pop(0)
        reste.append(0)
        for i, coef in enumerate(diviseur):
            reste[i] ^= _gf_mul(coef, facteur)
    return reste


# ---------------------------------------------------------------------------
# Codage
# ---------------------------------------------------------------------------
def _flux(octets: bytes, version: int) -> list[int]:
    """Mode, longueur, donnees, terminaison, bourrage : les octets de donnees."""
    bits: list[int] = []

    def ajouter(valeur: int, longueur: int) -> None:
        bits.extend((valeur >> i) & 1 for i in reversed(range(longueur)))

    ajouter(0b0100, 4)
    ajouter(len(octets), 8 if version < 10 else 16)
    for octet in octets:
        ajouter(octet, 8)
    place = octets_donnees(version) * 8
    ajouter(0, min(4, place - len(bits)))
    ajouter(0, -len(bits) % 8)
    codes = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    bourrage = (0xEC, 0x11)
    i = 0
    while len(codes) < octets_donnees(version):
        codes.append(bourrage[i % 2])
        i += 1
    return codes


def entrelacer(donnees: list[int], version: int) -> list[int]:
    """Decoupe en blocs, ajoute la correction de chacun, entrelace le tout."""
    nb_blocs = _NB_BLOCS[version]
    correction = _CORRECTION_PAR_BLOC[version]
    total = modules_bruts(version) // 8
    nb_courts = nb_blocs - total % nb_blocs
    longueur_courte = total // nb_blocs - correction
    diviseur = diviseur_rs(correction)
    blocs, debut = [], 0
    for i in range(nb_blocs):
        longueur = longueur_courte + (0 if i < nb_courts else 1)
        bloc = donnees[debut:debut + longueur]
        debut += longueur
        blocs.append((bloc, reste_rs(bloc, diviseur)))
    sortie = [bloc[i] for i in range(longueur_courte + 1)
              for bloc, _ in blocs if i < len(bloc)]
    sortie += [ecc[i] for i in range(correction) for _, ecc in blocs]
    return sortie


# ---------------------------------------------------------------------------
# Matrice
# ---------------------------------------------------------------------------
def positions_alignement(version: int) -> list[int]:
    if version == 1:
        return []
    nb = version // 7 + 2
    pas = (version * 8 + nb * 3 + 5) // (nb * 4 - 4) * 2
    taille = version * 4 + 17
    return sorted([taille - 7 - i * pas for i in range(nb - 1)] + [6])


def bits_format(masque: int) -> int:
    """15 bits : niveau + masque, BCH(15,5), puis le masque fixe 0x5412."""
    donnee = _NIVEAU_M << 3 | masque
    reste = donnee
    for _ in range(10):
        reste = (reste << 1) ^ ((reste >> 9) * 0x537)
    return (donnee << 10 | reste) ^ 0x5412


def bits_version(version: int) -> int:
    reste = version
    for _ in range(12):
        reste = (reste << 1) ^ ((reste >> 11) * 0x1F25)
    return version << 12 | reste


@dataclass
class QR:
    version: int
    masque: int
    modules: list[list[bool]]     # modules[y][x], True = noir
    fonction: list[list[bool]]    # motifs fixes, hors donnees

    @property
    def taille(self) -> int:
        return len(self.modules)


class _Construction:
    def __init__(self, version: int):
        self.version = version
        self.taille = version * 4 + 17
        self.modules = [[False] * self.taille for _ in range(self.taille)]
        self.fonction = [[False] * self.taille for _ in range(self.taille)]

    def fixe(self, x: int, y: int, noir: bool) -> None:
        self.modules[y][x] = noir
        self.fonction[y][x] = True

    def motifs_fixes(self) -> None:
        n = self.taille
        for i in range(n):                                   # lignes de synchro
            self.fixe(6, i, i % 2 == 0)
            self.fixe(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (n - 4, 3), (3, n - 4)):      # reperes + separateurs
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < n and 0 <= y < n:
                        self.fixe(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        positions = positions_alignement(self.version)
        dernier = len(positions) - 1
        for i, ax in enumerate(positions):                   # alignement
            for j, ay in enumerate(positions):
                if (i, j) in ((0, 0), (0, dernier), (dernier, 0)):
                    continue                                 # sous un repere
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.fixe(ax + dx, ay + dy, max(abs(dx), abs(dy)) != 1)
        self.format(0)                                       # place reservee
        if self.version >= 7:
            bits = bits_version(self.version)
            for i in range(18):
                noir = (bits >> i) & 1 == 1
                a, b = n - 11 + i % 3, i // 3
                self.fixe(a, b, noir)
                self.fixe(b, a, noir)

    def format(self, masque: int) -> None:
        bits = bits_format(masque)
        n = self.taille

        def bit(i: int) -> bool:
            return (bits >> i) & 1 == 1

        for i in range(6):                                   # 1re copie
            self.fixe(8, i, bit(i))
        self.fixe(8, 7, bit(6))
        self.fixe(8, 8, bit(7))
        self.fixe(7, 8, bit(8))
        for i in range(9, 15):
            self.fixe(14 - i, 8, bit(i))
        for i in range(8):                                   # 2e copie
            self.fixe(n - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.fixe(8, n - 15 + i, bit(i))
        self.fixe(8, n - 8, True)                            # module toujours noir

    def ordre_zigzag(self):
        """Positions des modules de donnees, dans l'ordre de lecture de la norme."""
        n = self.taille
        for droite in range(n - 1, 0, -2):
            colonne = droite - 1 if droite <= 6 else droite  # saute la synchro
            montee = (colonne + 1) & 2 == 0
            for k in range(n):
                y = n - 1 - k if montee else k
                for x in (colonne, colonne - 1):
                    if not self.fonction[y][x]:
                        yield x, y

    def donnees(self, codes: list[int]) -> None:
        bits = [(code >> (7 - i)) & 1 == 1 for code in codes for i in range(8)]
        for indice, (x, y) in enumerate(self.ordre_zigzag()):
            # Les modules restants (quelques-uns selon la version) restent blancs.
            self.modules[y][x] = bits[indice] if indice < len(bits) else False

    def masquer(self, masque: int) -> None:
        test = _MASQUES[masque]
        for y in range(self.taille):
            for x in range(self.taille):
                if not self.fonction[y][x] and test(x, y):
                    self.modules[y][x] = not self.modules[y][x]


def penalite(modules: list[list[bool]]) -> int:
    """Score de la norme : plus il est bas, plus le code se lit facilement."""
    n = len(modules)
    lignes = [list(r) for r in modules] + [[modules[y][x] for y in range(n)] for x in range(n)]
    score = 0
    motif_a = [True, False, True, True, True, False, True, False, False, False, False]
    motif_b = motif_a[::-1]
    for ligne in lignes:
        serie = 1
        for i in range(1, n + 1):                             # series de 5 et plus
            if i < n and ligne[i] == ligne[i - 1]:
                serie += 1
                continue
            if serie >= 5:
                score += 3 + serie - 5
            serie = 1
        for i in range(n - 10):                               # faux reperes
            fenetre = ligne[i:i + 11]
            if fenetre == motif_a or fenetre == motif_b:
                score += 40
    for y in range(n - 1):                                    # carres 2x2
        for x in range(n - 1):
            if modules[y][x] == modules[y][x + 1] == modules[y + 1][x] == modules[y + 1][x + 1]:
                score += 3
    noirs = sum(map(sum, modules))
    total = n * n
    score += ((abs(noirs * 20 - total * 10) + total - 1) // total - 1) * 10
    return score


def encoder(texte: str) -> QR:
    octets = texte.encode("utf-8")
    version = next((v for v in range(1, VERSION_MAX + 1) if len(octets) <= capacite(v)),
                   None)
    if version is None:
        raise ErreurQR(f"Texte trop long pour un QR code ({len(octets)} octets, "
                       f"maximum {capacite(VERSION_MAX)}).")
    codes = entrelacer(_flux(octets, version), version)

    meilleur = None
    for masque in range(8):
        essai = _Construction(version)
        essai.motifs_fixes()
        essai.donnees(codes)
        essai.masquer(masque)
        essai.format(masque)
        score = penalite(essai.modules)
        if meilleur is None or score < meilleur[0]:
            meilleur = (score, masque, essai)
    _, masque, retenu = meilleur
    return QR(version, masque, retenu.modules, retenu.fonction)


def svg(texte: str, pixels_par_module: int = 6, marge: int = 4,
        titre: str = "QR code") -> str:
    """SVG autonome, noir sur fond blanc, marge de 4 modules."""
    qr = encoder(texte)
    cote = qr.taille + 2 * marge
    chemin = "".join(f"M{x + marge},{y + marge}h1v1h-1z"
                     for y, ligne in enumerate(qr.modules)
                     for x, noir in enumerate(ligne) if noir)
    titre = (titre.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
             .replace('"', "&quot;"))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {cote} {cote}" '
            f'width="{cote * pixels_par_module}" height="{cote * pixels_par_module}" '
            f'shape-rendering="crispEdges" role="img" aria-label="{titre}">'
            f'<title>{titre}</title>'
            f'<rect width="{cote}" height="{cote}" fill="#ffffff"/>'
            f'<path d="{chemin}" fill="#000000"/></svg>')
