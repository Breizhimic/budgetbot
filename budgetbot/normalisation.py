"""Normalisation des libelles bancaires.

Deux formes sont produites pour chaque libelle brut :

* ``normaliser()``  -> forme "large" : majuscules, sans accents, espaces
  compresses, mais les prefixes bancaires (CB, VIR SEPA, PRLV...) sont
  CONSERVES. C'est sur cette forme que s'appliquent les regles de config.yaml
  (certaines regles ont besoin du prefixe, ex. ``^VIR SEPA RECU``).

* ``signature()``   -> forme "etroite" : on retire dates, numeros de carte,
  references de transaction et prefixes bancaires pour ne garder que
  l'identite du commercant. C'est la CLE des regles apprises :
  "CB CARREFOUR MARKET 12/03 CARTE 4979" -> "CARREFOUR MARKET".
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

# --------------------------------------------------------------------------
# Prefixes et fragments a retirer pour construire la signature.
# Ordre important : les plus longs d'abord.
# --------------------------------------------------------------------------
_PREFIXES = [
    "PAIEMENT PAR CARTE", "PAIEMENT CARTE", "ACHAT CARTE", "FACTURE CARTE",
    "PAIEMENT CB", "ACHAT CB", "CARTE BANCAIRE",
    "VIREMENT SEPA RECU", "VIREMENT SEPA EMIS", "VIREMENT SEPA",
    "VIR SEPA RECU", "VIR SEPA EMIS", "VIR SEPA", "VIR INST", "VIREMENT",
    "PRELEVEMENT SEPA", "PRELEVEMENT EUROPEEN", "PRELEVEMENT", "PRLV SEPA", "PRLV",
    "RETRAIT DAB", "RETRAIT AU DISTRIBUTEUR", "RETRAIT ESPECES", "RETRAIT",
    "REMISE CHEQUE", "CHEQUE",
    "ECHEANCE PRET", "COTISATION",
    "VIR", "CB", "CARTE",
]

# Fragments de bruit : dates, references, numeros de carte, mentions techniques.
_BRUIT = [
    re.compile(r"\b\d{1,2}[/.\-]\d{1,2}([/.\-]\d{2,4})?\b"),   # 12/03, 12/03/2026
    re.compile(r"\bCARTE\s*N?[O°]?\s*\d+\b"),                   # CARTE 4979
    re.compile(r"\b[X*]{2,}\d+\b"),                             # ****1234
    re.compile(r"\bREF\s*[:.]?\s*\S+"),                         # REF: ABC123
    re.compile(r"\bMANDAT\s*[:.]?\s*\S+"),
    re.compile(r"\bID\s*[:.]?\s*\d+\b"),
    re.compile(r"\bECH\s*\d+\b"),
    re.compile(r"\b\d{5,}\b"),                                  # longs numeros
    re.compile(r"\b\d{1,2}H\d{2}\b"),                           # 14H32
    re.compile(r"\bLE\s+\d{1,2}\b"),
]

_ESPACES = re.compile(r"\s+")
_PONCTU_BORD = re.compile(r"^[^\w]+|[^\w]+$")


def _sans_accents(texte: str) -> str:
    """Retire les accents en restant sur de l'ASCII imprimable."""
    decompose = unicodedata.normalize("NFKD", texte)
    return "".join(c for c in decompose if not unicodedata.combining(c))


def normaliser(libelle: object) -> str:
    """Forme large : MAJUSCULES, sans accents, espaces compresses."""
    if libelle is None:
        return ""
    texte = _sans_accents(str(libelle)).upper()
    # Les separateurs exotiques deviennent des espaces, on garde + / . & ' -
    texte = re.sub(r"[^\w+/.&'\- ]", " ", texte, flags=re.UNICODE)
    return _ESPACES.sub(" ", texte).strip()


def signature(libelle: object) -> str:
    """Forme etroite : l'identite du commercant, sans bruit ni prefixe.

    C'est la cle utilisee par les regles apprises. Deux libelles du meme
    commercant a deux dates differentes doivent produire la meme signature.
    """
    texte = normaliser(libelle)
    if not texte:
        return ""

    for motif in _BRUIT:
        texte = motif.sub(" ", texte)
    texte = _ESPACES.sub(" ", texte).strip()

    # Retrait iteratif des prefixes bancaires empiles ("CB PAIEMENT CB ...")
    change = True
    while change:
        change = False
        for prefixe in _PREFIXES:
            if texte == prefixe:
                return ""
            if texte.startswith(prefixe + " "):
                texte = texte[len(prefixe) + 1:].strip()
                change = True
                break

    # Nombres residuels isoles (souvent des restes de reference)
    texte = re.sub(r"\b\d+\b", " ", texte)
    texte = _ESPACES.sub(" ", texte).strip()
    texte = _PONCTU_BORD.sub("", texte)

    # On borne la longueur : au-dela, c'est du remplissage bancaire
    return texte[:48].strip()


def masquer(libelle: object, garder: int = 3) -> str:
    """Version anonymisee d'un libelle, pour les logs et les rapports partages.

    "CB CARREFOUR MARKET 12/03 CARTE 4979" -> "CAR*** MAR*** [#7f3a]"

    Le masque porte sur la SIGNATURE, pas sur le libelle brut : sinon toutes
    les lignes commencant par "PAIEMENT CB" produiraient le meme masque et la
    sortie serait illisible. Le suffixe est un hash court du libelle complet :
    deux lignes identiques donnent le meme masque -- on peut donc encore les
    regrouper a l'oeil -- sans que l'original soit reconstructible.
    """
    brut = str(libelle or "")
    if not brut.strip():
        return "(vide)"
    empreinte = hashlib.sha1(brut.encode("utf-8")).hexdigest()[:4]
    # La signature retire prefixes bancaires et bruit : c'est la partie
    # distinctive, donc la seule qui merite d'etre tronquee plutot qu'ecrasee.
    mots = (signature(brut) or normaliser(brut)).split()[:2]
    if not mots:
        return f"(masque) [#{empreinte}]"
    tronques = [m[:garder] + "***" if len(m) > garder else m for m in mots]
    return " ".join(tronques) + f" [#{empreinte}]"
