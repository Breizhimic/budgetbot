r"""Installation de BudgetBot sur ce PC : raccourcis, demarrage, premier lancement.

Lance par « Installer BudgetBot » a la racine du dossier : .bat sous Windows,
.command sous macOS, installer.sh sous Linux (ces deux-la preparent d'abord
l'environnement Python, voir outils/installer.sh). Rien n'est copie ailleurs :
BudgetBot reste dans son dossier (deplacable : relancer l'installation refait
les raccourcis). Aucun droit administrateur.

Nouvel ordinateur : sans ancienne installation sur celui-ci, l'installateur
propose de reprendre une sauvegarde faite sur l'autre (budgetbot/sauvegarde.py).

Nouvelle version : si une ancienne installation est trouvee (raccourcis, ou
dossier extrait a cote), l'installateur propose de l'arreter et d'en reprendre
les operations, regles, budgets, reglages et l'acces depuis le telephone
(budgetbot/mise_a_jour.py). Les donnees de l'ancien dossier ne sont pas modifiees.

    python\python.exe -s outils\installer.py
    python\python.exe -s outils\installer.py --demarrage non --sans-bureau --sans-lancer
    python\python.exe -s outils\installer.py --ancienne-version "D:\BudgetBot"
    python\python.exe -s outils\installer.py --ancienne-version non
    python\python.exe -s outils\installer.py --sauvegarde budgetbot-sauvegarde-2026-10-26.zip
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
sys.path.insert(0, str(RACINE / "outils"))
from budgetbot import systeme  # noqa: E402

BIBLIOTHEQUES = ("pandas", "numpy", "flask", "matplotlib", "yaml")


def _titre(texte: str) -> None:
    print(f"\n  {texte}\n  " + "-" * len(texte))


def problemes() -> list[str]:
    """Ce qui empecherait BudgetBot de fonctionner, en clair. Vide = tout va bien."""
    trouves = []
    manquantes = [nom for nom in BIBLIOTHEQUES if importlib.util.find_spec(nom) is None]
    if manquantes:
        trouves.append(
            "Bibliothèques introuvables : " + ", ".join(manquantes) + ". Le dossier "
            "est peut-être incomplet : extrais à nouveau le fichier en entier"
            + ("." if systeme.WINDOWS else ", puis relance l'installation (il faut "
               "Internet pour télécharger les bibliothèques)."))
    essai = RACINE / "data" / ".essai_ecriture"
    try:
        essai.parent.mkdir(parents=True, exist_ok=True)
        essai.write_text("ok", encoding="utf-8")
        essai.unlink()
    except OSError:
        trouves.append(
            f"Impossible d'écrire dans {essai.parent}. Déplace le dossier BudgetBot "
            f"dans tes Documents, puis relance l'installation.")
    return trouves


def dossier_acceptable() -> bool:
    """Dossier synchronise avec un service en ligne : tes operations y partiraient.
    Il faut le vouloir explicitement. False : installation a interrompre."""
    service = systeme.service_en_ligne(RACINE)
    if service:
        _titre("Attention : ce dossier part en ligne")
        print(f"  Ce dossier est synchronisé avec {service} : tes opérations y seraient")
        print("  copiées, et la synchronisation peut abîmer la base de BudgetBot.")
        print("  Déplace le dossier BudgetBot ailleurs (ton dossier personnel, par exemple),")
        print("  puis relance l'installation.")
        reponse = _demander("  Continuer quand même ici ? Tape o pour oui, n pour non, "
                            "puis Entrée [n] : ", "n", "n")
        return reponse in ("o", "oui", "y", "yes")
    if systeme.MACOS and any(RACINE.is_relative_to(Path.home() / nom)
                             for nom in ("Documents", "Desktop", "Downloads")):
        print("\n  Conseil : range plutôt BudgetBot dans ton dossier personnel (Finder,")
        print("  menu Aller, Départ). macOS limite l'accès à ce dossier, ce qui peut gêner le")
        print("  démarrage automatique, et iCloud peut synchroniser Bureau et Documents.")
    return True


def _demander(question: str, defaut: str, sans_reponse: str) -> str:
    """Reponse tapee ; Entree seule = `defaut`. Sans console (entree fermee) :
    `sans_reponse`, toujours le choix qui ne touche a rien."""
    try:
        reponse = input(question).strip().lower()
    except EOFError:
        return sans_reponse
    return reponse or defaut


def demander_demarrage(defaut: bool = False) -> bool:
    print("\n  Démarrer BudgetBot automatiquement à l'ouverture de ta session ?")
    print("  (Il tourne alors discrètement en arrière-plan, sans fenêtre.)")
    if defaut:
        print("  (C'était le cas avec ton ancienne version.)")
    reponse = _demander("  Tape o pour oui, n pour non, puis Entrée "
                        + ("[o] : " if defaut else "[n] : "), "o" if defaut else "n", "n")
    return reponse in ("o", "oui", "y", "yes")


def choisir_ancienne(choix: str | None, raccourcis: dict):
    """L'ancienne installation a reprendre, ou None."""
    from budgetbot import mise_a_jour

    if choix == "non":
        return None
    if choix:
        ancienne = mise_a_jour.installation(Path(choix))
        if ancienne is None:
            print(f"\n  Aucune ancienne version avec des opérations dans {choix}.")
        return ancienne
    if mise_a_jour.nb_operations(RACINE / "data" / "budgetbot.db"):
        return None                   # dossier deja utilise : rien a reprendre
    trouvees = mise_a_jour.candidats(RACINE, raccourcis)
    if not trouvees:
        return None

    _titre("Ancienne version de BudgetBot")
    if len(trouvees) == 1:
        ancienne = trouvees[0]
        print(f"  Trouvée : {ancienne.dossier}")
        print(f"            {ancienne.resume()}")
        print("\n  Reprendre tes opérations, tes règles, tes budgets, tes réglages et")
        print("  l'accès depuis ton téléphone dans cette nouvelle version ?")
        print("  L'ancienne version sera arrêtée ; son dossier n'est pas modifié.")
        reponse = _demander("  Tape o pour oui, n pour non, puis Entrée [o] : ", "o", "n")
        return ancienne if reponse in ("o", "oui", "y", "yes") else None
    for numero, ancienne in enumerate(trouvees, 1):
        print(f"  {numero}. {ancienne.dossier}")
        print(f"     {ancienne.resume()}")
    print("  0. aucune, ne rien reprendre")
    print("\n  Laquelle reprendre dans cette nouvelle version ? L'ancienne version sera")
    print("  arrêtée ; son dossier n'est pas modifié.")
    reponse = _demander("  Tape son numéro puis Entrée [1] : ", "1", "0")
    try:
        numero = int(reponse)
    except ValueError:
        numero = 0
    return trouvees[numero - 1] if 1 <= numero <= len(trouvees) else None


