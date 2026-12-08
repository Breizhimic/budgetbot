"""Lecture auto-adaptative d'un releve bancaire CSV.

Rien n'est suppose du format : on detecte l'encodage, le separateur, la ligne
d'en-tete (les banques ajoutent souvent des lignes de garde), le role de chaque
colonne, le format de date et le separateur decimal. Tout est surchargeable via
config.yaml > csv_mapping quand la detection se trompe.

Sortie : une liste de dicts prets pour stockage.inserer_transactions(), plus un
rapport de detection affichable par la CLI.
"""

from __future__ import annotations

import csv
import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from .normalisation import masquer, signature as calcul_signature

ENCODAGES = ("utf-8-sig", "utf-8", "cp1252", "latin-1")
SEPARATEURS = (";", ",", "\t", "|")

FORMATS_DATE = (
    "%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y",
    "%Y/%m/%d", "%d %m %Y", "%Y%m%d", "%d/%m/%Y %H:%M", "%Y-%m-%d %H:%M:%S",
)

# Noms de colonnes connus, par role. Compares sur une forme normalisee
# (minuscules, sans accents, sans ponctuation).
ALIAS = {
    # "started date" / "completed date" : format Revolut & neobanques. La
    # premiere colonne reconnue gagne, et l'ordre du fichier place "started"
    # avant "completed" -- c'est la date ou tu as depense, la bonne pour un budget.
    "date": ["date", "date operation", "date de l operation", "date d operation",
             "date comptable", "date de comptabilisation", "date valeur",
             "date de valeur", "operation date", "transaction date", "date achat",
             "date transaction", "dateop", "started date", "completed date",
             "date started", "date completed", "booking date", "value date"],
    "libelle": ["libelle", "libelle operation", "libelle simplifie",
                "libelle complet", "description", "nature", "nature operation",
                "motif", "detail", "details", "intitule", "communication",
                "label", "narrative", "objet", "reference", "informations",
                "payee", "beneficiaire", "merchant"],
    "montant": ["montant", "montant operation", "montant eur", "montant en eur",
                "amount", "valeur", "somme", "montant euro", "montant euros"],
    "debit": ["debit", "debit euros", "debit eur", "retrait", "sortie",
              "depense", "montant debit", "debits"],
    "credit": ["credit", "credit euros", "credit eur", "versement", "entree",
               "recette", "montant credit", "credits"],
    "compte": ["compte", "numero de compte", "num compte", "compte bancaire",
               "account", "iban", "numero compte"],
    # "type" tout court est deliberement ABSENT : chez Revolut la colonne Type
    # vaut CARD_PAYMENT / TOPUP / ATM, pas D ou C. La prendre pour un sens
    # inverserait des signes au hasard. Le contenu est verifie avant usage.
    "sens": ["sens", "type operation", "debit credit", "d c", "sens operation"],
    # Etat de l'operation : une ligne annulee ou refusee n'est pas une depense.
    "statut": ["state", "statut", "status", "etat", "etat operation"],
    # Frais preleves en plus du montant (retrait DAB, change).
    "frais": ["fee", "fees", "frais", "commission", "frais operation"],
    "devise": ["currency", "devise", "monnaie", "currency code"],
}

# Etats qui ne correspondent a aucun mouvement d'argent reel. PENDING est exclu
# volontairement : l'operation se represente ensuite en COMPLETED, l'importer
# maintenant creerait un doublon a la date d'autorisation.
ETATS_IGNORES = ("PENDING", "REVERTED", "DECLINED", "FAILED", "CANCELLED",
                 "CANCELED", "REJECTED", "REFUSE", "ANNULE", "EN ATTENTE")

# Valeurs acceptables dans une vraie colonne "sens".
_SENS_DEBIT = ("D", "DEBIT", "DEB", "DR")
_SENS_CREDIT = ("C", "CREDIT", "CRE", "CR")

_NON_ALNUM = re.compile(r"[^a-z0-9]+")


class ErreurIngestion(RuntimeError):
    """Le fichier n'a pas pu etre interprete : message destine a l'utilisateur."""


