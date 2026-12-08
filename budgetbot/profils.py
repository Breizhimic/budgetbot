"""Plusieurs personnes sur la meme machine : une instance BudgetBot par profil.

Un profil est un dossier autonome sous profils/<cle>/ :

    profils/marie/config/config.yaml              ports, acces distant
    profils/marie/config/rules.yaml               regles de categorisation
    profils/marie/config/personnalisation.yaml    ecrit par l'onglet Reglages
    profils/marie/data/budgetbot.db               transactions
    profils/marie/data/incoming/                  releves deposes
    profils/marie/data/reports/                   bilans
    profils/marie/data/models/                    classifieur de secours
    profils/marie/data/logs/                      journal du service

Rien n'est partage : ni base, ni categories, ni budgets, ni releves, ni
rapports. Le cloisonnement vient du systeme de fichiers et de ports distincts,
pas d'un filtre applicatif : aucune requete SQL ne peut donc melanger deux
profils, meme en cas de bug dans une page.

Chaque profil a son propre port web local, son propre port d'acces distant et
sa propre liste d'identites Tailscale autorisees. Un profil cree sans identite
Tailscale a l'acces distant DESACTIVE : laisser la liste vide voudrait dire
« tout utilisateur de mon tailnet », soit l'inverse du cloisonnement voulu.
"""

from __future__ import annotations

import re
import shutil
import socket
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

from . import configuration, tailscale
from .configuration import DOSSIER_CONFIG, RACINE, ErreurConfig

DOSSIER_PROFILS = RACINE / "profils"
NOM_METADONNEES = "profil.yaml"

# Profil principal : les ports historiques, deja documentes dans config.yaml.
CLE_PRINCIPAL = "principal"
PORT_WEB_PRINCIPAL = 8765
PORT_DISTANT_PRINCIPAL = 8766
PORT_TAILSCALE_PRINCIPAL = 10000

# Chaque profil supplementaire prend une tranche de 10 ports, pour laisser de
# la place a d'eventuels ports futurs sans jamais empieter sur le voisin.
PAS_PORTS = 10

# Noms de dossier a ne pas utiliser : soit reserves, soit source de confusion.
CLES_RESERVEES = {CLE_PRINCIPAL, "config", "data", "logs", "profils",
                  "budgetbot", "venv", "raccourcis", "outils", "tests"}


class ErreurProfil(RuntimeError):
    """Operation impossible sur un profil : message destine a l'utilisateur."""


# ---------------------------------------------------------------------------
# Identite d'un profil
# ---------------------------------------------------------------------------
def cle_depuis_nom(nom: str) -> str:
    """Nom lisible -> nom de dossier sans accent ni espace ni majuscule."""
    sans_accent = "".join(
        c for c in unicodedata.normalize("NFKD", str(nom or ""))
        if not unicodedata.combining(c))
    cle = re.sub(r"[^a-z0-9]+", "_", sans_accent.lower()).strip("_")
    if not cle:
        raise ErreurProfil(
            f"« {nom} » ne donne aucun nom de dossier utilisable "
            f"(il faut au moins une lettre ou un chiffre).")
    if len(cle) > 32:
        cle = cle[:32].rstrip("_")
    if cle in CLES_RESERVEES:
        raise ErreurProfil(f"« {cle} » est un nom réservé. Choisis-en un autre.")
    return cle


@dataclass(frozen=True)
class Profil:
    """Un jeu complet de fichiers et de ports, independant des autres."""

    cle: str
    nom: str
    dossier: Path
    port_web: int
    port_distant: int
    port_tailscale: int
    utilisateurs: tuple[str, ...] = ()
    acces_distant: bool = False
    principal: bool = False

    # -- chemins ------------------------------------------------------------
    @property
    def chemin_config(self) -> Path:
        return (DOSSIER_CONFIG if self.principal else self.dossier / "config") / "config.yaml"

    @property
    def chemin_regles(self) -> Path:
        return (DOSSIER_CONFIG if self.principal else self.dossier / "config") / "rules.yaml"

    @property
    def chemin_db(self) -> Path:
        if self.principal:
            return configuration.CHEMIN_DB
        return self.dossier / "data" / "budgetbot.db"

    @property
    def chemin_journal(self) -> Path:
        return self.chemin_db.parent / "logs" / "budgetbot.log"

    # -- aide a l'affichage -------------------------------------------------
    @property
    def url_locale(self) -> str:
        return f"http://127.0.0.1:{self.port_web}/"

    def commande_tailscale(self, activer: bool = True) -> str:
        """La commande a lancer sur CETTE machine pour publier ce profil."""
        if activer:
            return (f"tailscale serve --bg --https={self.port_tailscale} "
                    f"http://127.0.0.1:{self.port_distant}")
        return f"tailscale serve --https={self.port_tailscale} off"

    def options_cli(self) -> list[str]:
        """Les options a passer a `python -m budgetbot` pour ce profil."""
        if self.principal:
            return []
        return ["--config", str(self.chemin_config),
                "--regles", str(self.chemin_regles),
                "--db", str(self.chemin_db)]

    def existe(self) -> bool:
        return self.chemin_config.exists()