def _chemin_glisse(texte: str) -> Path | None:
    """Fichier glisse dans la fenetre : Windows l'entoure de guillemets, le
    Terminal du Mac protege les espaces par des barres obliques inverses."""
    texte = texte.strip().strip('"').strip("'")
    if not texte:
        return None
    if not systeme.WINDOWS:
        texte = texte.replace("\\ ", " ")
    return Path(texte).expanduser()


def proposer_sauvegarde(choix: str | None) -> bool:
    """Nouvel ordinateur : reprendre une sauvegarde faite sur l'autre.
    False : installation a interrompre (sauvegarde illisible donnee en option)."""
    from budgetbot import configuration, sauvegarde, stockage

    if choix == "non" or mise_a_jour_nb_operations():
        return True
    if choix:
        chemin = Path(choix)
    else:
        _titre("Tu viens d'un autre ordinateur ?")
        print("  Si tu as une sauvegarde de BudgetBot (fichier budgetbot-sauvegarde-....zip,")
        print("  faite dans Réglages sur l'autre ordinateur), glisse-la dans cette fenêtre")
        print("  puis appuie sur Entrée. Sinon, appuie simplement sur Entrée.")
        try:
            saisie = input("  Sauvegarde : ")
        except EOFError:
            saisie = ""
        chemin = _chemin_glisse(saisie)
        if chemin is None:
            return True
    config = configuration.charger()
    conn = stockage.connexion(None)
    try:
        contenu, avertissements = sauvegarde.restaurer(chemin, conn, config)
    except sauvegarde.ErreurSauvegarde as exc:
        print(f"  {exc}")
        print("  Rien n'a été repris. Tu pourras restaurer ta sauvegarde plus tard,")
        print("  dans BudgetBot : onglet Réglages, « Restaurer une sauvegarde ».")
        return choix is None
    finally:
        conn.close()
    print(f"  Repris : {contenu.resume()}.")
    for avertissement in avertissements:
        print(f"  Attention : {avertissement}")
    print("  L'accès depuis le téléphone dépend de l'ordinateur : s'il te sert,")
    print("  réactive-le ensuite avec « Acces mobile ».")
    return True


def mise_a_jour_nb_operations() -> int:
    from budgetbot import mise_a_jour
    return mise_a_jour.nb_operations(RACINE / "data" / "budgetbot.db")


def reprendre(ancienne) -> bool:
    """Recupere l'ancienne installation. False : installation a interrompre."""
    from budgetbot import mise_a_jour

    _titre("Reprise de ton ancienne version")
    try:
        bilan = mise_a_jour.recuperer(ancienne.dossier, RACINE)
    except mise_a_jour.ErreurMiseAJour as exc:
        print(f"  {exc}")
        return False
    except Exception as exc:  # noqa: BLE001 -- tout echec doit rester lisible
        print(f"  La reprise a échoué : {type(exc).__name__} : {exc}")
        print("  Ton ancien dossier n'a pas été modifié. Ferme BudgetBot et les fichiers")
        print("  ouverts de ce dossier, puis relance l'installation.")
        return False
    repris = [f"{bilan.operations} opération(s)", f"{bilan.regles} règle(s) apprise(s)"]
    if bilan.reglages:
        repris.append("tes catégories, budgets et réglages")
    if bilan.acces_mobile:
        repris.append("l'accès depuis ton téléphone (même adresse)")
    print("  Repris : " + ", ".join(repris) + ".")
    for avertissement in bilan.avertissements:
        print(f"  Attention : {avertissement}")
    print("  Ton ancien dossier n'a pas été modifié. Quand tu auras vérifié que tout")
    print("  est là, tu pourras le supprimer :")
    print(f"    {ancienne.dossier}")
    return True