@dataclass
class RapportDetection:
    """Ce que la detection automatique a conclu, pour affichage a l'utilisateur."""

    fichier: str = ""
    encodage: str = ""
    separateur: str = ""
    ligne_entete: int = 0
    colonnes_detectees: dict[str, str] = field(default_factory=dict)
    format_date: str = "auto"
    convention_montant: str = ""
    lignes_lues: int = 0
    lignes_ignorees: int = 0      # date/libelle/montant inexploitables
    avertissements: list[str] = field(default_factory=list)
    exemples: list[str] = field(default_factory=list)   # deja masques

    def texte(self) -> str:
        sep_lisible = {"\t": "TAB", " ": "ESPACE"}.get(self.separateur, self.separateur)
        lignes = [
            f"  fichier          : {self.fichier}",
            f"  encodage         : {self.encodage}",
            f"  separateur       : {sep_lisible!r}",
            f"  ligne d'en-tete  : {self.ligne_entete}",
            f"  format de date   : {self.format_date}",
            f"  montants         : {self.convention_montant}",
            "  colonnes         :",
        ]
        for role, col in self.colonnes_detectees.items():
            lignes.append(f"      {role:<9} <- {col!r}")
        lignes.append(f"  lignes lues      : {self.lignes_lues} "
                      f"({self.lignes_ignorees} ignorees)")
        if self.exemples:
            lignes.append("  apercu (libelles masques) :")
            lignes.extend(f"      {e}" for e in self.exemples)
        for avert in self.avertissements:
            lignes.append(f"  /!\\ {avert}")
        return "\n".join(lignes)


# ---------------------------------------------------------------------------
# Detection bas niveau
# ---------------------------------------------------------------------------
def _cle(nom: object) -> str:
    """Normalise un nom de colonne pour la comparaison aux alias."""
    texte = unicodedata.normalize("NFKD", str(nom or ""))
    texte = "".join(c for c in texte if not unicodedata.combining(c)).lower()
    return _NON_ALNUM.sub(" ", texte).strip()


def detecter_encodage(chemin: Path) -> str:
    for enc in ENCODAGES:
        try:
            with open(chemin, encoding=enc) as f:
                f.read()
            return enc
        except (UnicodeDecodeError, UnicodeError):
            continue
    return "latin-1"          # ne peut pas echouer : 1 octet = 1 caractere


def lire_lignes(chemin: Path, encodage: str, limite: int = 60) -> list[str]:
    with open(chemin, encoding=encodage, newline="") as f:
        return [ligne.rstrip("\r\n") for _, ligne in zip(range(limite), f)]


def detecter_separateur(lignes: list[str]) -> str:
    """Choisit le separateur qui decoupe le plus de colonnes, le plus regulierement.

    Le produit (nb de colonnes x regularite) evite le piege classique de la
    virgule decimale : "12,50" cree des virgules, mais en nombre irregulier
    d'une ligne a l'autre.
    """
    utiles = [l for l in lignes if l.strip()]
    if not utiles:
        raise ErreurIngestion("Fichier vide.")

    # csv.Sniffer d'abord : quand il est sur de lui, il a raison.
    try:
        dialecte = csv.Sniffer().sniff("\n".join(utiles[:20]), delimiters=";,\t|")
        if dialecte.delimiter in SEPARATEURS:
            return dialecte.delimiter
    except csv.Error:
        pass

    meilleur, score_max = ";", -1.0
    for sep in SEPARATEURS:
        comptes = [l.count(sep) for l in utiles]
        if not comptes:
            continue
        mode = max(set(comptes), key=comptes.count)
        if mode == 0:
            continue
        regularite = comptes.count(mode) / len(comptes)
        score = mode * regularite
        if score > score_max:
            meilleur, score_max = sep, score

    if score_max <= 0:
        raise ErreurIngestion(
            "Aucun separateur reconnu (testes : ';' ',' TAB '|'). "
            "Renseigne csv_mapping.separateur dans config.yaml.")
    return meilleur


def _role_colonne(nom: str) -> str | None:
    cle = _cle(nom)
    if not cle:
        return None
    for role, alias in ALIAS.items():               # correspondance exacte
        if cle in alias:
            return role
    for role, alias in ALIAS.items():               # puis sous-chaine
        for a in alias:
            if len(a) >= 5 and (a in cle or cle in a):
                return role
    return None


