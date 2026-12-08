"""Acces depuis le telephone, via Tailscale : etat, activation, desactivation.

BudgetBot continue de n'ecouter que sur 127.0.0.1. Activer l'acces mobile :

1. ouvre le second port local (acces_distant) et n'y autorise QUE l'identite
   Tailscale de la personne ;
2. le fait publier par `tailscale serve`, en HTTPS, sur son tailnet
   uniquement (jamais `funnel`, qui l'ouvrirait a Internet).

Le telephone affiche alors BudgetBot qui tourne sur l'ordinateur : les donnees ne
quittent pas l'ordinateur, et celui-ci doit etre allume.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import configuration, profils, systeme, tailscale
from .configuration import Config

PORT_HTTPS_PREFERE = 443          # adresse sans numero de port : la plus simple a taper
PORT_HTTPS_SECOURS = 10000        # si 443 sert deja a un autre service du PC

LIEN_TELECHARGEMENT = "https://tailscale.com/download"
LIEN_HTTPS = "https://login.tailscale.com/admin/dns"


class ErreurAcces(RuntimeError):
    """Activation impossible : message clair, et un lien a ouvrir s'il y en a un."""

    def __init__(self, message: str, lien: str | None = None):
        super().__init__(message)
        self.lien = lien


@dataclass
class Etat:
    installe: bool
    connecte: bool
    identite: str | None
    machine: str | None
    https: bool
    actif: bool                   # acces_distant.actif dans la configuration
    autorises: list[str]
    port_local: int               # acces_distant.port
    port_https: int | None        # publication tailscale qui vise port_local

    @property
    def adresse(self) -> str | None:
        if self.machine and self.port_https:
            return tailscale.adresse(self.machine, self.port_https)
        return None

    @property
    def operationnel(self) -> bool:
        return bool(self.actif and self.connecte and self.adresse)


def etat(config: Config) -> Etat:
    statut = tailscale.statut()
    acces = config.acces_distant
    port_local = int(acces.get("port", profils.PORT_DISTANT_PRINCIPAL))
    port_https = next((p for p, cible in tailscale.publications() if cible == port_local),
                      None)
    return Etat(
        installe=tailscale.executable() is not None,
        connecte=tailscale.connecte(statut),
        identite=tailscale.identite(statut),
        machine=tailscale.nom_machine(statut),
        https=tailscale.https_actif(statut),
        actif=bool(acces.get("actif")),
        autorises=[str(u) for u in (acces.get("utilisateurs_autorises") or []) if u],
        port_local=port_local,
        port_https=port_https)


def _verifier_prerequis(e: Etat) -> None:
    if not e.installe:
        raise ErreurAcces(
            "Tailscale n'est pas installé sur cet ordinateur. Installe-le (gratuit), "
            "connecte-toi avec ton compte, puis relance.", LIEN_TELECHARGEMENT)
    if not e.connecte:
        ou = ("dans la barre des menus, en haut à droite" if systeme.MACOS else
              "commande « sudo tailscale up »" if systeme.LINUX else
              "icône près de l'horloge, en bas à droite")
        raise ErreurAcces(
            f"Tailscale est installé mais pas connecté. Ouvre Tailscale ({ou}), "
            "connecte-toi, puis relance.")
    if not e.identite:
        raise ErreurAcces(
            "Tailscale ne rattache cet ordinateur à aucun compte d'utilisateur (appareil "
            "« taggé »). Connecte Tailscale avec ton compte personnel, puis relance.")
    if not e.machine:
        raise ErreurAcces("Tailscale ne donne pas de nom à cet ordinateur (MagicDNS désactivé ?).",
                          LIEN_HTTPS)
    if not e.https:
        raise ErreurAcces(
            "Les certificats HTTPS ne sont pas activés sur ton réseau Tailscale. "
            "Sur la page qui va s'ouvrir, clique sur « Enable HTTPS » (une seule "
            "fois), puis relance.", LIEN_HTTPS)


def _port_https_libre(port_local: int) -> int:
    publies, _ = tailscale.ports_publies()
    if PORT_HTTPS_PREFERE not in publies:
        return PORT_HTTPS_PREFERE
    port = PORT_HTTPS_SECOURS
    while port in publies:
        port += 1
    return port


def _ecrire_config(config: Config, utilisateurs: list[str]) -> None:
    """Reecrit acces_distant dans config.yaml (ports inchanges), valide, recharge.

    Liste vide = acces desactive. En cas de configuration refusee, le fichier
    d'origine est remis en place.
    """
    chemin = config.chemin_config
    origine = chemin.read_text(encoding="utf-8")
    nouveau = profils.adapter_config(
        origine, int(config.web.get("port", profils.PORT_WEB_PRINCIPAL)),
        int(config.acces_distant.get("port", profils.PORT_DISTANT_PRINCIPAL)),
        utilisateurs)
    chemin.write_text(nouveau, encoding="utf-8")
    try:
        configuration.charger(config.chemin_config, config.chemin_regles, config.chemin_perso)
    except configuration.ErreurConfig:
        chemin.write_text(origine, encoding="utf-8")
        raise
    config.recharger_si_modifie(forcer=True)


def activer(config: Config, simulation: bool = False) -> Etat:
    """Autorise l'identite de cet ordinateur et publie BudgetBot sur le tailnet.

    Idempotent : une publication existante vers le port local est reutilisee.
    `simulation` : tout verifier et tout calculer, sans rien modifier.
    """
    e = etat(config)
    _verifier_prerequis(e)
    port_https = e.port_https or _port_https_libre(e.port_local)
    autorises = sorted(set(e.autorises) | {e.identite}) if e.actif else [e.identite]
    if simulation:
        e.actif, e.autorises, e.port_https = True, autorises, port_https
        return e

    if not (e.actif and e.identite in e.autorises):
        _ecrire_config(config, autorises)
    if e.port_https is None:
        resultat = tailscale.publier(port_https, e.port_local)
        if resultat is None or resultat.returncode != 0:
            detail = ((resultat.stderr or resultat.stdout) if resultat else "") or ""
            if not e.actif:
                _ecrire_config(config, [])          # pas de demi-activation
            raise ErreurAcces(
                "Tailscale a refusé de publier BudgetBot sur ton réseau privé.\n"
                + detail.strip()[-600:]
                + ("\nSous Linux, autorise ton compte une fois pour toutes avec : "
                   "sudo tailscale set --operator=$USER, puis relance."
                   if systeme.LINUX and ("denied" in detail.lower()
                                         or "operator" in detail.lower()) else ""),
                LIEN_HTTPS if "https" in detail.lower() else None)
    return etat(config)


def desactiver(config: Config) -> Etat:
    """Retire la publication et ferme le port distant (identites effacees)."""
    e = etat(config)
    if e.port_https is not None:
        resultat = tailscale.retirer(e.port_https)
        if resultat is None or resultat.returncode != 0:
            detail = ((resultat.stderr or resultat.stdout) if resultat else "") or ""
            raise ErreurAcces("Tailscale n'a pas retiré la publication.\n"
                              + detail.strip()[-600:])
    if e.actif:
        _ecrire_config(config, [])
    return etat(config)