def main(argv: list[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(description="Installer BudgetBot sur cet ordinateur.")
    analyseur.add_argument("--demarrage", choices=("oui", "non"),
                           help="ne pas poser la question du démarrage automatique")
    analyseur.add_argument("--sans-bureau", action="store_true",
                           help="ne pas créer de raccourci sur le Bureau (Windows), dans "
                                "Applications (macOS) ni sur le Bureau (Linux)")
    analyseur.add_argument("--sans-lancer", action="store_true",
                           help="ne pas ouvrir BudgetBot à la fin")
    analyseur.add_argument("--ancienne-version", metavar="DOSSIER",
                           help="dossier de l'ancienne version à reprendre, sans question ; "
                                "« non » pour ne rien chercher")
    analyseur.add_argument("--sauvegarde", metavar="FICHIER",
                           help="sauvegarde d'un autre ordinateur à reprendre, sans "
                                "question ; « non » pour ne pas la proposer")
    args = analyseur.parse_args(argv)

    _titre("Installation de BudgetBot")
    print(f"  Dossier : {RACINE}")

    bloquants = problemes()
    if bloquants:
        print("\n  L'installation ne peut pas continuer :")
        for probleme in bloquants:
            print(f"    - {probleme}")
        return 1
    print("  Vérifications : tout est en place.")
    if not dossier_acceptable():
        print("\n  Installation interrompue : rien n'a été modifié.")
        return 1

    import creer_raccourcis
    from budgetbot import mise_a_jour

    raccourcis = {} if args.ancienne_version == "non" else mise_a_jour.lire_raccourcis()
    ancienne = choisir_ancienne(args.ancienne_version, raccourcis)
    if ancienne and not reprendre(ancienne):
        return 1
    if not ancienne and not proposer_sauvegarde(
            args.sauvegarde or ("non" if args.ancienne_version and args.ancienne_version != "non"
                                else None)):
        return 1
    # Demarrage automatique de l'ancienne version : propose par defaut, et
    # retire si la personne n'en veut plus (il relancerait l'ancien dossier).
    demarrage_ancien = bool(ancienne) and raccourcis.get("Startup") == ancienne.dossier

    demarrage = (args.demarrage == "oui" if args.demarrage
                 else demander_demarrage(demarrage_ancien))
    options = [] if args.sans_bureau else ["--bureau"]
    # « non » ne retire rien : on ne touche au demarrage de la session que
    # pour y ajouter BudgetBot quand la personne le demande -- ou pour en
    # retirer l'entree de l'ancienne version reprise.
    if demarrage:
        options.append("--demarrage")
    elif demarrage_ancien:
        options.append("--retirer-demarrage")

    _titre("Raccourcis")
    # Le detail technique de creer_raccourcis (chemins, options en ligne de
    # commande) n'aide pas ici : on ne le montre qu'en cas d'echec.
    detail = io.StringIO()
    try:
        with contextlib.redirect_stdout(detail):
            code = creer_raccourcis.main(options)
    except Exception as exc:  # noqa: BLE001 -- tout echec doit rester lisible
        detail.write(f"\n{type(exc).__name__} : {exc}\n")
        code = 1
    if code != 0:
        print(detail.getvalue())
        print("\n  Les raccourcis n'ont pas pu être créés. Tu peux quand même utiliser")
        print("  BudgetBot en double-cliquant sur « Lancer BudgetBot ».")
        return code or 1
    ou = ("sur ton Bureau" if systeme.WINDOWS else
          "dans tes Applications (Launchpad, ou Spotlight : tape BudgetBot)" if systeme.MACOS
          else "dans le menu des applications (tape BudgetBot)")
    if not args.sans_bureau:
        print(f"  « BudgetBot » {ou}.")
    print("  Dossier « Raccourcis » : « BudgetBot » et « Arrêter BudgetBot ».")
    print("  Démarrage automatique : " + ("activé." if demarrage else "non."))

    _titre("C'est prêt")
    if not args.sans_bureau:
        print(f"  « BudgetBot » est {ou} : ouvre-le pour afficher")
        print("  BudgetBot dans ton navigateur.")
    print("  Pour l'arrêter : dossier « Raccourcis » > « Arrêter BudgetBot »"
          + (", ou « Arrêter BudgetBot » dans le menu." if systeme.LINUX else "."))
    print("  Tes données resteront dans le dossier « data » : pense à le sauvegarder.")

    if not args.sans_lancer:
        print("\n  Ouverture de BudgetBot...")
        from budgetbot import cli
        cli.main(["ouvrir"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