def detecter_ligne_entete(lignes: list[str], sep: str) -> int:
    """Trouve la ligne d'en-tete : celle qui couvre le plus de roles connus.

    Les exports bancaires commencent souvent par des lignes de garde
    (nom du titulaire, numero de compte, solde...) avant le vrai tableau.
    """
    meilleur, score_max = 0, 0
    for i, ligne in enumerate(lignes[:30]):
        if not ligne.strip():
            continue
        roles = {r for r in (_role_colonne(c) for c in ligne.split(sep)) if r}
        # Un en-tete credible contient au moins une date et un libelle/montant
        score = len(roles) + (2 if "date" in roles else 0)
        if score > score_max:
            meilleur, score_max = i, score
    return meilleur if score_max >= 3 else 0


# ---------------------------------------------------------------------------
# Parsing des valeurs
# ---------------------------------------------------------------------------
_CAR_MONTANT = re.compile(r"[^\d,.\-+()]")


def parser_montant(valeur: object) -> float | None:
    """Convertit une cellule en float. Gere 1 234,56 / 1,234.56 / (12.34) / 12.34 EUR."""
    if valeur is None:
        return None
    texte = str(valeur).strip()
    if not texte or texte.lower() in {"nan", "none", "null", "-", "--", ""}:
        return None

    negatif = texte.startswith("(") and texte.endswith(")")   # comptabilite anglo
    texte = _CAR_MONTANT.sub("", texte).replace("(", "").replace(")", "")
    if not texte or texte in {"-", "+", ".", ","}:
        return None

    negatif = negatif or texte.startswith("-")
    texte = texte.lstrip("+-")

    if "," in texte and "." in texte:
        # Le dernier separateur rencontre est le separateur decimal.
        if texte.rfind(",") > texte.rfind("."):
            texte = texte.replace(".", "").replace(",", ".")     # 1.234,56
        else:
            texte = texte.replace(",", "")                       # 1,234.56
    elif "," in texte:
        if texte.count(",") > 1:
            texte = texte.replace(",", "")                       # 1,234,567
        else:
            texte = texte.replace(",", ".")                      # 12,50 (cas FR)
    elif texte.count(".") > 1:
        texte = texte.replace(".", "")                           # 1.234.567

    try:
        montant = float(texte)
    except ValueError:
        return None
    return -montant if negatif else montant


def _part_conforme(echantillon: pd.Series, fmt: str) -> float:
    """Part des valeurs ecrites dans ce format. Une date hors de ce que pandas 2
    sait representer (« 31/12/9999 ») compte : elle est bien dans le format, et
    sera ecartee plus loin comme date impossible."""
    lues = pd.to_datetime(echantillon, format=fmt, errors="coerce")
    conformes = lues.notna()
    if not conformes.all():
        def _au_format(valeur) -> bool:
            try:
                datetime.strptime(str(valeur).strip(), fmt)
            except ValueError:
                return False
            return True
        conformes = conformes | echantillon.map(_au_format).astype(bool)
    return float(conformes.mean())


def detecter_format_date(serie: pd.Series) -> str | None:
    """Choisit le format de date qui parse le plus de valeurs (>= 80 %)."""
    echantillon = serie.dropna().astype(str).str.strip()
    echantillon = echantillon[echantillon != ""].head(200)
    if echantillon.empty:
        return None

    meilleur, meilleur_score = None, 0.0
    for fmt in FORMATS_DATE:
        score = _part_conforme(echantillon, fmt)
        if score > meilleur_score:
            meilleur, meilleur_score = fmt, score
        if score == 1.0:
            break
    return meilleur if meilleur_score >= 0.8 else None


def _fraction_dates(serie: pd.Series) -> float:
    echantillon = serie.dropna().astype(str).head(100)
    if echantillon.empty:
        return 0.0
    meilleur = 0.0
    for fmt in FORMATS_DATE:
        meilleur = max(meilleur, _part_conforme(echantillon, fmt))
    return meilleur


def _fraction_montants(serie: pd.Series) -> float:
    echantillon = serie.dropna().astype(str).head(100)
    if echantillon.empty:
        return 0.0
    return sum(parser_montant(v) is not None for v in echantillon) / len(echantillon)


# ---------------------------------------------------------------------------
# Mapping des colonnes
# ---------------------------------------------------------------------------
def _colonne_ressemble_a_une_date(serie: pd.Series) -> bool:
    """Vrai si la colonne contient surtout des dates.

    Indispensable avant de chercher un montant : "02/03/2026" depouille de ses
    slashs devient 2032026, un nombre parfaitement valide. Sans ce garde-fou,
    une seconde colonne de date (Date Valeur, Date Comptable) est prise pour un
    montant et le releve entier part en vrille.
    """
    return _fraction_dates(serie) >= 0.5