# ---------------------------------------------------------------------------
# Lecture
# ---------------------------------------------------------------------------
def _lire_yaml(chemin: Path) -> dict:
    if not chemin.exists():
        return {}
    with open(chemin, encoding="utf-8") as f:
        contenu = yaml.safe_load(f) or {}
    return contenu if isinstance(contenu, dict) else {}


def _entier(valeur, defaut: int) -> int:
    try:
        return int(valeur)
    except (TypeError, ValueError):
        return defaut


def profil_principal() -> Profil:
    """Le profil historique : config/ et data/ a la racine du projet."""
    brut = _lire_yaml(DOSSIER_CONFIG / "config.yaml")
    distant = brut.get("acces_distant") or {}
    utilisateurs = tuple(str(u).strip() for u in (distant.get("utilisateurs_autorises") or []) if u)
    return Profil(
        cle=CLE_PRINCIPAL,
        nom="Principal (toi)",
        dossier=RACINE,
        port_web=_entier((brut.get("web") or {}).get("port"), PORT_WEB_PRINCIPAL),
        port_distant=_entier(distant.get("port"), PORT_DISTANT_PRINCIPAL),
        port_tailscale=PORT_TAILSCALE_PRINCIPAL,
        utilisateurs=utilisateurs,
        acces_distant=bool(distant.get("actif")),
        principal=True)


def _profil_depuis_dossier(dossier: Path) -> Profil | None:
    brut = _lire_yaml(dossier / "config" / "config.yaml")
    if not brut:
        return None
    meta = _lire_yaml(dossier / NOM_METADONNEES)
    distant = brut.get("acces_distant") or {}
    rang = _entier(meta.get("rang"), 1)
    utilisateurs = tuple(str(u).strip() for u in (distant.get("utilisateurs_autorises") or []) if u)
    return Profil(
        cle=dossier.name,
        nom=str(meta.get("nom") or dossier.name),
        dossier=dossier,
        port_web=_entier((brut.get("web") or {}).get("port"),
                         PORT_WEB_PRINCIPAL + PAS_PORTS * rang),
        port_distant=_entier(distant.get("port"),
                             PORT_DISTANT_PRINCIPAL + PAS_PORTS * rang),
        port_tailscale=_entier(meta.get("port_tailscale"),
                               PORT_TAILSCALE_PRINCIPAL + rang),
        utilisateurs=utilisateurs,
        acces_distant=bool(distant.get("actif")))


def lister(inclure_principal: bool = True) -> list[Profil]:
    """Tous les profils, le principal d'abord puis les autres par nom."""
    autres = []
    if DOSSIER_PROFILS.exists():
        for dossier in sorted(DOSSIER_PROFILS.iterdir()):
            if not dossier.is_dir() or dossier.name.startswith("."):
                continue
            profil = _profil_depuis_dossier(dossier)
            if profil is not None:
                autres.append(profil)
    return ([profil_principal()] if inclure_principal else []) + autres


def trouver(cle: str) -> Profil:
    """Un profil par sa cle. Leve ErreurProfil si inconnu."""
    demande = str(cle or "").strip().lower()
    if demande in ("", CLE_PRINCIPAL, "moi"):
        return profil_principal()
    for profil in lister(inclure_principal=False):
        if profil.cle == demande:
            return profil
    connus = ", ".join(p.cle for p in lister()) or CLE_PRINCIPAL
    raise ErreurProfil(f"Profil « {cle} » inconnu. Profils existants : {connus}.")


def collisions_de_ports() -> list[str]:
    """Deux profils qui se disputent un port : un seul demarrerait."""
    vus: dict[int, str] = {}
    problemes = []
    for profil in lister():
        for role, port in (("web", profil.port_web),
                           ("accès distant", profil.port_distant)):
            if port in vus:
                problemes.append(
                    f"port {port} ({role}) utilisé par « {profil.cle} » "
                    f"et par « {vus[port]} »")
            else:
                vus[port] = profil.cle
    return problemes