def _separer_montant_et_solde(df: pd.DataFrame, candidats: list[str],
                              col_date: str | None = None
                              ) -> tuple[str, str, str] | None:
    """Parmi des colonnes numeriques, distingue le MONTANT du SOLDE.

    Le solde est le cumul des montants. Deux formes existent :

    * solde apres CHAQUE operation : solde[i] - solde[i-1] == montant[i]
      (dans un sens de tri ou dans l'autre) ;
    * solde de FIN DE JOURNEE, commun a toutes les operations d'un meme jour
      (Boursobank) : l'ecart ligne a ligne ne colle plus des qu'un jour compte
      plusieurs operations, mais d'un jour a l'autre, la variation du solde
      egale la somme des montants du jour.

    Qu'une paire de colonnes quelconques verifie l'une de ces egalites au
    centime sur 80 % des lignes ou des jours est pratiquement impossible par
    hasard : c'est une identification fiable, pas une supposition.

    Retourne (montant, solde, "operation" | "journee") ou None.
    """
    if len(df) < 3:
        return None
    valeurs = {c: pd.to_numeric(df[c].map(parser_montant), errors="coerce")
               for c in candidats}
    minimum = max(2, int(0.8 * (len(df) - 1)))

    jours = None
    if col_date and col_date in df.columns:
        fmt = detecter_format_date(df[col_date])
        jours = (pd.to_datetime(df[col_date], format=fmt, errors="coerce") if fmt
                 else pd.to_datetime(df[col_date], errors="coerce", dayfirst=True))
        jours = jours.dt.normalize()
        if jours.notna().mean() < 0.8:
            jours = None

    for montant in candidats:
        for solde in candidats:
            if montant == solde:
                continue
            m, s = valeurs[montant], valeurs[solde]

            # 1. Solde apres chaque operation
            croissant = (s.diff() - m).abs()
            decroissant = ((s.shift(1) - s) - m.shift(1)).abs()
            if (int((croissant < 0.011).sum()) >= minimum
                    or int((decroissant < 0.011).sum()) >= minimum):
                return montant, solde, "operation"

            # 2. Solde de fin de journee
            if jours is None:
                continue
            t = pd.DataFrame({"d": jours, "m": m, "s": s}).dropna()
            if t["d"].nunique() < 3:
                continue
            requis = max(2, int(0.8 * (t["d"].nunique() - 1)))
            # "first" ou "last" : selon l'ordre du fichier, la ligne portant
            # le solde de cloture du jour est en tete ou en fin de groupe.
            for prise in ("first", "last"):
                jour = (t.groupby("d")
                         .agg(total=("m", "sum"), solde=("s", prise))
                         .sort_index())
                ok = int(((jour["solde"].diff() - jour["total"]).abs() < 0.011).sum())
                if ok >= requis:
                    return montant, solde, "journee"
    return None
    valeurs = {c: pd.to_numeric(df[c].map(parser_montant), errors="coerce")
               for c in candidats}
    minimum = max(2, int(0.8 * (len(df) - 1)))

    for montant in candidats:
        for solde in candidats:
            if montant == solde:
                continue
            m, s = valeurs[montant], valeurs[solde]
            # Ordre chronologique : solde[i] = solde[i-1] + montant[i]
            croissant = (s.diff() - m).abs()
            # Plus recent en premier (courant chez Boursobank) :
            # solde[i-1] = solde[i] + montant[i-1]
            decroissant = ((s.shift(1) - s) - m.shift(1)).abs()
            if (int((croissant < 0.011).sum()) >= minimum
                    or int((decroissant < 0.011).sum()) >= minimum):
                return montant, solde
    return None


def _colonnes_complementaires(df: pd.DataFrame, a: str, b: str) -> bool:
    """Vrai si a et b se comportent comme un couple debit / credit.

    Un vrai couple debit/credit est complementaire : quand l'un est rempli,
    l'autre est vide. Deux colonnes toujours remplies (montant et solde) ne
    le sont pas, et les additionner donnerait n'importe quoi.
    """
    rempli_a = df[a].notna() & (df[a].astype(str).str.strip() != "")
    rempli_b = df[b].notna() & (df[b].astype(str).str.strip() != "")
    if not (rempli_a.any() and rempli_b.any()):
        return False
    return float((rempli_a & rempli_b).mean()) < 0.10


def mapper_colonnes(df: pd.DataFrame, forcage: dict[str, str] | None,
                    rapport: RapportDetection) -> dict[str, str]:
    """Associe un role (date, libelle, montant, debit, credit, compte) a une colonne."""
    mapping: dict[str, str] = {}

    # 1. Forcage explicite depuis config.yaml
    for role, colonne in (forcage or {}).items():
        if colonne in df.columns:
            mapping[role] = colonne
        else:
            rapport.avertissements.append(
                f"csv_mapping.colonnes.{role} = {colonne!r} : colonne absente du "
                f"fichier, detection automatique utilisee a la place.")

    # 2. Detection par nom
    for colonne in df.columns:
        role = _role_colonne(colonne)
        if role and role not in mapping:
            mapping[role] = colonne

    # 3. Repli positionnel sur le contenu, pour les fichiers sans en-tete parlant
    restantes = [c for c in df.columns if c not in mapping.values()]

    if "date" not in mapping:
        scores = {c: _fraction_dates(df[c]) for c in restantes}
        meilleure = max(scores, key=scores.get) if scores else None
        if meilleure and scores[meilleure] >= 0.8:
            mapping["date"] = meilleure
            restantes.remove(meilleure)
            rapport.avertissements.append(
                f"Colonne date deduite du contenu : {meilleure!r}.")

    if "montant" not in mapping and not ("debit" in mapping or "credit" in mapping):
        # Les colonnes de date sont ecartees AVANT tout calcul : une date
        # depouillee de ses separateurs est un nombre valide, et une "Date
        # Valeur" non utilisee serait sinon prise pour un montant.
        candidats = [c for c in restantes if not _colonne_ressemble_a_une_date(df[c])]
        numeriques = [c for c in candidats if _fraction_montants(df[c]) >= 0.8]

        paire = (_separer_montant_et_solde(df, numeriques, mapping.get("date"))
                 if len(numeriques) >= 2 else None)

        if paire:
            montant, solde, nature = paire
            mapping["montant"] = montant
            restantes.remove(montant)
            quoi = ("solde de fin de journee" if nature == "journee"
                    else "solde courant")
            rapport.avertissements.append(
                f"Colonne montant deduite du contenu : {montant!r} "
                f"({solde!r} identifiee comme {quoi}, ignoree).")
        elif len(numeriques) == 1:
            mapping["montant"] = numeriques[0]
            restantes.remove(numeriques[0])
            rapport.avertissements.append(
                f"Colonne montant deduite du contenu : {numeriques[0]!r}.")
        elif len(numeriques) >= 2:
            a, b = numeriques[0], numeriques[1]
            if _colonnes_complementaires(df, a, b):
                mapping["debit"], mapping["credit"] = a, b
                for c in (a, b):
                    restantes.remove(c)
                rapport.avertissements.append(
                    f"Deux colonnes complementaires trouvees : {a!r} lue comme "
                    f"debit et {b!r} comme credit. Verifie l'apercu ci-dessous.")
            else:
                # Plutot que de deviner et de produire des chiffres faux en
                # silence, on s'arrete et on demande.
                raise ErreurIngestion(
                    "Impossible de designer la colonne des montants sans risque.\n"
                    "Plusieurs colonnes numeriques sont candidates : "
                    + ", ".join(repr(c) for c in numeriques) + "\n"
                    "Elles ne se comportent ni comme un couple debit/credit "
                    "(complementaires), ni comme un couple montant/solde "
                    "(cumulatif).\n\n"
                    "Indique la bonne dans config/config.yaml :\n"
                    "  csv_mapping:\n"
                    "    colonnes:\n"
                    f"      montant: {numeriques[0]!r}")

    if "libelle" not in mapping and restantes:
        # La colonne texte la plus riche
        longueurs = {}
        for c in restantes:
            moyenne = df[c].dropna().astype(str).str.len().mean()
            longueurs[c] = 0.0 if pd.isna(moyenne) else float(moyenne)
        if longueurs and max(longueurs.values()) > 0:
            meilleure = max(longueurs, key=longueurs.get)
            mapping["libelle"] = meilleure
            rapport.avertissements.append(
                f"Colonne libelle deduite du contenu : {meilleure!r}.")

    manquants = [r for r in ("date", "libelle") if r not in mapping]
    if "montant" not in mapping and "debit" not in mapping and "credit" not in mapping:
        manquants.append("montant (ou debit/credit)")
    if manquants:
        raise ErreurIngestion(
            "Colonnes introuvables : " + ", ".join(manquants) + ".\n"
            "Colonnes presentes dans le fichier : "
            + ", ".join(repr(c) for c in df.columns) + "\n"
            "Renseigne csv_mapping.colonnes dans config/config.yaml pour lever "
            "l'ambiguite.")

    return mapping