# ---------------------------------------------------------------------------
# Tailscale (lecture seule, au mieux : sans Tailscale, on fait sans)
# ---------------------------------------------------------------------------
def ports_publies() -> tuple[set[int], set[int]]:
    """Voir tailscale.ports_publies()."""
    return tailscale.ports_publies()


def adresse_tailnet(profil: Profil) -> str | None:
    """Adresse HTTPS de ce profil sur le tailnet, si Tailscale repond."""
    machine = tailscale.nom_machine(tailscale.statut())
    return tailscale.adresse(machine, profil.port_tailscale) if machine else None


def nom_du_tailnet() -> str | None:
    """Nom du tailnet que la personne invitee doit rejoindre."""
    return tailscale.nom_tailnet(tailscale.statut())


def _ecoute(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as prise:
        prise.settimeout(0.3)
        return prise.connect_ex(("127.0.0.1", port)) == 0


# ---------------------------------------------------------------------------
# Creation
# ---------------------------------------------------------------------------
def _rang_libre() -> int:
    """Premiere tranche de ports libre : profils, tailscale serve, ecoute locale.

    Un port HTTPS deja publie sur le tailnet est le cas grave : `tailscale
    serve --https=N` remplacerait la publication d'un autre service.
    """
    tailnet, locaux = ports_publies()
    for profil in lister():
        locaux.update({profil.port_web, profil.port_distant})
        tailnet.add(profil.port_tailscale)
    rang = 1
    while rang < 1000:
        web = PORT_WEB_PRINCIPAL + PAS_PORTS * rang
        distant = PORT_DISTANT_PRINCIPAL + PAS_PORTS * rang
        public = PORT_TAILSCALE_PRINCIPAL + rang
        if (web not in locaux and distant not in locaux and public not in tailnet
                and not _ecoute(web) and not _ecoute(distant)):
            return rang
        rang += 1
    raise ErreurProfil("Plus aucun jeu de ports libre pour un nouveau profil.")


_PORT = re.compile(r"^(?P<avant>\s*port:\s*)(?P<valeur>\S+)(?P<apres>.*)$")
_ACTIF = re.compile(r"^(?P<avant>\s*actif:\s*)(?P<valeur>\S+)(?P<apres>.*)$")
_AUTORISES = re.compile(r"^(?P<avant>\s*utilisateurs_autorises:\s*).*$")
_SECTION = re.compile(r"^(?P<nom>[A-Za-z_][\w-]*):\s*(#.*)?$")


def adapter_config(texte: str, port_web: int, port_distant: int,
                   utilisateurs: list[str], actif: bool | None = None) -> str:
    """Copie de config.yaml avec les ports et l'acces distant de ce profil.

    Reecriture ligne a ligne et non relecture YAML : config.yaml est surtout
    fait de commentaires qui expliquent chaque reglage, et un yaml.safe_dump
    les effacerait tous. On n'ecrit donc que les 4 valeurs concernees.

    Leve ErreurProfil si l'une des 4 est introuvable : mieux vaut echouer que
    livrer un profil qui ecouterait sur les ports du profil principal.

    `actif` : par defaut, actif des qu'une identite est autorisee. True avec une
    liste vide = tout le tailnet (cas d'une configuration reprise telle quelle).
    """
    actif = bool(utilisateurs) if actif is None else actif
    liste = "[" + ", ".join(f'"{u}"' for u in utilisateurs) + "]"
    attendus = {"web.port", "acces_distant.port",
                "acces_distant.actif", "acces_distant.utilisateurs_autorises"}
    faits: set[str] = set()

    section = None
    sortie = []
    for ligne in texte.splitlines(keepends=True):
        nu = ligne.rstrip("\r\n")
        entete = _SECTION.match(nu)
        if entete:
            section = entete.group("nom")

        def remplacer(motif: re.Pattern, valeur: str, cle: str) -> bool:
            correspondance = motif.match(nu)
            if not correspondance or cle in faits:
                return False
            apres = correspondance.groupdict().get("apres", "")
            fin = ligne[len(nu):]
            sortie.append(f"{correspondance.group('avant')}{valeur}{apres}{fin}")
            faits.add(cle)
            return True

        if section == "web" and remplacer(_PORT, str(port_web), "web.port"):
            continue
        if section == "acces_distant":
            if remplacer(_PORT, str(port_distant), "acces_distant.port"):
                continue
            if remplacer(_ACTIF, "true" if actif else "false",
                         "acces_distant.actif"):
                continue
            if remplacer(_AUTORISES, liste,
                         "acces_distant.utilisateurs_autorises"):
                continue
        sortie.append(ligne)

    manquants = attendus - faits
    if manquants:
        raise ErreurProfil(
            "config/config.yaml ne contient pas les réglages attendus "
            f"({', '.join(sorted(manquants))}) : profil non créé. "
            "Restaure config.yaml ou crée le profil à la main.")
    return "".join(sortie)


def creer(nom: str, utilisateurs: list[str] | None = None) -> Profil:
    """Cree un profil complet et verifie qu'il se charge. Idempotence : non.

    Le profil est refuse s'il existe deja : ecraser la configuration de
    quelqu'un d'autre ne doit jamais etre un effet de bord d'une faute de
    frappe. En cas d'echec de validation, le dossier tout juste cree est
    retire pour ne pas laisser un profil a moitie fait.
    """
    utilisateurs = [str(u).strip() for u in (utilisateurs or []) if str(u).strip()]
    cle = cle_depuis_nom(nom)
    dossier = DOSSIER_PROFILS / cle
    if dossier.exists():
        raise ErreurProfil(
            f"Le profil « {cle} » existe déjà ({dossier}). "
            f"Choisis un autre nom, ou supprime-le d'abord.")

    source = DOSSIER_CONFIG / "config.yaml"
    regles = DOSSIER_CONFIG / "rules.yaml"
    for chemin in (source, regles):
        if not chemin.exists():
            raise ErreurProfil(f"Fichier de référence introuvable : {chemin}")

    rang = _rang_libre()
    port_web = PORT_WEB_PRINCIPAL + PAS_PORTS * rang
    port_distant = PORT_DISTANT_PRINCIPAL + PAS_PORTS * rang
    port_tailscale = PORT_TAILSCALE_PRINCIPAL + rang

    # Tout ce qui peut echouer (lecture, reecriture) avant de creer le dossier.
    config_adaptee = adapter_config(
        source.read_text(encoding="utf-8"), port_web, port_distant, utilisateurs)

    try:
        (dossier / "config").mkdir(parents=True)
        (dossier / "data").mkdir(parents=True)
        (dossier / "config" / "config.yaml").write_text(
            config_adaptee, encoding="utf-8")
        shutil.copy2(regles, dossier / "config" / "rules.yaml")
        (dossier / NOM_METADONNEES).write_text(
            "# Profil BudgetBot. Ecrit par `python -m budgetbot profil creer`.\n"
            + yaml.safe_dump({"nom": str(nom).strip(),
                              "cle": cle,
                              "rang": rang,
                              "port_tailscale": port_tailscale,
                              "cree_le": datetime.now().strftime("%Y-%m-%d %H:%M")},
                             allow_unicode=True, sort_keys=False),
            encoding="utf-8")

        profil = trouver(cle)
        # Validation reelle : la configuration se charge-t-elle ?
        configuration.charger(profil.chemin_config, profil.chemin_regles)
        # Base et dossiers de travail, pour que `etat` reponde tout de suite.
        from . import stockage
        stockage.connexion(profil.chemin_db).close()
        for sous in ("incoming", "reports", "models", "logs"):
            (profil.chemin_db.parent / sous).mkdir(parents=True, exist_ok=True)
    except (ErreurConfig, ErreurProfil, OSError) as exc:
        shutil.rmtree(dossier, ignore_errors=True)
        raise ErreurProfil(f"Profil « {cle} » non créé : {exc}") from exc

    return profil


# ---------------------------------------------------------------------------
# Suppression
# ---------------------------------------------------------------------------
def supprimer(cle: str) -> Path:
    """Met le profil de cote au lieu de l'effacer. Retourne le nouveau chemin.

    Un renommage et non un effacement : les transactions d'une autre personne
    ne doivent pas disparaitre sur une seule commande. Le dossier mis de cote
    se supprime a la main quand on est sur.
    """
    profil = trouver(cle)
    if profil.principal:
        raise ErreurProfil(
            "Le profil principal ne se supprime pas. Pour vider ses données : "
            "python -m budgetbot reinitialiser")

    from . import arriere_plan
    pid = arriere_plan.pid_ecoutant(profil.port_web)
    if pid is not None:
        raise ErreurProfil(
            f"Le profil « {profil.cle} » est en cours d'exécution "
            f"(port {profil.port_web}). Arrête-le d'abord :\n"
            f"  python -m budgetbot --profil {profil.cle} arreter")

    destination = profil.dossier.with_name(
        f"{profil.cle}.mis-de-cote-{datetime.now():%Y%m%d-%H%M}")
    profil.dossier.rename(destination)
    return destination