# ---------------------------------------------------------------------------
# Pipeline principal
# ---------------------------------------------------------------------------
def _empreinte_fichier(chemin: Path) -> str:
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(65536), b""):
            h.update(bloc)
    return h.hexdigest()


def calculer_uid(compte: str, date_iso: str, montant: float,
                 signature: str, occurrence: int) -> str:
    """Identifiant stable et reproductible d'une transaction (dedoublonnage).

    L'occurrence distingue deux achats reellement identiques le meme jour
    (deux cafes au meme endroit) sans les confondre avec un doublon d'import.
    """
    brut = f"{compte}|{date_iso}|{montant:.2f}|{signature}|{occurrence}"
    return hashlib.sha1(brut.encode("utf-8")).hexdigest()[:20]


def lire_releve(chemin: Path, config, compte: str | None = None
                ) -> tuple[list[dict], RapportDetection, str]:
    """Lit un CSV bancaire et renvoie (transactions, rapport, empreinte fichier)."""
    chemin = Path(chemin)
    if not chemin.exists():
        raise ErreurIngestion(f"Fichier introuvable : {chemin}")

    forcage = config.csv_mapping or {}
    rapport = RapportDetection(fichier=chemin.name)

    # --- encodage / separateur / en-tete ---------------------------------
    encodage = forcage.get("encodage") or detecter_encodage(chemin)
    rapport.encodage = encodage
    lignes = lire_lignes(chemin, encodage)
    if not any(l.strip() for l in lignes):
        raise ErreurIngestion("Fichier vide.")

    separateur = forcage.get("separateur") or detecter_separateur(lignes)
    rapport.separateur = separateur

    entete = forcage.get("ligne_entete")
    entete = detecter_ligne_entete(lignes, separateur) if entete is None else int(entete)
    rapport.ligne_entete = entete

    # --- lecture pandas ---------------------------------------------------
    try:
        df = pd.read_csv(chemin, sep=separateur, encoding=encodage,
                         skiprows=entete, dtype=str, engine="python",
                         on_bad_lines="skip", skip_blank_lines=True)
    except Exception as exc:
        raise ErreurIngestion(
            f"Lecture impossible ({type(exc).__name__} : {exc}).\n"
            f"Essaie de forcer csv_mapping.separateur / .encodage / .ligne_entete "
            f"dans config/config.yaml.") from exc

    df = df.dropna(how="all").dropna(axis=1, how="all")
    df.columns = [str(c).strip() for c in df.columns]
    if df.empty:
        raise ErreurIngestion(
            f"Aucune ligne de donnees apres la ligne d'en-tete {entete}. "
            f"Verifie csv_mapping.ligne_entete dans config/config.yaml.")

    mapping = mapper_colonnes(df, forcage.get("colonnes"), rapport)
    rapport.colonnes_detectees = dict(mapping)

    # --- dates ------------------------------------------------------------
    col_date = df[mapping["date"]]
    fmt = forcage.get("format_date") or detecter_format_date(col_date)
    if fmt:
        dates = pd.to_datetime(col_date, format=fmt, errors="coerce")
        rapport.format_date = fmt
    else:
        dates = pd.to_datetime(col_date, errors="coerce", dayfirst=True)
        rapport.format_date = "auto (dayfirst=True)"
        rapport.avertissements.append(
            "Format de date non identifie de facon fiable : lecture jour/mois/annee "
            "par defaut. Verifie les dates dans l'apercu, et au besoin fixe "
            "csv_mapping.format_date.")

    # Dates impossibles : « 31/12/9999 » (sentinelle « sans date » de certains
    # exports) ou faute de saisie. En base, elles fabriquaient des mois fantomes.
    borne_basse = pd.Timestamp("1990-01-01")
    borne_haute = pd.Timestamp.today().normalize() + pd.Timedelta(days=366)
    hors_bornes = dates.notna() & ((dates < borne_basse) | (dates > borne_haute))
    # pandas 2 (Python 3.10) ne represente pas l'an 9999 : la date devient vide
    # au lieu d'etre lue. Meme diagnostic qu'avec pandas 3, pour le meme fichier.
    nb_hors_bornes = int(hors_bornes.sum())
    if fmt:
        def _annee_impossible(valeur) -> bool:
            try:
                annee = datetime.strptime(str(valeur).strip(), fmt).year
            except ValueError:
                return False
            return annee < borne_basse.year or annee > borne_haute.year
        vides = dates.isna() & col_date.notna()
        if vides.any():
            nb_hors_bornes += int(col_date[vides].map(_annee_impossible).sum())
    if nb_hors_bornes:
        rapport.avertissements.append(
            f"{nb_hors_bornes} ligne(s) ecartee(s) : date impossible (avant 1990 "
            f"ou plus d'un an apres aujourd'hui, par exemple 31/12/9999 utilise comme "
            f"« sans date »).")
        dates = dates.mask(hors_bornes)

    # --- montants ---------------------------------------------------------
    if "montant" in mapping:
        montants = df[mapping["montant"]].map(parser_montant)
        source_montant = f"colonne unique {mapping['montant']!r}"
    else:
        debit = (df[mapping["debit"]].map(parser_montant).fillna(0.0)
                 if "debit" in mapping else 0.0)
        credit = (df[mapping["credit"]].map(parser_montant).fillna(0.0)
                  if "credit" in mapping else 0.0)
        # Certaines banques ecrivent deja le debit en negatif : abs() uniformise.
        montants = abs(credit) - abs(debit)
        source_montant = "credit - debit"

    montants = pd.to_numeric(montants, errors="coerce")

    # Colonne "sens" (D/C) : certaines banques donnent tout en positif.
    # On n'y touche QUE si la colonne contient vraiment des marqueurs D/C :
    # une colonne "Type" pleine de CARD_PAYMENT ne doit rien inverser.
    if "sens" in mapping and "montant" in mapping:
        sens = df[mapping["sens"]].astype(str).str.strip().str.upper()
        valeurs = {v for v in sens.unique() if v and v != "NAN"}
        credible = valeurs and valeurs <= set(_SENS_DEBIT) | set(_SENS_CREDIT)
        if credible:
            est_debit = sens.isin(_SENS_DEBIT)
            montants = montants.abs() * est_debit.map({True: -1.0, False: 1.0})
            source_montant += f" + colonne sens {mapping['sens']!r}"
        else:
            apercu = ", ".join(sorted(valeurs)[:4])
            rapport.avertissements.append(
                f"Colonne {mapping['sens']!r} ignorée pour le signe : elle "
                f"contient {apercu}… et non des marqueurs débit/crédit.")
            mapping.pop("sens")
            rapport.colonnes_detectees.pop("sens", None)

    # Frais preleves en plus du montant (retrait DAB, change) : ils sortent du
    # compte comme le reste, les oublier sous-estime la depense reelle.
    if "frais" in mapping and forcage.get("deduire_frais", True):
        frais = df[mapping["frais"]].map(parser_montant).fillna(0.0).abs()
        if frais.sum() > 0:
            montants = montants - frais
            source_montant += f" - frais {mapping['frais']!r}"

    inverser = forcage.get("inverser_signe")
    if inverser is None:
        # Garde-fou : un releve ou (presque) tout est positif est suspect.
        valides = montants.dropna()
        if len(valides) >= 5 and (valides > 0).mean() >= 0.9 and "sens" not in mapping:
            rapport.avertissements.append(
                "Plus de 90 % des montants sont positifs alors que la convention "
                "attendue est 'depense = negatif'. Si ton releve liste les depenses "
                "en positif, mets csv_mapping.inverser_signe: true dans "
                "config/config.yaml et relance l'import.")
    elif inverser:
        montants = -montants
        source_montant += " (signe inverse via config)"

    rapport.convention_montant = source_montant + "  [depense = negatif]"

    # --- assemblage -------------------------------------------------------
    compte_defaut = compte or config.compte_par_defaut
    if "compte" in mapping:
        comptes = df[mapping["compte"]].fillna("").astype(str).str.strip()
        comptes = comptes.where(comptes != "", compte_defaut)
    else:
        comptes = pd.Series([compte_defaut] * len(df), index=df.index)

    libelles = df[mapping["libelle"]].fillna("").astype(str).str.strip()

    # --- etats a ecarter : annule, refuse, en attente ----------------------
    etats_ignores = tuple(
        str(e).upper() for e in forcage.get("etats_ignores", ETATS_IGNORES))
    if "statut" in mapping:
        etats = df[mapping["statut"]].fillna("").astype(str).str.strip().str.upper()
    else:
        etats = pd.Series([""] * len(df), index=df.index)

    # --- devise : ne jamais additionner des monnaies differentes -----------
    devises = None
    if "devise" in mapping and forcage.get("devise_unique", True):
        devises = df[mapping["devise"]].fillna("").astype(str).str.strip().str.upper()
        presentes = {d for d in devises.unique() if d}
        if len(presentes) > 1:
            attendue = config.devise.upper()
            if attendue not in presentes:
                raise ErreurIngestion(
                    f"Le fichier mélange plusieurs devises ({', '.join(sorted(presentes))}) "
                    f"et aucune ne correspond à general.devise ({config.devise}). "
                    f"Exporte un relevé par devise, ou corrige general.devise "
                    f"dans config/config.yaml.")
            rapport.avertissements.append(
                f"Plusieurs devises présentes ({', '.join(sorted(presentes))}) : "
                f"seules les lignes en {attendue} sont importées. Additionner des "
                f"monnaies différentes n'aurait aucun sens.")
        else:
            devises = None      # une seule devise : rien a filtrer

    lignes_valides: list[dict] = []
    ignorees = 0
    ecartees_etat: dict[str, int] = {}
    ecartees_devise = 0
    compteur_occurrences: dict[tuple, int] = {}

    for idx in df.index:
        date = dates.get(idx)
        montant = montants.get(idx)
        libelle = libelles.get(idx, "")

        etat = etats.get(idx, "")
        if etat and etat in etats_ignores:
            ecartees_etat[etat] = ecartees_etat.get(etat, 0) + 1
            continue

        if devises is not None and devises.get(idx, "") != config.devise.upper():
            ecartees_devise += 1
            continue

        if pd.isna(date) or pd.isna(montant) or not str(libelle).strip():
            ignorees += 1
            continue
        if float(montant) == 0.0:
            ignorees += 1          # lignes de solde / operations nulles
            continue

        montant = float(montant)
        date_iso = date.strftime("%Y-%m-%d")
        sig = calcul_signature(libelle)
        cpt = str(comptes.get(idx, compte_defaut))

        cle = (cpt, date_iso, round(montant, 2), sig)
        occurrence = compteur_occurrences.get(cle, 0)
        compteur_occurrences[cle] = occurrence + 1

        lignes_valides.append({
            "uid": calculer_uid(cpt, date_iso, montant, sig, occurrence),
            "date_op": date_iso,
            "mois": date_iso[:7],
            "libelle": str(libelle),
            "signature": sig,
            "montant": round(montant, 2),
            "compte": cpt,
        })

    if not lignes_valides:
        raise ErreurIngestion(
            "Aucune operation exploitable n'a pu etre extraite "
            f"({ignorees} lignes ecartees faute de date, de libelle ou de montant "
            "valide). Verifie le mapping de colonnes affiche ci-dessus.")

    rapport.lignes_lues = len(lignes_valides)
    rapport.lignes_ignorees = ignorees

    if ecartees_etat:
        detail = ", ".join(f"{nb} {etat}" for etat, nb in sorted(ecartees_etat.items()))
        rapport.avertissements.append(
            f"{sum(ecartees_etat.values())} ligne(s) écartée(s) car sans mouvement "
            f"réel ({detail}). Une opération en attente reviendra dans un prochain "
            f"export une fois confirmée.")
    if ecartees_devise:
        rapport.avertissements.append(
            f"{ecartees_devise} ligne(s) écartée(s) : devise différente de "
            f"{config.devise}.")
    # Apercu volontairement masque : ce rapport peut finir dans un log
    rapport.exemples = [
        f"{l['date_op']}  {l['montant']:>10.2f}  {masquer(l['libelle'])}"
        for l in lignes_valides[:3]
    ]

    if ignorees > len(lignes_valides) * 0.2:
        rapport.avertissements.append(
            f"{ignorees} lignes ecartees sur {ignorees + len(lignes_valides)} : "
            f"c'est beaucoup. Le mapping de colonnes est peut-etre a revoir.")

    return lignes_valides, rapport, _empreinte_fichier(chemin)
